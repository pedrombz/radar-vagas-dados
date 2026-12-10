"""Optional Gemini 3.5 Flash enrichment producing concise PT-BR match insights for each job."""

from __future__ import annotations

import structlog
from google import genai
from google.genai import types

from radar_vagas.core.config import Settings, get_settings
from radar_vagas.core.models import AREA_LABELS, EvaluatedJob, WorkModality

logger = structlog.get_logger(__name__)


class JobSummarizer:
    """Generates a short PT-BR insight for top jobs (falls back cleanly with zero cost if no API key)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client: genai.Client | None = None

    @property
    def enabled(self) -> bool:
        return self.settings.gemini_configured

    def _get_client(self) -> genai.Client:
        if self._client is None:
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def summarize(self, job: EvaluatedJob, raw_description: str = "") -> str:
        """Return a 2-sentence PT-BR match insight & quick application tip."""
        if not self.enabled:
            return self._deterministic_summary(job)

        prompt = (
            "Você é um mentor de carreira em Dados ajudando um candidato Júnior/Estágio de Fortaleza-CE "
            "(prioridade Home Office) a decidir rápido se vale aplicar para a vaga abaixo.\n"
            f"Vaga: {job.title} @ {job.company}\n"
            f"Área: {AREA_LABELS[job.area]} | Modalidade: {job.modality.value} | Local: {job.location}\n"
            f"Skills detectadas: {', '.join(job.matched_skills) or 'não especificadas'}\n"
            f"Trecho da descrição:\n{raw_description[:700]}\n\n"
            "Responda em PT-BR em no máximo 2 frases curtas (sem markdown com asteriscos): "
            "1) O que essa vaga parece exigir na prática; 2) Uma dica objetiva para se destacar na candidatura."
        )
        try:
            resp = self._get_client().models.generate_content(
                model=self.settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.3, max_output_tokens=160),
            )
            text = (resp.text or "").replace("**", "").strip()
            return text[:360] if text else self._deterministic_summary(job)
        except Exception as exc:
            logger.warning("ai_job_summary_fallback", error=str(exc))
            return self._deterministic_summary(job)

    @staticmethod
    def _deterministic_summary(job: EvaluatedJob) -> str:
        mod_txt = "100% Home Office" if job.modality == WorkModality.REMOTE else "Base Fortaleza-CE"
        skills_txt = (
            f"Stack identificada: {', '.join(job.matched_skills[:5])}."
            if job.matched_skills
            else "Confira os requisitos completos no link da vaga."
        )
        return f"Vaga de {AREA_LABELS[job.area]} ({mod_txt}) alinhada ao seu perfil Júnior/Entrada. {skills_txt}"
