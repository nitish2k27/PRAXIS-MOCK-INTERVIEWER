"""Dashboard sessions list + report retrieval."""

from __future__ import annotations

from sqlalchemy import select

from praxis.db.models import InterviewSession, User
from praxis.reports.persist import persist_completed_session
from praxis.schemas.state import CompetencyState, GraphState, RoundResult, TurnRecord


async def test_sessions_requires_auth(client) -> None:
    r = await client.get("/sessions")
    assert r.status_code == 401


async def test_sessions_empty_for_new_user(client) -> None:
    await client.get("/auth/google/callback", follow_redirects=False)
    r = await client.get("/sessions")
    assert r.status_code == 200
    assert r.json() == []


async def test_report_endpoint_returns_cross_round_report(client, db) -> None:
    await client.get("/auth/google/callback", follow_redirects=False)
    user = (await db.execute(select(User))).scalars().first()

    interview = InterviewSession(user_id=user.id, status="in_progress")
    db.add(interview)
    await db.flush()

    def _round(rtype: str, label: str, comp: str, score: float) -> RoundResult:
        return RoundResult(
            round_type=rtype,
            round_label=label,
            score=score,
            band="lean hire",
            competencies=[CompetencyState(name=comp, weight=1.0, score=score)],
            turns=[
                TurnRecord(seq=0, speaker="interviewer", text=f"{label} question."),
                TurnRecord(
                    seq=1,
                    speaker="candidate",
                    text=f"{label} answer.",
                    intent="answer",
                    competency=comp,
                    scores={comp: score},
                    overall=score,
                ),
            ],
        )

    state = GraphState(
        session_id=interview.id,
        session_complete=True,
        round_complete=True,
        round_weights={"system_design": 0.5, "hr": 0.5},
        round_results=[
            _round("system_design", "System Design", "requirements", 0.72),
            _round("hr", "HR / Behavioral", "leadership", 0.68),
        ],
        report={
            "overall_band": "lean hire",
            "overall_score": 0.70,
            "summary": "Solid overall.",
            "rounds": [
                {
                    "round_type": "system_design",
                    "round_label": "System Design",
                    "score": 0.72,
                    "band": "lean hire",
                    "per_competency": [
                        {"name": "requirements", "score": 0.72, "evidence": "System Design answer."}
                    ],
                },
                {
                    "round_type": "hr",
                    "round_label": "HR / Behavioral",
                    "score": 0.68,
                    "band": "lean hire",
                    "per_competency": [
                        {"name": "leadership", "score": 0.68, "evidence": "HR / Behavioral answer."}
                    ],
                },
            ],
            "strengths": ["ownership"],
            "gaps": ["metrics"],
            "remediation": ["quantify impact"],
        },
    )
    await persist_completed_session(db, state)
    await db.commit()

    r = await client.get(f"/sessions/{interview.id}/report")
    assert r.status_code == 200
    body = r.json()
    assert body["overall_band"] == "lean hire"
    assert body["overall_score"] == 0.70
    assert body["strengths"] == ["ownership"]
    assert [rd["round_type"] for rd in body["rounds"]] == ["system_design", "hr"]
    design = next(rd for rd in body["rounds"] if rd["round_type"] == "system_design")
    assert design["round_label"] == "System Design"
    assert design["per_competency"][0]["evidence"] == "System Design answer."
    assert len(design["transcript"]) == 2


async def test_report_404_when_absent(client, db) -> None:
    await client.get("/auth/google/callback", follow_redirects=False)
    user = (await db.execute(select(User))).scalars().first()
    interview = InterviewSession(user_id=user.id, status="screened")
    db.add(interview)
    await db.commit()

    r = await client.get(f"/sessions/{interview.id}/report")
    assert r.status_code == 404
