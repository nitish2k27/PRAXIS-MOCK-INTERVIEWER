"""Interview-session listing + detail for the dashboard."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from praxis.auth.deps import get_current_user
from praxis.db.models import InterviewSession, User
from praxis.db.repositories import ReportRepository, RoundRepository, TurnRepository
from praxis.db.session import get_session

router = APIRouter(tags=["sessions"])


def _items(value: Any) -> list[Any]:
    """Unwrap a `{"items": [...]}` JSON column (see reports.persist) to a plain list."""
    if isinstance(value, dict):
        return list(value.get("items", []))
    return []


def session_detail(s: InterviewSession) -> dict[str, Any]:
    """Full detail shape, shared by `POST /screening` and `GET /sessions/{id}`."""
    return {
        "id": s.id,
        "status": s.status,
        "resume_id": s.resume_id,
        "jd_id": s.jd_id,
        "company_profile_id": s.company_profile_id,
        "fit_score": s.fit_score,
        "config_json": s.config_json,
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "completed_at": s.completed_at.isoformat() if s.completed_at else None,
    }


@router.get("/sessions")
async def list_sessions(
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[dict[str, Any]]:
    stmt = (
        select(InterviewSession)
        .where(InterviewSession.user_id == user.id)
        .order_by(InterviewSession.started_at.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [
        {
            "id": r.id,
            "status": r.status,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            "company_profile_id": r.company_profile_id,
            "fit_score": r.fit_score,
        }
        for r in rows
    ]


@router.get("/sessions/{session_id}")
async def get_session_detail(
    session_id: str,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    row = await session.get(InterviewSession, session_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="session not found")
    return session_detail(row)


async def _round_transcript(session: AsyncSession, round_id: str) -> list[dict[str, Any]]:
    return [
        {
            "seq": t.seq,
            "speaker": t.speaker,
            "text": t.transcript,
            "intent": t.intent,
            "scores": t.scores_json,
        }
        for t in await TurnRepository(session).list_for_round(round_id)
    ]


@router.get("/sessions/{session_id}/report")
async def get_session_report(
    session_id: str,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    """The cross-round report: overall band/score + a per-round breakdown (score, rubric
    dimensions with evidence, and that round's transcript). Phase 4 replaces the single-round
    `rounds[0]` transcript with an array of rounds."""
    row = await session.get(InterviewSession, session_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="session not found")

    report = await ReportRepository(session).get_by_session(session_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="report not ready")

    payload = report.per_competency_json if isinstance(report.per_competency_json, dict) else {}
    report_rounds: list[dict[str, Any]] = list(payload.get("rounds") or [])

    # Match the synthesized per-round breakdown (score/band/evidence, ordered) to the persisted
    # Round rows by round type to attach each round's transcript. Round types are unique/session.
    db_by_type = {r.type: r for r in await RoundRepository(session).list_for_session(session_id)}
    rounds_out: list[dict[str, Any]] = []
    for rr in report_rounds:
        rtype = rr.get("round_type")
        db_round = db_by_type.get(rtype) if isinstance(rtype, str) else None
        transcript = await _round_transcript(session, db_round.id) if db_round else []
        rounds_out.append(
            {
                "round_type": rr.get("round_type"),
                "round_label": rr.get("round_label", ""),
                "score": rr.get("score"),
                "band": rr.get("band", "incomplete"),
                "per_competency": rr.get("per_competency", []),
                "transcript": transcript,
            }
        )

    return {
        "session_id": session_id,
        "overall_band": report.overall_band,
        "overall_score": payload.get("overall_score"),
        "summary": payload.get("summary", ""),
        "strengths": _items(report.strengths_json),
        "gaps": _items(report.gaps_json),
        "remediation": _items(report.remediation_json),
        "rounds": rounds_out,
    }
