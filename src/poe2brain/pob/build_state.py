# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Named PoB XML checkpoints and in-build tree and gear selections."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree as ET

from poe2brain.config import get_pob_slot_snapshot_path
from poe2brain.pob.slot_state import (
    build_diff,
    build_summary,
    ensure_pob_slot_loaded,
    save_pob_slot_snapshot,
    write_atomic,
)

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


def execute_pob_export(svc: BuildService, slot: str, fmt: str) -> dict[str, Any]:
    snapshot = get_pob_slot_snapshot_path(slot)
    if fmt in ("xml", "code") and snapshot.is_file():
        if snapshot.with_suffix(".source.json").is_file():
            ensure_pob_slot_loaded(svc, slot)
        exported = snapshot.read_text(encoding="utf-8")
        if fmt == "code":
            from poe2brain.pob.guide_xml import encode_pob2_xml_to_code

            exported = encode_pob2_xml_to_code(exported)
    else:
        ensure_pob_slot_loaded(svc, slot)
        exported = svc.export_build(slot=slot, fmt=fmt)
    return {"slot": slot, "format": fmt, "exported": exported}


def _apply_xml(svc: BuildService, slot: str, old: str, xml: str) -> None:
    svc.bridge.call("load_build_xml", {"slot": slot, "name": slot, "xml": xml})
    svc.bridge.push_undo_snapshot(slot, xml=old)


def execute_pob_checkpoint(
    svc: BuildService, slot: str, action: str, name: str | None = None, other: str | None = None
) -> dict[str, Any]:
    snapshot = get_pob_slot_snapshot_path(slot)
    path = snapshot.with_suffix(".checkpoints.json")
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    out: dict[str, Any] = {"slot": slot, "action": action}
    if action == "list":
        out["checkpoints"] = [
            {"name": key, "created_at": entry["created_at"], "stats": entry["stats"]}
            for key, entry in saved.items()
        ]
        return out
    if not name or not name.strip():
        raise ValueError("Provide a checkpoint name.")
    out["name"] = name
    if action == "diff":
        if not other:
            raise ValueError("Provide both checkpoint names.")
        for key in (name, other):
            if key not in saved:
                raise ValueError(f"No checkpoint {key!r} in slot {slot!r}.")
        out.update(other=other, diff=build_diff(saved[name], saved[other]))
        return out
    if action == "restore":
        if name not in saved:
            raise ValueError(f"No checkpoint {name!r} in slot {slot!r}.")
    elif action == "save":
        if name in saved:
            raise ValueError(f"Checkpoint {name!r} already exists in slot {slot!r}.")
    else:
        raise ValueError("Choose save, list, diff or restore.")
    ensure_pob_slot_loaded(svc, slot)
    current = snapshot.read_text(encoding="utf-8")
    now = datetime.now(UTC).isoformat(timespec="microseconds")
    tag = name if action == "save" else f"pre-restore-{now}"
    saved[tag] = {"created_at": now, "xml": current, **build_summary(svc, slot)}
    write_atomic(path, json.dumps(saved, ensure_ascii=False))
    if action == "restore":
        _apply_xml(svc, slot, current, saved[name]["xml"])
        save_pob_slot_snapshot(svc, slot, xml=saved[name]["xml"])
        out["pre_restore"] = tag
    out["stats"] = saved[name]["stats"]
    return out


def execute_pob_variant(
    svc: BuildService,
    slot: str,
    *,
    spec: str | None = None,
    itemset: str | None = None,
    target: str | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    if (spec is None) == (itemset is None):
        raise ValueError("Choose either spec or itemset.")
    action = spec or itemset
    if action not in ("list", "select", "copy"):
        raise ValueError("Choose list, select or copy.")
    ensure_pob_slot_loaded(svc, slot)
    current = get_pob_slot_snapshot_path(slot).read_text(encoding="utf-8")
    root = ET.fromstring(current)
    parent, child, attr = (
        ("Tree", "Spec", "activeSpec") if spec else ("Items", "ItemSet", "activeItemSet")
    )
    container = root.find(parent)
    # PoB numbers specs by position, but item set IDs need not be contiguous.
    entries = {
        i if spec else int(node.attrib["id"]): node
        for i, node in enumerate(container.findall(child), 1)
    }
    active = int(container.get(attr, "1"))
    out: dict[str, Any] = {"slot": slot, "action": action, "kind": "spec" if spec else "itemset"}
    if action != "list":
        if target is None and action == "copy":
            selected = active
        elif target and target.isdecimal() and int(target) in entries:
            selected = int(target)
        else:
            matches = [i for i, node in entries.items() if target and node.get("title") == target]
            if len(matches) != 1:
                raise ValueError(f"Unknown or ambiguous {child} {target!r}. Use an ID from list.")
            selected = matches[0]
        if action == "copy":
            if (
                not name
                or not name.strip()
                or any(n.get("title") == name for n in entries.values())
            ):
                raise ValueError(f"Provide a unique, nonempty {child} name.")
            new_id = max(entries) + 1
            clone = deepcopy(entries[selected])
            clone.set("title", name)
            if itemset:
                clone.set("id", str(new_id))
            container.append(clone)
            entries[new_id] = clone
            out["copied_id"] = new_id
        else:
            active = selected
            container.set(attr, str(active))
        _apply_xml(svc, slot, current, ET.tostring(root, encoding="unicode"))
        save_pob_slot_snapshot(svc, slot)
    out["active_id"] = active
    out["entries"] = [
        {"id": i, "name": node.get("title"), "active": i == active} for i, node in entries.items()
    ]
    return out
