"""Persist a completed round's graph state to Postgres (round + turns + report).

Called once when the HR round finishes (the report node ran). Maps the in-memory `GraphState`
onto the `rounds`/`turns`/`reports` tables via repositories — no raw SQL — and marks the
session completed. List-valued report fields are wrapped as `{"items": [...]}` to fit the JSON
columns' typed shape; the SPA reads `.items`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from praxis.db.models import InterviewSession
from praxis.db.repositories import ReportRepository, RoundRepository, TurnRepository
from praxis.schemas.state import GraphState


def _items(values: list[Any] | None) -> dict[str, Any]:
    return {"items": values or []}


async def persist_completed_round(session: AsyncSession, state: GraphState) -> str:
    """Write the round, its turns, and the report. Returns the new round id."""
    report = state.report or {}

    round_ = await RoundRepository(session).create(
        session_id=state.session_id,
        type=state.round_type,
        status="completed",
        score=state.round_score,
        rubric_json={
            "competencies": [c.model_dump() for c in state.competencies],
            "summary": report.get("summary", ""),
        },
    )
    round_.completed_at = datetime.now(UTC)

    turns = TurnRepository(session)
    for turn in state.turns:
        await turns.add(
            round_id=round_.id,
            seq=turn.seq,
            speaker=turn.speaker,
            transcript=turn.text,
            intent=turn.intent,
            retrieval_refs_json={"refs": turn.refs} if turn.refs else None,
            scores_json=(
                {"dimensions": turn.scores, "overall": turn.overall, "critique": turn.critique}
                if turn.scores is not None
                else None
            ),
        )

    await ReportRepository(session).create(
        session_id=state.session_id,
        overall_band=report.get("overall_band"),
        per_competency_json=_items(report.get("per_competency")),
        strengths_json=_items(report.get("strengths")),
        gaps_json=_items(report.get("gaps")),
        remediation_json=_items(report.get("remediation")),
    )

    interview = await session.get(InterviewSession, state.session_id)
    if interview is not None:
        interview.status = "completed"
        interview.completed_at = datetime.now(UTC)

    await session.flush()
    return round_.id
