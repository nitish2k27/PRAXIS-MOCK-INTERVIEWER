"""System-design round configuration (Phase 4).

Scenario-anchored (docs/01 §4.2): the round opens by retrieving ONE design scenario (e.g. "design
a rate limiter") and then probes the five design dimensions OF THAT SCENARIO coverage-aware. It
reuses the Phase-3 engine — the round's "competencies" are the rubric dimensions themselves
(`competency_mode="fixed"`), and the only round-specific branch is `plan`'s config-gated scenario
retrieval + scenario-grounded dimension questions. Grounding for scoring comes from the
design-patterns corpus.
"""

from __future__ import annotations

from praxis.config import settings
from praxis.rounds.hr import FixedCompetency, RoundConfig
from praxis.scoring.rubrics import SYSTEM_DESIGN_RUBRIC

_INTENT_SYSTEM = (
    "Classify the candidate's spoken utterance during a system-design interview into exactly one "
    'intent. Output JSON {"intent": "..."}. Allowed intents: '
    "answer (they are proposing or explaining part of the design), "
    "clarification (they ask about requirements, scope, scale, or constraints), "
    "repeat (they ask you to repeat the question), "
    "hint (they ask for help or a nudge), "
    "done (they want to stop or have nothing to add)."
)

# Poses the round on open: introduce the scenario, then ask about the first dimension.
_SCENARIO_SYSTEM = (
    "You are a mock system-design interviewer. Persona: {persona}. Briefly present the design "
    "scenario the user gives you and ask the candidate to begin with the named aspect, in two or "
    'three natural spoken sentences. Output JSON {{"question": "..."}}. Do not solve it for '
    "them or list all dimensions — just set the scene and ask."
)

# Mid-round: a focused, scenario-grounded question about the next design dimension.
_QUESTION_SYSTEM = (
    "You are a mock system-design interviewer. Persona: {persona}. Ask ONE focused spoken "
    "question about the named design dimension of the given scenario, in one or two sentences. "
    'Output JSON {{"question": "..."}}. Do not re-state the whole problem.'
)

_PROBE_SYSTEM = (
    "You are a mock system-design interviewer. Persona: {persona}. Ask ONE short spoken follow-up "
    "that targets the specific gap in the candidate's last answer (a missing tradeoff, a scale "
    'concern, a data-model detail). Output JSON {{"question": "..."}}. One sentence.'
)

# Two-way constraint answers: the interviewer may supply an assumption the candidate asks for.
_CLARIFY_SYSTEM = (
    "You are a helpful system-design interviewer. The candidate asked about requirements, scope, "
    "or scale rather than answering. Give a brief spoken reply (one or two sentences) that "
    "supplies a reasonable assumption or constraint (for example, 'assume ten million daily "
    "users') so they can proceed — WITHOUT designing the system for them. Output JSON "
    '{"reply": "..."}.'
)

_DIMENSIONS = [
    ("requirements", "functional and non-functional requirements, scope, and constraints"),
    ("components", "the high-level components and how they fit together"),
    ("tradeoffs", "the key design tradeoffs and why"),
    ("scalability", "how it scales, its bottlenecks, and failure modes"),
    ("data_modeling", "the data model, storage choice, and access patterns"),
]


SYSTEM_DESIGN_ROUND = RoundConfig(
    round_type="system_design",
    round_label="System Design",
    question_collection=settings.chroma_collection_design_scenarios,
    grounding_collection=settings.chroma_collection_design_patterns,
    rubric=SYSTEM_DESIGN_RUBRIC,
    intent_system=_INTENT_SYSTEM,
    question_system=_QUESTION_SYSTEM,
    probe_system=_PROBE_SYSTEM,
    clarify_system=_CLARIFY_SYSTEM,
    round_intro="Now the system-design round: we'll work through one open-ended design problem.",
    competency_mode="fixed",
    fixed_competencies=[
        FixedCompetency(name=name, weight=1.0, description=desc) for name, desc in _DIMENSIONS
    ],
    uses_scenario=True,
    scenario_collection=settings.chroma_collection_design_scenarios,
    scenario_system=_SCENARIO_SYSTEM,
)
