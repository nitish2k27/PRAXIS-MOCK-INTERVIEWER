"""Report synthesis: turn accumulated multi-round graph state into one cross-round report.

Reads state only — no new retrieval or scoring (docs/01 §3.6). The overall band and score are
computed deterministically by the caller (round-weighted mean + config thresholds); the LLM
writes the narrative (summary, strengths, gaps, remediation, per-competency evidence quotes,
spoken closing) across all rounds that ran. `FakeReportSynthesizer` is the deterministic double.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field

from praxis.orchestrator.llm import LLMAdapter
from praxis.schemas.report import CompetencyReport, ReportData, RoundReport
from praxis.schemas.state import GraphState, RoundResult

_REPORT_SYSTEM = (
    "You write concise, fair interview reports spanning multiple rounds. Output JSON only. Base "
    "every statement on the transcript; do not invent achievements. Quotes in `evidence` must "
    "come from the candidate's own words."
)


class ReportSynthesizer(Protocol):
    async def synthesize(
        self, state: GraphState, *, overall_score: float | None, overall_band: str
    ) -> ReportData:
        """Synthesize one cross-round report from the finished-round snapshots in state."""
        ...


class _ReportNarrative(BaseModel):
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    remediation: list[str] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)  # competency/dimension -> quote
    closing: str = ""


def _round_report(result: RoundResult, evidence: dict[str, str]) -> RoundReport:
    return RoundReport(
        round_type=result.round_type,
        round_label=result.round_label,
        score=result.score,
        band=result.band,
        per_competency=[
            CompetencyReport(name=c.name, score=c.score, evidence=evidence.get(c.name, ""))
            for c in result.competencies
        ],
    )


def _render_transcript(results: list[RoundResult]) -> str:
    blocks: list[str] = []
    for r in results:
        lines = [f"## Round: {r.round_label or r.round_type}"]
        for t in r.turns:
            who = "Interviewer" if t.speaker == "interviewer" else "Candidate"
            lines.append(f"{who}: {t.text}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


class LLMReportSynthesizer:
    def __init__(self, llm: LLMAdapter) -> None:
        self._llm = llm

    async def synthesize(
        self, state: GraphState, *, overall_score: float | None, overall_band: str
    ) -> ReportData:
        results = state.round_results
        round_lines = "\n".join(
            f"- {r.round_label or r.round_type}: score="
            f"{r.score if r.score is not None else 'n/a'} (band {r.band})"
            for r in results
        )
        comp_lines = "\n".join(
            f"- [{r.round_label or r.round_type}] {c.name}: "
            f"score={c.score if c.score is not None else 'n/a'}"
            for r in results
            for c in r.competencies
        )
        prompt = (
            "Write the JSON cross-round interview report. Include `summary`, `strengths`, `gaps`, "
            "`remediation` (lists of short strings), an `evidence` object mapping each competency "
            "or design dimension name to a one-line quote from the candidate, and a one-sentence "
            f"spoken `closing`.\n\nOVERALL BAND: {overall_band} (overall score "
            f"{overall_score if overall_score is not None else 'n/a'})\n\n"
            f"ROUNDS:\n{round_lines}\n\nCOMPETENCIES / DIMENSIONS:\n{comp_lines}\n\n"
            f"TRANSCRIPT:\n{_render_transcript(results)}"
        )
        out = await self._llm.complete_json(
            prompt=prompt, schema=_ReportNarrative, system=_REPORT_SYSTEM
        )
        return ReportData(
            overall_band=overall_band,
            overall_score=overall_score,
            rounds=[_round_report(r, out.evidence) for r in results],
            summary=out.summary,
            strengths=out.strengths,
            gaps=out.gaps,
            remediation=out.remediation,
            closing=out.closing or "That's the end of the interview. Thank you for your time.",
        )


class FakeReportSynthesizer:
    """Deterministic cross-round report for tests."""

    async def synthesize(
        self, state: GraphState, *, overall_score: float | None, overall_band: str
    ) -> ReportData:
        return ReportData(
            overall_band=overall_band,
            overall_score=overall_score,
            rounds=[_round_report(r, {}) for r in state.round_results],
            summary="fake summary",
            strengths=["clear communication"],
            gaps=["more specifics"],
            remediation=["practice structured answers"],
            closing="That's the end of the interview. Thank you for your time.",
        )


_synthesizer: ReportSynthesizer | None = None


def get_report_synthesizer() -> ReportSynthesizer:
    """FastAPI dependency. Tests override via `app.dependency_overrides`."""
    global _synthesizer
    if _synthesizer is None:
        from praxis.orchestrator.llm import get_llm

        _synthesizer = LLMReportSynthesizer(get_llm())
    return _synthesizer
