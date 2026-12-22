from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto

STAGE_KIND = {1: "Prefix", 2: "Suffix", 3: "Suffix", 4: "Prefix"}
AFFIX_GROUPS = {"Prefix": "Префиксы", "Suffix": "Суффиксы"}


class CraftState(Enum):
    IDLE = auto()
    WAITING_FOR_STASH = auto()
    WAITING_FOR_WELL = auto()
    READING_CHOICES = auto()
    AWAITING_CONFIRMATION = auto()
    APPLYING_CHOICE = auto()
    VERIFYING = auto()
    COMPLETE = auto()
    PAUSED = auto()
    ERROR = auto()
    STOPPED = auto()


class ScreenState(Enum):
    """Coarse game-screen states used before any input is considered safe."""

    UNKNOWN = auto()
    ZONE_READY = auto()
    NAVIGATING_TO_WELL = auto()
    LOCAL_STASH_OPEN = auto()
    HEART_TOOLTIP = auto()
    WELL_EMPTY = auto()
    WELL_LOADED = auto()
    CHOICES_VISIBLE = auto()
    TELEPORT = auto()


@dataclass(frozen=True, slots=True)
class Modifier:
    id: int
    kind: str
    template: str
    min_value: float | None = None
    max_value: float | None = None
    stages: tuple[int, ...] | None = None
    weight: float | None = None
    market_score: float = 0.0
    tags: frozenset[str] = frozenset()
    source_url: str = ""
    source_date: str = ""
    confidence: str = "confirmed"
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OfferedModifier:
    modifier: Modifier
    value: float | None
    confidence: float
    raw_text: str


@dataclass(slots=True)
class CraftContext:
    stage: int = 1
    selected: list[OfferedModifier] = field(default_factory=list)
    estimated_value: float = 0.0
