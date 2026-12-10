"""End-to-end tests for SQLite deduplication, Telegram Bot commands, buttons, and owner security."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radar_vagas.bot.monitor import JobRadarService
from radar_vagas.bot.telegram_bot import TelegramVagasBot
from radar_vagas.core.config import Settings
from radar_vagas.core.models import JobStatus, RawJob


class FakeTelegramVagasBot(TelegramVagasBot):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings=settings)
        self.sent_messages: list[dict[str, Any]] = []
        self.callbacks: list[str] = []

    def send_message(
        self,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        disable_preview: bool = True,
    ) -> bool:
        self.sent_messages.append({"text": text, "reply_markup": reply_markup})
        return True

    def answer_callback_query(self, cb_id: str, text: str = "") -> None:
        self.callbacks.append(text)


def _setup(tmp_path: Path) -> tuple[JobRadarService, FakeTelegramVagasBot]:
    settings = Settings(
        telegram_bot_token="123456:TEST",
        telegram_chat_id="9289443666",
        gemini_api_key="",
        ai_summary_enabled=False,
        data_dir=tmp_path / "data",
    )
    svc = JobRadarService(settings=settings)
    bot = FakeTelegramVagasBot(settings=settings)
    return svc, bot


def test_dedup_and_telegram_bot_full_workflow(tmp_path: Path) -> None:
    svc, bot = _setup(tmp_path)

    sample_raw = [
        RawJob(
            fingerprint="job_remoto_1",
            source="Greenhouse (Stone)",
            company="Stone",
            title="Engenheiro de Dados Júnior",
            location="100% Remoto - Brasil",
            description="Python, SQL, Spark, Airflow, dbt",
            url="https://boards.greenhouse.io/stone/jobs/1",
            is_remote_hint=True,
            country_hint="BR",
        ),
        RawJob(
            fingerprint="job_fortal_2",
            source="Greenhouse (Arco Educação)",
            company="Arco Educação",
            title="Estágio em Dados e BI",
            location="Fortaleza - CE",
            description="SQL, Power BI, Python",
            url="https://boards.greenhouse.io/arco/jobs/2",
            is_remote_hint=False,
            country_hint="BR",
        ),
        RawJob(
            fingerprint="job_senior_sp",
            source="Greenhouse (Stone)",
            company="Stone",
            title="Engenheiro de Dados Sênior",
            location="São Paulo - SP",
            description="Spark, Kafka",
            url="https://boards.greenhouse.io/stone/jobs/3",
            is_remote_hint=False,
            country_hint="BR",
        ),
    ]

    # 1. First scan finds exactly 2 valid jobs (Remote Jr ranked above Fortaleza Intern)
    total, new_jobs = svc.scan_sync(raw_jobs_override=sample_raw, enrich_ai=False)
    assert total == 3
    assert len(new_jobs) == 2
    assert new_jobs[0].fingerprint == "job_remoto_1"
    assert new_jobs[1].fingerprint == "job_fortal_2"

    # 2. Second scan returns 0 duplicates
    _, dup_jobs = svc.scan_sync(raw_jobs_override=sample_raw, enrich_ai=False)
    assert dup_jobs == []

    # 3. Unauthorized Telegram user is blocked
    unauth = bot.handle_update({"message": {"chat": {"id": 111}, "text": "/top"}}, svc)
    assert unauth["handled"] is False
    assert unauth["reason"] == "unauthorized"

    # 4. Authorized /top, /perfil, /metricas
    res_top = bot.handle_update({"message": {"chat": {"id": 9289443666}, "text": "/top"}}, svc)
    assert res_top["count"] == 2
    bot.handle_update({"message": {"chat": {"id": 9289443666}, "text": "/perfil"}}, svc)
    assert any("Fortaleza - CE" in m["text"] for m in bot.sent_messages)

    # 5. Inline callbacks: save, apply, mute company
    bot.handle_update(
        {
            "callback_query": {
                "id": "cb1",
                "data": "save:job_remoto_1",
                "message": {"chat": {"id": 9289443666}},
            }
        },
        svc,
    )
    saved = svc.db.get_job("job_remoto_1")
    assert saved is not None and saved.status == JobStatus.SAVED

    bot.handle_update(
        {
            "callback_query": {
                "id": "cb2",
                "data": "apply:job_fortal_2",
                "message": {"chat": {"id": 9289443666}},
            }
        },
        svc,
    )
    applied = svc.db.get_job("job_fortal_2")
    assert applied is not None and applied.status == JobStatus.APPLIED

    bot.handle_update(
        {
            "callback_query": {
                "id": "cb3",
                "data": "mute:job_remoto_1",
                "message": {"chat": {"id": 9289443666}},
            }
        },
        svc,
    )
    assert "stone" in svc.db.get_ignored_companies()

    # 6. /salvas, /aplicadas, /metricas reflect accurate funnel
    res_app = bot.handle_update({"message": {"chat": {"id": 9289443666}, "text": "/aplicadas"}}, svc)
    assert res_app["count"] == 1
    bot.handle_update({"message": {"chat": {"id": 9289443666}, "text": "/metricas"}}, svc)
    assert any("Candidaturas: <code>1</code>" in m["text"] for m in bot.sent_messages)
