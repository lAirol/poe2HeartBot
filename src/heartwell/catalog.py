from __future__ import annotations

import json
import re
from pathlib import Path

from .models import Modifier

DATA_PATH = Path(__file__).with_name("data") / "modifiers.json"
ALIASES_PATH = Path(__file__).with_name("data") / "ru_aliases.json"


def resale_order() -> list[int]:
    groups = json.loads(DATA_PATH.with_name("resale_conquerors.json").read_text(encoding="utf-8"))
    return groups["Prefix"] + groups["Suffix"]


def load_catalog(path: Path = DATA_PATH) -> list[Modifier]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    aliases = (
        json.loads(ALIASES_PATH.read_text(encoding="utf-8"))
        if path == DATA_PATH and ALIASES_PATH.exists()
        else {}
    )
    return [
        Modifier(
            id=row["id"],
            kind=row["kind"],
            template=row["template"],
            min_value=row.get("min_value"),
            max_value=row.get("max_value"),
            stages=tuple(row["stages"]) if row.get("stages") else None,
            weight=row.get("weight"),
            market_score=row.get("market_score", 0.0),
            tags=frozenset(row.get("tags", [])),
            source_url=row.get("source_url", ""),
            source_date=row.get("source_date", ""),
            confidence=row.get("confidence", "confirmed"),
            aliases=tuple(aliases.get(str(row["id"]), [])),
        )
        for row in rows
    ]


def normalize_text(text: str) -> str:
    text = text.lower().replace("—", "-").replace("–", "-")
    text = re.sub(r"\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)", "#", text)
    text = re.sub(r"\d+(?:[.,]\d+)?", "#", text)
    return re.sub(r"[^\w#]+", " ", text, flags=re.UNICODE).replace("_", " ").strip()
