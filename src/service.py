import csv
import json
from pathlib import Path
from typing import Optional
from psycopg.types.json import Jsonb

from src.db import get_connection
from src.extractor import NotaExtractor, get_extractor
from src.rules import (
    PedidoCompra,
    avaliar_nota,
    limpar_cnpj,
    limpar_numero_nota,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def carregar_dados_iniciais(
    pedidos_path: Optional[Path] = None,
    notas_path: Optional[Path] = None,
) -> dict:
    """Carrega pedidos.csv e notas.json para o Postgres de forma idempotente."""
    pedidos_file = pedidos_path or (DATA_DIR / "pedidos.csv")
    notas_file = notas_path or (DATA_DIR / "notas.json")

    pedidos_inseridos = 0
    notas_inseridas = 0

    with get_connection() as conn:
        with conn.cursor() as cur:
            # 1. Carga de pedidos (upsert idempotente)
            with pedidos_file.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    pedido_id = row["pedido"].strip()
                    cnpj_orig = row["cnpj_fornecedor"].strip()
                    fornecedor = row["fornecedor"].strip()
                    valor = float(row["valor"].strip())
                    status = row["status"].strip().lower()

                    cur.execute(
                        """
                        INSERT INTO pedidos_compra (pedido, cnpj_fornecedor, cnpj_limpo, fornecedor, valor, status)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (pedido) DO UPDATE SET
                            cnpj_fornecedor = EXCLUDED.cnpj_fornecedor,
                            cnpj_limpo = EXCLUDED.cnpj_limpo,
                            fornecedor = EXCLUDED.fornecedor,
                            valor = EXCLUDED.valor,
                            status = EXCLUDED.status;
                        """,
                        (pedido_id, cnpj_orig, limpar_cnpj(cnpj_orig), fornecedor, valor, status),
                    )
                    pedidos_inseridos += 1

            # 2. Carga de notas (não sobrescreve notas já carregadas/processadas)
            notas_raw = json.loads(notas_file.read_text(encoding="utf-8"))
            for item in notas_raw:
                cur.execute(
                    """
                    INSERT INTO notas_fiscais (id, formato, conteudo_bruto)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (id) DO NOTHING;
                    """,
                    (item["id"], item["formato"], Jsonb(item["conteudo"])),
                )
                if cur.rowcount > 0:
                    notas_inseridas += 1

    return {
        "pedidos_processados": pedidos_inseridos,
        "notas_novas_carregadas": notas_inseridas,
    }


def processar_notas_pendentes(
    extractor: Optional[NotaExtractor] = None,
    usar_ia: bool = True,
) -> dict:
    """
    Processa todas as notas pendentes garantindo:
    - Concorrência segura via FOR UPDATE SKIP LOCKED
    - Extração via LLM ou fallback sem chave
    - Decisão determinística em código
    - Persistência idempotente + trilha completa de auditoria
    """
    ext = extractor or get_extractor(forcar_mock=not usar_ia)
    resumo_status: dict[str, int] = {
        "Aprovada": 0,
        "Revisão humana": 0,
        "Rejeitada": 0,
        "Duplicada": 0,
    }
    detalhes_lote = []

    with get_connection() as conn:
        with conn.cursor() as cur:
            # Carrega pedidos de compra
            cur.execute("SELECT * FROM pedidos_compra;")
            pedidos = [
                PedidoCompra(
                    pedido=r["pedido"],
                    cnpj_fornecedor=r["cnpj_fornecedor"],
                    cnpj_limpo=r["cnpj_limpo"],
                    fornecedor=r["fornecedor"],
                    valor=float(r["valor"]),
                    status=r["status"],
                )
                for r in cur.fetchall()
            ]

            # Carrega chaves (cnpj_limpo, numero_nota_limpo) já processadas (exceto duplicadas)
            cur.execute("""
                SELECT cnpj_limpo, numero_nota_limpo
                FROM decisoes_notas
                WHERE status <> 'Duplicada'
                  AND cnpj_limpo IS NOT NULL
                  AND numero_nota_limpo IS NOT NULL;
            """)
            notas_ja_processadas = {
                (r["cnpj_limpo"], r["numero_nota_limpo"]) for r in cur.fetchall()
            }

            # Bloqueia apenas notas pendentes desta transação (evita processamento duplo concorrente)
            cur.execute("""
                SELECT id, formato, conteudo_bruto
                FROM notas_fiscais
                WHERE status_processamento = 'pendente'
                ORDER BY id ASC
                FOR UPDATE SKIP LOCKED;
            """)
            pendentes = cur.fetchall()

            for nota in pendentes:
                nota_id = nota["id"]
                formato = nota["formato"]
                conteudo = nota["conteudo_bruto"]

                if formato == "json" and isinstance(conteudo, dict):
                    cnpj_emitente = conteudo.get("cnpj_emitente")
                    numero_nota = str(conteudo.get("numero_nota")) if conteudo.get("numero_nota") is not None else None
                    numero_pedido = conteudo.get("pedido")
                    valor_total = float(conteudo["valor_total"]) if conteudo.get("valor_total") is not None else None
                    extrator_usado = "json_direto"
                    versao_prompt = None
                    saida_bruta = conteudo
                else:
                    texto = conteudo if isinstance(conteudo, str) else json.dumps(conteudo, ensure_ascii=False)
                    res_ext = ext.extrair(texto)
                    cnpj_emitente = res_ext.dados.cnpj_emitente
                    numero_nota = res_ext.dados.numero_nota
                    numero_pedido = res_ext.dados.numero_pedido
                    valor_total = res_ext.dados.valor_total
                    extrator_usado = res_ext.extrator_usado
                    versao_prompt = res_ext.versao_prompt
                    saida_bruta = res_ext.saida_bruta

                decisao = avaliar_nota(
                    cnpj_emitente=cnpj_emitente,
                    numero_nota=numero_nota,
                    numero_pedido=numero_pedido,
                    valor_total=valor_total,
                    pedidos=pedidos,
                    notas_ja_processadas=notas_ja_processadas,
                )

                cnpj_limpo = limpar_cnpj(cnpj_emitente) or None
                nf_limpo = limpar_numero_nota(numero_nota) or None

                # Grava decisão idempotente
                cur.execute(
                    """
                    INSERT INTO decisoes_notas (
                        nota_id, cnpj_emitente, cnpj_limpo, numero_nota, numero_nota_limpo,
                        numero_pedido, valor_total, status, motivo
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (nota_id) DO NOTHING;
                    """,
                    (
                        nota_id,
                        cnpj_emitente,
                        cnpj_limpo,
                        numero_nota,
                        nf_limpo,
                        decisao.pedido_casado,
                        valor_total,
                        decisao.status,
                        decisao.motivo,
                    ),
                )

                # Grava trilha imutável de auditoria
                cur.execute(
                    """
                    INSERT INTO auditoria_triagem (
                        nota_id, conteudo_entrada, extrator_usado, versao_prompt,
                        saida_extracao_bruta, regra_aplicada, status_resultante, detalhes_decisao
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        nota_id,
                        Jsonb(conteudo),
                        extrator_usado,
                        versao_prompt,
                        Jsonb(saida_bruta),
                        decisao.regra_aplicada,
                        decisao.status,
                        decisao.motivo,
                    ),
                )

                # Marca nota como processada
                cur.execute(
                    "UPDATE notas_fiscais SET status_processamento = 'processada' WHERE id = %s;",
                    (nota_id,),
                )

                # Atualiza conjunto em memória para detectar duplicadas dentro do mesmo lote (ex: N01 -> N09)
                if decisao.status != "Duplicada" and cnpj_limpo and nf_limpo:
                    notas_ja_processadas.add((cnpj_limpo, nf_limpo))

                resumo_status[decisao.status] = resumo_status.get(decisao.status, 0) + 1
                detalhes_lote.append(
                    {
                        "id": nota_id,
                        "status": decisao.status,
                        "regra": decisao.regra_aplicada,
                        "motivo": decisao.motivo,
                    }
                )

    return {
        "extrator_configurado": ext.nome,
        "total_processadas_agora": len(detalhes_lote),
        "resumo_por_status": resumo_status,
        "detalhes": detalhes_lote,
    }


def resetar_base_demo() -> dict:
    """Limpa as tabelas da demonstração para permitir novas rodadas de teste."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "TRUNCATE TABLE auditoria_triagem, decisoes_notas, notas_fiscais, pedidos_compra RESTART IDENTITY CASCADE;"
            )
    return {"mensagem": "Base de demonstração resetada com sucesso."}


def listar_notas(status_filtro: Optional[str] = None) -> list[dict]:
    mapa_status = {
        "revisao": "Revisão humana",
        "revisão": "Revisão humana",
        "revisão humana": "Revisão humana",
        "revisao humana": "Revisão humana",
        "aprovada": "Aprovada",
        "rejeitada": "Rejeitada",
        "duplicada": "Duplicada",
    }

    with get_connection() as conn:
        with conn.cursor() as cur:
            query = """
                SELECT
                    n.id,
                    n.formato,
                    n.status_processamento,
                    d.cnpj_emitente,
                    d.numero_nota,
                    d.numero_pedido,
                    d.valor_total,
                    d.status,
                    d.motivo,
                    d.decidido_por,
                    d.decidido_em
                FROM notas_fiscais n
                LEFT JOIN decisoes_notas d ON d.nota_id = n.id
            """
            params = ()
            if status_filtro:
                status_exato = mapa_status.get(status_filtro.strip().lower(), status_filtro)
                query += " WHERE d.status = %s"
                params = (status_exato,)

            query += " ORDER BY n.id ASC;"
            cur.execute(query, params)
            rows = cur.fetchall()
            for r in rows:
                if r.get("valor_total") is not None:
                    r["valor_total"] = float(r["valor_total"])
            return rows


def obter_detalhe_nota(nota_id: str) -> Optional[dict]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    n.id,
                    n.formato,
                    n.conteudo_bruto,
                    n.status_processamento,
                    d.cnpj_emitente,
                    d.numero_nota,
                    d.numero_pedido,
                    d.valor_total,
                    d.status,
                    d.motivo,
                    d.decidido_por,
                    d.decidido_em
                FROM notas_fiscais n
                LEFT JOIN decisoes_notas d ON d.nota_id = n.id
                WHERE n.id = %s;
                """,
                (nota_id.upper(),),
            )
            nota = cur.fetchone()
            if not nota:
                return None

            if nota.get("valor_total") is not None:
                nota["valor_total"] = float(nota["valor_total"])

            cur.execute(
                """
                SELECT
                    id,
                    extrator_usado,
                    versao_prompt,
                    conteudo_entrada,
                    saida_extracao_bruta,
                    regra_aplicada,
                    status_resultante,
                    detalhes_decisao,
                    registrado_em
                FROM auditoria_triagem
                WHERE nota_id = %s
                ORDER BY id ASC;
                """,
                (nota_id.upper(),),
            )
            nota["trilha_auditoria"] = cur.fetchall()
            return nota


def registrar_revisao_humana(nota_id: str, novo_status: str, analista: str, justificativa: str) -> dict:
    if novo_status not in ("Aprovada", "Rejeitada"):
        raise ValueError("Status da revisão deve ser 'Aprovada' ou 'Rejeitada'.")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT n.conteudo_bruto, d.status
                FROM notas_fiscais n
                JOIN decisoes_notas d ON d.nota_id = n.id
                WHERE n.id = %s
                FOR UPDATE;
                """,
                (nota_id.upper(),),
            )
            row = cur.fetchone()
            if not row:
                raise LookupError(f"Nota {nota_id} não encontrada ou ainda não processada.")
            if row["status"] != "Revisão humana":
                raise ValueError(f"Nota {nota_id} está com status '{row['status']}' e não aguarda revisão.")

            motivo_final = f"[Revisão por {analista}]: {justificativa}"
            cur.execute(
                """
                UPDATE decisoes_notas
                SET status = %s,
                    motivo = %s,
                    decidido_por = %s,
                    decidido_em = NOW()
                WHERE nota_id = %s;
                """,
                (novo_status, motivo_final, analista, nota_id.upper()),
            )

            cur.execute(
                """
                INSERT INTO auditoria_triagem (
                    nota_id, conteudo_entrada, extrator_usado, versao_prompt,
                    saida_extracao_bruta, regra_aplicada, status_resultante, detalhes_decisao
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
                """,
                (
                    nota_id.upper(),
                    Jsonb(row["conteudo_bruto"]),
                    "revisao_manual_humana",
                    None,
                    None,
                    "DECISAO_ANALISTA_CONTAS_A_PAGAR",
                    novo_status,
                    motivo_final,
                ),
            )

    return {"nota_id": nota_id.upper(), "status": novo_status, "decidido_por": analista}