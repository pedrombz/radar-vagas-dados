"""Domain schemas for normalized jobs, matching results, and Telegram tracking."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


class DataArea(StrEnum):
    DATA_ENGINEERING = "data_engineering"
    DATA_SCIENCE = "data_science"
    AI_ML = "ai_ml"
    ANALYTICS_BI = "analytics_bi"


AREA_LABELS: dict[DataArea, str] = {
    DataArea.DATA_ENGINEERING: "Engenharia de Dados",
    DataArea.DATA_SCIENCE: "Ciência de Dados",
    DataArea.AI_ML: "AI / ML Engineering",
    DataArea.ANALYTICS_BI: "Analytics / BI",
}


class WorkModality(StrEnum):
    REMOTE = "remote"
    FORTALEZA_LOCAL = "fortaleza_local"
    REJECTED = "rejected"


class SeniorityTier(StrEnum):
    INTERNSHIP = "estagio"
    TRAINEE = "trainee"
    JUNIOR = "junior"
    ASSISTANT = "assistente"
    UNSPECIFIED_ENTRY = "nao_especificado"


class JobStatus(StrEnum):
    NEW = "new"
    SENT = "sent"
    SAVED = "saved"
    APPLIED = "applied"
    IGNORED = "ignored"


class RawJob(BaseModel):
    """Normalized job item collected from any public job board or ATS API."""

    fingerprint: str
    source: str
    company: str
    title: str
    location: str = ""
    description: str = ""
    url: str
    salary: str = ""
    is_remote_hint: bool = False
    country_hint: str = ""
    published_at: str | None = None


class EvaluatedJob(BaseModel):
    """A job that passed strict Data + Jr/Entry + Remote/Fortaleza-CE gates."""

    fingerprint: str
    source: str
    company: str
    title: str
    location: str
    url: str
    salary: str = ""
    area: DataArea
    modality: WorkModality
    seniority: SeniorityTier
    match_score: int = Field(ge=0, le=100)
    matched_skills: list[str] = Field(default_factory=list)
    match_reasons: list[str] = Field(default_factory=list)
    ai_summary: str = ""
    status: JobStatus = JobStatus.NEW
    published_at: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class BotStats(BaseModel):
    total_tracked: int = 0
    sent_count: int = 0
    saved_count: int = 0
    applied_count: int = 0
    ignored_count: int = 0
    remote_count: int = 0
    fortaleza_count: int = 0
    ignored_companies: int = 0
    by_area: dict[str, int] = Field(default_factory=dict)
