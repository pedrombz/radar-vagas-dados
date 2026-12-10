"""Strict Data + Junior/Entry-Level + Home Office / Fortaleza-CE filter & scoring engine."""

from __future__ import annotations

import re
from typing import Any

from radar_vagas.core.models import (
    DataArea,
    EvaluatedJob,
    RawJob,
    SeniorityTier,
    WorkModality,
)

# Domain classification patterns (matched on normalized title!)
_AREA_PATTERNS: list[tuple[DataArea, list[re.Pattern[str]]]] = [
    (
        DataArea.DATA_ENGINEERING,
        [
            re.compile(r"\b(engenheir[oa]|engenharia)\s+de\s+dados\b", re.IGNORECASE),
            re.compile(r"\bdata\s+engineer(ing)?\b", re.IGNORECASE),
            re.compile(r"\banalytics\s+engineer(ing)?\b", re.IGNORECASE),
            re.compile(r"\b(etl|elt|big\s+data|data\s+platform|lakehouse|dataops)\b", re.IGNORECASE),
        ],
    ),
    (
        DataArea.AI_ML,
        [
            re.compile(r"\b(machine\s+learning|ml\s+engineer|mlops)\b", re.IGNORECASE),
            re.compile(r"\b(ai\s+engineer|intelig[eê]ncia\s+artificial|(engenheir[oa]|engenharia)\s+de\s+ia)\b", re.IGNORECASE),
            re.compile(r"\b(llm|genai|generative\s+ai|ia\s+generativa|agentic\s+ai|ai\s+agents?|agentes?\s+de\s+ia|nlp|computer\s+vision|deep\s+learning)\b", re.IGNORECASE),
        ],
    ),
    (
        DataArea.DATA_SCIENCE,
        [
            re.compile(r"\b(cientista|ci[eê]ncia)\s+de\s+dados\b", re.IGNORECASE),
            re.compile(r"\bdata\s+scien(tist|ce)\b", re.IGNORECASE),
            re.compile(r"\b(pesquisa\s+operacional|modelagem\s+estat[ií]stica)\b", re.IGNORECASE),
        ],
    ),
    (
        DataArea.ANALYTICS_BI,
        [
            re.compile(r"\b(analista|est[aá]gio|estagi[aá]ri[oa]|assistente|trainee|auxiliar).{0,25}\bdados\b", re.IGNORECASE),
            re.compile(r"\bdata\s+analy(st|tics)\b", re.IGNORECASE),
            re.compile(r"\b(business\s+intelligence|analista\s+de\s+bi|\bbi\b|power\s*bi|looker|tableau)\b", re.IGNORECASE),
            re.compile(r"\b(dados\s+e\s+analytics|dados\s*&\s*analytics|people\s+analytics|product\s+analytics)\b", re.IGNORECASE),
        ],
    ),
]

_YEARS_EXP_RE = re.compile(r"\b([3-9]|1[0-5])\s*\+?\s*(anos|years)\s+(de\s+experi[eê]ncia|of\s+experience|experience)", re.IGNORECASE)

_BR_LATAM_GLOBAL_HINTS = (
    "brazil",
    "brasil",
    "latam",
    "latin america",
    "south america",
    "américa latina",
    "america latina",
    "americas",
    "worldwide",
    "anywhere",
    "global",
    "fortaleza",
    "ceará",
    "ceara",
    "br",
)


def classify_data_area(title: str) -> DataArea | None:
    """Return the matched DataArea if the job title belongs to Data/AI/Analytics, else None."""
    for area, patterns in _AREA_PATTERNS:
        if any(p.search(title) for p in patterns):
            return area
    return None


def _contains_token(text_lower: str, keyword: str) -> bool:
    kw = keyword.lower().strip()
    if not kw:
        return False
    # Short tokens (<=3 chars like 'jr', 'sr', 'ii', 'iii', 'iv', 'pl') require word boundaries
    if len(kw) <= 3 or kw.endswith("."):
        return bool(re.search(rf"(?<![a-z0-9À-ÿ]){re.escape(kw)}(?![a-z0-9À-ÿ])", text_lower))
    return kw in text_lower


def evaluate_seniority(
    title: str,
    description: str,
    profile: dict[str, Any],
) -> tuple[SeniorityTier | None, str]:
    """Enforce 'Júnior pra baixo' seniority gate. Returns (tier, reason) or (None, reject_reason)."""
    sen_cfg = profile.get("seniority", {})
    title_lower = title.lower()
    desc_lower = description.lower()

    # 1. Hard-block senior/mid/management titles
    blocked = sen_cfg.get("blocked_title_keywords", [])
    for bad in blocked:
        if _contains_token(title_lower, str(bad)):
            return None, f"blocked_seniority:{bad}"

    # 2. Detect explicit entry-level / junior tiers
    if any(_contains_token(title_lower, k) for k in ("estágio", "estagio", "estagiário", "estagiario", "intern", "internship")):
        return SeniorityTier.INTERNSHIP, "Estágio / Intern"
    if _contains_token(title_lower, "trainee"):
        return SeniorityTier.TRAINEE, "Trainee"
    if any(_contains_token(title_lower, k) for k in ("assistente", "auxiliar", "aprendiz")):
        return SeniorityTier.ASSISTANT, "Assistente / Aprendiz"
    if any(
        _contains_token(title_lower, k)
        for k in ("júnior", "junior", "jr", "entry level", "entry-level", "new grad", "associate", "analista i", "engenheiro i", "cientista i", "level 1", "l1")
    ):
        return SeniorityTier.JUNIOR, "Júnior / Entry-Level"

    # 3. Unspecified level in title -> check description for 3+ years red flags
    if not sen_cfg.get("allow_unspecified_level", True):
        return None, "unspecified_seniority_disabled"

    years_match = _YEARS_EXP_RE.search(desc_lower)
    if years_match:
        max_yrs = int(sen_cfg.get("max_years_experience", 2))
        if int(years_match.group(1)) > max_yrs:
            return None, f"requires_{years_match.group(1)}_years"

    # Reject if description explicitly calls it senior/pleno role
    if re.search(r"\b(vaga\s+pleno|vaga\s+s[eê]nior|senior\s+role|staff\s+level)\b", desc_lower):
        return None, "senior_in_description"

    return SeniorityTier.UNSPECIFIED_ENTRY, "Nível aberto (sem trava Sênior/Pleno)"


