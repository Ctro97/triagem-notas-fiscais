import csv
import json
from pathlib import Path
from src.extractor import MockRegexNotaExtractor
from src.rules import (
    PedidoCompra,
    avaliar_nota,
    limpar_cnpj,
    limpar_numero_nota,
    validar_cnpj,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def carregar_pedidos_fixture() -> list[PedidoCompra]:
    pedidos = []
    with (DATA_DIR / "pedidos.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cnpj_orig = row["cnpj_fornecedor"].strip()
            pedidos.append(
                PedidoCompra(
                    pedido=row["pedido"].strip(),
                    cnpj_fornecedor=cnpj_orig,
                    cnpj_limpo=limpar_cnpj(cnpj_orig),
                    fornecedor=row["fornecedor"].strip(),
                    valor=float(row["valor"].strip()),
                    status=row["status"].strip().lower(),
                )
            )
    return pedidos


def test_validacao_cnpj_modulo_11():
    assert validar_cnpj("52.601.815/0001-20") is True
    assert validar_cnpj("39099603000128") is True
    # CNPJ da N08 com DV inválido
    assert validar_cnpj("51.819.093/0001-14") is False
    # CNPJ repetido ou tamanho errado
    assert validar_cnpj("11.111.111/1111-11") is False
    assert validar_cnpj("123") is False


def test_extractor_fallback_sem_chave_e_lixo():
    ext = MockRegexNotaExtractor()

    # Texto válido com ruído no final (N02)
    res = ext.extrair(
        "BETA SERVICOS LTDA CNPJ 90.830.166/0001-28\n"
        "NF-e nº 000.881 série 1\nRef. seu pedido PC-101\nVALOR TOTAL DA NOTA: R$ 320,50"
    )
    assert res.dados.cnpj_emitente == "90.830.166/0001-28"
    assert res.dados.numero_nota == "000.881"
    assert res.dados.numero_pedido == "PC-101"
    assert res.dados.valor_total == 320.50

    # Lixo completo devolvido -> não quebra e cai em Revisão humana por campos ausentes
    res_lixo = ext.extrair("Texto ilegível sem nenhum dado fiscal")
    assert res_lixo.dados.cnpj_emitente is None
    decisao = avaliar_nota(
        cnpj_emitente=res_lixo.dados.cnpj_emitente,
        numero_nota=res_lixo.dados.numero_nota,
        numero_pedido=res_lixo.dados.numero_pedido,
        valor_total=res_lixo.dados.valor_total,
        pedidos=carregar_pedidos_fixture(),
        notas_ja_processadas=set(),
    )
    assert decisao.status == "Revisão humana"
    assert decisao.regra_aplicada == "REGRA_CAMPO_OBRIGATORIO_AUSENTE"


def test_casos_de_borda_tolerancia_e_precedencia():
    pedidos = carregar_pedidos_fixture()

    # Limite exato de 0.5% acima em PC-100 (1500.00 * 1.005 = 1507.50) -> Aprovada
    dec_limite_ok = avaliar_nota("52.601.815/0001-20", "9001", "PC-100", 1507.50, pedidos, set())
    assert dec_limite_ok.status == "Aprovada"

    # 0.51% acima em PC-100 -> Revisão humana
    dec_revisao = avaliar_nota("52.601.815/0001-20", "9002", "PC-100", 1507.65, pedidos, set())
    assert dec_revisao.status == "Revisão humana"

    # Precedência: Duplicada vence mesmo se valor estourar 5% ou pedido não existir
    processadas = {(limpar_cnpj("52.601.815/0001-20"), limpar_numero_nota("4512"))}
    dec_dup = avaliar_nota("52.601.815/0001-20", "4512", "PC-999", 99999.00, pedidos, processadas)
    assert dec_dup.status == "Duplicada"

    # Precedência: Rejeitada (pedido fechado) vence de Revisão humana (valor > 50k)
    pedidos_com_alto_fechado = pedidos + [
        PedidoCompra("PC-200", "52.601.815/0001-20", limpar_cnpj("52.601.815/0001-20"), "Acme", 60000.0, "fechado")
    ]
    dec_rej_vence = avaliar_nota("52.601.815/0001-20", "9003", "PC-200", 60000.0, pedidos_com_alto_fechado, set())
    assert dec_rej_vence.status == "Rejeitada"


def test_gabarito_completo_12_notas():
    pedidos = carregar_pedidos_fixture()
    notas = json.loads((DATA_DIR / "notas.json").read_text(encoding="utf-8"))
    ext = MockRegexNotaExtractor()

    processadas: set[tuple[str, str]] = set()
    resultados: dict[str, str] = {}

    for nota in notas:
        conteudo = nota["conteudo"]
        if nota["formato"] == "json":
            cnpj = conteudo["cnpj_emitente"]
            nf = conteudo["numero_nota"]
            ped = conteudo.get("pedido")
            val = conteudo["valor_total"]
        else:
            extraido = ext.extrair(conteudo).dados
            cnpj = extraido.cnpj_emitente
            nf = extraido.numero_nota
            ped = extraido.numero_pedido
            val = extraido.valor_total

        decisao = avaliar_nota(cnpj, nf, ped, val, pedidos, processadas)
        resultados[nota["id"]] = decisao.status

        if decisao.status != "Duplicada" and limpar_cnpj(cnpj) and limpar_numero_nota(nf):
            processadas.add((limpar_cnpj(cnpj), limpar_numero_nota(nf)))

    gabarito_esperado = {
        "N01": "Aprovada",
        "N02": "Aprovada",
        "N03": "Aprovada",
        "N04": "Revisão humana",
        "N05": "Rejeitada",
        "N06": "Revisão humana",
        "N07": "Rejeitada",
        "N08": "Revisão humana",
        "N09": "Duplicada",
        "N10": "Revisão humana",
        "N11": "Rejeitada",
        "N12": "Rejeitada",
    }
    assert resultados == gabarito_esperado