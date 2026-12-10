"""Interactive private Telegram Bot for RadarVagasDados."""

from __future__ import annotations

import html
import time
from typing import Any

import httpx
import structlog

from radar_vagas.bot.monitor import JobRadarService
from radar_vagas.core.config import Settings, get_settings
from radar_vagas.core.models import (
    AREA_LABELS,
    DataArea,
    EvaluatedJob,
    JobStatus,
    SeniorityTier,
    WorkModality,
)
from radar_vagas.core.security import SlidingWindowRateLimiter, constant_time_equals

logger = structlog.get_logger(__name__)

BOT_COMMANDS = [
    {"command": "buscar", "description": "Buscar novas vagas de Dados (Jr/Estágio) agora"},
    {"command": "top", "description": "Ver as 5 melhores vagas encontradas"},
    {"command": "salvas", "description": "Ver vagas salvas com estrela"},
    {"command": "aplicadas", "description": "Ver vagas onde você já se candidatou"},
    {"command": "perfil", "description": "Ver filtros ativos (Jr, Home Office, Fortaleza-CE)"},
    {"command": "ignorar", "description": "Silenciar uma empresa (/ignorar NomeEmpresa)"},
    {"command": "metricas", "description": "Resumo do seu funil de candidaturas"},
    {"command": "ajuda", "description": "Ver todos os comandos do bot"},
]

_SENIORITY_LABELS = {
    SeniorityTier.INTERNSHIP: "Estágio / Intern",
    SeniorityTier.TRAINEE: "Trainee",
    SeniorityTier.ASSISTANT: "Assistente / Aprendiz",
    SeniorityTier.JUNIOR: "Júnior / Entry-Level",
    SeniorityTier.UNSPECIFIED_ENTRY: "Nível aberto (sem trava Sênior)",
}


def _esc(val: str) -> str:
    return html.escape(val or "", quote=False)


