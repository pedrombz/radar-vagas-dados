"""Async parallel collectors for official public job boards & ATS JSON APIs."""

from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any

import httpx
import structlog

from radar_vagas.core.config import Settings, get_settings
from radar_vagas.core.models import RawJob
from radar_vagas.core.security import validate_safe_url

logger = structlog.get_logger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": "RadarVagasDados/0.1 (+https://github.com/pedrombz)",
    "Accept": "application/json",
}


def make_fingerprint(company: str, title: str, url: str) -> str:
    key = f"{company.strip().lower()}|{title.strip().lower()}|{url.strip().lower()}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _clean_html(text: str, max_len: int = 1200) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def _safe_job(
    *,
    source: str,
    company: str,
    title: str,
    location: str,
    description: str,
    url: str,
    salary: str = "",
    is_remote_hint: bool = False,
    country_hint: str = "",
    published_at: str | None = None,
) -> RawJob | None:
    ok, _ = validate_safe_url(url)
    if not ok or not title.strip():
        return None
    clean_company = company.strip() or "Empresa não informada"
    clean_title = title.strip()
    return RawJob(
        fingerprint=make_fingerprint(clean_company, clean_title, url),
        source=source,
        company=clean_company,
        title=clean_title,
        location=location.strip(),
        description=_clean_html(description),
        url=url.strip(),
        salary=salary.strip(),
        is_remote_hint=is_remote_hint,
        country_hint=country_hint,
        published_at=published_at,
    )


async def collect_greenhouse(
    client: httpx.AsyncClient,
    boards: list[dict[str, Any]],
) -> list[RawJob]:
    async def _one(cfg: dict[str, Any]) -> list[RawJob]:
        slug = cfg["slug"]
        company = cfg.get("company", slug)
        country_hint = cfg.get("country_hint", "")
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
        try:
            resp = await client.get(url, timeout=10.0)
            if resp.status_code != 200:
                return []
            items: list[RawJob] = []
            for j in resp.json().get("jobs", []):
                loc = (j.get("location") or {}).get("name") or ""
                job = _safe_job(
                    source=f"Greenhouse ({company})",
                    company=company,
                    title=j.get("title") or "",
                    location=loc,
                    description=j.get("content") or "",
                    url=j.get("absolute_url") or "",
                    is_remote_hint="remote" in loc.lower() or "remoto" in loc.lower(),
                    country_hint=country_hint,
                    published_at=j.get("updated_at"),
                )
                if job:
                    items.append(job)
            return items
        except Exception as exc:
            logger.warning("greenhouse_collect_failed", board=slug, error=str(exc))
            return []

    batches = await asyncio.gather(*[_one(b) for b in boards])
    return [j for batch in batches for j in batch]


async def collect_lever(
    client: httpx.AsyncClient,
    boards: list[dict[str, Any]],
) -> list[RawJob]:
    async def _one(cfg: dict[str, Any]) -> list[RawJob]:
        slug = cfg["slug"]
        company = cfg.get("company", slug)
        country_hint = cfg.get("country_hint", "")
        url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
        try:
            resp = await client.get(url, timeout=10.0)
            if resp.status_code != 200:
                return []
            items: list[RawJob] = []
            for j in resp.json():
                cats = j.get("categories") or {}
                loc = cats.get("location") or ""
                workplace = (j.get("workplaceType") or "").lower()
                is_rem = workplace == "remote" or "remote" in loc.lower() or "remoto" in loc.lower()
                job = _safe_job(
                    source=f"Lever ({company})",
                    company=company,
                    title=j.get("text") or "",
                    location=f"{loc} ({workplace})" if workplace else loc,
                    description=j.get("descriptionPlain") or "",
                    url=j.get("hostedUrl") or j.get("applyUrl") or "",
                    is_remote_hint=is_rem,
                    country_hint=country_hint,
                )
                if job:
                    items.append(job)
            return items
        except Exception as exc:
            logger.warning("lever_collect_failed", board=slug, error=str(exc))
            return []

    batches = await asyncio.gather(*[_one(b) for b in boards])
    return [j for batch in batches for j in batch]


