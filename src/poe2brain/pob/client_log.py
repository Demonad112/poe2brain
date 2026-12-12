# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Extract only observed session facts from a supplied Client.txt excerpt."""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import Any

_RECORD = re.compile(
    r"^(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})\s+"
    r"(?:\d+\s+[0-9a-fA-F]+\s+)?\[([^\]]+)\]\s*:?\s*(.*)$"
)
_ZONE = re.compile(r"You have entered (.+?)\.?")
_DEATH = re.compile(r"You (?:(?:have )?died|(?:have been|were) (?:slain|killed)(?: by .+)?)[.!]?")


def _records(lines: Iterable[str]) -> Iterator[tuple[datetime, str | None]]:
    for line in lines:
        record = _RECORD.fullmatch(line.strip())
        if not record:
            continue
        try:
            timestamp = datetime.fromisoformat(record[1].replace("/", "-"))
        except ValueError:
            continue
        yield timestamp, record[3] if record[2].startswith("INFO Client") else None


def zone_entries(lines: Iterable[str]) -> Iterator[tuple[datetime, str]]:
    """Yield timestamped system zone entries without retaining chat or other log data."""
    for timestamp, message in _records(lines):
        if message and (entered := _ZONE.fullmatch(message)):
            yield timestamp, entered[1]


def parse_client_log(text: str) -> dict[str, Any]:
    """Use the observed time span. Only whole system messages can change zone or death state."""
    start = end = None
    zones: deque[str] = deque(maxlen=10)
    deaths = []
    for timestamp, message in _records(text.splitlines()):
        start = start or timestamp
        end = timestamp
        if not message:
            continue
        if entered := _ZONE.fullmatch(message):
            zones.append(entered[1])
        elif _DEATH.fullmatch(message):
            deaths.append(
                {
                    "timestamp": timestamp.isoformat(),
                    "zone": zones[-1] if zones else None,
                    "damage_type": None,
                    "amount": None,
                    "killer": None,
                }
            )
    return {
        "session_start": start.isoformat() if start else None,
        "session_end": end.isoformat() if end else None,
        "observed_duration_seconds": int((end - start).total_seconds()) if start and end else None,
        "recent_zones": list(zones),
        "death_count": len(deaths),
        "deaths": deaths,
    }