def evaluate_location(
    job: RawJob,
    profile: dict[str, Any],
) -> tuple[WorkModality, str]:
    """Enforce Priority #1 Home Office (BR/LATAM/Global) and Priority #2 Fortaleza-CE on-site/hybrid."""
    loc_cfg = profile.get("location", {})
    loc_text = f"{job.location} {job.title}".lower()
    full_text = f"{job.location} {job.title} {job.description[:400]}".lower()

    accepted_local = [str(k).lower() for k in loc_cfg.get("accepted_onsite_locations", [])]
    remote_kws = [str(k).lower() for k in loc_cfg.get("remote_keywords", [])]
    blocked_regions = [str(k).lower() for k in loc_cfg.get("blocked_remote_regions", [])]

    is_fortaleza = any(_contains_token(loc_text, loc_kw) for loc_kw in accepted_local)
    is_remote = job.is_remote_hint or any(_contains_token(loc_text, rkw) for rkw in remote_kws)

    # If explicitly in Fortaleza/CE and ALSO remote -> prioritize as REMOTE + note Fortaleza!
    if is_remote:
        # Filter out US-only / Europe-only / EMEA-only remote jobs that don't accept Brazil
        has_blocked_region = any(reg in loc_text for reg in blocked_regions)
        has_br_or_global = (
            job.country_hint.upper() in {"BR", "LATAM"}
            or any(_contains_token(loc_text, h) for h in _BR_LATAM_GLOBAL_HINTS)
            or any(_contains_token(full_text, h) for h in ("brazil", "brasil", "latam", "worldwide", "anywhere"))
        )
        if has_blocked_region and not has_br_or_global:
            return WorkModality.REJECTED, "remote_restricted_outside_brazil"
        if is_fortaleza:
            return WorkModality.REMOTE, "Home Office + Base Fortaleza-CE"
        return WorkModality.REMOTE, "Home Office / Remoto"

    if is_fortaleza:
        return WorkModality.FORTALEZA_LOCAL, "Presencial/Híbrido — Fortaleza-CE"

    return WorkModality.REJECTED, f"outside_fortaleza_non_remote:{job.location[:40]}"


def evaluate_job(
    job: RawJob,
    profile: dict[str, Any],
    ignored_companies: set[str] | None = None,
    min_score: int = 55,
) -> EvaluatedJob | None:
    """Evaluate a RawJob against all user constraints. Returns EvaluatedJob if qualified, else None."""
    if ignored_companies and job.company.strip().lower() in ignored_companies:
        return None

    # 1. Must be in one of the 4 Data areas
    area = classify_data_area(job.title)
    if area is None:
        return None

    target_areas = set(profile.get("candidate", {}).get("target_areas", []))
    if target_areas and area.value not in target_areas:
        return None

    # 2. Strict seniority gate (Júnior pra baixo)
    seniority, sen_reason = evaluate_seniority(job.title, job.description, profile)
    if seniority is None:
        return None

    # 3. Strict location & modality gate (Home Office priority + Fortaleza-CE)
    modality, loc_reason = evaluate_location(job, profile)
    if modality == WorkModality.REJECTED:
        return None

    # 4. Score computation (0 - 100)
    score = 38
    reasons: list[str] = [loc_reason, sen_reason]

    loc_cfg = profile.get("location", {})
    if modality == WorkModality.REMOTE:
        score += int(loc_cfg.get("remote_bonus_points", 25))
    elif modality == WorkModality.FORTALEZA_LOCAL:
        score += int(loc_cfg.get("local_city_bonus_points", 12))

    if seniority in {
        SeniorityTier.INTERNSHIP,
        SeniorityTier.TRAINEE,
        SeniorityTier.JUNIOR,
        SeniorityTier.ASSISTANT,
    }:
        score += 20
    else:
        score += 8

    # Stack skill matching
    haystack = f"{job.title} {job.description}".lower()
    skills_cfg = [str(s) for s in profile.get("skills_boost", [])]
    matched_skills = [s for s in skills_cfg if _contains_token(haystack, s)]
    score += min(17, len(matched_skills) * 3)

    # Extra nudge for Brazil-native boards
    if job.country_hint.upper() == "BR":
        score = min(100, score + 5)
        reasons.append("Empresa/Vaga Brasil")

    final_score = min(100, score)
    if final_score < min_score:
        return None

    return EvaluatedJob(
        fingerprint=job.fingerprint,
        source=job.source,
        company=job.company,
        title=job.title,
        location=job.location or ("Remoto" if modality == WorkModality.REMOTE else "Fortaleza - CE"),
        url=job.url,
        salary=job.salary,
        area=area,
        modality=modality,
        seniority=seniority,
        match_score=final_score,
        matched_skills=matched_skills[:8],
        match_reasons=reasons,
        published_at=job.published_at,
    )
