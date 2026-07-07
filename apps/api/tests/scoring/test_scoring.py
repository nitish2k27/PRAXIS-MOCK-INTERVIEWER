"""Rubric + scorer tests (prompted scorer via FakeLLM; FakeScorer; aggregation)."""

from __future__ import annotations

import pytest

from praxis.orchestrator.llm import FakeLLM
from praxis.scoring.rubrics import HR_RUBRIC, resolve_rubric
from praxis.scoring.scorer import FakeScorer, PromptedScorer


def test_hr_rubric_has_four_dimensions() -> None:
    assert HR_RUBRIC.names() == ["communication", "structure", "specificity", "fit"]


def test_normalized_weights_sum_to_one() -> None:
    norm = HR_RUBRIC.normalized()
    assert sum(d.weight for d in norm.dimensions) == pytest.approx(1.0)


def test_aggregate_is_weighted_mean() -> None:
    scores = {"communication": 1.0, "structure": 0.0, "specificity": 1.0, "fit": 0.0}
    # equal weights → mean of the four = 0.5
    assert HR_RUBRIC.aggregate(scores) == pytest.approx(0.5)


def test_resolve_rubric_overrides_and_renormalizes() -> None:
    resolved = resolve_rubric(HR_RUBRIC, {"communication": 0.7, "structure": 0.1})
    weights = {d.name: d.weight for d in resolved.dimensions}
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights["communication"] > weights["fit"]


async def test_prompted_scorer_uses_module_aggregate_not_llm() -> None:
    # LLM returns per-dimension scores; the overall must be the rubric aggregate, not from the LLM.
    llm = FakeLLM(
        [
            {
                "dimensions": {
                    "communication": 0.8,
                    "structure": 0.4,
                    "specificity": 0.6,
                    "fit": 0.2,
                },
                "critique": "Decent but light on results.",
            }
        ]
    )
    scorer = PromptedScorer(llm)
    result = await scorer.score(
        question="Tell me about a conflict.",
        answer="I disagreed with a teammate and we resolved it.",
        rubric=HR_RUBRIC,
        grounding=["STAR method reference"],
    )
    assert result.overall == pytest.approx(HR_RUBRIC.aggregate(result.dimensions))
    assert result.overall == pytest.approx((0.8 + 0.4 + 0.6 + 0.2) / 4)
    assert result.critique == "Decent but light on results."
    # The prompt mentioned 'JSON' (Groq json_object requirement) and the grounding.
    assert "JSON" in llm.calls[0]["prompt"] or "json" in (llm.calls[0]["system"] or "").lower()


async def test_prompted_scorer_clamps_and_fills_missing_dimensions() -> None:
    llm = FakeLLM([{"dimensions": {"communication": 2.0}, "critique": ""}])
    scorer = PromptedScorer(llm)
    result = await scorer.score(question="q", answer="a", rubric=HR_RUBRIC, grounding=[])
    assert result.dimensions["communication"] == 1.0  # clamped
    assert result.dimensions["fit"] == 0.0  # missing → 0


async def test_fake_scorer_is_deterministic() -> None:
    scorer = FakeScorer([{"communication": 0.9}], default=0.3)
    result = await scorer.score(question="q", answer="a", rubric=HR_RUBRIC, grounding=[])
    assert result.dimensions["communication"] == 0.9
    assert result.dimensions["fit"] == 0.3
    assert scorer.calls[0]["answer"] == "a"
