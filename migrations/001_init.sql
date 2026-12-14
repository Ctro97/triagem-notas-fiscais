CREATE TABLE IF NOT EXISTS pedidos_compra (
    pedido              VARCHAR(50) PRIMARY KEY
    , cnpj_fornecedor   VARCHAR(20) NOT NULL
    , cnpj_limpo        VARCHAR(14) NOT NULL
    , fornecedor        VARCHAR(255) NOT NULL
    , valor             NUMERIC(12, 2) NOT NULL
    , status            VARCHAR(20) NOT NULL
    , carregado_em      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS notas_fiscais (
    id                          VARCHAR(20) PRIMARY KEY
    , formato                   VARCHAR(20) NOT NULL
    , conteudo_bruto JSONB      NOT NULL
    , status_processamento      VARCHAR(20) NOT NULL DEFAULT 'pendente'
    , criado_em                 TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS decisoes_notas (
    id                  SERIAL PRIMARY KEY
    , nota_id           VARCHAR(20) NOT NULL UNIQUE REFERENCES notas_fiscais(id)
    , cnpj_emitente     VARCHAR(20)
    , cnpj_limpo        VARCHAR(14)
    , numero_nota       VARCHAR(50)
    , numero_nota_limpo VARCHAR(50)
    , numero_pedido     VARCHAR(50)
    , valor_total       NUMERIC(12, 2)
    , status            VARCHAR(30) NOT NULL
    , motivo            TEXT NOT NULL
    , decidido_por      VARCHAR(50) NOT NULL DEFAULT 'motor_automatico'
    , decidido_em       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Garantia física no banco contra notas duplicadas (mesmo CNPJ + mesmo número de nota)
CREATE UNIQUE INDEX IF NOT EXISTS uq_nota_fiscal_unica
ON
    decisoes_notas (cnpj_limpo, numero_nota_limpo)
WHERE
    status <> 'Duplicada'
    AND cnpj_limpo IS NOT NULL
    AND numero_nota_limpo IS NOT NULL;

CREATE TABLE IF NOT EXISTS auditoria_triagem (
    id                          SERIAL PRIMARY KEY
    , nota_id                   VARCHAR(20) NOT NULL REFERENCES notas_fiscais(id)
    , conteudo_entrada JSONB    NOT NULL
    , extrator_usado            VARCHAR(50) NOT NULL
    , versao_prompt             VARCHAR(30)
    , saida_extracao_bruta JSONB
    , regra_aplicada            VARCHAR(100) NOT NULL
    , status_resultante         VARCHAR(30) NOT NULL
    , detalhes_decisao          TEXT NOT NULL
    , registrado_em             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);