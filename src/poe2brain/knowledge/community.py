# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Public PoE2 community wiki. Keep these extracts outside the synced GGG catalog."""

import threading
import time
from typing import Any
from urllib.parse import quote

from poe2brain.http import Poe2HttpClient, get_cached_json

_WIKI = "https://www.poe2wiki.net"
_REQUEST_LOCK = threading.Lock()
_next_request = 0.0


def _query(**search: str) -> list[dict[str, Any]]:
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "prop": "extracts|revisions",
        "explaintext": "1",
        "exchars": "1000",
        "rvprop": "timestamp",
        "redirects": "1",
        **search,
    }

    def fetch() -> list[dict[str, Any]]:
        global _next_request
        delay = _next_request - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _next_request = time.monotonic() + 1
        client = Poe2HttpClient()
        try:
            data = client.get_json(f"{_WIKI}/api.php", params=params)
        finally:
            client.close()
        if "error" in data:
            raise ValueError(f"Community wiki: {data['error']['info']}")
        return data.get("query", {}).get("pages", [])

    # Serialize cache misses so concurrent callers share both the pace and the result.
    with _REQUEST_LOCK:
        return get_cached_json(
            f"{_WIKI}/api.php",
            params=params,
            ttl_seconds=3600,
            fetcher=fetch,
            allow_stale_on_error=False,
        )


def execute_community_wiki(query: str) -> dict[str, Any]:
    query = query.strip()
    if not query or "|" in query:
        raise ValueError("Provide one community wiki page title or search query.")
    pages = _query(titles=query)
    if not pages or "missing" in pages[0] or "invalid" in pages[0]:
        pages = _query(generator="search", gsrsearch=query, gsrnamespace="0", gsrlimit="1")
    page = pages[0] if pages else {}
    title = page.get("title")
    revisions = page.get("revisions")
    return {
        "query": query,
        "source": "wiki",
        "source_label": "Community-sourced PoE2 Wiki (not GGG data)",
        "title": title,
        "url": f"{_WIKI}/wiki/{quote(title.replace(' ', '_'))}" if title else None,
        "revision_timestamp": revisions[0]["timestamp"] if revisions else None,
        "extract": page.get("extract") or None,
    }
