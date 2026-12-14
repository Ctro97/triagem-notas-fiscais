# Triagem Inteligente de Notas Fiscais

Serviço de automação auditável e idempotente para conferência de Notas Fiscais (JSON estruturado e texto/OCR não estruturado) contra Pedidos de Compra.

## Como Rodar

### 1. Acesso Online (Ambiente de Demonstração)
A aplicação está publicada e pronta para uso sem necessidade de configuração local:
* **Dashboard Operacional:** `https://triagem-notas-fiscais.onrender.com/dashboard`
* **Documentação Interativa (Swagger):** `https://triagem-notas-fiscais.onrender.com/docs`

**Fluxo de uso na interface:**
1. Clique em **1. Carregar Dados** para ingerir `data/pedidos.csv` e `data/notas.json` no banco.
2. Escolha no seletor **Usar IA (Gemini)** se deseja extrair os textos não estruturados via LLM (`gemini-3.5-flash-lite`) ou testar o fallback (`mock_regex_fallback`).
3. Clique em **2. Processar Pendentes** para rodar o motor de regras e visualizar os KPIs e motivos.
4. Use os filtros ou clique em **Auditoria** em qualquer linha para inspecionar o payload bruto, o extrator utilizado e a regra disparada. Nas notas em **Revisão humana**, utilize os botões **Aprovar** ou **Rejeitar**.
5. Para repetir os testes do zero comparando IA vs. Regex, clique em **Resetar Demo**.

### 2. Execução Local

```bash
# 1. Clone o repositório e acesse a pasta
git clone https://github.com/Ctro97/triagem-notas-fiscais.git
cd triagem-notas-fiscais

# 2. Crie e ative o ambiente virtual
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
.venv\Scripts\activate     # Windows

# 3. Instale as dependências
pip install -r requirements.txt

# 4. Configure as variáveis de ambiente (.env)
# DATABASE_URL=postgresql://usuario:senha@host/banco?sslmode=require
# GEMINI_API_KEY=sua_chave_google_ai_studio (opcional; se omitida, usa fallback Regex)

# 5. Suba o servidor (as migrations rodam automaticamente no startup)
uvicorn src.main:app --reload
```

---

## Arquitetura e Endpoints

* **Extração vs. Decisão:** A camada de extração (`src/extractor.py`) implementa o padrão *Strategy/Protocol* (`NotaExtractor`), suportando `gemini-3.5-flash-lite` com *Structured Outputs* (Pydantic) quando `GEMINI_API_KEY` está configurada, e fallback determinístico (`MockRegexNotaExtractor`) para execução offline ou sem custo de API. Toda decisão financeira roda em código puro e isolado de I/O (`src/rules.py`).
* **Motor de Regras e Validação:** Validação matemática de CNPJ via Módulo 11 e avaliação determinística seguindo a precedência: `Duplicada > Rejeitada > Revisão humana > Aprovada`.
* **Idempotência e Concorrência no Postgres:**
  * Carga de dados via `ON CONFLICT` e unicidade lógica parcial em `(cnpj_limpo, numero_nota_limpo)`.
  * Processamento concorrente protegido por `SELECT ... FOR UPDATE SKIP LOCKED` para evitar duplo processamento em múltiplas requisições simultâneas.
  * Trilha imutável (`auditoria_triagem`) registrando payload bruto, extrator/versão de prompt, regra disparada e intervenções manuais.

| Método | Endpoint | Descrição |
| :--- | :--- | :--- |
| `GET` | `/dashboard` | Interface operacional para carga, triagem, KPIs, fila de revisão e auditoria |
| `GET` | `/docs` | Documentação interativa OpenAPI (Swagger) |
| `GET` | `/health` | Healthcheck da aplicação |
| `POST` | `/carga` | Ingestão idempotente de `data/pedidos.csv` e `data/notas.json` |
| `POST` | `/processar` | Executa extração e triagem das notas pendentes (aceita `?usar_ia=true\|false`) |
| `POST` | `/resetar-demo` | Limpa as tabelas da demonstração para novas rodadas de validação |
| `GET` | `/notas` | Lista notas processadas (filtro opcional via query param `?status=`) |
| `GET` | `/notas/{nota_id}` | Retorna payload original, decisão atual e trilha completa de auditoria |
| `POST` | `/notas/{nota_id}/revisao` | Registra aprovação ou rejeição manual (`status`, `analista`, `justificativa`) para itens em `Revisão humana` |

---

## Decisões de Design e Trade-offs

