# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Compare exact UTC samples from the rolling market-data release."""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import date as calendar_date
from typing import Any
from urllib.parse import urljoin

from poe2brain.config import get_http_cache_dir
from poe2brain.http import Poe2HttpClient, get_cached_json
from poe2brain.trade.economy_sources import (
    _candidate_alias_slugs,
    _matches_category,
    _normalize_category_filter,
    normalize_market_slug,
)


def load_market_archive(client: Poe2HttpClient, manifest_url: str) -> dict[str, Any]:
    def download() -> dict[str, Any]:
        manifest = client.get_json(manifest_url)
        if "archive_asset" not in manifest:
            raise ValueError("This market release has no daily archive.")
        response = client.get_response(urljoin(manifest_url, manifest["archive_asset"]))
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != manifest["archive_sha256"]:
            raise ValueError("Market archive SHA256 mismatch.")
        return json.loads(gzip.decompress(response.content))

    return get_cached_json(
        f"{manifest_url}#archive",
        fetcher=download,
        cache_dir=get_http_cache_dir() / "market_bundle",
        ttl_seconds=6 * 3600,
    )


def replay_market(
    archive: dict[str, Any],
    *,
    league: str,
    since: str | None,
    date: str | None,
    item: str | None,
    category: str | None,
    limit: int,
) -> dict[str, Any]:
    days = next(
        (v for k, v in archive["leagues"].items() if k.casefold() == league.strip().casefold()),
        None,
    )
    if not days:
        raise ValueError(f"No archived prices for {league}.")
    start = calendar_date.fromisoformat(since).isoformat() if since else min(days)
    end = calendar_date.fromisoformat(date).isoformat() if date else max(days)
    if start > end:
        raise ValueError("since must be on or before date.")
    first, last = days.get(start), days.get(end)
    left = first["prices"] if first else {}
    right = last["prices"] if last else {}
    prices = left | right
    cat = _normalize_category_filter(category)
    if item:
        aliases = set(_candidate_alias_slugs(item))
        matches = [
            key
            for key, row in prices.items()
            if key in aliases or normalize_market_slug(row["name"]) in aliases
        ]
        if not matches:
            prices = {item: {"name": item, "category": None}}
        else:
            prices = {k: prices[k] for k in matches}
    rows = []
    for key, row in prices.items():
        if not _matches_category(row["category"], cat):
            continue
        a = left.get(key, {}).get("exalted")
        b = right.get(key, {}).get("exalted")
        if not item and (a is None or b is None):
            continue
        rows.append(
            {
                "id": key,
                "name": row["name"],
                "category": row["category"],
                "since_exalted": a,
                "exalted": b,
                "change_exalted": round(b - a, 8) if a is not None and b is not None else None,
                "change_pct": round((b / a - 1) * 100, 2) if a and b is not None else None,
            }
        )
    if not item:
        rows.sort(key=lambda r: (-abs(r["change_pct"]), r["id"]))
        rows = rows[:limit]
    return {
        "league": league,
        "since": start,
        "date": end,
        "first_available": min(days),
        "last_available": max(days),
        "since_updated_at": first["updated_at"] if first else None,
        "updated_at": last["updated_at"] if last else None,
        "count": len(rows),
        "items": rows,
    }
