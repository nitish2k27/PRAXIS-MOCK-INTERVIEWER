"""Rubric scorer adapter. Rubric numbers come from here — never from the interviewer node.

`PromptedScorer` is the MVP implementation (build plan Phase 3): it asks the LLM for
per-dimension scores plus a grounded critique, but the *aggregate* is computed deterministically
from the rubric weights in this module, so the score is defensible and the swap to a LoRA scorer
(Phase 6, `lora_client.py`) is a drop-in behind this same interface. `FakeScorer` is a
deterministic fake for tests.

The interviewer LLM (orchestrator nodes) only generates utterances and the probe decision;
it never produces scores.
"""

from __future__ import annotations

from collections import deque
from typing import Protocol

from pydantic import BaseModel, Field

from praxis.orchestrator.llm import LLMAdapter
from praxis.scoring.rubrics import Rubric


class TurnScore(BaseModel):
    """One scored answer: per-dimension scores (0..1), the rubric-weighted overall, critique."""

    dimensions: dict[str, float] = Field(default_factory=dict)
    overall: float = 0.0
    critique: str = ""


class ScorerAdapter(Protocol):
    async def score(
        self,
        *,
        question: str,
        answer: str,
        rubric: Rubric,
        grounding: list[str],
    ) -> TurnScore:
        """Score `answer` to `question` against `rubric`, grounded in `grounding` references."""
        ...


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


_SCORER_SYSTEM = (
    "You are a strict, fair interview answer evaluator. You output JSON only. Score each rubric "
    "dimension from 0 to 1 based ONLY on the answer and the provided reference material; do not "
    "reward claims the answer does not support. Keep the critique to two sentences."
)


class _ScorerOutput(BaseModel):
    dimensions: dict[str, float] = Field(default_factory=dict)
    critique: str = ""


class PromptedScorer:
    """LLM-backed rubric scorer (MVP). The aggregate is computed here, not by the LLM."""

    def __init__(self, llm: LLMAdapter) -> None:
        self._llm = llm

    async def score(
        self,
        *,
        question: str,
        answer: str,
        rubric: Rubric,
        grounding: list[str],
    ) -> TurnScore:
        dims = "\n".join(f"- {d.name}: {d.description}" for d in rubric.dimensions)
        refs = "\n".join(f"- {g}" for g in grounding) if grounding else "(none)"
        prompt = (
            "Score the candidate's answer against the rubric. Return JSON with a `dimensions` "
            "object mapping each dimension name to a number from 0 to 1, and a `critique` string.\n\n"
            f"QUESTION:\n{question}\n\nANSWER:\n{answer}\n\n"
            f"RUBRIC DIMENSIONS:\n{dims}\n\nREFERENCE MATERIAL:\n{refs}"
        )
        out = await self._llm.complete_json(
            prompt=prompt, schema=_ScorerOutput, system=_SCORER_SYSTEM
        )
        scores = {name: _clamp01(out.dimensions.get(name, 0.0)) for name in rubric.names()}
        return TurnScore(dimensions=scores, overall=rubric.aggregate(scores), critique=out.critique)


class FakeScorer:
    """Deterministic scorer for tests. Returns queued dimension maps, then a constant default."""

    def __init__(
        self,
        responses: list[dict[str, float]] | None = None,
        *,
        default: float = 0.5,
        critique: str = "fake critique",
    ) -> None:
        self._responses: deque[dict[str, float]] = deque(responses or [])
        self._default = default
        self._critique = critique
        self.calls: list[dict[str, object]] = []

    async def score(
        self,
        *,
        question: str,
        answer: str,
        rubric: Rubric,
        grounding: list[str],
    ) -> TurnScore:
        self.calls.append({"question": question, "answer": answer, "grounding": grounding})
        raw = self._responses.popleft() if self._responses else {}
        scores = {name: _clamp01(raw.get(name, self._default)) for name in rubric.names()}
        return TurnScore(
            dimensions=scores, overall=rubric.aggregate(scores), critique=self._critique
        )


_scorer: ScorerAdapter | None = None


def get_scorer() -> ScorerAdapter:
    """FastAPI dependency. Tests override via `app.dependency_overrides`.

    Phase 3 uses the prompted scorer; Phase 6 will select the LoRA backend via
    `settings.scorer_backend`.
    """
    global _scorer
    if _scorer is None:
        from praxis.orchestrator.llm import get_llm

        _scorer = PromptedScorer(get_llm())
    return _scorer
