"""Report repository — all `reports` DB access goes through here."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from praxis.db.models import Report


class ReportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        session_id: str,
        overall_band: str | None = None,
        per_competency_json: dict[str, Any] | None = None,
        strengths_json: dict[str, Any] | None = None,
        gaps_json: dict[str, Any] | None = None,
        remediation_json: dict[str, Any] | None = None,
    ) -> Report:
        report = Report(
            session_id=session_id,
            overall_band=overall_band,
            per_competency_json=per_competency_json,
            strengths_json=strengths_json,
            gaps_json=gaps_json,
            remediation_json=remediation_json,
        )
        self.session.add(report)
        await self.session.flush()
        return report

    async def get_by_session(self, session_id: str) -> Report | None:
        stmt = select(Report).where(Report.session_id == session_id)
        return (await self.session.execute(stmt)).scalars().first()
