"""Report synthesis: turn accumulated graph state into a structured report.

Reads state only — no new retrieval or scoring (docs/01 §3.6). The band and round score are
computed deterministically by the caller; the LLM writes the narrative (summary, strengths,
gaps, remediation, per-competency evidence quotes, spoken closing). `FakeReportSynthesizer`
is the deterministic test double.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field

from praxis.orchestrator.llm import LLMAdapter
from praxis.schemas.report import CompetencyReport, ReportData
from praxis.schemas.state import GraphState

_REPORT_SYSTEM = (
    "You write concise, fair interview reports. Output JSON only. Base every statement on the "
    "transcript; do not invent achievements. Quotes in `evidence` must come from the candidate's "
    "own words."
)


class ReportSynthesizer(Protocol):
    async def synthesize(
        self, state: GraphState, *, round_score: float | None, band: str
    ) -> ReportData:
        """Synthesize a report from final round state."""
        ...


class _ReportNarrative(BaseModel):
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    remediation: list[str] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)  # competency -> quote
    closing: str = ""


def _render_transcript(state: GraphState) -> str:
    lines = []
    for t in state.turns:
        who = "Interviewer" if t.speaker == "interviewer" else "Candidate"
        lines.append(f"{who}: {t.text}")
    return "\n".join(lines)


def _per_competency(state: GraphState, evidence: dict[str, str]) -> list[CompetencyReport]:
    return [
        CompetencyReport(name=c.name, score=c.score, evidence=evidence.get(c.name, ""))
        for c in state.competencies
    ]


class LLMReportSynthesizer:
    def __init__(self, llm: LLMAdapter) -> None:
        self._llm = llm

    async def synthesize(
        self, state: GraphState, *, round_score: float | None, band: str
    ) -> ReportData:
        comp_lines = "\n".join(
            f"- {c.name}: score={c.score if c.score is not None else 'n/a'} (weight {c.weight:.2f})"
            for c in state.competencies
        )
        prompt = (
            "Write the JSON interview report for this HR round. Include `summary`, `strengths`, "
            "`gaps`, `remediation` (lists of short strings), an `evidence` object mapping each "
            "competency name to a one-line quote from the candidate, and a one-sentence spoken "
            f"`closing`.\n\nOVERALL BAND: {band} (round score "
            f"{round_score if round_score is not None else 'n/a'})\n\n"
            f"COMPETENCIES:\n{comp_lines}\n\nTRANSCRIPT:\n{_render_transcript(state)}"
        )
        out = await self._llm.complete_json(
            prompt=prompt, schema=_ReportNarrative, system=_REPORT_SYSTEM
        )
        return ReportData(
            overall_band=band,
            round_score=round_score,
            summary=out.summary,
            per_competency=_per_competency(state, out.evidence),
            strengths=out.strengths,
            gaps=out.gaps,
            remediation=out.remediation,
            closing=out.closing or "That's the end of this round. Thank you for your time.",
        )


class FakeReportSynthesizer:
    """Deterministic report for tests."""

    async def synthesize(
        self, state: GraphState, *, round_score: float | None, band: str
    ) -> ReportData:
        return ReportData(
            overall_band=band,
            round_score=round_score,
            summary="fake summary",
            per_competency=_per_competency(state, {}),
            strengths=["clear communication"],
            gaps=["more specifics"],
            remediation=["practice STAR structure"],
            closing="That's the end of this round. Thank you for your time.",
        )


_synthesizer: ReportSynthesizer | None = None


def get_report_synthesizer() -> ReportSynthesizer:
    """FastAPI dependency. Tests override via `app.dependency_overrides`."""
    global _synthesizer
    if _synthesizer is None:
        from praxis.orchestrator.llm import get_llm

        _synthesizer = LLMReportSynthesizer(get_llm())
    return _synthesizer
