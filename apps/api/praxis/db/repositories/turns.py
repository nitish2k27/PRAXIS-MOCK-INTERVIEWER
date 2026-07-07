"""Turn repository — all `turns` DB access goes through here."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from praxis.db.models import Turn


class TurnRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self,
        *,
        round_id: str,
        seq: int,
        speaker: str,
        transcript: str | None = None,
        intent: str | None = None,
        retrieval_refs_json: dict[str, Any] | None = None,
        scores_json: dict[str, Any] | None = None,
        audio_url: str | None = None,
    ) -> Turn:
        turn = Turn(
            round_id=round_id,
            seq=seq,
            speaker=speaker,
            transcript=transcript,
            intent=intent,
            retrieval_refs_json=retrieval_refs_json,
            scores_json=scores_json,
            audio_url=audio_url,
        )
        self.session.add(turn)
        await self.session.flush()
        return turn

    async def list_for_round(self, round_id: str) -> list[Turn]:
        stmt = select(Turn).where(Turn.round_id == round_id).order_by(Turn.seq)
        return list((await self.session.execute(stmt)).scalars().all())
