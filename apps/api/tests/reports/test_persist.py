"""Persistence of a completed multi-round session (N rounds + turns + one report) to the DB."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from praxis.db.models import InterviewSession, User
from praxis.db.repositories import ReportRepository, RoundRepository, TurnRepository
from praxis.reports.persist import persist_completed_session
from praxis.schemas.state import CompetencyState, GraphState, RoundResult, TurnRecord


async def _seed_session(db: AsyncSession) -> str:
    user = User(oauth_provider="google", oauth_sub="sub-1", email="u@example.com")
    db.add(user)
    await db.flush()
    interview = InterviewSession(user_id=user.id, status="in_progress")
    db.add(interview)
    await db.flush()
    return interview.id


def _completed_state(session_id: str) -> GraphState:
    design_round = RoundResult(
        round_type="system_design",
        round_label="System Design",
        score=0.7,
        band="lean hire",
        competencies=[CompetencyState(name="requirements", weight=1.0, score=0.7)],
        turns=[
            TurnRecord(seq=0, speaker="interviewer", text="Design a rate limiter.", question="..."),
            TurnRecord(
                seq=1,
                speaker="candidate",
                text="Token bucket per client.",
                intent="answer",
                competency="requirements",
                scores={"requirements": 0.7},
                overall=0.7,
                critique="Add limits sharing.",
                refs=["dp-requirements-1"],
            ),
        ],
    )
    hr_round = RoundResult(
        round_type="hr",
        round_label="HR / Behavioral",
        score=0.72,
        band="lean hire",
        competencies=[CompetencyState(name="leadership", weight=1.0, score=0.72)],
        turns=[
            TurnRecord(
                seq=0, speaker="interviewer", text="Tell me about leadership.", question="..."
            ),
            TurnRecord(
                seq=1,
                speaker="candidate",
                text="I led a launch.",
                intent="answer",
                competency="leadership",
                scores={"communication": 0.8},
                overall=0.72,
                refs=["ref-leadership-1"],
            ),
        ],
    )
    return GraphState(
        session_id=session_id,
        round_type="hr",
        session_complete=True,
        round_complete=True,
        round_weights={"system_design": 0.5, "hr": 0.5},
        round_results=[design_round, hr_round],
        report={
            "overall_band": "lean hire",
            "overall_score": 0.71,
            "summary": "Solid across both rounds.",
            "rounds": [
                {
                    "round_type": "system_design",
                    "round_label": "System Design",
                    "score": 0.7,
                    "band": "lean hire",
                    "per_competency": [
                        {
                            "name": "requirements",
                            "score": 0.7,
                            "evidence": "Token bucket per client.",
                        }
                    ],
                },
                {
                    "round_type": "hr",
                    "round_label": "HR / Behavioral",
                    "score": 0.72,
                    "band": "lean hire",
                    "per_competency": [
                        {"name": "leadership", "score": 0.72, "evidence": "I led a launch."}
                    ],
                },
            ],
            "strengths": ["ownership"],
            "gaps": ["metrics"],
            "remediation": ["quantify impact"],
        },
    )


async def test_persist_completed_session_writes_all_rounds(db: AsyncSession) -> None:
    session_id = await _seed_session(db)

    round_ids = await persist_completed_session(db, _completed_state(session_id))
    assert len(round_ids) == 2

    rounds = await RoundRepository(db).list_for_session(session_id)
    assert {r.type for r in rounds} == {"system_design", "hr"}
    assert all(r.status == "completed" for r in rounds)
    design = next(r for r in rounds if r.type == "system_design")
    assert design.score == 0.7
    assert design.rubric_json["round_label"] == "System Design"

    # Each round's turns are persisted under its own round id.
    design_turns = await TurnRepository(db).list_for_round(design.id)
    assert [t.seq for t in design_turns] == [0, 1]
    assert design_turns[1].scores_json["overall"] == 0.7
    assert design_turns[1].retrieval_refs_json == {"refs": ["dp-requirements-1"]}

    # Exactly one cross-round report row, carrying the per-round breakdown + overall score.
    report = await ReportRepository(db).get_by_session(session_id)
    assert report is not None
    assert report.overall_band == "lean hire"
    assert report.strengths_json == {"items": ["ownership"]}
    assert report.per_competency_json["overall_score"] == 0.71
    assert [r["round_type"] for r in report.per_competency_json["rounds"]] == [
        "system_design",
        "hr",
    ]

    interview = await db.get(InterviewSession, session_id)
    assert interview is not None
    assert interview.status == "completed"
    assert interview.completed_at is not None
