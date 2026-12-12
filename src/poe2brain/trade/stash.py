# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Local, opt-in history of pasted stash dumps and their original quotes."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from contextlib import closing
from datetime import UTC, datetime
from typing import Any

from poe2brain.config import get_cache_dir
from poe2brain.trade.advisor import DumpTriageReport
from poe2brain.trade.item_parser import STACK_SIZE_RE

_SUMMARY = "timestamp, fetched_at, quantity, unpriced_quantity, total_exalted"


def _total(values: Iterable[float | None]) -> float | None:
    total = 0.0
    for value in values:
        if value is None:
            return None
        total += value
    return round(total, 4)


def _positions(report: DumpTriageReport, blocks: list[str]) -> dict[str, Any]:
    positions: dict[str, Any] = {}
    for entry in report.entries:
        # Stack counts can change between pastes. Different gear rolls must stay separate.
        name = entry.item_label.removeprefix(f"{entry.stack_size}x ")
        if entry.rarity == "currency" and entry.price_source != "trade2":
            key = name
        else:
            key = "\n".join(
                line.strip()
                for line in blocks[entry.index].splitlines()
                if line.strip() and not STACK_SIZE_RE.match(line.strip())
            )
        position = positions.setdefault(
            key,
            {
                "name": name,
                "quantity": 0,
                "unit_exalted": entry.unit_exalted,
                "source": entry.price_source,
            },
        )
        if position["unit_exalted"] != entry.unit_exalted:
            unit = position["unit_exalted"]
            previous = position["quantity"]
            position["unit_exalted"] = (
                (unit * previous + entry.unit_exalted * entry.stack_size)
                / (previous + entry.stack_size)
                if unit is not None and entry.unit_exalted is not None
                else None
            )
        position["quantity"] += entry.stack_size
    return positions


def _diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    changes = []
    old, new = before["positions"], after["positions"]
    for key in sorted(old.keys() | new.keys()):
        left, right = old.get(key, {}), new.get(key, {})
        a, b = left.get("quantity", 0), right.get("quantity", 0)
        p, q = left.get("unit_exalted"), right.get("unit_exalted")
        # Value additions at entry, removals at exit, and reprice only retained units.
        unit = q if b > a else p
        quantity_effect = (b - a) * unit if unit is not None else (0 if a == b else None)
        price_effect = None
        if not min(a, b):
            price_effect = 0
        elif p is not None and q is not None:
            price_effect = round(min(a, b) * (q - p), 4)
        if a != b or p != q or p is None:
            changes.append(
                {
                    "name": (right or left)["name"],
                    "quantity_before": a,
                    "quantity_after": b,
                    "quantity_delta": b - a,
                    "unit_exalted_before": p,
                    "unit_exalted_after": q,
                    "quantity_effect_exalted": (
                        round(quantity_effect, 4) if quantity_effect is not None else None
                    ),
                    "price_effect_exalted": price_effect,
                }
            )
    start, end = before["total_exalted"], after["total_exalted"]
    return {
        "before": {k: v for k, v in before.items() if k != "positions"},
        "after": {k: v for k, v in after.items() if k != "positions"},
        "delta_exalted": round(end - start, 4) if None not in (start, end) else None,
        "quantity_effect_exalted": _total(c["quantity_effect_exalted"] for c in changes),
        "price_effect_exalted": _total(c["price_effect_exalted"] for c in changes),
        "changes": changes,
    }


def _compare(
    db: sqlite3.Connection, league: str, current: dict[str, Any], compare_to: str
) -> dict[str, Any] | None:
    query = f"SELECT {_SUMMARY}, positions FROM dumps WHERE league = ? AND timestamp "
    if compare_to == "previous":
        row = db.execute(
            query + "< ? ORDER BY timestamp DESC LIMIT 1", (league, current["timestamp"])
        ).fetchone()
        if row is None:
            return None
    else:
        row = db.execute(query + "= ?", (league, compare_to)).fetchone()
        if row is None or compare_to >= current["timestamp"]:
            raise ValueError(f"Choose an earlier timestamp from stash history for {league}.")
    return _diff({**row, "positions": json.loads(row["positions"])}, current)


def _summaries(db: sqlite3.Connection, league: str) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in db.execute(
            f"SELECT {_SUMMARY} FROM dumps WHERE league = ? ORDER BY timestamp", (league,)
        )
    ]


def stash_history(league: str, compare_to: str | None = None) -> dict[str, Any]:
    path = get_cache_dir() / "stash.sqlite"
    if not path.exists():
        return (
            {"league": league, "history": []}
            if compare_to is None
            else {"league": league, "diff": None}
        )
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        if compare_to is None:
            return {"league": league, "history": _summaries(db, league)}
        row = db.execute(
            f"SELECT {_SUMMARY}, positions FROM dumps WHERE league = ? "
            "ORDER BY timestamp DESC LIMIT 1",
            (league,),
        ).fetchone()
        diff = None
        if row:
            current = {**row, "positions": json.loads(row["positions"])}
            diff = _compare(db, league, current, compare_to)
        return {"league": league, "diff": diff}


def analyze_stash(
    report: DumpTriageReport,
    items: Sequence[str] | str,
    blocks: list[str],
    *,
    fetched_at: str | None,
    track: bool,
    compare_to: str,
) -> dict[str, Any]:
    if not blocks:
        raise ValueError("Supply a non-empty stash dump.")
    positions = _positions(report, blocks)
    summary = {
        "timestamp": datetime.now(UTC).isoformat(timespec="microseconds"),
        "fetched_at": fetched_at,
        "quantity": sum(e.stack_size for e in report.entries),
        "unpriced_quantity": sum(e.stack_size for e in report.entries if e.unit_exalted is None),
        "total_exalted": report.total_estimated_exalted,
    }
    path = get_cache_dir() / "stash.sqlite"
    if track:
        path.parent.mkdir(parents=True, exist_ok=True)
    if not track and not path.exists():
        raise ValueError(f"No stash history for {report.league}.")
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        if track:
            db.execute("""
                CREATE TABLE IF NOT EXISTS dumps (
                    league TEXT COLLATE NOCASE, timestamp TEXT, fetched_at TEXT,
                    quantity INTEGER, unpriced_quantity INTEGER, total_exalted REAL,
                    raw_dump TEXT, positions TEXT, PRIMARY KEY (league, timestamp)
                )
            """)
            db.execute(
                f"INSERT INTO dumps (league, {_SUMMARY}, raw_dump, positions) "
                "VALUES (:league, :timestamp, :fetched_at, :quantity, :unpriced_quantity, "
                ":total_exalted, :raw_dump, :positions)",
                {
                    **summary,
                    "league": report.league,
                    "raw_dump": json.dumps(items),
                    "positions": json.dumps(positions),
                },
            )
        diff = _compare(db, report.league, {**summary, "positions": positions}, compare_to)
        history = _summaries(db, report.league)
    return {"league": report.league, **summary, "tracked": track, "history": history, "diff": diff}
