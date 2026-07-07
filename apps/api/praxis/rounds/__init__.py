"""Round registry: the data-driven configs the one interview engine drives (Phase 4).

`ROUND_CONFIGS` maps a round type to its `RoundConfig`. The controller resolves the current
round's config from state (`state.round_type`) on every node call, so the engine stays a single
round-agnostic graph. `coding` joins in Phase 5.
"""

from __future__ import annotations

from praxis.rounds.hr import HR_ROUND, FixedCompetency, RoundConfig
from praxis.rounds.system_design import SYSTEM_DESIGN_ROUND

ROUND_CONFIGS: dict[str, RoundConfig] = {
    "hr": HR_ROUND,
    "system_design": SYSTEM_DESIGN_ROUND,
}

__all__ = [
    "ROUND_CONFIGS",
    "RoundConfig",
    "FixedCompetency",
    "HR_ROUND",
    "SYSTEM_DESIGN_ROUND",
]
