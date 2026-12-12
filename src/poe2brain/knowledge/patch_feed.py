# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Official PoE2 patch threads, indexed separately from engine version checks."""

from __future__ import annotations

import re
import sqlite3
import time
from contextlib import closing
from datetime import date
from html import unescape
from html.parser import HTMLParser
from typing import Any

from poe2brain.config import get_cache_dir
from poe2brain.http import Poe2HttpClient
from poe2brain.knowledge.patch_deltas import lookup_1_0_delta

_FORUM = "https://www.pathofexile.com/forum"
_LISTING = f"{_FORUM}/view-forum/2212"
_THREAD = re.compile(
    r"""<a\b[^>]*\bhref=["'](?:https://www\.pathofexile\.com)?/forum/view-thread/(\d+)/?["'][^>]*>"""
    r"(.*?)</a>",
    re.I | re.S,
)
_VERSION = re.compile(r"\b\d+\.\d+\.\d+(?:\.\d+)*[a-z]?\b", re.I)
_DATE = re.compile(
    r"\b(\d{4}-\d\d-\d\d)|\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"[a-z]*\s+(\d{1,2}),?\s+(\d{4})\b",
    re.I,
)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def _post_date(text: str) -> str | None:
    match = _DATE.search(text)
    if not match:
        return None
    iso, month, day, year = match.groups()
    if iso:
        return date.fromisoformat(iso).isoformat()
    return date(int(year), _MONTHS.index(month.lower()) + 1, int(day)).isoformat()


def _threads(html: str) -> list[dict[str, Any]]:
    threads = {}
    for row in re.split(r"</tr\s*>", html, flags=re.I):
        links = list(_THREAD.finditer(row))
        for i, link in enumerate(links):
            thread_id, label = link.groups()
            title = " ".join(unescape(re.sub(r"<[^>]+>", "", label)).split())
            version = _VERSION.search(title)
            hotfix = "hotfix" in title.lower()
            if thread_id in threads or not (version or hotfix):
                continue
            # The first date in a thread row is its creation date, before the latest reply.
            end = links[i + 1].start() if i + 1 < len(links) else len(row)
            threads[thread_id] = {
                "patch": version.group() if version else None,
                "kind": "hotfix" if hotfix else "patch",
                "title": title,
                "url": f"{_FORUM}/view-thread/{thread_id}",
                "date": _post_date(row[link.end() : end]),
            }
    return list(threads.values())


class _FirstPost(HTMLParser):
    """Keep only the original post's change lines, excluding replies and signatures."""

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.done = False
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.done:
            return
        if tag == "div":
            classes = (dict(attrs).get("class") or "").split()
            if self.depth or "content" in classes:
                self.depth += 1
        if self.depth and tag in {"br", "p", "li", "div", "h2", "h3"}:
            self.text.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.depth and tag == "div":
            self.depth -= 1
            self.done = self.depth == 0

    def handle_data(self, data: str) -> None:
        if self.depth:
            self.text.append(data)


def _index_post(db: sqlite3.Connection, client: Poe2HttpClient, thread: dict[str, Any]) -> None:
    url = thread["url"]
    cached = db.execute("SELECT published, fetched FROM posts WHERE url = ?", (url,)).fetchone()
    if cached and time.time() - cached[1] < 86400:
        thread["date"] = thread["date"] or cached[0]
        return
    html = client.get_text(url, headers={"Accept": "text/html"})
    post = _FirstPost()
    post.feed(html)
    lines = [" ".join(line.split()) for line in "".join(post.text).splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"Cannot read the original patch post at {url}")
    if not thread["date"]:
        stamp = re.search(
            r"""<(?:time\b|span[^>]*class=["']post_date["'])[^>]*>[^<]*""", html, re.I
        )
        thread["date"] = _post_date(stamp.group()) if stamp else None
    with db:
        db.execute(
            "INSERT OR REPLACE INTO posts VALUES (?, ?, ?)", (url, thread["date"], time.time())
        )
        if cached:
            db.execute("DELETE FROM changes WHERE url = ?", (url,))
        db.executemany(
            "INSERT INTO changes (url, patch, body) VALUES (?, ?, ?)",
            ((url, thread["patch"], line) for line in lines),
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
    matches = []
    seen = set()
    page = 1
    with (
        closing(Poe2HttpClient()) as client,
        closing(sqlite3.connect(cache / "notes.sqlite")) as db,
    ):
        db.execute(
            "CREATE TABLE IF NOT EXISTS posts (url TEXT PRIMARY KEY, published TEXT, fetched REAL)"
        )
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS changes USING fts5(url UNINDEXED, patch, body)"
        )
        while len(matches) < limit:
            url = _LISTING if page == 1 else f"{_LISTING}/page/{page}"
            html = client.get_text(
                url, headers={"Accept": "text/html"}, ttl_seconds=900, cache_dir=cache
            )
            threads = _threads(html)
            if not threads:
                raise ValueError(f"No patch threads found at {url}")
            for thread in threads:
                link = thread["url"]
                if link in seen or (since and thread["date"] and thread["date"] < since):
                    continue
                seen.add(link)
                title_match = query.casefold() in thread["title"].casefold()
                if by_patch and thread["patch"] != query:
                    continue
                if query or not thread["date"]:
                    _index_post(db, client, thread)
                if since and (not thread["date"] or thread["date"] < since):
                    continue
                changes = []
                if query:
                    changes = [
                        row[0]
                        for row in db.execute(
                            "SELECT body FROM changes WHERE url = ? AND changes MATCH ? "
                            "ORDER BY rowid",
                            (link, phrases),
                        )
                    ]
                if changes or title_match:
                    matches.append({**thread, "changes": changes})
            page += 1
            if not re.search(rf"/view-forum/2212/page/{page}\b", html):
                break
            if since and all(t["date"] and t["date"] < since for t in threads):
                break
    matches.sort(key=lambda row: row["date"] or "", reverse=True)
    results = matches[:limit]
    return {
        "query": query,
        "since": since,
        "source": _LISTING,
        "count": len(results),
        "results": results,
    }
