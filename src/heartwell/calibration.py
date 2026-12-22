from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .models import ScreenState
from .vision import Region


@dataclass(frozen=True, slots=True)
class CalibrationProfile:
    name: str
    resolution: tuple[int, int]
    regions: dict[str, Region]
    points: dict[str, tuple[int, int]]
    references: dict[ScreenState, list[Path]]
    start_state: ScreenState


def load_profile(path: Path) -> CalibrationProfile:
    data = json.loads(path.read_text(encoding="utf-8"))
    project_root = path.parent.parent
    regions = {
        name: Region(value["x"], value["y"], value["width"], value["height"])
        for name, value in data["regions"].items()
    }
    references = {
        ScreenState[state]: [project_root / item for item in paths]
        for state, paths in data["references"].items()
    }
    return CalibrationProfile(
        name=data["name"],
        resolution=tuple(data["resolution"]),
        regions=regions,
        points={name: tuple(value) for name, value in data["points"].items()},
        references=references,
        start_state=ScreenState[data["start_state"]],
    )
