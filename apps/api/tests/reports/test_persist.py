"""Persistence of a completed round (round + turns + report) to the DB."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from praxis.db.models import InterviewSession, User
from praxis.db.repositories import ReportRepository, RoundRepository, TurnRepository
from praxis.reports.persist import persist_completed_round
from praxis.schemas.state import CompetencyState, GraphState, TurnRecord


async def _seed_session(db: AsyncSession) -> str:
    user = User(oauth_provider="google", oauth_sub="sub-1", email="u@example.com")
    db.add(user)
    await db.flush()
    interview = InterviewSession(user_id=user.id, status="in_progress")
    db.add(interview)
    await db.flush()
    return interview.id


def _completed_state(session_id: str) -> GraphState:
    return GraphState(
        session_id=session_id,
        round_type="hr",
        round_complete=True,
        round_score=0.72,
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
                critique="Good, add metrics.",
                refs=["ref-leadership-1"],
            ),
            TurnRecord(seq=2, speaker="interviewer", text="Thanks, that's the end."),
        ],
        report={
            "overall_band": "lean hire",
            "summary": "Solid.",
            "per_competency": [
                {"name": "leadership", "score": 0.72, "evidence": "I led a launch."}
            ],
            "strengths": ["ownership"],
            "gaps": ["metrics"],
            "remediation": ["quantify impact"],
        },
    )


async def test_persist_completed_round_writes_all(db: AsyncSession) -> None:
    session_id = await _seed_session(db)

    round_id = await persist_completed_round(db, _completed_state(session_id))

    rounds = await RoundRepository(db).list_for_session(session_id)
    assert len(rounds) == 1
    assert rounds[0].type == "hr"
    assert rounds[0].status == "completed"
    assert rounds[0].score == 0.72

    turns = await TurnRepository(db).list_for_round(round_id)
    assert [t.seq for t in turns] == [0, 1, 2]
    candidate = turns[1]
    assert candidate.scores_json["overall"] == 0.72
    assert candidate.retrieval_refs_json == {"refs": ["ref-leadership-1"]}

    report = await ReportRepository(db).get_by_session(session_id)
    assert report is not None
    assert report.overall_band == "lean hire"
    assert report.strengths_json == {"items": ["ownership"]}

    interview = await db.get(InterviewSession, session_id)
    assert interview is not None
    assert interview.status == "completed"
    assert interview.completed_at is not None
