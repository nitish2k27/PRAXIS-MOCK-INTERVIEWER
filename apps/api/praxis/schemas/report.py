"""Interview report models (Phase 4 — cross-round synthesis).

The report is a synthesis of accumulated graph state — no new retrieval or scoring. Each round
that ran contributes a `RoundReport` (its score, band, and per-dimension/competency evidence);
the top-level `overall_band`/`overall_score` are derived deterministically (config thresholds +
round-weighted mean), and the LLM synthesizer only writes the narrative fields.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from praxis.config import settings


class CompetencyReport(BaseModel):
    name: str
    score: float | None = None
    evidence: str = ""  # a short quote or paraphrase from the transcript


class RoundReport(BaseModel):
    round_type: str
    round_label: str = ""
    score: float | None = None
    band: str = "incomplete"
    per_competency: list[CompetencyReport] = Field(default_factory=list)


class ReportData(BaseModel):
    overall_band: str
    overall_score: float | None = None
    rounds: list[RoundReport] = Field(default_factory=list)
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    remediation: list[str] = Field(default_factory=list)
    closing: str = ""  # spoken closing line for the interviewer


def band_for_score(score: float | None) -> str:
    """Deterministic band label from a score (defensible, not LLM-decided)."""
    if score is None:
        return "incomplete"
    if score >= settings.report_band_strong:
        return "strong"
    if score >= settings.report_band_lean:
        return "lean hire"
    if score >= settings.report_band_borderline:
        return "borderline"
    return "not yet"
