"""Core Job Radar service + Background periodic monitor (08:00-21:00 BRT)."""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog

from radar_vagas.collectors.sources import collect_all_jobs
from radar_vagas.core.config import Settings, get_settings
from radar_vagas.core.models import EvaluatedJob, JobStatus, RawJob
from radar_vagas.matching.ai_summarizer import JobSummarizer
from radar_vagas.matching.filter_engine import evaluate_job
from radar_vagas.storage.database import JobsDB

logger = structlog.get_logger(__name__)


def _resolve_tz(tz_name: str) -> tzinfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=-3))


class JobRadarService:
    """Orchestrates live collection, Jr/Fortaleza/Remote filtering, deduplication, and AI insights."""

    def __init__(
        self,
        settings: Settings | None = None,
        db: JobsDB | None = None,
        summarizer: JobSummarizer | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.db = db or JobsDB(settings=self.settings)
        self.summarizer = summarizer or JobSummarizer(settings=self.settings)

    def scan_sync(
        self,
        raw_jobs_override: list[RawJob] | None = None,
        enrich_ai: bool = True,
    ) -> tuple[int, list[EvaluatedJob]]:
        """Collect jobs, filter by profile, deduplicate in SQLite, and return (total_scanned, new_matches)."""
        if raw_jobs_override is not None:
            raw_jobs = raw_jobs_override
        else:
            raw_jobs = asyncio.run(collect_all_jobs(self.settings))

        profile = self.settings.load_profile()
        ignored = self.db.get_ignored_companies()
        existing_fps = self.db.get_all_fingerprints()
        new_matches: list[tuple[EvaluatedJob, str]] = []

        for raw in raw_jobs:
            if raw.fingerprint in existing_fps:
                continue
            evaluated = evaluate_job(
                raw,
                profile=profile,
                ignored_companies=ignored,
                min_score=self.settings.min_match_score,
            )
            if evaluated is None:
                continue
            new_matches.append((evaluated, raw.description))

        # Sort highest match first (Home Office + explicit Jr/Estágio rise to top!)
        new_matches.sort(key=lambda pair: pair[0].match_score, reverse=True)

        saved_new: list[EvaluatedJob] = []
        for idx, (job, raw_desc) in enumerate(new_matches):
            # Enrich top matches with Gemini 3.5 Flash (or deterministic summary)
            if enrich_ai and idx < self.settings.max_jobs_per_push:
                job.ai_summary = self.summarizer.summarize(job, raw_description=raw_desc)
            else:
                job.ai_summary = JobSummarizer._deterministic_summary(job)

            if self.db.insert_new_job(job):
                saved_new.append(job)

        logger.info(
            "radar_scan_complete",
            scanned=len(raw_jobs),
            new_matches=len(saved_new),
        )
        return len(raw_jobs), saved_new


class PeriodicMonitor:
    """Background thread scanning for fresh Data jobs every N minutes during active hours."""

    def __init__(self, service: JobRadarService, on_new_jobs: object) -> None:
        self.service = service
        self.on_new_jobs = on_new_jobs
        self.tz = _resolve_tz(service.settings.monitor_timezone)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def is_within_active_hours(self, now: datetime | None = None) -> bool:
        cur = now or datetime.now(self.tz)
        start = self.service.settings.monitor_active_start_hour
        end = self.service.settings.monitor_active_end_hour
        return start <= cur.hour <= end

    def run_once(self, force: bool = False) -> list[EvaluatedJob]:
        if not force and not self.is_within_active_hours():
            return []
        _, new_jobs = self.service.scan_sync(enrich_ai=True)
        if new_jobs and callable(self.on_new_jobs):
            to_push = new_jobs[: self.service.settings.max_jobs_per_push]
            self.on_new_jobs(to_push)
            for j in to_push:
                self.service.db.update_status(j.fingerprint, JobStatus.SENT)
            return to_push
        return []

    def start_background(self) -> None:
        if not self.service.settings.monitor_enabled:
            return
        if self._thread and self._thread.is_alive():
            return

        interval_sec = self.service.settings.monitor_interval_minutes * 60

        def _loop() -> None:
            logger.info(
                "job_monitor_started",
                interval_min=self.service.settings.monitor_interval_minutes,
                hours=f"{self.service.settings.monitor_active_start_hour:02d}h-{self.service.settings.monitor_active_end_hour:02d}h",
            )
            # First run shortly after startup so user sees fresh jobs right away
            self._stop.wait(3)
            while not self._stop.is_set():
                try:
                    self.run_once(force=False)
                except Exception as exc:
                    logger.warning("monitor_tick_failed", error=str(exc))
                self._stop.wait(interval_sec)

        self._thread = threading.Thread(target=_loop, name="radar-vagas-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
