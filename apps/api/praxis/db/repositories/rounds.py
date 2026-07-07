"""Round repository — all `rounds` DB access goes through here."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from praxis.db.models import Round


class RoundRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        session_id: str,
        type: str,
        status: str = "completed",
        stage: str | None = None,
        score: float | None = None,
        rubric_json: dict[str, Any] | None = None,
    ) -> Round:
        round_ = Round(
            session_id=session_id,
            type=type,
            status=status,
            stage=stage,
            score=score,
            rubric_json=rubric_json,
        )
        self.session.add(round_)
        await self.session.flush()
        return round_

    async def list_for_session(self, session_id: str) -> list[Round]:
        stmt = select(Round).where(Round.session_id == session_id)
        return list((await self.session.execute(stmt)).scalars().all())
