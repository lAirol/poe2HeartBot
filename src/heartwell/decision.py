from __future__ import annotations

import random
from dataclasses import dataclass

from .models import CraftContext, OfferedModifier

EXTRA_IDS = frozenset({9, 10, 11, 12})

# Compatible pairs for the resale preset. These are build preferences, not prices.
AFFIX_PAIRS = (
    (9, 56),
    (12, 56),
    (9, 20),
    (21, 24),
    (70, 71),
    (40, 41),
    (49, 67),
    (50, 70),
    (50, 71),
    (24, 37),
    (24, 73),
    (30, 54),
)


def paired_with(mid, previous_ids):
    return next(
        (
            other
            for a, b in AFFIX_PAIRS
            for key, other in ((a, b), (b, a))
            if key == mid and other in previous_ids
        ),
        None,
    )


@dataclass(frozen=True, slots=True)
class ScoredChoice:
    offer: OfferedModifier
    score: float
    explanation: str


class DecisionEngine:
    """Scores the current roll plus sampled future stages.

    Market scores are user-editable priors, not asserted prices. The Monte Carlo
    term only activates when stage-specific pools are known.
    """

    def __init__(self, tag_weights: dict[str, float] | None = None, simulations: int = 500):
        self.tag_weights = tag_weights or {}
        self.simulations = simulations

    def score(self, offer: OfferedModifier, context: CraftContext) -> ScoredChoice:
        mod = offer.modifier
        roll = self._roll_quality(offer)
        base = mod.market_score * (0.65 + 0.35 * roll)
        tag_score = sum(self.tag_weights.get(tag, 0.0) for tag in mod.tags)
        synergy = 0.0
        chosen_tags = [tag for item in context.selected for tag in item.modifier.tags]
        for tag in mod.tags:
            synergy += chosen_tags.count(tag) * 0.75
        confidence_penalty = max(0.0, 1.0 - offer.confidence) * 5.0
        total = base + tag_score + synergy - confidence_penalty
        reason = (
            f"market prior {mod.market_score:.1f}, roll {roll:.0%}, "
            f"tag preference {tag_score:+.1f}, synergy {synergy:+.1f}, "
            f"OCR confidence {offer.confidence:.0%}"
        )
        return ScoredChoice(offer, total, reason)

    def choose(self, offers: list[OfferedModifier], context: CraftContext) -> ScoredChoice:
        if not offers:
            raise ValueError("No modifier offers supplied")
        return max(
            (self.score(item, context) for item in offers),
            key=lambda item: (
                item.offer.modifier.id in EXTRA_IDS,
                (item.offer.value or 0) if item.offer.modifier.id in EXTRA_IDS else 0,
                item.score,
            ),
        )

    @staticmethod
    def _roll_quality(offer: OfferedModifier) -> float:
        lo, hi, value = offer.modifier.min_value, offer.modifier.max_value, offer.value
        if value is None or lo is None or hi is None or hi <= lo:
            return 0.5
        return min(1.0, max(0.0, (value - lo) / (hi - lo)))

    def simulate_future(self, values: list[float], stages_left: int, seed: int = 0) -> float:
        if not values or stages_left <= 0:
            return 0.0
        rng = random.Random(seed)
        totals = [
            sum(max(rng.choices(values, k=3)) for _ in range(stages_left))
            for _ in range(self.simulations)
        ]
        return sum(totals) / len(totals)
