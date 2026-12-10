# Security Policy — RadarVagasDados

## Implemented Controls

- **Private Telegram Owner Lock:** Every incoming message and inline callback validates `TELEGRAM_CHAT_ID` using constant-time `hmac.compare_digest` (`src/radar_vagas/core/security.py`). Unauthorized chats are silently ignored and logged.
- **Zero Scraping / Official Public APIs Only:** Queries only public JSON ATS/job endpoints (Greenhouse, Lever, Ashby, SmartRecruiters, Remotive, RemoteOK, Jobicy, GitHub API, optional Adzuna BR) with strict SSRF validation (`validate_safe_url`) blocking `file://`, `localhost`, RFC1918 private IPs, and cloud metadata IPs.
- **Secret Hygiene & Log Redaction:** `.env` and `data/` are excluded via `.gitignore`; `structlog` automatically redacts API keys and tokens before outputting logs.
- **Rate Limiting:** Sliding-window rate limiter prevents command spam and manual scan abuse.
- **Automated Auditing:** Run `uv run radar-vagas security-check` anytime; CI (`.github/workflows/ci.yml`) and Dependabot (`.github/dependabot.yml`) run continuously.
