"""HR / behavioral round configuration.

Data-driven so the per-round LangGraph engine (`orchestrator/`) is round-agnostic: a round is
just its collections, rubric, metadata filter, and the system prompts for each node. Phase 4's
system-design round will add another `RoundConfig` and reuse the same engine.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from praxis.config import settings
from praxis.scoring.rubrics import HR_RUBRIC, Rubric


class RoundConfig(BaseModel):
    round_type: str
    question_collection: str
    grounding_collection: str
    rubric: Rubric
    intent_system: str
    question_system: str
    probe_system: str
    clarify_system: str

    def question_where(self, archetype: str) -> dict[str, Any]:
        """Scope question retrieval to this archetype (or archetype-agnostic items)."""
        return {"archetype": {"$in": [archetype, "any"]}}


_INTENT_SYSTEM = (
    "Classify the candidate's spoken utterance in an interview into exactly one intent. "
    'Output JSON {"intent": "..."}. Allowed intents: '
    "answer (they are answering the question), "
    "clarification (they ask what you mean or for constraints/context), "
    "repeat (they ask you to repeat the question), "
    "hint (they ask for help or a hint), "
    "done (they want to stop or have nothing to add)."
)

_QUESTION_SYSTEM = (
    "You are a mock interviewer. Persona: {persona}. Ask the given behavioral question in one or "
    "two natural, spoken sentences, matching the persona's tone. Output JSON "
    '{{"question": "..."}}. Do not add preamble or commentary beyond the question itself.'
)

_PROBE_SYSTEM = (
    "You are a mock interviewer. Persona: {persona}. Ask ONE short spoken follow-up that targets "
    'the specific gap in the candidate\'s previous answer. Output JSON {{"question": "..."}}. '
    "Keep it to one sentence; do not re-ask the whole question."
)

_CLARIFY_SYSTEM = (
    "You are a supportive mock interviewer. The candidate did not answer — they asked for "
    "clarification or a hint. Give a brief, encouraging spoken reply (one or two sentences) that "
    'helps them engage WITHOUT answering the question for them. Output JSON {"reply": "..."}.'
)


HR_ROUND = RoundConfig(
    round_type="hr",
    question_collection=settings.chroma_collection_hr_questions,
    grounding_collection=settings.chroma_collection_concept_refs,
    rubric=HR_RUBRIC,
    intent_system=_INTENT_SYSTEM,
    question_system=_QUESTION_SYSTEM,
    probe_system=_PROBE_SYSTEM,
    clarify_system=_CLARIFY_SYSTEM,
)
