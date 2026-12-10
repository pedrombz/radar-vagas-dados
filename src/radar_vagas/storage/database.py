"""SQLite WAL persistence for deduplicated jobs, saved/applied funnel, and ignored companies."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from radar_vagas.core.config import Settings, get_settings
from radar_vagas.core.models import (
    BotStats,
    DataArea,
    EvaluatedJob,
    JobStatus,
    SeniorityTier,
    WorkModality,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_dt(val: str | None) -> datetime:
    if not val:
        return datetime.now(UTC)
    return datetime.fromisoformat(val)


class JobsDB:
    """Thread-safe SQLite repository for zero-duplicate job tracking."""

    def __init__(self, db_path: Path | None = None, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.db_path = db_path or self.settings.db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    fingerprint TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    company TEXT NOT NULL,
                    title TEXT NOT NULL,
                    location TEXT NOT NULL,
                    url TEXT NOT NULL,
                    salary TEXT NOT NULL DEFAULT '',
                    area TEXT NOT NULL,
                    modality TEXT NOT NULL,
                    seniority TEXT NOT NULL,
                    match_score INTEGER NOT NULL,
                    matched_skills_json TEXT NOT NULL DEFAULT '[]',
                    match_reasons_json TEXT NOT NULL DEFAULT '[]',
                    ai_summary TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'new',
                    published_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
                CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(match_score DESC);

                CREATE TABLE IF NOT EXISTS ignored_companies (
                    company_norm TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS kv_state (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> EvaluatedJob:
        return EvaluatedJob(
            fingerprint=row["fingerprint"],
            source=row["source"],
            company=row["company"],
            title=row["title"],
            location=row["location"],
            url=row["url"],
            salary=row["salary"],
            area=DataArea(row["area"]),
            modality=WorkModality(row["modality"]),
            seniority=SeniorityTier(row["seniority"]),
            match_score=int(row["match_score"]),
            matched_skills=json.loads(row["matched_skills_json"] or "[]"),
            match_reasons=json.loads(row["match_reasons_json"] or "[]"),
            ai_summary=row["ai_summary"],
            status=JobStatus(row["status"]),
            published_at=row["published_at"],
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def has_job(self, fingerprint: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM jobs WHERE fingerprint = ?", (fingerprint,)
            ).fetchone()
            return row is not None

    def get_all_fingerprints(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT fingerprint FROM jobs").fetchall()
            return {str(r["fingerprint"]) for r in rows}

    def insert_new_job(self, job: EvaluatedJob) -> bool:
        """Insert a freshly discovered job; returns True only if it was genuinely unseen."""
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO jobs (
                    fingerprint, source, company, title, location, url, salary,
                    area, modality, seniority, match_score, matched_skills_json,
                    match_reasons_json, ai_summary, status, published_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.fingerprint,
                    job.source,
                    job.company,
                    job.title,
                    job.location,
                    job.url,
                    job.salary,
                    job.area.value,
                    job.modality.value,
                    job.seniority.value,
                    job.match_score,
                    json.dumps(job.matched_skills, ensure_ascii=False),
                    json.dumps(job.match_reasons, ensure_ascii=False),
                    job.ai_summary,
                    job.status.value,
                    job.published_at,
                    now,
                    now,
                ),
            )
            return cur.rowcount > 0

    def update_status(self, fingerprint: str, status: JobStatus, ai_summary: str | None = None) -> EvaluatedJob | None:
        now = _now_iso()
        with self._connect() as conn:
            if ai_summary is not None:
                conn.execute(
                    "UPDATE jobs SET status = ?, ai_summary = ?, updated_at = ? WHERE fingerprint = ?",
                    (status.value, ai_summary, now, fingerprint),
                )
            else:
                conn.execute(
                    "UPDATE jobs SET status = ?, updated_at = ? WHERE fingerprint = ?",
                    (status.value, now, fingerprint),
                )
        return self.get_job(fingerprint)

    def get_job(self, fingerprint: str) -> EvaluatedJob | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE fingerprint = ?", (fingerprint,)
            ).fetchone()
            return self._row_to_job(row) if row else None

    def list_jobs(
        self,
        status: JobStatus | None = None,
        limit: int = 25,
        order_by_score: bool = True,
    ) -> list[EvaluatedJob]:
        order_clause = "ORDER BY match_score DESC, created_at DESC" if order_by_score else "ORDER BY updated_at DESC"
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    f"SELECT * FROM jobs WHERE status = ? {order_clause} LIMIT ?",
                    (status.value, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT * FROM jobs {order_clause} LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_job(r) for r in rows]

    # ------------------------------------------------------------------
    # Ignored Companies Blocklist
    # ------------------------------------------------------------------
    def ignore_company(self, company_name: str) -> None:
        norm = company_name.strip().lower()
        if not norm:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO ignored_companies (company_norm, display_name, created_at)
                VALUES (?, ?, ?)
                """,
                (norm, company_name.strip(), _now_iso()),
            )
            conn.execute(
                "UPDATE jobs SET status = 'ignored', updated_at = ? WHERE lower(company) = ?",
                (_now_iso(), norm),
            )

    def unignore_company(self, company_name: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM ignored_companies WHERE company_norm = ?",
                (company_name.strip().lower(),),
            )
            return cur.rowcount > 0

    def get_ignored_companies(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT company_norm FROM ignored_companies").fetchall()
            return {str(r["company_norm"]) for r in rows}

    # ------------------------------------------------------------------
    # Key-Value State & Stats
    # ------------------------------------------------------------------
    def get_kv(self, key: str) -> Any | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value_json FROM kv_state WHERE key = ?", (key,)).fetchone()
            return json.loads(row["value_json"]) if row else None

    def set_kv(self, key: str, value: Any) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO kv_state (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value, ensure_ascii=False), _now_iso()),
            )

    def get_stats(self) -> BotStats:
        jobs = self.list_jobs(limit=1000)
        by_area: dict[str, int] = {a.value: 0 for a in DataArea}
        for j in jobs:
            by_area[j.area.value] = by_area.get(j.area.value, 0) + 1
        return BotStats(
            total_tracked=len(jobs),
            sent_count=sum(1 for j in jobs if j.status == JobStatus.SENT),
            saved_count=sum(1 for j in jobs if j.status == JobStatus.SAVED),
            applied_count=sum(1 for j in jobs if j.status == JobStatus.APPLIED),
            ignored_count=sum(1 for j in jobs if j.status == JobStatus.IGNORED),
            remote_count=sum(1 for j in jobs if j.modality == WorkModality.REMOTE),
            fortaleza_count=sum(1 for j in jobs if j.modality == WorkModality.FORTALEZA_LOCAL),
            ignored_companies=len(self.get_ignored_companies()),
            by_area=by_area,
        )
