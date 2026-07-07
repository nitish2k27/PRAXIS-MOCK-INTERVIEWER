"""Dashboard sessions list + report retrieval."""

from __future__ import annotations

from sqlalchemy import select

from praxis.db.models import InterviewSession, User
from praxis.reports.persist import persist_completed_round
from praxis.schemas.state import CompetencyState, GraphState, TurnRecord


async def test_sessions_requires_auth(client) -> None:
    r = await client.get("/sessions")
    assert r.status_code == 401


async def test_sessions_empty_for_new_user(client) -> None:
    await client.get("/auth/google/callback", follow_redirects=False)
    r = await client.get("/sessions")
    assert r.status_code == 200
    assert r.json() == []


async def test_report_endpoint_returns_synthesized_report(client, db) -> None:
    await client.get("/auth/google/callback", follow_redirects=False)
    user = (await db.execute(select(User))).scalars().first()

    interview = InterviewSession(user_id=user.id, status="in_progress")
    db.add(interview)
    await db.flush()

    state = GraphState(
        session_id=interview.id,
        round_type="hr",
        round_complete=True,
        round_score=0.68,
        competencies=[CompetencyState(name="leadership", weight=1.0, score=0.68)],
        turns=[
            TurnRecord(seq=0, speaker="interviewer", text="Tell me about leadership."),
            TurnRecord(
                seq=1,
                speaker="candidate",
                text="I led a launch.",
                intent="answer",
                competency="leadership",
                scores={"communication": 0.7},
                overall=0.68,
            ),
        ],
        report={
            "overall_band": "lean hire",
            "per_competency": [
                {"name": "leadership", "score": 0.68, "evidence": "I led a launch."}
            ],
            "strengths": ["ownership"],
            "gaps": ["metrics"],
            "remediation": ["quantify impact"],
        },
    )
    await persist_completed_round(db, state)
    await db.commit()

    r = await client.get(f"/sessions/{interview.id}/report")
    assert r.status_code == 200
    body = r.json()
    assert body["overall_band"] == "lean hire"
    assert body["round_score"] == 0.68
    assert body["strengths"] == ["ownership"]
    assert len(body["transcript"]) == 2


async def test_report_404_when_absent(client, db) -> None:
    await client.get("/auth/google/callback", follow_redirects=False)
    user = (await db.execute(select(User))).scalars().first()
    interview = InterviewSession(user_id=user.id, status="screened")
    db.add(interview)
    await db.commit()

    r = await client.get(f"/sessions/{interview.id}/report")
    assert r.status_code == 404