async def collect_ashby(
    client: httpx.AsyncClient,
    boards: list[dict[str, Any]],
) -> list[RawJob]:
    async def _one(cfg: dict[str, Any]) -> list[RawJob]:
        slug = cfg["slug"]
        company = cfg.get("company", slug)
        country_hint = cfg.get("country_hint", "")
        url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
        try:
            resp = await client.get(url, timeout=10.0)
            if resp.status_code != 200:
                return []
            items: list[RawJob] = []
            for j in resp.json().get("jobs", []):
                loc = j.get("location") or ""
                is_rem = bool(j.get("isRemote")) or "remote" in loc.lower()
                job = _safe_job(
                    source=f"Ashby ({company})",
                    company=company,
                    title=j.get("title") or "",
                    location=loc,
                    description=j.get("descriptionPlain") or j.get("descriptionHtml") or "",
                    url=j.get("jobUrl") or j.get("applyUrl") or "",
                    is_remote_hint=is_rem,
                    country_hint=country_hint,
                    published_at=j.get("publishedAt"),
                )
                if job:
                    items.append(job)
            return items
        except Exception as exc:
            logger.warning("ashby_collect_failed", board=slug, error=str(exc))
            return []

    batches = await asyncio.gather(*[_one(b) for b in boards])
    return [j for batch in batches for j in batch]


async def collect_smartrecruiters(
    client: httpx.AsyncClient,
    boards: list[dict[str, Any]],
) -> list[RawJob]:
    async def _one(cfg: dict[str, Any]) -> list[RawJob]:
        slug = cfg["slug"]
        company = cfg.get("company", slug)
        query = cfg.get("query", "dados")
        url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
        try:
            resp = await client.get(url, params={"q": query, "limit": 30}, timeout=10.0)
            if resp.status_code != 200:
                return []
            items: list[RawJob] = []
            for j in resp.json().get("content", []):
                loc_obj = j.get("location") or {}
                city = loc_obj.get("city") or ""
                region = loc_obj.get("region") or ""
                country = loc_obj.get("country") or ""
                is_rem = bool(loc_obj.get("remote"))
                loc_str = ", ".join(p for p in [city, region, country] if p)
                ref_id = j.get("id") or ""
                job_url = f"https://jobs.smartrecruiters.com/{slug}/{ref_id}" if ref_id else ""
                job = _safe_job(
                    source=f"SmartRecruiters ({company})",
                    company=company,
                    title=j.get("name") or "",
                    location=f"{loc_str} (Remoto)" if is_rem else loc_str,
                    description="",
                    url=job_url,
                    is_remote_hint=is_rem,
                    country_hint=country.upper(),
                    published_at=j.get("releasedDate"),
                )
                if job:
                    items.append(job)
            return items
        except Exception as exc:
            logger.warning("smartrecruiters_collect_failed", board=slug, error=str(exc))
            return []

    batches = await asyncio.gather(*[_one(b) for b in boards])
    return [j for batch in batches for j in batch]


async def collect_remotive(client: httpx.AsyncClient) -> list[RawJob]:
    try:
        resp = await client.get(
            "https://remotive.com/api/remote-jobs",
            params={"category": "data", "limit": 40},
            timeout=10.0,
        )
        if resp.status_code != 200:
            return []
        items: list[RawJob] = []
        for j in resp.json().get("jobs", []):
            loc = j.get("candidate_required_location") or "Worldwide"
            job = _safe_job(
                source="Remotive",
                company=j.get("company_name") or "",
                title=j.get("title") or "",
                location=f"Remote ({loc})",
                description=j.get("description") or "",
                url=j.get("url") or "",
                salary=j.get("salary") or "",
                is_remote_hint=True,
                country_hint="GLOBAL",
                published_at=j.get("publication_date"),
            )
            if job:
                items.append(job)
        return items
    except Exception as exc:
        logger.warning("remotive_collect_failed", error=str(exc))
        return []


