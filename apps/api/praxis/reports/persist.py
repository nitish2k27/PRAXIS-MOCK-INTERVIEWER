"""Persist a completed multi-round session to Postgres (N rounds + turns + one report).

Called once when the session finishes (`final_report` ran, `session_complete` is set). Maps the
in-memory `GraphState.round_results` onto the `rounds`/`turns`/`reports` tables via repositories —
no raw SQL — and marks the session completed. There is **no schema change** (Phase 4): each
finished round becomes a `Round` (+ its `Turn`s) and the whole session gets **one** cross-round
`Report`. The report's per-round breakdown (`rounds` + `overall_score`) rides in the existing
`per_competency_json` column as a `{"rounds", "overall_score", "summary"}` payload; list-valued
narrative fields are wrapped as `{"items": [...]}`. The sessions route reads these back.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from praxis.db.models import InterviewSession
from praxis.db.repositories import ReportRepository, RoundRepository, TurnRepository
from praxis.schemas.state import GraphState, RoundResult


def _items(values: list[Any] | None) -> dict[str, Any]:
    return {"items": values or []}


async def _persist_round(session: AsyncSession, state: GraphState, result: RoundResult) -> str:
    round_ = await RoundRepository(session).create(
        session_id=state.session_id,
        type=result.round_type,
        status="completed",
        score=result.score,
        rubric_json={
            "round_label": result.round_label,
            "band": result.band,
            "competencies": [c.model_dump() for c in result.competencies],
        },
    )
    round_.completed_at = datetime.now(UTC)

    turns = TurnRepository(session)
    for turn in result.turns:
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
    return round_.id


async def persist_completed_session(session: AsyncSession, state: GraphState) -> list[str]:
    """Write every finished round (+ turns) and one cross-round report. Returns the round ids."""
    report = state.report or {}

    round_ids = [await _persist_round(session, state, r) for r in state.round_results]

    await ReportRepository(session).create(
        session_id=state.session_id,
        overall_band=report.get("overall_band"),
        # Per-round breakdown + overall score/summary live here (no schema change).
        per_competency_json={
            "rounds": report.get("rounds") or [],
            "overall_score": report.get("overall_score"),
            "summary": report.get("summary", ""),
        },
        strengths_json=_items(report.get("strengths")),
        gaps_json=_items(report.get("gaps")),
        remediation_json=_items(report.get("remediation")),
    )

    interview = await session.get(InterviewSession, state.session_id)
    if interview is not None:
        interview.status = "completed"
        interview.completed_at = datetime.now(UTC)

    await session.flush()
    return round_ids
