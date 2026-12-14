import re
from dataclasses import dataclass
from typing import Optional


def limpar_cnpj(cnpj: Optional[str]) -> str:
    if not cnpj:
        return ""
    return re.sub(r"\D", "", str(cnpj))


def limpar_numero_nota(numero: Optional[str]) -> str:
    if not numero:
        return ""
    somente_digitos = re.sub(r"\D", "", str(numero))
    return somente_digitos.lstrip("0") or "0"


def validar_cnpj(cnpj: Optional[str]) -> bool:
    """Valida tamanho (14 dígitos) e dígitos verificadores (Módulo 11) do CNPJ."""
    digits = limpar_cnpj(cnpj)
    if len(digits) != 14 or digits == digits[0] * 14:
        return False

    pesos_1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    soma_1 = sum(int(digits[i]) * pesos_1[i] for i in range(12))
    resto_1 = soma_1 % 11
    dv_1 = 0 if resto_1 < 2 else 11 - resto_1

    pesos_2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    soma_2 = sum(int(digits[i]) * pesos_2[i] for i in range(13))
    resto_2 = soma_2 % 11
    dv_2 = 0 if resto_2 < 2 else 11 - resto_2

    return digits[-2:] == f"{dv_1}{dv_2}"


@dataclass
class PedidoCompra:
    pedido: str
    cnpj_fornecedor: str
    cnpj_limpo: str
    fornecedor: str
    valor: float
    status: str  # 'aberto' ou 'fechado'


@dataclass
class DecisaoTriagem:
    status: str  # 'Duplicada', 'Rejeitada', 'Revisão humana', 'Aprovada'
    regra_aplicada: str
    motivo: str
    pedido_casado: Optional[str] = None


