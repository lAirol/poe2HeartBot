"""Plan physical inventory slots and save the current trip between restarts."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .batch import Settings
from .controller import SafetyError
from .game_vision import PACK, require


def plan_load(
    cfg: Settings,
    wanted: int,
    slots: int,
    held: int,
    stacks: dict,
    allow_short: bool,
    *,
    heart_slots=None,
    omen_slots=None,
):
    """Prefer full coverage, then use the fewest additional backpack slots."""
    sources = sorted(stacks, key=stacks.get, reverse=True)
    cost = sum(cfg.stages)
    target = min(wanted, cfg.batch_size, slots if heart_slots is None else heart_slots)
    # A shortage in the stash may be approved. A shortage caused by leaving
    # supplies behind for lack of backpack space calls for a smaller trip.
    total = held + sum(stacks.values())
    if cost and not allow_short:
        target = min(target, total // cost)
    best = (0, 0)
    stock = held
    for used in range(min(len(sources), slots if omen_slots is None else omen_slots) + 1):
        possible = min(target, slots - used)
        if cost and (stock < total or not allow_short):
            possible = min(possible, stock // cost)
        if possible > best[0]:
            best = possible, used
        if used < len(sources):
            stock += stacks[sources[used]]
    n, used = best
    require(n > 0, "Не хватает места в инвентаре или предзнаменований для рейса")
    return n, sources[:used]


@dataclass
class Trip:
    source: str
    destination: str
    remaining: int
    reroll_first: bool
    shortage: int = 0
    slots: list[int] = field(default_factory=list)
    phase: str = "loading"
    next_point: int = 0
    depositing: int | None = None
    pending: list = field(default_factory=list)
    before_reset: list = field(default_factory=list)
    layout: list = field(default_factory=lambda: Settings("a", "b").layout)

    first_extra: bool = False
    previous_ids: list[int] = field(default_factory=list)
    trial_source_slot: int | None = None

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def read(cls, path: Path, cfg: Settings):
        require(path.is_file(), "Нет сохранённой партии")
        try:
            trip = cls(**json.loads(path.read_text(encoding="utf-8")))
            # Old saves could reserve omens on suffix stages. Only these flags are obsolete.
            if (
                isinstance(trip.layout, list)
                and len(trip.layout) == 6
                and all(type(b) is bool for b in trip.layout[3:5])
            ):
                trip.layout[3:5] = [False, False]
            require(
                trip.layout == cfg.layout, "Восстановите раскладку и этапы сброса текущей партии"
            )
            require(
                (trip.source, trip.destination, trip.reroll_first)
                == (cfg.source, cfg.destination, cfg.reroll_first),
                "Вкладки или режим предзнаменований изменились",
            )
            require(
                trip.phase in {"loading", "craft", "unload"}
                and type(trip.first_extra) is bool
                and isinstance(trip.previous_ids, list)
                and len(trip.previous_ids) <= 4
                and all(type(mid) is int and 1 <= mid <= 73 for mid in trip.previous_ids)
                and type(trip.remaining) is int
                and 0 <= trip.remaining <= 144
                and (
                    trip.trial_source_slot is None
                    or (
                        trip.remaining <= 1
                        and type(trip.trial_source_slot) is int
                        and 0 <= trip.trial_source_slot < len(cfg.source_map)
                        and cfg.source_map[trip.trial_source_slot] in "AH"
                    )
                )
                and type(trip.shortage) is int
                and 0 <= trip.shortage <= 576
                and isinstance(trip.slots, list)
                and len(set(trip.slots)) == len(trip.slots) <= trip.remaining
                and all(type(i) is int and 0 <= i < len(PACK) for i in trip.slots)
                and all(cfg.pack_map[i] in "AH" for i in trip.slots)
                and (trip.phase != "craft" or trip.slots)
                and type(trip.next_point) is int
                and trip.next_point >= 0
                and (
                    trip.depositing is None
                    or (
                        trip.phase == "unload"
                        and trip.slots
                        and type(trip.depositing) is int
                        and 0 <= trip.depositing < 144
                        and cfg.destination_map[trip.depositing] == "H"
                    )
                )
                and isinstance(trip.pending, list)
                and (
                    not trip.pending
                    or (
                        len(trip.pending) == 3
                        and trip.pending[0] in trip.slots
                        and trip.pending[1] in range(1, 5)
                        and type(trip.pending[2]) is bool
                    )
                )
                and isinstance(trip.before_reset, list),
                "Некорректное сохранение партии",
            )
        except (ValueError, TypeError) as exc:
            raise SafetyError("Не удалось прочитать сохранение партии") from exc
        return trip
