from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from .controller import SafetyError
from .decision import EXTRA_IDS, DecisionEngine, paired_with
from .models import AFFIX_GROUPS, STAGE_KIND, CraftContext, OfferedModifier

# A: shared, H: Heart, O: omen, .: reserved for the player.
SOURCE = "A" * 12 + "H" * 132
DESTINATION = "H" * 144
INVENTORY = "A" * 60
QUESTIONS = ("start", "shortage", "reveal", "choice", "reroll", "confirm")
PROMPT_MODES = ("manual", "auto", "custom")
LIVE_RESOLUTION = "2560x1440"
RESOLUTIONS = {
    LIVE_RESOLUTION: "2560×1440 · QHD",
    "1920x1080": "1920×1080 · Full HD",
    "1920x1200": "1920×1200 · 16:10",
    "2560x1600": "2560×1600 · 16:10",
}


def allowed(grid, layout, role):
    return [p for p, code in zip(grid, layout, strict=True) if code in ("A", role)]


@dataclass(frozen=True)
class Settings:
    source: str
    destination: str
    reroll_first: bool = False
    batch_size: int = 50
    priority: tuple[int, ...] = ()
    to_well: tuple = ()
    to_stash: tuple = ()
    quick_well: bool = False
    source_map: str = SOURCE
    destination_map: str = DESTINATION
    pack_map: str = INVENTORY
    reroll_second: bool = False
    reroll_third: bool = False
    reroll_last: bool = True
    stop_on_shortage: bool = False
    prompt_mode: str = "manual"
    questions: tuple[str, ...] = QUESTIONS
    speed: float = 1.0
    last_requires_first_extra: bool = True
    prefer_pairs: bool = False
    higher_extra_first: bool = False
    resolution: str = LIVE_RESOLUTION

    def __post_init__(self):
        if not isinstance(self.resolution, str) or self.resolution not in RESOLUTIONS:
            raise ValueError("Неизвестное разрешение игры")
        if self.prompt_mode not in PROMPT_MODES:
            raise ValueError("Неизвестный режим подтверждений")
        if not isinstance(self.questions, (list, tuple)) or any(
            q not in QUESTIONS for q in self.questions
        ):
            raise ValueError("Проверьте список вопросов")
        object.__setattr__(self, "questions", tuple(self.questions))
        if type(self.speed) not in (int, float) or not 0.5 <= self.speed <= 3:
            raise ValueError("Скорость должна быть от 0,5 до 3")
        if not all(isinstance(s, str) for s in (self.source, self.destination)):
            raise ValueError("Названия вкладок должны быть текстом")
        for layout, size, roles in (
            (self.source_map, 144, "AHO."),
            (self.destination_map, 144, "H."),
            (self.pack_map, 60, "AHO."),
        ):
            if not isinstance(layout, str) or len(layout) != size or set(layout) - set(roles):
                raise ValueError("Некорректная сетка ячеек")
            if not set(layout).intersection("AH"):
                raise ValueError("В каждой сетке нужно место для Сердца")
        if any(
            type(b) is not bool
            for b in (
                *self.stages,
                self.reroll_second,
                self.reroll_third,
                self.stop_on_shortage,
                self.last_requires_first_extra,
                self.prefer_pairs,
                self.higher_extra_first,
            )
        ):
            raise ValueError("Проверьте настройки сброса")
        names = {name.strip().casefold() for name in (self.source, self.destination)}
        if "" in names or len(names) != 2:
            raise ValueError("Укажите две разные вкладки")
        if type(self.batch_size) is not int or not 1 <= self.batch_size <= 50:
            raise ValueError("Размер партии должен быть от 1 до 50")
        if type(self.reroll_first) is not bool:
            raise ValueError("reroll_first должен быть true или false")
        if type(self.quick_well) is not bool:
            raise ValueError("quick_well должен быть true или false")
        if not isinstance(self.priority, (tuple, list)) or any(
            type(n) is not int or not 1 <= n <= 73 for n in self.priority
        ):
            raise ValueError("В priority нужны номера модов от 1 до 73")
        if len(set(self.priority)) != len(self.priority):
            raise ValueError("Приоритеты не должны повторяться")
        for x, y in (*self.to_well, *self.to_stash):
            if (
                type(x) is not int
                or type(y) is not int
                or not (-165 <= x <= 165 and -165 <= y <= 165)
            ):
                raise ValueError("Проверьте точки мини-карты")

    @classmethod
    def load(cls, path: Path) -> Settings:
        return cls(**json.loads(path.read_text(encoding="utf-8-sig")))

    @property
    def prompts(self):
        if self.prompt_mode == "custom":
            return frozenset(self.questions)
        return frozenset(QUESTIONS if self.prompt_mode == "manual" else ())

    @property
    def stages(self):
        return (self.reroll_first, False, False, self.reroll_last)

    @property
    def layout(self):
        return [self.source_map, self.pack_map, self.destination_map, *self.stages[1:]]

    def needs_omen(self, stage: int, first_extra: bool) -> bool:
        if stage == 4 and self.last_requires_first_extra and not first_extra:
            return False
        return 1 <= stage <= 4 and self.stages[stage - 1]

    def plan(self, hearts: int, omens: int, free: int) -> tuple[int, int]:
        cost = sum(self.stages)
        count = min(self.batch_size, hearts, omens // cost if cost else hearts, free)
        if count <= 0:
            raise SafetyError("Нет Сердец, запаса предзнаменований или места на выходе")
        return count, math.ceil(count * cost / 10)


def validate_offers(offers: list[OfferedModifier], stage: int | None = None) -> None:
    if len(offers) != 3:
        raise SafetyError("Неполный набор вариантов")
    if stage is not None and any(o.modifier.kind != STAGE_KIND[stage] for o in offers):
        raise SafetyError(
            f"Этап {stage}: ожидаются только {AFFIX_GROUPS[STAGE_KIND[stage]].lower()}"
        )
    if len({offer.modifier.id for offer in offers}) != 3:
        raise SafetyError("Повторяющиеся варианты, проверьте распознавание")
    for offer in offers:
        mod = offer.modifier
        if not 0.92 <= offer.confidence <= 1 or offer.value is None:
            raise SafetyError("Не удалось уверенно прочитать все три варианта")
        if mod.min_value is not None and mod.max_value is not None:
            low, high = sorted((mod.min_value, mod.max_value))
            if not low <= offer.value <= high:
                raise SafetyError("Число вне диапазона мода")
        elif offer.value != 1:
            raise SafetyError("Неверное фиксированное значение свойства")


def decide(
    settings: Settings,
    context: CraftContext,
    offers: list[OfferedModifier],
    *,
    rerolled: bool = False,
    first_extra: bool | None = None,
    previous_ids: tuple[int, ...] | None = None,
    engine: DecisionEngine | None = None,
) -> int | None:
    """Index of the selected row, or None for a single reroll on this reveal."""
    if not 1 <= context.stage <= 4:
        raise SafetyError("Неизвестный этап")
    validate_offers(offers, context.stage)
    if first_extra is None:
        first_extra = bool(context.selected and context.selected[0].modifier.id in EXTRA_IDS)
    if (
        settings.needs_omen(context.stage, first_extra)
        and not rerolled
        and not any(o.modifier.id in EXTRA_IDS for o in offers)
    ):
        return None
    scorer = engine or DecisionEngine()
    priority = settings.priority
    if previous_ids is None:
        previous_ids = tuple(o.modifier.id for o in context.selected)

    def rank(index: int):
        offer = offers[index]
        mid = offer.modifier.id
        return (
            mid in EXTRA_IDS,
            offer.value if mid in EXTRA_IDS and settings.higher_extra_first else 0,
            settings.prefer_pairs
            and mid not in EXTRA_IDS
            and paired_with(mid, previous_ids) is not None,
            -priority.index(mid) if mid in priority else -len(priority),
            offer.value if mid in EXTRA_IDS else 0,
            scorer.score(offer, context).score,
        )

    return max(range(3), key=rank)