class TelegramVagasBot:
    """Private Telegram Bot secured to TELEGRAM_CHAT_ID with inline job-tracking buttons."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._cmd_limiter = SlidingWindowRateLimiter(max_requests=25, window_seconds=60)
        self._scan_limiter = SlidingWindowRateLimiter(max_requests=6, window_seconds=600)

    @property
    def enabled(self) -> bool:
        return self.settings.telegram_configured

    @property
    def _base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.settings.telegram_bot_token}"

    # ------------------------------------------------------------------
    # Low-Level Telegram API
    # ------------------------------------------------------------------
    def send_message(
        self,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        disable_preview: bool = True,
    ) -> bool:
        if not self.enabled:
            return False
        payload: dict[str, Any] = {
            "chat_id": self.settings.telegram_chat_id,
            "text": text[:4090],
            "parse_mode": "HTML",
            "disable_web_page_preview": disable_preview,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(f"{self._base_url}/sendMessage", json=payload)
                resp.raise_for_status()
            return True
        except Exception as exc:
            logger.warning("telegram_send_failed", error=str(exc))
            return False

    def answer_callback_query(self, cb_id: str, text: str = "") -> None:
        if not self.enabled:
            return
        try:
            with httpx.Client(timeout=10.0) as client:
                client.post(
                    f"{self._base_url}/answerCallbackQuery",
                    json={"callback_query_id": cb_id, "text": text[:190]},
                )
        except Exception as exc:
            logger.warning("telegram_answer_cb_failed", error=str(exc))

    def register_commands(self) -> bool:
        if not self.enabled:
            return False
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(
                    f"{self._base_url}/setMyCommands",
                    json={"commands": BOT_COMMANDS},
                )
                resp.raise_for_status()
            logger.info("telegram_vagas_commands_registered", count=len(BOT_COMMANDS))
            return True
        except Exception as exc:
            logger.warning("telegram_register_commands_failed", error=str(exc))
            return False

    # ------------------------------------------------------------------
    # Job Card Formatting & Push
    # ------------------------------------------------------------------
    @staticmethod
    def format_job_card(job: EvaluatedJob) -> tuple[str, dict[str, Any]]:
        mod_badge = (
            "🏠 <b>HOME OFFICE</b>"
            if job.modality == WorkModality.REMOTE
            else "📍 <b>FORTALEZA - CE</b>"
        )
        area_lbl = AREA_LABELS.get(job.area, job.area.value)
        sen_lbl = _SENIORITY_LABELS.get(job.seniority, job.seniority.value)
        skills = ", ".join(job.matched_skills[:6]) if job.matched_skills else "ver descrição"

        lines = [
            f"{mod_badge}  •  🎯 <b>Match {job.match_score}%</b>",
            f"<code>{_esc(area_lbl)} • {_esc(sen_lbl)}</code>",
            "",
            f"💼 <b>{_esc(job.title)}</b>",
            f"🏢 {_esc(job.company)}  •  🌎 {_esc(job.location)}",
            f"🛠️ <b>Stack:</b> {_esc(skills)}",
        ]
        if job.salary:
            lines.append(f"💰 <b>Salário:</b> {_esc(job.salary)}")
        if job.ai_summary:
            lines.append("")
            lines.append(f"💡 {_esc(job.ai_summary)}")
        lines.append(f"<i>📡 Fonte: {_esc(job.source)}</i>")

        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "🔗 Abrir & Candidatar", "url": job.url},
                    {"text": "⭐ Salvar", "callback_data": f"save:{job.fingerprint}"},
                ],
                [
                    {"text": "✅ Já me candidatei", "callback_data": f"apply:{job.fingerprint}"},
                    {"text": "🚫 Ignorar Empresa", "callback_data": f"mute:{job.fingerprint}"},
                ],
            ]
        }
        return "\n".join(lines), keyboard

    def push_jobs(self, jobs: list[EvaluatedJob], header: str | None = None) -> int:
        if not jobs:
            return 0
        if header:
            self.send_message(header)
        sent = 0
        for job in jobs:
            text, kb = self.format_job_card(job)
            if self.send_message(text, reply_markup=kb):
                sent += 1
        return sent

    # ------------------------------------------------------------------
    # Update Routing (Auth + Rate Limit + Commands + Callbacks)
    # ------------------------------------------------------------------
    def _is_authorized(self, chat_id: str | int | None) -> bool:
        if chat_id is None:
            return False
        return constant_time_equals(str(chat_id), self.settings.telegram_chat_id.strip())

    def handle_update(self, update: dict[str, Any], service: JobRadarService) -> dict[str, Any]:
        if "callback_query" in update:
            return self._handle_callback(update["callback_query"], service)
        if "message" in update:
            return self._handle_message(update["message"], service)
        return {"handled": False, "reason": "unsupported"}

    def _handle_message(self, message: dict[str, Any], service: JobRadarService) -> dict[str, Any]:
        chat_id = (message.get("chat") or {}).get("id")
        if not self._is_authorized(chat_id):
            logger.warning("telegram_vagas_unauthorized", chat_id=chat_id)
            return {"handled": False, "reason": "unauthorized"}

        if not self._cmd_limiter.allow(str(chat_id)):
            self.send_message("⏳ Calma! Muitas mensagens seguidas, aguarde alguns segundos.")
            return {"handled": False, "reason": "rate_limited"}

        text = (message.get("text") or "").strip()
        if not text:
            return {"handled": False, "reason": "empty"}

        cmd_token, _, arg = text.partition(" ")
        cmd = cmd_token.split("@", 1)[0].lower() if text.startswith("/") else ""
        arg = arg.strip()

        if cmd in {"/start", "/ajuda", "/help"}:
            self._cmd_help(service)
            return {"handled": True, "command": cmd}
        if cmd == "/buscar":
            return self._cmd_scan(service)
        if cmd == "/top":
            return self._cmd_top(service)
        if cmd == "/salvas":
            return self._cmd_list_status(service, JobStatus.SAVED, "⭐ Vagas Salvas")
        if cmd == "/aplicadas":
            return self._cmd_list_status(service, JobStatus.APPLIED, "✅ Candidaturas Enviadas")
        if cmd == "/perfil":
            self._cmd_profile(service)
            return {"handled": True, "command": "/perfil"}
        if cmd == "/ignorar":
            return self._cmd_ignore_company(arg, service)
        if cmd == "/desbloquear":
            return self._cmd_unignore_company(arg, service)
        if cmd == "/metricas":
            self._cmd_metrics(service)
            return {"handled": True, "command": "/metricas"}

        self.send_message("💡 Use <code>/buscar</code> para varrer vagas agora ou <code>/ajuda</code> para ver os comandos.")
        return {"handled": True, "command": "hint"}

    def _handle_callback(self, cb: dict[str, Any], service: JobRadarService) -> dict[str, Any]:
        chat_id = ((cb.get("message") or {}).get("chat") or {}).get("id")
        cb_id = str(cb.get("id", ""))
        if not self._is_authorized(chat_id):
            return {"handled": False, "reason": "unauthorized"}

        data = str(cb.get("data", ""))
        if ":" not in data:
            self.answer_callback_query(cb_id, "Ação inválida.")
            return {"handled": False, "reason": "malformed"}

        action, fp = data.split(":", 1)
        job = service.db.get_job(fp)
        if not job:
            self.answer_callback_query(cb_id, "Vaga não encontrada.")
            return {"handled": True, "action": "not_found"}

        if action == "save":
            service.db.update_status(fp, JobStatus.SAVED)
            self.answer_callback_query(cb_id, "⭐ Vaga salva!")
            self.send_message(f"⭐ Salva em <code>/salvas</code>: <b>{_esc(job.title)}</b> ({_esc(job.company)})")
            return {"handled": True, "action": "save", "fingerprint": fp}

        if action == "apply":
            service.db.update_status(fp, JobStatus.APPLIED)
            self.answer_callback_query(cb_id, "✅ Marcada como candidatada!")
            self.send_message(
                f"✅ Boa sorte! Registrada em <code>/aplicadas</code>: <b>{_esc(job.title)}</b> ({_esc(job.company)})"
            )
            return {"handled": True, "action": "apply", "fingerprint": fp}

        if action == "mute":
            service.db.ignore_company(job.company)
            self.answer_callback_query(cb_id, f"🚫 {job.company} silenciada.")
            self.send_message(
                f"🚫 Empresa <b>{_esc(job.company)}</b> silenciada — não vou mais enviar vagas dela.\n"
                f"<i>(Para reverter: /desbloquear {_esc(job.company)})</i>"
            )
            return {"handled": True, "action": "mute", "company": job.company}

        self.answer_callback_query(cb_id, "Ação desconhecida.")
        return {"handled": False, "reason": "unknown_action"}

    # ------------------------------------------------------------------
    # Command Implementations
    # ------------------------------------------------------------------
    def _cmd_help(self, service: JobRadarService) -> None:
        cfg = service.settings
        ai_tag = f"Gemini ({cfg.gemini_model})" if cfg.gemini_configured else "Resumo Determinístico"
        self.send_message(
            "📡 <b>RadarVagasDados — Seu Radar Pessoal de Vagas</b>\n\n"
            "<b>Comandos:</b>\n"
            "• <code>/buscar</code> — varrer todas as fontes agora\n"
            "• <code>/top</code> — ver as 5 vagas com maior match\n"
            "• <code>/salvas</code> — ver suas vagas salvas ⭐\n"
            "• <code>/aplicadas</code> — acompanhar candidaturas ✅\n"
            "• <code>/perfil</code> — ver filtros (Jr/Estágio, Home Office, Fortaleza-CE)\n"
            "• <code>/ignorar Empresa</code> — silenciar uma empresa\n"
            "• <code>/metricas</code> — estatísticas do seu radar\n\n"
            f"<b>Status:</b> Monitor a cada <code>{cfg.monitor_interval_minutes} min</code> "
            f"({cfg.monitor_active_start_hour:02d}h–{cfg.monitor_active_end_hour:02d}h BRT) • IA: <code>{_esc(ai_tag)}</code>"
        )

    def _cmd_scan(self, service: JobRadarService) -> dict[str, Any]:
        if not self._scan_limiter.allow(self.settings.telegram_chat_id or "owner"):
            self.send_message("⏳ Aguarde alguns minutos antes de rodar outra busca manual.")
            return {"handled": False, "command": "/buscar", "reason": "rate_limited"}

        self.send_message(
            "🔎 Varrendo vagas de <b>Dados (Jr/Estágio)</b> com prioridade <b>Home Office</b> e <b>Fortaleza-CE</b>..."
        )
        total_scanned, new_jobs = service.scan_sync(enrich_ai=True)
        if not new_jobs:
            self.send_message(
                f"✅ Varri <code>{total_scanned}</code> vagas abertas, mas não encontrei nenhuma <b>nova</b> "
                "no seu perfil agora.\nUse <code>/top</code> para rever as melhores já encontradas!"
            )
            return {"handled": True, "command": "/buscar", "scanned": total_scanned, "new_count": 0}

        to_push = new_jobs[: service.settings.max_jobs_per_push]
        self.push_jobs(
            to_push,
            header=f"🎯 Encontrei <b>{len(new_jobs)} nova(s) vaga(s)</b> (varridas: {total_scanned}). Enviando top {len(to_push)}:",
        )
        for j in to_push:
            service.db.update_status(j.fingerprint, JobStatus.SENT)
        return {"handled": True, "command": "/buscar", "scanned": total_scanned, "new_count": len(new_jobs)}

    def _cmd_top(self, service: JobRadarService) -> dict[str, Any]:
        all_jobs = [
            j for j in service.db.list_jobs(limit=30, order_by_score=True)
            if j.status != JobStatus.IGNORED
        ][:5]
        if not all_jobs:
            self.send_message("📭 Nenhuma vaga no radar ainda. Envie <code>/buscar</code> para fazer a primeira varredura!")
            return {"handled": True, "command": "/top", "count": 0}

        self.push_jobs(all_jobs, header=f"🏆 <b>Top {len(all_jobs)} vagas com maior match no seu perfil:</b>")
        return {"handled": True, "command": "/top", "count": len(all_jobs)}

    def _cmd_list_status(self, service: JobRadarService, status: JobStatus, title: str) -> dict[str, Any]:
        jobs = service.db.list_jobs(status=status, limit=15, order_by_score=False)
        if not jobs:
            self.send_message(f"{title}: nenhuma vaga aqui ainda.")
            return {"handled": True, "count": 0}

        lines = [f"<b>{title} ({len(jobs)}):</b>\n"]
        for j in jobs:
            mod = "🏠" if j.modality == WorkModality.REMOTE else "📍"
            lines.append(
                f"• {mod} <a href=\"{_esc(j.url)}\">{_esc(j.title)}</a> — <b>{_esc(j.company)}</b> ({j.match_score}%)"
            )
        self.send_message("\n".join(lines))
        return {"handled": True, "count": len(jobs)}

    def _cmd_profile(self, service: JobRadarService) -> None:
        ignored = sorted(service.db.get_ignored_companies())
        ignored_txt = ", ".join(ignored[:10]) if ignored else "nenhuma"
        self.send_message(
            "🎯 <b>Seu Perfil de Busca Ativo:</b>\n\n"
            "• <b>Áreas:</b> Engenharia de Dados, Ciência de Dados/ML, AI/LLMs, Analytics/BI\n"
            "• <b>Senioridade:</b> Estágio, Trainee, Assistente, Júnior *(Pleno/Sênior/Lead bloqueados)*\n"
            "• <b>Prioridade 1:</b> 🏠 Home Office (Brasil / LATAM / Global)\n"
            "• <b>Prioridade 2:</b> 📍 Presencial/Híbrido somente em <b>Fortaleza - CE / RMF</b>\n"
            f"• <b>Score mínimo:</b> <code>{service.settings.min_match_score}%</code>\n"
            f"• <b>Empresas silenciadas:</b> <code>{_esc(ignored_txt)}</code>"
        )

    def _cmd_ignore_company(self, company: str, service: JobRadarService) -> dict[str, Any]:
        if len(company) < 2:
            self.send_message("Uso: <code>/ignorar NomeDaEmpresa</code>")
            return {"handled": True, "ignored": False}
        service.db.ignore_company(company)
        self.send_message(f"🚫 Empresa <b>{_esc(company)}</b> adicionada à lista de bloqueio.")
        return {"handled": True, "ignored": True, "company": company}

    def _cmd_unignore_company(self, company: str, service: JobRadarService) -> dict[str, Any]:
        if not company:
            self.send_message("Uso: <code>/desbloquear NomeDaEmpresa</code>")
            return {"handled": True, "removed": False}
        removed = service.db.unignore_company(company)
        msg = (
            f"✅ Empresa <b>{_esc(company)}</b> removida da lista de bloqueio."
            if removed
            else f"⚠️ Empresa <b>{_esc(company)}</b> não estava silenciada."
        )
        self.send_message(msg)
        return {"handled": True, "removed": removed}

    def _cmd_metrics(self, service: JobRadarService) -> None:
        st = service.db.get_stats()
        area_lines = "\n".join(
            f"  • {_esc(AREA_LABELS.get(DataArea(k), k))}: <code>{v}</code>"
            for k, v in st.by_area.items()
        )
        self.send_message(
            "📊 <b>Métricas do RadarVagasDados</b>\n\n"
            f"• Vagas compatíveis rastreadas: <code>{st.total_tracked}</code>\n"
            f"• 🏠 Home Office: <code>{st.remote_count}</code> | 📍 Fortaleza-CE: <code>{st.fortaleza_count}</code>\n"
            f"• ⭐ Salvas: <code>{st.saved_count}</code> | ✅ Candidaturas: <code>{st.applied_count}</code>\n"
            f"• 🚫 Empresas silenciadas: <code>{st.ignored_companies}</code>\n\n"
            f"<b>Por área:</b>\n{area_lines}"
        )

    # ------------------------------------------------------------------
    # Long-Polling Runner
    # ------------------------------------------------------------------
    def run_polling(self, service: JobRadarService, poll_interval: float = 2.0) -> None:
        if not self.enabled:
            raise RuntimeError("Configure TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env.")

        self.register_commands()
        offset = 0
        logger.info("telegram_vagas_polling_started", chat_id=self.settings.telegram_chat_id)
        with httpx.Client(timeout=35.0) as client:
            while True:
                try:
                    resp = client.get(
                        f"{self._base_url}/getUpdates",
                        params={
                            "timeout": 25,
                            "offset": offset,
                            "allowed_updates": ["message", "callback_query"],
                        },
                    )
                    resp.raise_for_status()
                    for update in resp.json().get("result", []):
                        offset = update["update_id"] + 1
                        self.handle_update(update, service)
                except KeyboardInterrupt:
                    break
                except Exception as exc:
                    logger.warning("telegram_vagas_poll_error", error=str(exc))
                    time.sleep(poll_interval)
