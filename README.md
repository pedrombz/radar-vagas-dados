# RadarVagasDados — Bot Autônomo de Vagas de Dados no Telegram

Bot privado no **Telegram** que monitora automaticamente vagas abertas nas 4 áreas de Dados (**Engenharia de Dados, Ciência de Dados/ML, AI Engineering/LLMs e Analytics/BI**), filtrado sob medida para:

- **Senioridade:** **Júnior para baixo** (*Estágio, Trainee, Assistente, Aprendiz e Júnior* — bloqueia automaticamente Pleno, Sênior, Staff, Lead, Especialista, Gerente e vagas pedindo 3+ anos).
- **Modalidade & Localização:**
  - **Prioridade 1 (+25 pts):** 🏠 **Home Office / Remoto** (Brasil, LATAM ou Global — bloqueando vagas "Remote - US/EU Only").
  - **Prioridade 2 (+12 pts):** 📍 **Presencial ou Híbrido somente em Fortaleza - CE** (e RMF: Eusébio, Maracanaú, Caucaia, Aquiraz — bloqueia presencial/híbrido de outras cidades).
- **Deduplicação em SQLite:** nunca envia a mesma vaga duas vezes.
- **Resumo inteligente opcional:** usa **Gemini 3.5 Flash** (Free Tier) para gerar um resumo de 2 linhas em PT-BR + dica rápida de candidatura (ou funciona 100% sem chave com resumo determinístico).
- **Zero scraping quebrável / zero CAPTCHA:** consulta apenas APIs JSON oficiais e públicas (**Greenhouse** — incluindo *Arco Educação [Fortaleza-CE], Stone, QuintoAndar, Wellhub, EBANX, VTEX, Brex, Databricks, GitLab, Stripe, Cloudflare, MongoDB* — **Lever**, **Ashby**, **SmartRecruiters**, **Remotive**, **RemoteOK**, **Jobicy**, **GitHub Vagas BR** e opcionalmente **Adzuna Brasil** para vagas locais de Fortaleza).

---

## Comandos no Telegram

| Comando | O que faz |
| :--- | :--- |
| `/buscar` | Faz uma varredura ao vivo em todas as fontes agora e envia as novas vagas |
| `/top` | Reenvia as 5 melhores vagas já encontradas por nota de match |
| `/salvas` | Lista vagas marcadas com `⭐ Salvar` |
| `/aplicadas` | Mini-CRM com todas as vagas onde você clicou em `✅ Já me candidatei` |
| `/perfil` | Mostra seus filtros ativos e empresas silenciadas |
| `/ignorar Empresa` | Silencia uma empresa permanentemente (reverter com `/desbloquear Empresa`) |
| `/metricas` | Mostra total rastreado, Home Office vs Fortaleza-CE, salvas e candidaturas |
| `/ajuda` | Lista comandos e status do monitor automático |

**Botões inline em cada vaga enviada:**
- `🔗 Abrir & Candidatar` (link direto da vaga)
- `⭐ Salvar`
- `✅ Já me candidatei`
- `🚫 Ignorar Empresa`

---

## Quickstart

```powershell
cd radar-vagas-dados
uv sync --extra dev
Copy-Item .env.example .env
```

Preencha `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` no `.env` (e opcionalmente `GEMINI_API_KEY` gratuita do Google AI Studio e `ADZUNA_APP_ID`/`ADZUNA_APP_KEY` gratuitos em https://developer.adzuna.com/ para ampliar ainda mais vagas locais de Fortaleza-CE).

### Testar uma varredura no terminal:
```powershell
uv run radar-vagas scan
```

### Ligar o Bot + Monitor Automático (a cada 2h, das 08h às 21h BRT):
```powershell
uv run radar-vagas bot
# ou:
.\start-vagas-bot.ps1
```

### Rodar testes e auditoria de segurança:
```powershell
uv run pytest -v
uv run radar-vagas security-check
```
