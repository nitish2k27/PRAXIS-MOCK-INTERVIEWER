"""Interview report models (Phase 3, single HR round; cross-round in Phase 4).

The report is a synthesis of accumulated graph state — no new retrieval or scoring. The
`overall_band` is derived deterministically from the round score (config thresholds); the LLM
synthesizer only writes the narrative fields.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from praxis.config import settings


class CompetencyReport(BaseModel):
    name: str
    score: float | None = None
    evidence: str = ""  # a short quote or paraphrase from the transcript


class ReportData(BaseModel):
    overall_band: str
    round_score: float | None = None
    summary: str = ""
    per_competency: list[CompetencyReport] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    remediation: list[str] = Field(default_factory=list)
    closing: str = ""  # spoken closing line for the interviewer


def band_for_score(score: float | None) -> str:
    """Deterministic band label from the round score (defensible, not LLM-decided)."""
    if score is None:
        return "incomplete"
    if score >= settings.report_band_strong:
        return "strong"
    if score >= settings.report_band_lean:
        return "lean hire"
    if score >= settings.report_band_borderline:
        return "borderline"
    return "not yet"
