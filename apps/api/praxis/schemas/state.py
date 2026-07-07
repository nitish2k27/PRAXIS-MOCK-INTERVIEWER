"""The single LangGraph state object (docs/01 §5). Every node reads and writes this one model.

Phase 4 turns it into a multi-round funnel: the same state carries the whole session. The
controller nodes derive a `round_plan`, drive each round through the reused per-round nodes
(the *current* round is `round_type`), snapshot each finished round into `round_results`, and
gate/advance between rounds via conditional edges. It is seeded from the screened session
(screening competencies, persona, round weights), driven one candidate utterance at a time by
the orchestrator (`is_start` / `incoming_transcript` in, `pending_utterance` out), and
synthesized into one cross-round report when `session_complete` flips. No loose dicts are
passed between nodes — this is the contract.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class CompetencyState(BaseModel):
    name: str
    weight: float
    covered: bool = False  # resume coverage from screening (not the interview score)
    score: float | None = None  # mean interview score for this competency (0..1)
    asked_count: int = 0


class TurnRecord(BaseModel):
    seq: int
    speaker: Literal["interviewer", "candidate"]
    text: str
    intent: str | None = None
    competency: str | None = None
    question: str | None = None  # for candidate turns: the question being answered
    scores: dict[str, float] | None = None
    overall: float | None = None
    critique: str | None = None
    refs: list[str] = Field(default_factory=list)


class RoundResult(BaseModel):
    """A snapshot of one finished round (Phase 4). Frozen when the round ends so the per-round
    scratchpad can be reset for the next round while cross-round synthesis reads these."""

    round_type: str
    round_label: str = ""
    score: float | None = None
    band: str = "incomplete"
    competencies: list[CompetencyState] = Field(default_factory=list)
    turns: list[TurnRecord] = Field(default_factory=list)


class RoundTransition(BaseModel):
    """Announced to the WS layer when the controller advances to a new round (Phase 4)."""

    round_type: str
    round_label: str
    round_index: int  # 0-based index into round_plan
    total_rounds: int
    intro: str = ""


class GraphState(BaseModel):
    # --- identity / config (seeded once) ---
    session_id: str
    user_id: str = ""
    company_profile_id: str | None = None
    archetype: str = "faang-structured"
    round_type: str = "hr"  # the CURRENT round; set by controller_setup / advance_round
    persona: dict[str, Any] = Field(default_factory=dict)
    rubric_weights: dict[str, float] = Field(default_factory=dict)
    resume_summary: dict[str, Any] = Field(default_factory=dict)
    jd_summary: dict[str, Any] = Field(default_factory=dict)
    competencies: list[CompetencyState] = Field(default_factory=list)  # the current round's

    # --- multi-round controller (Phase 4) ---
    round_weights: dict[str, float] = Field(default_factory=dict)  # profile round_mix (agg wts)
    round_plan: list[str] = Field(default_factory=list)  # round types, in order
    current_round_index: int = 0
    round_opening: bool = False  # the next `plan` call opens a round
    screening_competencies: list[CompetencyState] = Field(default_factory=list)  # HR source
    scenario: str | None = None  # system-design: the posed scenario text
    scenario_ref: str | None = None  # its corpus id
    round_results: list[RoundResult] = Field(default_factory=list)  # finished-round snapshots
    pending_round_transition: RoundTransition | None = None  # set on advance, read by WS

    # --- per-invocation input ---
    is_start: bool = False
    incoming_transcript: str | None = None

    # --- loop bookkeeping (per round; reset by round_summary) ---
    turns: list[TurnRecord] = Field(default_factory=list)
    asked_question_ids: list[str] = Field(default_factory=list)
    current_competency: str | None = None
    current_question: str | None = None
    probe_depth: int = 0
    questions_asked: int = 0

    # --- per-turn output (read by the WS layer) ---
    last_intent: str | None = None
    pending_utterance: str = ""
    pending_kind: str | None = None  # question | probe | clarify | closing
    should_score: bool = False
    last_score: dict[str, Any] | None = None  # serialized TurnScore for state_update

    # --- round / session end ---
    round_complete: bool = False  # back-compat: flips true each time a round finishes
    round_score: float | None = None  # back-compat: the just-finished round's score
    session_complete: bool = False  # the new terminal signal (final_report ran)
    report: dict[str, Any] | None = None  # serialized cross-round ReportData
