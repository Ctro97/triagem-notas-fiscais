# Triagem Inteligente de Notas Fiscais

Serviço de automação auditável e idempotente para conferência de Notas Fiscais (JSON estruturado e texto/OCR não estruturado) contra Pedidos de Compra.

## Arquitetura

* **Extração vs. Decisão:** A camada de extração (`src/extractor.py`) usa o padrão *Strategy/Protocol* (`NotaExtractor`), suportando `gemini-2.5-flash` com *Structured Outputs* (Pydantic) quando `GEMINI_API_KEY` está presente, e fallback determinístico (`MockRegexNotaExtractor`) para execução offline/testes sem custo de API. Toda decisão financeira roda em código puro e isolado de I/O (`src/rules.py`).
* **Validação:** Validação matemática de CNPJ via Módulo 11 e avaliação determinística seguindo a hierarquia: `Duplicada > Rejeitada > Revisão humana > Aprovada`.
* **Idempotência e Concorrência no Postgres:**
  * Carga de dados via `ON CONFLICT` e unicidade lógica parcial em `(cnpj_limpo, numero_nota_limpo)`.
  * Processamento concorrente protegido por `SELECT ... FOR UPDATE SKIP LOCKED` para evitar duplo processamento em múltiplas workers/requisições.
  * Trilha imutável (`auditoria_triagem`) registrando payload bruto, extrator/versão de prompt, regra disparada e intervenções manuais.

## API

| Método | Endpoint | Descrição |
| :--- | :--- | :--- |
| `GET` | `/dashboard` | Interface operacional para carga, triagem, KPIs, fila de revisão e auditoria |
| `GET` | `/docs` | Documentação interativa OpenAPI (Swagger) |
| `GET` | `/health` | Healthcheck da aplicação |
| `POST` | `/carga` | Ingestão idempotente de `data/pedidos.csv` e `data/notas.json` |
| `POST` | `/processar` | Executa extração e triagem das notas pendentes |
| `GET` | `/notas` | Lista notas processadas (filtro opcional via query param `?status=`) |
| `GET` | `/notas/{nota_id}` | Retorna payload original, decisão atual e trilha completa de auditoria |
| `POST` | `/notas/{nota_id}/revisao` | Registra aprovação ou rejeição manual (`status`, `analista`, `justificativa`) para itens em `Revisão humana` |

## Variáveis de Ambiente

* `DATABASE_URL`: String de conexão PostgreSQL (migrations aplicadas automaticamente no startup via `migrations/001_init.sql`).
* `GEMINI_API_KEY` *(opcional)*: Habilita extração via LLM; omitida, utiliza o extrator regex determinístico.

## Testes

```bash
python -m pytest -v