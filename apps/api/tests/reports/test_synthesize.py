"""Report synthesizer tests (band derivation + LLM/fake synthesis)."""

from __future__ import annotations

import pytest

from praxis.orchestrator.llm import FakeLLM
from praxis.reports.synthesize import FakeReportSynthesizer, LLMReportSynthesizer
from praxis.schemas.report import band_for_score
from praxis.schemas.state import CompetencyState, GraphState, TurnRecord


def _state() -> GraphState:
    return GraphState(
        session_id="s1",
        competencies=[
            CompetencyState(name="leadership", weight=0.6, score=0.8),
            CompetencyState(name="teamwork", weight=0.4, score=0.5),
        ],
        turns=[
            TurnRecord(seq=0, speaker="interviewer", text="Tell me about leadership."),
            TurnRecord(seq=1, speaker="candidate", text="I led a launch.", overall=0.8),
        ],
    )


@pytest.mark.parametrize(
    ("score", "band"),
    [
        (None, "incomplete"),
        (0.9, "strong"),
        (0.6, "lean hire"),
        (0.45, "borderline"),
        (0.1, "not yet"),
    ],
)
def test_band_for_score(score: float | None, band: str) -> None:
    assert band_for_score(score) == band


async def test_llm_synthesizer_builds_report_from_state() -> None:
    llm = FakeLLM(
        [
            {
                "summary": "Solid leadership, lighter on teamwork.",
                "strengths": ["clear ownership"],
                "gaps": ["few specifics on collaboration"],
                "remediation": ["prepare a teamwork STAR story"],
                "evidence": {"leadership": "I led a launch."},
                "closing": "Thanks, that wraps up this round.",
            }
        ]
    )
    report = await LLMReportSynthesizer(llm).synthesize(
        _state(), round_score=0.68, band="lean hire"
    )

    assert report.overall_band == "lean hire"
    assert report.round_score == pytest.approx(0.68)
    assert report.closing == "Thanks, that wraps up this round."
    leadership = next(c for c in report.per_competency if c.name == "leadership")
    assert leadership.evidence == "I led a launch."
    assert leadership.score == pytest.approx(0.8)


async def test_fake_synthesizer_is_deterministic() -> None:
    report = await FakeReportSynthesizer().synthesize(_state(), round_score=0.7, band="strong")
    assert report.overall_band == "strong"
    assert {c.name for c in report.per_competency} == {"leadership", "teamwork"}
