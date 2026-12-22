from __future__ import annotations

import random

from .models import STAGE_KIND, Modifier, OfferedModifier


class WellSimulator:
    def __init__(self, catalog: list[Modifier], seed: int = 0):
        self.catalog = catalog
        self.random = random.Random(seed)

    def offers(self, stage: int) -> list[OfferedModifier]:
        if stage not in STAGE_KIND:
            raise ValueError("Этап должен быть от 1 до 4")
        pool = [
            m
            for m in self.catalog
            if m.kind == STAGE_KIND[stage] and (m.stages is None or stage in m.stages)
        ]
        selected = self.random.sample(pool, 3)
        return [OfferedModifier(m, self._roll(m), 1.0, m.template) for m in selected]

    def _roll(self, modifier: Modifier) -> float | None:
        if modifier.min_value is None or modifier.max_value is None:
            return None
        return round(self.random.uniform(modifier.min_value, modifier.max_value), 2)