* **Separação estrita entre LLM e Regra de Negócio ("LLM extrai, código decide"):**
  * *Decisão:* O LLM é utilizado exclusivamente para estruturar texto não padronizado (OCR/corpo de e-mail) em um schema Pydantic validado de acordo com as regas definidas.
  * *Trade-off:* Exige manutenção explícita das regras em código quando regras de negócio financeiras mudam, mas elimina alucinações em decisões e garante auditabilidade total.
* **Toggle em tempo de execução (`?usar_ia=true|false`) + Fallback Regex:** (Ajustes realizados após geração do código pela IA).
  * *Decisão:* Adição de uma *feature flag* tanto na API quanto no Dashboard para alternar entre o modelo `gemini-3.5-flash-lite` e o extrator Regex, além do botão `Resetar Demo`. 
  * *Trade-off:* O extrator Regex cobre apenas padrões textuais conhecidos (enquanto o LLM generaliza layouts inéditos), mas garante zero custo de API, disponibilidade offline e facilidade de validação ponta a ponta para qualquer avaliador.
* **Identidade Visual e Experiência Operacional no Dashboard:** (Ajustes realizados após geração do código pela IA).
  * *Decisão:* Interface construída em *dark mode* institucional (`#0B0D12`) alinhada à paleta e logotipo da Sólides (`#3D194F`, `#EB14ED`, `#F0EAF1`), com modal de auditoria expandido e quebra de linha formatada para leitura confortável de JSONs extensos. 
  * *Trade-off:* Uso de HTML/Tailwind servido diretamente pelo FastAPI em vez de um projeto separado em React/Next.js reduz a complexidade de deploy.
* **SQL e Migrations Automatizadas:**
  * *Decisão:* Uso direto de SQL parametrizado com `FOR UPDATE SKIP LOCKED` e aplicação automática de `migrations/001_init.sql` no `lifespan` da aplicação, em vez de um ORM pesado.
  * *Trade-off:* Menos abstração para modelos complexos no futuro, porém controle absoluto sobre transações, locks de concorrência e performance no PostgreSQL (Neon).

---

## O que ficou de fora e próximos passos (com mais tempo)

* **Autenticação e Controle de Acesso (RBAC):** O endpoint `/notas/{nota_id}/revisao` e o botão `/resetar-demo` são abertos para facilitar a avaliação. Em produção, seria essencial implementar autenticação (OAuth2/JWT) para capturar automaticamente o usuário logado e restringir ações.
* **Ingestão Real de Arquivos (PDF/XML/Imagem) e Filas Assíncronas:** O MVP processa payloads JSON e strings simulando OCR. Com mais tempo, adicionaria upload de PDFs/XMLs de NF-e, armazenamento em Object Storage (S3/GCS/AWS) e processamento assíncrono via fila.
* **Rate Limiting, Retries e Observabilidade:** Implementação de *exponential backoff* nas chamadas ao Gemini, métricas de latência/custo por extraçã e alertas para aumento na taxa de notas enviadas para revisão humana.
* **Testes End-to-End de Banco e Concorrência:** Além dos testes unitários do motor de regras e extratores, adicionar testes de integração rodando contra um container PostgreSQL real (Testcontainers) para simular requisições concorrentes simultâneas.
* **Feedback Visual e Microinterações:** Implementação de *loading states* (spinners e bloqueio temporário de botões durante chamadas ao LLM para evitar cliques duplicados), *toast notifications* auto-ocultáveis no lugar do banner estático, e modais customizados para confirmação de reset e justificativa de revisão humana (substituindo `confirm()` e `prompt()` nativos do navegador).

---

## Como a IA foi utilizada no desenvolvimento

* **Geração e Estruturação de Código:** Todo o código da aplicação (estrutura de pastas, motor de regras determinístico, queries SQL com controle de concorrência, testes automatizados e interface HTML/Tailwind do dashboard) foi gerado com apoio de IA generativa a partir da especificação de arquitetura e regras de negócio definidas para o problema.

## Passos manuais após geração de código

* **Validação Ponta a Ponta e Depuração:** Todas as funcionalidades, fluxos de exceção (divergências de valor, CNPJ inválido, duplicidade, pedido fechado/inexistente e alçada) e comportamentos de idempotência foram testados manualmente via Dashboard, Swagger e consultas diretas no banco PostgreSQL (Neon), incluindo ajustes de compatibilidade de schema Pydantic com o SDK `google-genai` e atualização do modelo para `gemini-3.5-flash-lite`.
* **Governança e Segurança de Credenciais:** Revisão manual das variáveis de ambiente (`.env` isolado no `.gitignore`), garantia de que nenhuma chave de API (`DATABASE_URL` ou `GEMINI_API_KEY`) fosse versionada no repositório público e validação de que o LLM atua estritamente na extração de dados, sem poder de decisão sobre aprovação ou rejeição financeira.

---

## Testes

```bash
python -m pytest -v
```
