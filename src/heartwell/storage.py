from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS crafts (
 id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
 input_cost REAL, estimated_value REAL, sale_price REAL, duration_seconds REAL,
 status TEXT NOT NULL, error TEXT
);
CREATE TABLE IF NOT EXISTS decisions (
 id INTEGER PRIMARY KEY, craft_id INTEGER NOT NULL REFERENCES crafts(id),
 stage INTEGER NOT NULL, offers_json TEXT NOT NULL, selected_json TEXT,
 explanation TEXT
);
"""


class CraftStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.executescript(SCHEMA)

    def create_craft(self, started_at: str, input_cost: float | None = None) -> int:
        cursor = self.connection.execute(
            "INSERT INTO crafts(started_at,input_cost,status) VALUES(?,?,?)",
            (started_at, input_cost, "running"),
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def add_decision(
        self, craft_id: int, stage: int, offers: list[dict], selected: dict, explanation: str
    ) -> None:
        self.connection.execute(
            "INSERT INTO decisions(craft_id,stage,offers_json,selected_json,explanation) VALUES(?,?,?,?,?)",
            (craft_id, stage, json.dumps(offers), json.dumps(selected), explanation),
        )
        self.connection.commit()

    def export_csv(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = self.connection.execute("SELECT * FROM crafts ORDER BY id").fetchall()
        columns = [item[0] for item in self.connection.execute("SELECT * FROM crafts").description]
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(columns)
            writer.writerows(rows)
