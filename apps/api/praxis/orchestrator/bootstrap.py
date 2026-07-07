"""Build the initial `GraphState` for a session from a screened interview session.

Reads the persisted screening artifacts (competency map on `config_json`, the resolved company
profile) and seeds the one state object the multi-round controller drives. It seeds
`screening_competencies` (the HR source) and `round_weights` (the profile's round mix, reused as
cross-round aggregation weights) but does NOT fix `round_type` or the working `competencies` —
`controller_setup` derives the round plan and seeds the first round. Keeps the WS layer thin: the
handler loads rows, calls this, and hands the state to the engine.
"""

from __future__ import annotations

from typing import Any

from praxis.db.models import CompanyProfile, InterviewSession
from praxis.schemas.state import CompetencyState, GraphState


def _competencies(config: dict[str, Any] | None) -> list[CompetencyState]:
    comp_map = (config or {}).get("competency_map") or {}
    out: list[CompetencyState] = []
    for c in comp_map.get("competencies", []):
        name = c.get("name")
        if not name:
            continue
        out.append(
            CompetencyState(
                name=name,
                weight=float(c.get("weight", 0.0)),
                covered=bool(c.get("covered", False)),
            )
        )
    return out


def _round_weights(profile: CompanyProfile | None) -> dict[str, float]:
    if profile is None:
        return {}
    return {str(k): float(v) for k, v in (profile.round_mix_json or {}).items()}


def initial_state_from_session(
    interview: InterviewSession,
    profile: CompanyProfile | None,
) -> GraphState:
    config = interview.config_json or {}
    return GraphState(
        session_id=interview.id,
        user_id=interview.user_id,
        company_profile_id=interview.company_profile_id,
        archetype=interview.company_profile_id or "faang-structured",
        persona=dict(profile.persona_json) if profile else {},
        rubric_weights=dict(profile.rubric_weights_json) if profile else {},
        round_weights=_round_weights(profile),
        resume_summary=config.get("resume_summary", {}),
        jd_summary=config.get("jd_summary", {}),
        screening_competencies=_competencies(config),
    )
