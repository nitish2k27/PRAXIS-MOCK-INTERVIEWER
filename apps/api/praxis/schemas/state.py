"""The single LangGraph state object (docs/01 §5). Every node reads and writes this one model.

In Phase 3 it carries one HR round. It is seeded from the screened session (competencies,
persona, summaries), driven one candidate utterance at a time by the orchestrator
(`is_start` / `incoming_transcript` in, `pending_utterance` out), and synthesized into a
report at the end. No loose dicts are passed between nodes — this is the contract.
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


class GraphState(BaseModel):
    # --- identity / config (seeded once) ---
    session_id: str
    user_id: str = ""
    company_profile_id: str | None = None
    archetype: str = "faang-structured"
    round_type: str = "hr"
    persona: dict[str, Any] = Field(default_factory=dict)
    rubric_weights: dict[str, float] = Field(default_factory=dict)
    resume_summary: dict[str, Any] = Field(default_factory=dict)
    jd_summary: dict[str, Any] = Field(default_factory=dict)
    competencies: list[CompetencyState] = Field(default_factory=list)

    # --- per-invocation input ---
    is_start: bool = False
    incoming_transcript: str | None = None

    # --- loop bookkeeping ---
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

    # --- round end ---
    round_complete: bool = False
    round_score: float | None = None
    report: dict[str, Any] | None = None  # serialized ReportData
