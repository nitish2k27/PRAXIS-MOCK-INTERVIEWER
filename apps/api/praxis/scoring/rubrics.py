"""Per-round scoring rubrics. Data-driven so every round reuses the same scorer/aggregator.

A `Rubric` is a set of weighted dimensions. The HR rubric (docs/03) scores communication,
STAR structure, specificity, and role fit. Company profiles may re-weight dimensions by name
(`rubric_weights_json`); unknown keys are ignored and weights are renormalized. Aggregation
(the round/turn weighted mean) lives here — never in the LLM — so numbers stay defensible.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, Field


class RubricDimension(BaseModel):
    name: str
    description: str
    weight: float


class Rubric(BaseModel):
    round_type: str
    dimensions: list[RubricDimension] = Field(default_factory=list)

    def names(self) -> list[str]:
        return [d.name for d in self.dimensions]

    def normalized(self) -> Rubric:
        total = sum(d.weight for d in self.dimensions)
        if total <= 0:
            return self
        return Rubric(
            round_type=self.round_type,
            dimensions=[d.model_copy(update={"weight": d.weight / total}) for d in self.dimensions],
        )

    def aggregate(self, scores: Mapping[str, float]) -> float:
        """Weighted mean of per-dimension scores, over the rubric's (normalized) weights."""
        norm = self.normalized()
        return sum(d.weight * float(scores.get(d.name, 0.0)) for d in norm.dimensions)


# HR / behavioral rubric (docs/03 Phase 3).
HR_RUBRIC = Rubric(
    round_type="hr",
    dimensions=[
        RubricDimension(
            name="communication",
            description="Clarity, concision, and natural delivery of the answer.",
            weight=0.25,
        ),
        RubricDimension(
            name="structure",
            description="STAR completeness: Situation, Task, Action, and Result are all present.",
            weight=0.25,
        ),
        RubricDimension(
            name="specificity",
            description="Concrete details, real examples, and quantified impact (not vague or hypothetical).",
            weight=0.25,
        ),
        RubricDimension(
            name="fit",
            description="Alignment of the answer with the role and the company's values.",
            weight=0.25,
        ),
    ],
)


# System-design rubric (docs/01 §4.2, Phase 4). The five design dimensions double as the
# round's "competencies" (each seeded weight 1.0 in the round config); the scorer grades an
# answer against these, grounded in the design-patterns corpus.
SYSTEM_DESIGN_RUBRIC = Rubric(
    round_type="system_design",
    dimensions=[
        RubricDimension(
            name="requirements",
            description="Clarifies functional and non-functional requirements, scope, and constraints before designing.",
            weight=0.2,
        ),
        RubricDimension(
            name="components",
            description="Proposes a sound high-level architecture with the right components and clear responsibilities.",
            weight=0.2,
        ),
        RubricDimension(
            name="tradeoffs",
            description="Reasons explicitly about tradeoffs and justifies choices against alternatives.",
            weight=0.2,
        ),
        RubricDimension(
            name="scalability",
            description="Addresses scale, bottlenecks, availability, and failure modes with concrete techniques.",
            weight=0.2,
        ),
        RubricDimension(
            name="data_modeling",
            description="Designs an appropriate data model, storage choice, and access patterns for the workload.",
            weight=0.2,
        ),
    ],
)


def resolve_rubric(base: Rubric, weights: Mapping[str, float] | None) -> Rubric:
    """Override dimension weights by name from a company profile, then normalize."""
    if not weights:
        return base.normalized()
    dims = [
        d.model_copy(update={"weight": float(weights[d.name])}) if d.name in weights else d
        for d in base.dimensions
    ]
    return Rubric(round_type=base.round_type, dimensions=dims).normalized()
