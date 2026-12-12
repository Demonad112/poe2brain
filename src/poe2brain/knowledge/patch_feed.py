# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Official PoE2 community patch notes, indexed separately from engine version checks."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from poe2brain.config import get_cache_dir
from poe2brain.http import Poe2HttpClient, get_cached_json
from poe2brain.knowledge.patch_deltas import lookup_1_0_delta

_SITE = "https://pathofexile2.com"
_POSTS = f"{_SITE}/internal-api/community/posts"
_LISTING = _POSTS + "?limit=40&offset={offset}&sort=&tags[]=patch-notes"
_VERSION = re.compile(r"\b\d+\.\d+\.\d+(?:\.\d+)*[a-z]?\b", re.I)
_HOTFIX = re.compile(r"\bhotfix\b(?:\s+(\d+))?", re.I)


def _posts(client: Poe2HttpClient, cache: Path) -> Iterator[dict[str, Any]]:
    offset = 0
    while True:
        page = get_cached_json(
            _LISTING.format(offset=offset), client=client, cache_dir=cache, ttl_seconds=900
        )
        posts = page["data"]
        yield from posts
        offset += len(posts)
        if not posts or offset >= page["meta"]["pagination"]["total"]:
            break


def _lines(doc: dict[str, Any], title: str) -> Iterator[str]:
    """Keep section headings and parent bullets with each searchable paragraph."""
    headings: dict[int, str] = {}

    def walk(node: dict[str, Any], parents: tuple[str, ...]) -> Iterator[str]:
        nested = parents
        for child in node.get("content", []):
            kind = child["type"]
            if kind not in {"heading", "paragraph"}:
                yield from walk(child, nested)
                continue
            text = "".join(
                "\n" if part["type"] == "hardBreak" else part.get("text", "")
                for part in child.get("content", [])
            ).strip()
            if kind == "heading":
                level = child["attrs"]["level"]
                for previous in list(headings):
                    if previous >= level:
                        del headings[previous]
                if text and text != title:
                    headings[level] = text
                continue
            for line in text.splitlines():
                line = " ".join(line.split())
                if line:
                    yield " > ".join((*headings.values(), *parents, line))
            if node["type"] == "listItem" and text:
                nested = (*parents, " ".join(text.split()))

    yield from walk(doc, ())


def _index_post(
    db: sqlite3.Connection,
    client: Poe2HttpClient,
    post: dict[str, Any],
    url: str,
    patch: str | None,
) -> None:
    updated = post.get("updateTime")
    cached = db.execute("SELECT updated FROM post_revisions WHERE url = ?", (url,)).fetchone()
    if cached == (updated,):
        return
    doc = post.get("content") or client.get_json(f"{_POSTS}/{post['id']}")["data"]["content"]
    with db:
        db.execute("INSERT OR REPLACE INTO post_revisions VALUES (?, ?)", (url, updated))
        if cached:
            db.execute("DELETE FROM changes WHERE url = ?", (url,))
        db.executemany(
            "INSERT INTO changes (url, patch, body) VALUES (?, ?, ?)",
            ((url, patch, line) for line in _lines(doc, post["title"])),
        )


def execute_patch_feed(
    query: str = "", *, since: str | None = None, limit: int = 12
) -> dict[str, Any]:
    """List dated GGG entries or match an entity, its aliases and previous names."""
    if since is not None and date.fromisoformat(since).isoformat() != since:
        raise ValueError("Use YYYY-MM-DD for since.")
    query = " ".join(query.split())
    delta = lookup_1_0_delta(query)
    terms = [query]
    if delta:
        terms.extend([delta.name, *delta.aliases])
        if delta.renamed_from:
            terms.append(delta.renamed_from)
    by_patch = _VERSION.fullmatch(query)
    phrases = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
    cache = get_cache_dir() / "patch_feed"
    cache.mkdir(parents=True, exist_ok=True)
    entries: dict[str, dict[str, Any]] = {}
    order = {}
    with (
        closing(Poe2HttpClient()) as client,
        closing(sqlite3.connect(cache / "notes.sqlite")) as db,
    ):
        db.execute("CREATE TABLE IF NOT EXISTS post_revisions (url TEXT PRIMARY KEY, updated TEXT)")
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS changes USING fts5(url UNINDEXED, patch, body)"
        )
        for post in _posts(client, cache):
            created = datetime.fromisoformat(post["createTime"]).astimezone(UTC)
            published = created.date().isoformat()
            url = f"{_SITE}/community/post/{post['id']}"
            if url in entries or (since and published < since):
                continue
            title = post["title"]
            version = _VERSION.search(title)
            patch = version.group() if version else None
            if by_patch and patch != query:
                continue
            if query:
                _index_post(db, client, post, url, patch)
            hotfix = _HOTFIX.search(title)
            number = int(hotfix[1]) if hotfix and hotfix[1] else None
            order[url] = (created, number or 0)
            entries[url] = {
                "patch": patch,
                "kind": "hotfix" if hotfix else "patch",
                "title": title,
                "url": url,
                "date": published,
                "changes": [],
            }
        if query:
            for url, body in db.execute(
                "SELECT url, body FROM changes WHERE changes MATCH ? ORDER BY rowid", (phrases,)
            ):
                if url in entries:
                    entries[url]["changes"].append(body)

    # The community listing can put the oldest posts first, even within a single day.
    matches = [
        entry
        for entry in entries.values()
        if entry["changes"] or query.casefold() in entry["title"].casefold()
    ]
    matches.sort(key=lambda entry: order[entry["url"]], reverse=True)
    results = matches[:limit]
    return {
        "query": query,
        "since": since,
        "source": _LISTING.format(offset=0),
        "count": len(results),
        "results": results,
    }
