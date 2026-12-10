# RadarVagasDados — Bot Autônomo de Vagas de Dados no Telegram

[![CI](https://github.com/pedrombz/radar-vagas-dados/actions/workflows/ci.yml/badge.svg)](https://github.com/pedrombz/radar-vagas-dados/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![SQLite WAL](https://img.shields.io/badge/Persist%C3%AAncia-SQLite%20WAL-003B57?logo=sqlite&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Resumo%20IA-Gemini%203.5%20Flash-8E75B2?logo=googlegemini&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E.svg)](LICENSE)
[![Security](https://img.shields.io/badge/Security-SECURITY.md-0EA5E9.svg)](SECURITY.md)

Bot privado no **Telegram** que monitora automaticamente ~4.000+ vagas abertas em APIs públicas oficiais, filtra oportunidades nas 4 áreas de Dados (**Engenharia de Dados, Ciência de Dados/ML, AI Engineering/LLMs e Analytics/BI**), deduplica em SQLite e envia alertas com nota de match, resumo via **Gemini 3.5 Flash** e um mini-CRM de candidaturas direto no chat.

---

## Arquitetura

```mermaid
flowchart LR
    API["APIs Públicas Oficiais<br/>(Greenhouse, Lever, Ashby,<br/>SmartRecruiters, Remotive,<br/>RemoteOK, Jobicy, GitHub BR, Adzuna)"] --> COL["Coletores Async<br/>(httpx + asyncio.gather)"]
    COL --> FIL["Motor de Filtro & Score<br/>(4 Áreas • Senioridade •<br/>Home Office / Cidade • Stack)"]
    FIL --> DB[("SQLite WAL<br/>(Deduplicação + Funil)")]
    DB --> AI["Resumo & Dica PT-BR<br/>(Gemini 3.5 Flash opcional)"]
    AI --> TG["Bot Privado Telegram<br/>(Alertas + Botões Inline +<br/>Mini-CRM /salvas /aplicadas)"]
```

---

## Principais Recursos

- **Filtro rigoroso configurável (`config/profile.yaml`):**
  - **Áreas:** Engenharia de Dados, Ciência de Dados/ML, AI Engineering/LLMs e Analytics/BI.
  - **Senioridade:** configurável por nível (padrão atual: **Estágio, Trainee, Assistente e Júnior** — bloqueando automaticamente Pleno, Sênior, Staff, Lead, Especialista, Gerente e descrições exigindo 3+ anos).
  - **Modalidade & Localização:** prioridade máxima para **Home Office** (Brasil/LATAM/Global, bloqueando *Remote US/EU-only*) e presencial/híbrido filtrado para **Fortaleza - CE / RMF** (facilmente customizável para qualquer cidade no `profile.yaml`).
- **Coleta 100% via APIs oficiais públicas (zero scraping quebrável / zero CAPTCHA):**
  - **ATS Boards:** Greenhouse, Lever, Ashby e SmartRecruiters de empresas tech brasileiras e globais.
  - **Comunidades & Portais:** GitHub Vagas BR (`backend-br/vagas`, `qa-brasil/vagas`), Remotive, RemoteOK, Jobicy e integração pronta para **Adzuna Brasil** (chave gratuita).
- **Zero vagas repetidas:** deduplicação em lote por *fingerprint* SHA-256 no SQLite em modo WAL (~4.000 vagas filtradas em menos de 1 segundo).
- **Mini-CRM no Telegram:** salve vagas (`⭐ Salvar`), acompanhe candidaturas (`✅ Já me candidatei`) e silencie empresas (`🚫 Ignorar Empresa`) direto nos botões inline.
- **Segurança desde o design ([SECURITY.md](SECURITY.md)):** trava por `TELEGRAM_CHAT_ID` com comparação em tempo constante (`hmac.compare_digest`), proteção SSRF em URLs, rate limiter deslizante, redação automática de segredos em logs (`structlog`) e auditoria `radar-vagas security-check`.

---

## Comandos no Telegram

| Comando | O que faz |
| :--- | :--- |
| `/buscar` | Faz uma varredura ao vivo em todas as fontes agora e envia as novas vagas |
| `/top` | Reenvia as 5 melhores vagas já encontradas por nota de match |
| `/salvas` | Lista vagas marcadas com `⭐ Salvar` |
| `/aplicadas` | Acompanhamento de candidaturas marcadas com `✅ Já me candidatei` |
| `/perfil` | Mostra filtros ativos e empresas silenciadas |
| `/ignorar Empresa` | Silencia uma empresa permanentemente (reverter com `/desbloquear Empresa`) |
| `/metricas` | Estatísticas do funil (Home Office vs local, salvas, candidaturas, por área) |
| `/ajuda` | Lista comandos e status do monitor automático |

---

## Como rodar localmente (2 minutos)

```bash
git clone https://github.com/pedrombz/radar-vagas-dados.git
cd radar-vagas-dados
uv sync --extra dev
cp .env.example .env
```

1. Crie um bot gratuito no **`@BotFather`** (`/newbot`), pegue seu `TELEGRAM_BOT_TOKEN` e descubra seu `TELEGRAM_CHAT_ID` via `@userinfobot`.
2. Preencha ambos no `.env` *(opcional: adicione `GEMINI_API_KEY` gratuita do Google AI Studio para resumos com IA e `ADZUNA_APP_ID`/`ADZUNA_APP_KEY` gratuitos em https://developer.adzuna.com/ para ampliar vagas locais no Brasil)*.
3. Ajuste `config/profile.yaml` se quiser personalizar cidade, senioridade ou stack.

### Executar uma varredura no terminal:
```bash
uv run radar-vagas scan
```

### Ligar o Bot + Monitor Automático (a cada 2h, das 08h às 21h BRT):
```bash
uv run radar-vagas bot
```

### Docker:
```bash
docker compose up --build -d
```

### Testes, Lint & Auditoria de Segurança:
```bash
uv run ruff check src tests
uv run mypy src
uv run pytest -v
uv run radar-vagas security-check
```
