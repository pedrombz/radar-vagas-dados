"""Unit tests verifying strict Jr/Entry seniority, Home Office priority, Fortaleza-CE local filter, and Data areas."""

from __future__ import annotations

from radar_vagas.core.config import get_settings
from radar_vagas.core.models import DataArea, RawJob, SeniorityTier, WorkModality
from radar_vagas.matching.filter_engine import classify_data_area, evaluate_job


def _job(
    title: str,
    location: str,
    company: str = "Arco Educação",
    description: str = "Python SQL Spark Power BI dbt",
    is_remote_hint: bool = False,
    country_hint: str = "BR",
) -> RawJob:
    return RawJob(
        fingerprint=f"fp_{abs(hash(title + location)) % 100000}",
        source="TestSource",
        company=company,
        title=title,
        location=location,
        description=description,
        url="https://example.com/jobs/1",
        is_remote_hint=is_remote_hint,
        country_hint=country_hint,
    )


def test_classifies_all_four_data_areas_and_rejects_unrelated() -> None:
    assert classify_data_area("Engenheiro de Dados Júnior") == DataArea.DATA_ENGINEERING
    assert classify_data_area("Cientista de Dados Jr") == DataArea.DATA_SCIENCE
    assert classify_data_area("AI Engineer Intern (LLMs & RAG)") == DataArea.AI_ML
    assert classify_data_area("Estágio em Dados e Business Intelligence") == DataArea.ANALYTICS_BI
    assert classify_data_area("Representante Comercial Externo") is None
    assert classify_data_area("Desenvolvedor Frontend React Jr") is None


def test_strict_junior_and_below_seniority_gate() -> None:
    profile = get_settings().load_profile()

    # Accepted Jr / Estágio / Trainee / Assistente
    for title in [
        "Estágio em Engenharia de Dados",
        "Analista de Dados Júnior",
        "Data Scientist Intern",
        "Trainee em Inteligência Artificial",
        "Assistente de BI e Dados",
    ]:
        res = evaluate_job(_job(title, "Remoto - Brasil", is_remote_hint=True), profile)
        assert res is not None, f"Should accept {title}"
        assert res.seniority in {
            SeniorityTier.INTERNSHIP,
            SeniorityTier.JUNIOR,
            SeniorityTier.TRAINEE,
            SeniorityTier.ASSISTANT,
        }

    # Blocked Pleno / Sênior / Staff / Lead / Manager / II / III
    for bad_title in [
        "Engenheiro de Dados Sênior",
        "Senior Data Scientist",
        "Analista de Dados Pleno",
        "Data Engineer II",
        "Staff ML Engineer",
        "Tech Lead de Dados",
        "Gerente de Analytics e BI",
        "Especialista em Engenharia de Dados",
    ]:
        res = evaluate_job(_job(bad_title, "Remoto - Brasil", is_remote_hint=True), profile)
        assert res is None, f"Should block {bad_title}"

    # Unspecified title demanding 4+ years in description -> blocked
    exp_blocked = evaluate_job(
        _job(
            "Analista de Dados",
            "Remoto - Brasil",
            description="Requisitos: 4+ anos de experiência em SQL e Spark.",
            is_remote_hint=True,
        ),
        profile,
    )
    assert exp_blocked is None


def test_home_office_priority_and_fortaleza_only_onsite() -> None:
    profile = get_settings().load_profile()

    remote_jr = evaluate_job(
        _job("Engenheiro de Dados Júnior", "100% Remoto - Brasil", is_remote_hint=True),
        profile,
    )
    fortaleza_jr = evaluate_job(
        _job("Engenheiro de Dados Júnior", "Fortaleza - CE (Presencial)", is_remote_hint=False),
        profile,
    )
    sp_onsite_jr = evaluate_job(
        _job("Engenheiro de Dados Júnior", "São Paulo - SP (Híbrido)", is_remote_hint=False),
        profile,
    )
    us_only_remote = evaluate_job(
        _job(
            "Junior Data Engineer",
            "Remote - US Only",
            description="Python SQL Spark",
            is_remote_hint=True,
            country_hint="GLOBAL",
        ),
        profile,
    )
    worldwide_remote = evaluate_job(
        _job(
            "Junior Data Engineer",
            "Remote (Worldwide)",
            description="Python SQL Spark Airflow",
            is_remote_hint=True,
            country_hint="GLOBAL",
        ),
        profile,
    )

    assert remote_jr is not None and remote_jr.modality == WorkModality.REMOTE
    assert fortaleza_jr is not None and fortaleza_jr.modality == WorkModality.FORTALEZA_LOCAL
    # Home Office must outrank on-site Fortaleza!
    assert remote_jr.match_score > fortaleza_jr.match_score
    # Non-Fortaleza on-site/hybrid and US-only remote must be rejected!
    assert sp_onsite_jr is None
    assert us_only_remote is None
    assert worldwide_remote is not None and worldwide_remote.modality == WorkModality.REMOTE


def test_ignored_company_is_filtered_out() -> None:
    profile = get_settings().load_profile()
    res = evaluate_job(
        _job("Estágio em Dados", "Fortaleza, CE", company="Empresa Chata"),
        profile,
        ignored_companies={"empresa chata"},
    )
    assert res is None
