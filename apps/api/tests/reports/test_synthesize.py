"""Report synthesizer tests (band derivation + cross-round LLM/fake synthesis)."""

from __future__ import annotations

import pytest

from praxis.orchestrator.llm import FakeLLM
from praxis.reports.synthesize import FakeReportSynthesizer, LLMReportSynthesizer
from praxis.schemas.report import band_for_score
from praxis.schemas.state import CompetencyState, GraphState, RoundResult, TurnRecord


def _state() -> GraphState:
    """A finished two-round session: system design then HR, snapshotted in round_results."""
    return GraphState(
        session_id="s1",
        round_weights={"system_design": 0.5, "hr": 0.5},
        round_results=[
            RoundResult(
                round_type="system_design",
                round_label="System Design",
                score=0.7,
                band="lean hire",
                competencies=[
                    CompetencyState(name="requirements", weight=1.0, score=0.8),
                    CompetencyState(name="scalability", weight=1.0, score=0.6),
                ],
                turns=[
                    TurnRecord(seq=0, speaker="interviewer", text="Design a rate limiter."),
                    TurnRecord(
                        seq=1, speaker="candidate", text="I'd use a token bucket.", overall=0.8
                    ),
                ],
            ),
            RoundResult(
                round_type="hr",
                round_label="HR / Behavioral",
                score=0.65,
                band="lean hire",
                competencies=[CompetencyState(name="leadership", weight=0.6, score=0.65)],
                turns=[
                    TurnRecord(seq=0, speaker="interviewer", text="Tell me about leadership."),
                    TurnRecord(seq=1, speaker="candidate", text="I led a launch.", overall=0.65),
                ],
            ),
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


async def test_llm_synthesizer_builds_cross_round_report_from_state() -> None:
    llm = FakeLLM(
        [
            {
                "summary": "Strong design instincts, solid leadership.",
                "strengths": ["clear tradeoff reasoning"],
                "gaps": ["deeper scalability detail"],
                "remediation": ["practice capacity estimates"],
                "evidence": {
                    "requirements": "I'd use a token bucket.",
                    "leadership": "I led a launch.",
                },
                "closing": "Thanks, that wraps up the interview.",
            }
        ]
    )
    report = await LLMReportSynthesizer(llm).synthesize(
        _state(), overall_score=0.675, overall_band="lean hire"
    )

    assert report.overall_band == "lean hire"
    assert report.overall_score == pytest.approx(0.675)
    assert report.closing == "Thanks, that wraps up the interview."
    assert [r.round_type for r in report.rounds] == ["system_design", "hr"]
    design = report.rounds[0]
    assert design.round_label == "System Design"
    requirements = next(c for c in design.per_competency if c.name == "requirements")
    assert requirements.evidence == "I'd use a token bucket."
    assert requirements.score == pytest.approx(0.8)
    hr = report.rounds[1]
    leadership = next(c for c in hr.per_competency if c.name == "leadership")
    assert leadership.evidence == "I led a launch."


async def test_fake_synthesizer_is_deterministic() -> None:
    report = await FakeReportSynthesizer().synthesize(
        _state(), overall_score=0.7, overall_band="strong"
    )
    assert report.overall_band == "strong"
    assert {r.round_type for r in report.rounds} == {"system_design", "hr"}
