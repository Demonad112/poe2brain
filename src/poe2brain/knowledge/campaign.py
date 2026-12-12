# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Campaign route, observed progress and first-entry splits from Client.txt."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from contextlib import closing
from datetime import datetime
from typing import Any

from poe2brain.config import get_cache_dir
from poe2brain.knowledge.db import GamedataDB
from poe2brain.pob.client_log import zone_entries


def execute_campaign_route(db: GamedataDB, act: int | None = None) -> dict[str, Any]:
    rows = db.query_all(
        "SELECT * FROM campaign_areas WHERE ? IS NULL OR act = ? ORDER BY progression_order",
        (act, act),
    )
    areas = []
    for row in rows:
        area = dict(row)
        for field in ("connections", "boss_names", "quests"):
            area[field] = json.loads(area.pop(f"{field}_json"))
        for flag in ("is_town", "has_waypoint", "is_boss_area"):
            area[flag] = bool(area[flag])
        areas.append(area)
    return {"act": act, "areas": areas, "count": len(areas)}


def _zone_key(name: str) -> str:
    return name.casefold().removeprefix("the ")


def campaign_state(
    areas: list[dict[str, Any]], entries: Iterable[tuple[datetime, str]]
) -> dict[str, Any]:
    """Keep progress on town returns. A new starting beach begins a new observed run."""
    by_zone = defaultdict(list)
    for area in areas:
        by_zone[_zone_key(area["name"])].append(area)
    start = _zone_key(areas[0]["name"])
    arrivals: dict[str, datetime] = {}
    current_zone = None
    current = []
    for timestamp, current_zone in entries:
        key = _zone_key(current_zone)
        current = by_zone.get(key, [])
        if current:
            if key == start and arrivals.keys() - {start}:
                arrivals.clear()
            arrivals.setdefault(key, timestamp)

    splits = []
    progress = 0
    previous = None
    for key, timestamp in arrivals.items():
        if not splits:
            first = timestamp
        area = by_zone[key][0]
        progress = max(progress, area["progression_order"])
        splits.append(
            {
                "zone": area["name"],
                "entered_at": timestamp.isoformat(),
                "split_seconds": int((timestamp - previous).total_seconds()) if previous else None,
                "elapsed_seconds": int((timestamp - first).total_seconds()),
            }
        )
        previous = timestamp

    remaining = [
        a
        for a in areas
        if a["progression_order"] > progress and _zone_key(a["name"]) not in arrivals
    ]
    # Some quests have multiple locations (for example, The Edge of Oblivion).
    seen_quests = {
        q["quest_id"]
        for area in areas
        if _zone_key(area["name"]) in arrivals
        for q in area["quests"]
        if "quest_id" in q
    }
    missed = [
        a
        for a in areas
        if a["progression_order"] < progress
        and _zone_key(a["name"]) not in arrivals
        and any(q.get("quest_id") not in seen_quests for q in a["quests"])
    ]
    return {
        "current_zone": current_zone,
        "current_area": current[0] if len(current) == 1 else None,
        "area_candidates": current if len(current) > 1 else [],
        "next_area": next(iter(remaining), None),
        "next_objectives": [a for a in remaining if a["boss_names"] or a["quests"]][:3],
        "next_reward": next((a for a in remaining if a["quests"]), None),
        "possible_missed_rewards": missed,
        "reward_completion": None,
        "evidence": "Zone entries only. Unseen reward areas may be missing from the log.",
        "splits": splits,
    }


def record_splits(class_name: str, splits: list[dict[str, Any]]) -> None:
    """Repeated reads of the same run update the same first-entry records."""
    cache = get_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(cache / "campaign_splits.sqlite")) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS splits (
                class_name TEXT, run_start TEXT, zone TEXT, entered_at TEXT,
                split_seconds INTEGER, elapsed_seconds INTEGER,
                PRIMARY KEY(class_name, run_start, zone)
            )
        """)
        conn.executemany(
            "INSERT OR REPLACE INTO splits VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    class_name,
                    splits[0]["entered_at"],
                    s["zone"],
                    s["entered_at"],
                    s["split_seconds"],
                    s["elapsed_seconds"],
                )
                for s in splits
            ],
        )


def execute_campaign_status(
    db: GamedataDB, lines: Iterable[str], class_name: str | None = None
) -> dict[str, Any]:
    state = campaign_state(execute_campaign_route(db)["areas"], zone_entries(lines))
    if class_name:
        row = db.query_one(
            "SELECT name FROM passive_tree_classes WHERE name = ? COLLATE NOCASE",
            (class_name.strip(),),
        )
        if not row:
            raise ValueError(f"Unknown PoE2 class {class_name!r}.")
        class_name = row["name"]
        if state["splits"]:
            record_splits(class_name, state["splits"])
    state["class_name"] = class_name
    return state