async def collect_remoteok(client: httpx.AsyncClient) -> list[RawJob]:
    try:
        resp = await client.get("https://remoteok.com/api", timeout=10.0)
        if resp.status_code != 200:
            return []
        data = resp.json()
        items: list[RawJob] = []
        for j in data[1:80] if isinstance(data, list) else []:
            if not isinstance(j, dict):
                continue
            loc = j.get("location") or "Worldwide"
            sal_min = j.get("salary_min") or 0
            sal_max = j.get("salary_max") or 0
            salary = f"USD {sal_min:,} - {sal_max:,}" if sal_min and sal_max else ""
            tags = " ".join(j.get("tags") or [])
            job = _safe_job(
                source="RemoteOK",
                company=j.get("company") or "",
                title=j.get("position") or "",
                location=f"Remote ({loc})",
                description=f"{tags} {j.get('description') or ''}",
                url=j.get("url") or j.get("apply_url") or "",
                salary=salary,
                is_remote_hint=True,
                country_hint="GLOBAL",
                published_at=j.get("date"),
            )
            if job:
                items.append(job)
        return items
    except Exception as exc:
        logger.warning("remoteok_collect_failed", error=str(exc))
        return []


async def collect_jobicy(client: httpx.AsyncClient) -> list[RawJob]:
    try:
        resp = await client.get(
            "https://jobicy.com/api/v2/remote-jobs",
            params={"count": 40, "tag": "data"},
            timeout=10.0,
        )
        if resp.status_code != 200:
            return []
        items: list[RawJob] = []
        for j in resp.json().get("jobs", []):
            geo = j.get("jobGeo") or "Anywhere"
            job = _safe_job(
                source="Jobicy",
                company=j.get("companyName") or "",
                title=j.get("jobTitle") or "",
                location=f"Remote ({geo})",
                description=j.get("jobExcerpt") or j.get("jobDescription") or "",
                url=j.get("url") or "",
                is_remote_hint=True,
                country_hint="GLOBAL",
                published_at=j.get("pubDate"),
            )
            if job:
                items.append(job)
        return items
    except Exception as exc:
        logger.warning("jobicy_collect_failed", error=str(exc))
        return []


async def collect_github_vagas(
    client: httpx.AsyncClient,
    repos: list[dict[str, Any]],
    github_token: str = "",
) -> list[RawJob]:
    gh_headers = {"Accept": "application/vnd.github+json"}
    if github_token.strip():
        gh_headers["Authorization"] = f"Bearer {github_token.strip()}"

    async def _one(cfg: dict[str, Any]) -> list[RawJob]:
        repo = cfg["repo"]
        label = cfg.get("label", repo)
        url = f"https://api.github.com/repos/{repo}/issues"
        try:
            resp = await client.get(
                url,
                headers=gh_headers,
                params={"state": "open", "per_page": 35, "sort": "created", "direction": "desc"},
                timeout=10.0,
            )
            if resp.status_code != 200:
                return []
            items: list[RawJob] = []
            for issue in resp.json():
                if issue.get("pull_request"):
                    continue
                title = issue.get("title") or ""
                labels = " ".join(lb.get("name", "") for lb in (issue.get("labels") or []))
                body = issue.get("body") or ""
                loc = labels or title
                is_rem = any(k in f"{title} {labels}".lower() for k in ("remot", "home office", "remoto"))
                company_match = re.search(r"@\s*([A-Za-z0-9À-ÿ ._-]{2,40})", title)
                company = company_match.group(1).strip() if company_match else label
                job = _safe_job(
                    source=label,
                    company=company,
                    title=title,
                    location=loc,
                    description=f"{labels}\n{body}",
                    url=issue.get("html_url") or "",
                    is_remote_hint=is_rem,
                    country_hint="BR",
                    published_at=issue.get("created_at"),
                )
                if job:
                    items.append(job)
            return items
        except Exception as exc:
            logger.warning("github_vagas_collect_failed", repo=repo, error=str(exc))
            return []

    batches = await asyncio.gather(*[_one(r) for r in repos])
    return [j for batch in batches for j in batch]


