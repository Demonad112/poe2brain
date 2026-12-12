# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Immutable local PoB2 guides and revision comparisons."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree

from poe2brain.config import get_cache_dir, get_game_realm

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


def _directory(name: str) -> Path:
    if not re.fullmatch(r"[\w -][\w .-]*", name) or name != name.strip(" ."):
        raise ValueError("Guide names accept letters, digits, spaces, dots, _ and -.")
    return get_cache_dir() / "guides" / name


def _revisions(directory: Path) -> list[int]:
    return sorted(
        int(path.parent.name)
        for path in directory.glob("*/guide.json")
        if path.parent.name.isdecimal() and path.with_suffix(".html").is_file()
    )


def save_guide(
    svc: BuildService,
    slot: str,
    name: str,
    notes: str | None,
    craft: dict[str, Any] | None,
) -> dict[str, Any]:
    from poe2brain.pob.learning_html import grade_gear, render_learning_html

    directory = _directory(name)
    revision = max(_revisions(directory), default=0) + 1
    steps = None
    if craft is not None:
        steps = craft.get("policy_steps", craft.get("steps"))
        if not isinstance(steps, list) or not all(isinstance(s, str | dict) for s in steps):
            raise ValueError("Use policy_steps or steps containing strings or objects.")
    summary = svc.inspect_build(slot, include_item_raw=True)
    pack = json.loads(svc.export_build(slot, fmt="ggg_build_pack", name=name))
    tree = ElementTree.fromstring(svc.export_build(slot, fmt="xml")).find("Tree")
    url = tree.findtext(f"Spec[{tree.attrib['activeSpec']}]/URL")
    raw = summary["raw_pob_stats"]
    stats = {
        key: raw.get(key)
        for key in (
            "EffectiveDPS",
            "FullDPS",
            "TotalEHP",
            "Life",
            "EnergyShield",
            "Mana",
            "Armour",
            "Evasion",
            "FireResist",
            "ColdResist",
            "LightningResist",
            "ChaosResist",
        )
    }
    for key in ("Spirit", "SpiritReserved", "SpiritUnreserved"):
        stats[key] = raw.get(key) if raw.get("SpiritCalculated") else None
    metadata = {
        "name": name,
        "revision": revision,
        "slot": slot,
        "realm": get_game_realm(),
        "saved_at": datetime.now(UTC).isoformat(),
    }
    guide = {
        "schema_version": 1,
        **metadata,
        "character": summary["character"],
        "skills": summary["skills"]["socketGroups"],
        "gear": summary["items"],
        "passives": summary["tree"],
        "tree_url": url.strip() if url else None,
        "stats": stats,
        "milestones": pack["milestones"],
        "craft_steps": steps,
        "notes": notes,
    }
    html = render_learning_html(
        svc.audit_build(slot=slot), summary, grade_gear(summary["items"]), pack, guide=guide
    )
    target = directory / str(revision)
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as tmp:
        (Path(tmp) / "guide.json").write_text(
            json.dumps(guide, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (Path(tmp) / "guide.html").write_text(html, encoding="utf-8")
        Path(tmp).rename(target)
    return {
        **metadata,
        "json_path": str(target / "guide.json"),
        "html_path": str(target / "guide.html"),
    }


def _changes(before: dict, after: dict) -> dict:
    return {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in sorted(before.keys() | after.keys())
        if before.get(key) != after.get(key)
    }


def _diff(before: dict, after: dict) -> dict:
    def indexed(guide: dict, field: str, key: str) -> dict:
        return {str(row[key]): row for row in guide[field]}

    old, new = before["passives"], after["passives"]
    a, b = set(old["allocatedNodeIds"]), set(new["allocatedNodeIds"])
    return {
        "name": after["name"],
        "from_revision": before["revision"],
        "to_revision": after["revision"],
        "skills": _changes(indexed(before, "skills", "index"), indexed(after, "skills", "index")),
        "gear": _changes(indexed(before, "gear", "slot"), indexed(after, "gear", "slot")),
        "passives": {
            "added": sorted(b - a),
            "removed": sorted(a - b),
            "weapon_sets": _changes(
                {k: v for k, v in old.items() if k.startswith("weaponSet")},
                {k: v for k, v in new.items() if k.startswith("weaponSet")},
            ),
        },
        "stats": _changes(before["stats"], after["stats"]),
    }


def read_guide(
    action: str,
    name: str | None = None,
    *,
    revision: int | None = None,
    diff: int | None = None,
    out: Path | None = None,
) -> dict[str, Any]:
    if action == "list" and name is None:
        root = get_cache_dir() / "guides"
        return {
            "guides": [
                {"name": d.name, "revisions": revs}
                for d in sorted(root.glob("*"))
                if (revs := _revisions(d))
            ]
        }
    if not name:
        raise ValueError("A guide name is required.")
    directory = _directory(name)
    revs = _revisions(directory)
    if action == "list":
        return {"name": name, "revisions": revs}
    if not revs:
        raise ValueError(f"No saved guide named {name!r}.")

    def path(number: int) -> Path:
        if number not in revs:
            raise ValueError(f"No revision {number} for {name!r}.")
        return directory / str(number) / "guide.json"

    if action == "diff":
        if revision is None and len(revs) < 2:
            raise ValueError("Save at least two revisions to compare.")
        first = revs[-2] if revision is None else revision
        last = revs[-1] if diff is None else diff
        return _diff(json.loads(path(first).read_bytes()), json.loads(path(last).read_bytes()))
    current = revs[-1] if revision is None else revision
    source = path(current)
    if out is not None:
        suffix = out.suffix.lower()
        if suffix not in {".json", ".html"}:
            raise ValueError("Choose an .html or .json output file.")
        data = source.with_suffix(suffix).read_bytes()
        with out.open("xb") as dest:
            dest.write(data)
        return {"name": name, "revision": current, "out": str(out)}
    if action == "html":
        return {
            "name": name,
            "revision": current,
            "exported": source.with_suffix(".html").read_text(encoding="utf-8"),
        }
    return json.loads(source.read_bytes())
