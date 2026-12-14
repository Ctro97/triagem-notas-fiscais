import json
import os
import re
from typing import Optional, Protocol
from pydantic import BaseModel, ValidationError, field_validator


class DadosExtraidosNota(BaseModel):
    cnpj_emitente: Optional[str] = None
    numero_nota: Optional[str] = None
    numero_pedido: Optional[str] = None
    valor_total: Optional[float] = None

    @field_validator("valor_total")
    @classmethod
    def validar_valor_positivo(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v <= 0:
            raise ValueError("valor_total deve ser maior que zero")
        return v


class ResultadoExtracao(BaseModel):
    dados: DadosExtraidosNota
    extrator_usado: str
    versao_prompt: Optional[str] = None
    saida_bruta: dict


class NotaExtractor(Protocol):
    def extrair(self, texto_bruto: str) -> ResultadoExtracao:
        ...


class MockRegexNotaExtractor:
    """
    Implementação determinística de fallback que permite rodar toda a aplicação
    e os testes sem depender de chave de API ou acesso externo a LLMs.
    """

    nome = "mock_regex_fallback"
    versao_prompt = "regex-v1.0"

    def extrair(self, texto_bruto: str) -> ResultadoExtracao:
        # 1. Extrai CNPJ (com ou sem pontuação)
        cnpj_match = re.search(
            r"(?:C\.?N\.?P\.?J\.?[:\s]*)?(\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2})",
            texto_bruto,
            re.IGNORECASE,
        )
        cnpj = cnpj_match.group(1) if cnpj_match else None

        # 2. Extrai número da nota fiscal
        nf_match = re.search(
            r"(?:NF-e|Nota\s+Fiscal(?:\s+de\s+Servi[çc]o)?|NF)\s*(?:n[º°o\.]*)?\s*([\d\.]+)",
            texto_bruto,
            re.IGNORECASE,
        )
        numero_nota = nf_match.group(1).strip(".") if nf_match else None

        # 3. Extrai número do pedido (ex: PC-101)
        pedido_match = re.search(r"\b(PC-\d+)\b", texto_bruto, re.IGNORECASE)
        numero_pedido = pedido_match.group(1).upper() if pedido_match else None

        # 4. Extrai valor total (prioriza rótulos de Total; ignora linhas de ruído sem contexto válido)
        valor_total = None
        total_match = re.search(
            r"(?:VALOR\s+TOTAL(?:\s+DA\s+NOTA)?|TOTAL|Valor(?:\s+total)?)\s*:?\s*R\$\s*([\d\.]+,\d{2})",
            texto_bruto,
            re.IGNORECASE,
        )
        if total_match:
            valor_str = total_match.group(1).replace(".", "").replace(",", ".")
            try:
                valor_total = float(valor_str)
            except ValueError:
                valor_total = None

        raw_dict = {
            "cnpj_emitente": cnpj,
            "numero_nota": numero_nota,
            "numero_pedido": numero_pedido,
            "valor_total": valor_total,
        }

        # Valida com Pydantic antes de devolver ao motor de regras
        try:
            dados_validados = DadosExtraidosNota(**raw_dict)
        except ValidationError:
            dados_validados = DadosExtraidosNota()

        return ResultadoExtracao(
            dados=dados_validados,
            extrator_usado=self.nome,
            versao_prompt=self.versao_prompt,
            saida_bruta=raw_dict,
        )


class GeminiNotaExtractor:
    """
    Implementação real usando Google Gemini com Structured Outputs (Pydantic).
    Ativada automaticamente quando GEMINI_API_KEY está configurada.
    """

    nome = "gemini-3.5-flash-lite"
    versao_prompt = "prompt-nf-v1.0"

    PROMPT_TEMPLATE = (
        "Extraia os seguintes campos da nota fiscal brasileira abaixo:\n"
        "- cnpj_emitente: CNPJ do fornecedor/emitente\n"
        "- numero_nota: número da nota fiscal\n"
        "- numero_pedido: código do pedido de compra (ex: PC-100), se houver; caso contrário null\n"
        "- valor_total: valor total numérico da nota fiscal (float)\n\n"
        "Texto da nota:\n{texto}"
    )

    def __init__(self, api_key: str):
        from google import genai

        self.client = genai.Client(api_key=api_key)

    def extrair(self, texto_bruto: str) -> ResultadoExtracao:
        prompt = self.PROMPT_TEMPLATE.format(texto=texto_bruto)
        response = self.client.models.generate_content(
            model=self.nome,
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": DadosExtraidosNota,
                "temperature": 0.0,
            },
        )
        raw_text = response.text or "{}"
        try:
            raw_dict = json.loads(raw_text)
        except json.JSONDecodeError:
            raw_dict = {"raw_error": raw_text}

        # Validação obrigatória da saída do LLM antes de uso
        try:
            dados_validados = DadosExtraidosNota(**raw_dict)
        except ValidationError:
            dados_validados = DadosExtraidosNota()

        return ResultadoExtracao(
            dados=dados_validados,
            extrator_usado=self.nome,
            versao_prompt=self.versao_prompt,
            saida_bruta=raw_dict,
        )


def get_extractor(forcar_mock: bool = False) -> NotaExtractor:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not forcar_mock and api_key:
        return GeminiNotaExtractor(api_key=api_key)
    return MockRegexNotaExtractor()