def avaliar_nota(
    cnpj_emitente: Optional[str],
    numero_nota: Optional[str],
    numero_pedido: Optional[str],
    valor_total: Optional[float],
    pedidos: list[PedidoCompra],
    notas_ja_processadas: set[tuple[str, str]],
) -> DecisaoTriagem:
    """
    Motor determinístico de regras de negócio.
    Precedência obrigatória: Duplicada > Rejeitada > Revisão humana > Aprovada.
    """
    cnpj_norm = limpar_cnpj(cnpj_emitente)
    nf_norm = limpar_numero_nota(numero_nota)
    pedido_norm = numero_pedido.strip().upper() if numero_pedido else None

    # 1. REGRA DE DUPLICIDADE (Prioridade máxima)
    if cnpj_norm and nf_norm and (cnpj_norm, nf_norm) in notas_ja_processadas:
        return DecisaoTriagem(
            status="Duplicada",
            regra_aplicada="REGRA_DUPLICIDADE",
            motivo=f"Nota fiscal {numero_nota} do CNPJ {cnpj_emitente} já foi processada anteriormente.",
            pedido_casado=pedido_norm,
        )

    # Checa campos obrigatórios mínimos antes de avaliar pedidos
    campos_faltantes = []
    if not cnpj_norm:
        campos_faltantes.append("cnpj_emitente")
    if not nf_norm:
        campos_faltantes.append("numero_nota")
    if valor_total is None or valor_total <= 0:
        campos_faltantes.append("valor_total")

    cnpj_valido = validar_cnpj(cnpj_norm) if cnpj_norm else False

    # Localiza o pedido de compra (explícito ou por casamento de CNPJ + valor exato)
    pedido_encontrado: Optional[PedidoCompra] = None
    pedidos_by_id = {p.pedido.upper(): p for p in pedidos}

    if pedido_norm:
        pedido_encontrado = pedidos_by_id.get(pedido_norm)
        # Se o pedido informado não existe na base -> Rejeitada
        if pedido_encontrado is None:
            return DecisaoTriagem(
                status="Rejeitada",
                regra_aplicada="REGRA_PEDIDO_INEXISTENTE",
                motivo=f"Pedido de compra {pedido_norm} não encontrado na base.",
                pedido_casado=pedido_norm,
            )
    else:
        # Sem número de pedido: tenta casar pelo CNPJ e valor exato entre pedidos abertos
        if cnpj_valido and valor_total is not None:
            candidatos = [
                p
                for p in pedidos
                if p.status.lower() == "aberto"
                and p.cnpj_limpo == cnpj_norm
                and abs(p.valor - valor_total) < 0.005
            ]
            if len(candidatos) == 1:
                pedido_encontrado = candidatos[0]
            elif len(candidatos) > 1:
                ids_cand = ", ".join(c.pedido for c in candidatos)
                return DecisaoTriagem(
                    status="Revisão humana",
                    regra_aplicada="REGRA_MULTIPLOS_PEDIDOS_CANDIDATOS",
                    motivo=(
                        f"Nota sem número de pedido e há {len(candidatos)} pedidos abertos "
                        f"compatíveis para o CNPJ {cnpj_emitente} no valor R$ {valor_total:.2f} ({ids_cand})."
                    ),
                )
            else:
                return DecisaoTriagem(
                    status="Rejeitada",
                    regra_aplicada="REGRA_PEDIDO_INEXISTENTE_SEM_NUMERO",
                    motivo=(
                        f"Nota sem número de pedido e nenhum pedido aberto compatível encontrado "
                        f"para o CNPJ {cnpj_emitente} no valor R$ {valor_total or 0:.2f}."
                    ),
                )

    # 2. REGRAS DE REJEIÇÃO (Segundo nível de precedência)
    if pedido_encontrado is not None:
        if pedido_encontrado.status.lower() != "aberto":
            return DecisaoTriagem(
                status="Rejeitada",
                regra_aplicada="REGRA_PEDIDO_FECHADO",
                motivo=f"Pedido {pedido_encontrado.pedido} está com status '{pedido_encontrado.status}'.",
                pedido_casado=pedido_encontrado.pedido,
            )

        if cnpj_valido and cnpj_norm != pedido_encontrado.cnpj_limpo:
            return DecisaoTriagem(
                status="Rejeitada",
                regra_aplicada="REGRA_CNPJ_DIVERGENTE_PEDIDO",
                motivo=(
                    f"CNPJ da nota ({cnpj_emitente}) diverge do CNPJ cadastrado no pedido "
                    f"{pedido_encontrado.pedido} ({pedido_encontrado.cnpj_fornecedor})."
                ),
                pedido_casado=pedido_encontrado.pedido,
            )

        if valor_total is not None and pedido_encontrado.valor > 0:
            diff_pct = abs(valor_total - pedido_encontrado.valor) / pedido_encontrado.valor
            if diff_pct > 0.05:
                return DecisaoTriagem(
                    status="Rejeitada",
                    regra_aplicada="REGRA_DIVERGENCIA_VALOR_ACIMA_5_PCT",
                    motivo=(
                        f"Divergência de valor de {diff_pct * 100:.2f}% (acima do limite de 5%) "
                        f"entre nota (R$ {valor_total:.2f}) e pedido {pedido_encontrado.pedido} "
                        f"(R$ {pedido_encontrado.valor:.2f})."
                    ),
                    pedido_casado=pedido_encontrado.pedido,
                )

    # 3. REGRAS DE REVISÃO HUMANA (Terceiro nível de precedência)
    if campos_faltantes:
        return DecisaoTriagem(
            status="Revisão humana",
            regra_aplicada="REGRA_CAMPO_OBRIGATORIO_AUSENTE",
            motivo=f"Campos obrigatórios não puderam ser extraídos: {', '.join(campos_faltantes)}.",
            pedido_casado=pedido_encontrado.pedido if pedido_encontrado else pedido_norm,
        )

    if not cnpj_valido:
        return DecisaoTriagem(
            status="Revisão humana",
            regra_aplicada="REGRA_CNPJ_DV_INVALIDO",
            motivo=f"CNPJ '{cnpj_emitente}' possui dígito verificador inválido (possível erro de leitura/OCR).",
            pedido_casado=pedido_encontrado.pedido if pedido_encontrado else pedido_norm,
        )

    if pedido_encontrado is None:
        return DecisaoTriagem(
            status="Rejeitada",
            regra_aplicada="REGRA_PEDIDO_NAO_LOCALIZADO",
            motivo="Não foi possível associar a nota a um pedido de compra válido.",
        )

    diff_pct = abs(valor_total - pedido_encontrado.valor) / pedido_encontrado.valor
    if 0.005 < diff_pct <= 0.05:
        return DecisaoTriagem(
            status="Revisão humana",
            regra_aplicada="REGRA_DIVERGENCIA_VALOR_ENTRE_0_5_E_5_PCT",
            motivo=(
                f"Divergência de valor de {diff_pct * 100:.2f}% (entre 0,5% e 5%) entre nota "
                f"(R$ {valor_total:.2f}) e pedido {pedido_encontrado.pedido} (R$ {pedido_encontrado.valor:.2f})."
            ),
            pedido_casado=pedido_encontrado.pedido,
        )

    if valor_total > 50000.0:
        return DecisaoTriagem(
            status="Revisão humana",
            regra_aplicada="REGRA_VALOR_ACIMA_ALCADA_50K",
            motivo=(
                f"Valor da nota (R$ {valor_total:.2f}) excede a alçada de aprovação automática "
                f"de R$ 50.000,00 (Pedido {pedido_encontrado.pedido})."
            ),
            pedido_casado=pedido_encontrado.pedido,
        )

    # 4. APROVADA (Caminho feliz)
    return DecisaoTriagem(
        status="Aprovada",
        regra_aplicada="REGRA_APROVADA_AUTOMATICA",
        motivo=(
            f"Nota validada com sucesso contra o pedido {pedido_encontrado.pedido} "
            f"(diferença de {diff_pct * 100:.2f}%, dentro da tolerância de 0,5%)."
        ),
        pedido_casado=pedido_encontrado.pedido,
    )