async def collect_adzuna_br(
    client: httpx.AsyncClient,
    queries: list[dict[str, Any]],
    app_id: str,
    app_key: str,
) -> list[RawJob]:
    """Optional Adzuna Brazil API — indexes Fortaleza-CE & Brazilian local job boards."""
    if not app_id or not app_key:
        return []

    async def _one(q: dict[str, Any]) -> list[RawJob]:
        what = q.get("what", "dados junior")
        where = q.get("where", "Fortaleza")
        url = "https://api.adzuna.com/v1/api/jobs/br/search/1"
        try:
            resp = await client.get(
                url,
                params={
                    "app_id": app_id,
                    "app_key": app_key,
                    "results_per_page": 20,
                    "what": what,
                    "where": where,
                },
                timeout=10.0,
            )
            if resp.status_code != 200:
                return []
            items: list[RawJob] = []
            for j in resp.json().get("results", []):
                company = (j.get("company") or {}).get("display_name") or "Empresa BR"
                loc = (j.get("location") or {}).get("display_name") or where
                s_min = j.get("salary_min")
                s_max = j.get("salary_max")
                sal = f"R$ {int(s_min):,} - R$ {int(s_max):,}" if s_min and s_max else ""
                job = _safe_job(
                    source="Adzuna BR",
                    company=company,
                    title=j.get("title") or "",
                    location=loc,
                    description=j.get("description") or "",
                    url=j.get("redirect_url") or "",
                    salary=sal,
                    is_remote_hint="remot" in f"{j.get('title', '')} {loc}".lower(),
                    country_hint="BR",
                    published_at=j.get("created"),
                )
                if job:
                    items.append(job)
            return items
        except Exception as exc:
            logger.warning("adzuna_collect_failed", what=what, where=where, error=str(exc))
            return []

    batches = await asyncio.gather(*[_one(q) for q in queries])
    return [j for batch in batches for j in batch]


async def collect_all_jobs(settings: Settings | None = None) -> list[RawJob]:
    """Run all configured public job collectors concurrently and return deduplicated RawJobs."""
    cfg = settings or get_settings()
    sources = cfg.load_sources()

    async with httpx.AsyncClient(headers=DEFAULT_HEADERS, follow_redirects=True) as client:
        tasks = [
            collect_greenhouse(client, sources.get("greenhouse_boards", [])),
            collect_lever(client, sources.get("lever_boards", [])),
            collect_ashby(client, sources.get("ashby_boards", [])),
            collect_smartrecruiters(client, sources.get("smartrecruiters_boards", [])),
            collect_github_vagas(
                client,
                sources.get("github_vagas_repos", []),
                github_token=cfg.github_token,
            ),
        ]
        remote_apis = sources.get("public_remote_apis", {})
        if remote_apis.get("remotive", True):
            tasks.append(collect_remotive(client))
        if remote_apis.get("remoteok", True):
            tasks.append(collect_remoteok(client))
        if remote_apis.get("jobicy", True):
            tasks.append(collect_jobicy(client))

        if cfg.adzuna_configured:
            tasks.append(
                collect_adzuna_br(
                    client,
                    sources.get("adzuna_br", {}).get("queries", []),
                    app_id=cfg.adzuna_app_id,
                    app_key=cfg.adzuna_app_key,
                )
            )

        batches = await asyncio.gather(*tasks)

    seen: set[str] = set()
    unique: list[RawJob] = []
    for batch in batches:
        for job in batch:
            if job.fingerprint not in seen:
                seen.add(job.fingerprint)
                unique.append(job)

    logger.info("jobs_collected_total", unique_count=len(unique))
    return unique
