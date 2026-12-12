# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Resolve prose to named guide requirements without inventing a playable build."""

import re
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any, TypedDict

from poe2brain.knowledge.db import GamedataDB

_TOKEN = re.compile(r"[a-zA-Z0-9]+|[\u3400-\u9fff]")
_REVIEW = re.compile(
    r"\b(or|either|optional|alternative|instead|avoid|skip|never|without|not|don't)\b"
    r"|或|可选|可選|不要|不用|别|別",
    re.I,
)
_KIND = re.compile(r"\b(gem|skill|unique|keystone|notable|ascendancy)s?\b", re.I)
type Entity = tuple[str, str]


def _deletions(key: str) -> set[str]:
    return {key[:i] + key[i + 1 :] for i in range(len(key))} | {key}


@lru_cache(maxsize=1)
def _catalog() -> tuple[dict[str, set[Entity]], dict[str, set[str]], int, int]:
    with GamedataDB() as db:
        rows = db.query_all("""
            WITH catalog(kind, name, category) AS (
                SELECT 'gem', name, 'skill' FROM gems WHERE is_live_poe2
                UNION SELECT 'gem', name, 'base_item' FROM gems WHERE is_live_poe2
                UNION SELECT 'unique', name, 'unique' FROM uniques WHERE is_live_poe2
                UNION SELECT CASE WHEN is_keystone THEN 'keystone' ELSE 'notable' END,
                    name, 'passive' FROM passive_nodes WHERE is_keystone OR is_notable
                UNION SELECT 'ascendancy', en_name, category FROM entity_names
                    WHERE category='ascendancy'
            )
            SELECT DISTINCT kind, name, zh_name FROM catalog c LEFT JOIN entity_names e
                ON e.category=c.category AND e.en_name=c.name
        """)
    names = defaultdict(set)
    max_tokens = 0
    for kind, name, zh_name in rows:
        for alias in (name, zh_name):
            if alias:
                tokens = _TOKEN.findall(alias.casefold())
                names["".join(tokens)].add((kind, name))
                max_tokens = max(max_tokens, len(tokens))
    # A shared deletion identifies insertions, substitutions and transposed letters.
    near = defaultdict(set)
    for key in names:
        if len(key) >= 4:
            for variant in _deletions(key):
                near[variant].add(key)
    return names, near, max_tokens, max(map(len, names))


def _line_matches(line: str) -> list[dict[str, Any]]:
    names, near, max_tokens, max_chars = _catalog()
    tokens = list(_TOKEN.finditer(line))
    hints = {m[1].lower() for m in _KIND.finditer(line)}
    if "skill" in hints:
        hints.add("gem")
    spans = []
    for i in range(len(tokens)):
        key = ""
        for j in range(i, min(len(tokens), i + max_tokens)):
            if j > i and re.search(
                r"[,;:+/，。；：、]", line[tokens[j - 1].end() : tokens[j].start()]
            ):
                break
            key += tokens[j][0].lower()
            if len(key) > max_chars + 1:
                break
            if key in names:
                candidates = names[key]
                score = 1.0
            elif len(key) >= 5 or (len(key) == 4 and not key.isascii()):
                variants = {k for d in _deletions(key) for k in near.get(d, ())}
                # Do not create or change a support tier via fuzzy matching.
                variants = {k for k in variants if k != key + "i" and key != k + "i"}
                if not variants:
                    continue
                scores = {k: SequenceMatcher(None, key, k).ratio() for k in variants}
                score = max(scores.values())
                if score < 0.8:
                    continue
                candidates = {e for k in variants if scores[k] == score for e in names[k]}
            else:
                continue
            if len(candidates) > 1:
                candidates = {e for e in candidates if e[0] in hints} or candidates
            spans.append((score, i, j, candidates))

    # Exact names take precedence, then longest non-overlapping phrases.
    used = set()
    matches = []
    for score, i, j, candidates in sorted(spans, key=lambda s: (-s[0], s[1] - s[2], s[1])):
        span = range(i, j + 1)
        if used.isdisjoint(span):
            used.update(span)
            for kind, name in sorted(candidates):
                matches.append(
                    {
                        "kind": kind,
                        "name": name,
                        "confidence": round(score, 3),
                        "mention": line[tokens[i].start() : tokens[j].end()],
                        "ambiguous": len(candidates) > 1,
                    }
                )
    return matches


class GuideTextSpec(TypedDict):
    requirements: list[dict[str, Any]]
    ambiguous_lines: list[dict[str, Any]]


def parse_guide_text(text: str) -> GuideTextSpec:
    """Return a partial guide spec, retaining uncertain source lines for review."""
    if not text.strip():
        raise ValueError("Guide text cannot be empty.")
    requirements: dict[Entity, dict[str, Any]] = {}
    ambiguous = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        matches = _line_matches(line)
        if not matches or _REVIEW.search(line) or any(m["ambiguous"] for m in matches):
            ambiguous.append({"line": number, "text": line, "candidates": matches})
            continue
        for match in matches:
            entity = match["kind"], match["name"]
            if (
                entity not in requirements
                or requirements[entity]["confidence"] < match["confidence"]
            ):
                requirements[entity] = {**match, "line": number}
    return {"requirements": list(requirements.values()), "ambiguous_lines": ambiguous}
