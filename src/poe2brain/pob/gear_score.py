# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Measure individual equipped modifier lines against the unchanged PoB build."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import TYPE_CHECKING, Any

from poe2brain.pob.ablate import _extract_ablatable_affixes_detailed
from poe2brain.pob.slots import normalize_slot_name
from poe2brain.pob.upgrades import (
    _ATTRIBUTES,
    _RESISTS,
    _balanced_gain,
    _mod_fit,
    _parse_pob_item_mods,
)

if TYPE_CHECKING:
    from poe2brain.models.items import ParsedMod
    from poe2brain.pob.service import BuildService

_MAX_LINES = 80
_GAPS = tuple("Missing" + key for key in _RESISTS)
_METRICS = ("CombinedDPS", "TotalEHP", *_GAPS)
_FIELDS = [*_METRICS, *_ATTRIBUTES, *("Req" + key for key in _ATTRIBUTES)]


def _item_lines(
    item: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], str, str | None]]]:
    raw = item["raw"]
    affixes = _extract_ablatable_affixes_detailed(raw)
    rolled = item.get("rolledLines", {})
    fit_text = raw.splitlines()
    for index, _, text, _, position, _ in affixes:
        if str(index) in rolled:
            fit_text[position] = fit_text[position].removesuffix(text) + rolled[str(index)]
    parsed = _parse_pob_item_mods("\n".join(fit_text))
    mods: dict[str, deque[ParsedMod]] = defaultdict(deque)
    if parsed:
        for mod in parsed.mods:
            mods[mod.raw_text].append(mod)

    lines, candidates = [], []
    for index, group, original, removed, position, _ in affixes:
        text = rolled.get(str(index), original)
        mod = mods[text].popleft() if mods[text] else None
        fit = _mod_fit(mod) if mod else {}
        row = {
            "index": index,
            "group": group,
            "text": text,
            "display_tier": fit.get("display_tier"),
            "roll_percentile": fit.get("roll_percentile"),
            "max_roll": fit.get("max_roll"),
            "removal_delta": None,
            "max_roll_delta": None,
            "score": None,
            "must_not_remove": None,
            "requirements": None,
            "weakest": False,
        }
        lines.append(row)
        if index in item.get("unmodeledLines", ()):
            continue
        if group == "rune":
            # PoB regenerates deleted rune lines from socket names on import.
            variant = raw.splitlines()
            variant[position] = "{disabled}" + variant[position]
            removed = "\n".join(variant)
        upgraded = None
        best = row["max_roll"]
        if best and best != text:
            variant = raw.splitlines()
            variant[position] = variant[position].removesuffix(original) + best
            upgraded = "\n".join(variant)
        candidates.append((row, removed, upgraded))
    return lines, candidates


def requirement_losses(
    before: dict[str, Any], after: dict[str, Any]
) -> tuple[dict[str, float], bool | None]:
    """Find new or worsened resistance and attribute deficits for a PoB comparison."""
    delta = {
        k: after[k] - before[k] if before[k] is not None and after[k] is not None else None
        for k in _GAPS
    }
    # Protect only deficits introduced or worsened by this removal.
    needs = {k: delta[k] for k in _GAPS if delta[k] is not None and delta[k] > 0}
    unknown = any(delta[k] is None for k in _GAPS)
    for attr in _ATTRIBUTES:
        req = "Req" + attr
        # PoB omits ReqStr/Dex/Int when no source requires that attribute.
        if after[req] is None:
            continue
        if after[attr] is None or (before[req] is not None and before[attr] is None):
            unknown = True
            continue
        previous = max(0, before[req] - before[attr]) if before[req] is not None else 0
        loss = after[req] - after[attr] - previous
        if loss > 0:
            needs[attr] = loss
    return needs, None if unknown and not needs else bool(needs)


def _measure(row: dict[str, Any], key: str, result: dict[str, Any]) -> None:
    if not result["ok"]:
        return
    before, after = result["before"], result["after"]
    delta = {
        k: after[k] - before[k] if before[k] is not None and after[k] is not None else None
        for k in _METRICS
    }
    row[key] = delta
    if key != "removal_delta":
        return

    if row["max_roll"] == row["text"]:
        row["max_roll_delta"] = {
            k: before[k] - before[k] if before[k] is not None else None for k in _METRICS
        }

    row["requirements"], row["must_not_remove"] = requirement_losses(before, after)
    if None in delta.values():
        return
    losses = []
    for stat in ("CombinedDPS", "TotalEHP"):
        if before[stat] == 0 and delta[stat] != 0:
            return
        losses.append(-100 * delta[stat] / before[stat] if before[stat] else 0)
    resist = sum(delta[k] * (0.25 if k == "MissingChaosResist" else 0.35) for k in _GAPS)
    row["score"] = round(_balanced_gain(*losses, resist), 6)


def execute_gear_score(
    service: BuildService, *, slot: str = "main", equip_slot: str | None = None
) -> dict[str, Any]:
    """Rank by balanced loss on removal. All deltas are variant minus equipped."""
    gear = service.inspect_build(slot, include_item_raw=True)["items"]
    if equip_slot is not None:
        target = normalize_slot_name(equip_slot).casefold()
        gear = [item for item in gear if item["slot"].casefold() == target]
        if not gear:
            raise ValueError(f"Slot {slot!r} has no equipped item in {equip_slot!r}.")

    items, jobs = [], []
    for item in gear:
        lines, candidates = _item_lines(item)
        items.append({"equipment_slot": item["slot"], "name": item["name"], "lines": lines})
        for row, removed, upgraded in candidates:
            jobs.append((row, item["slot"], removed, upgraded))

    # Share the line budget across slots, with explicit affixes ahead of implicits.
    # A second batch measures only distinct top rolls for successfully removed lines.
    jobs.sort(
        key=lambda job: (
            job[0]["group"] in {"implicit", "rune", "enchant"},
            job[0]["group"] == "rune",
            job[0]["index"],
        )
    )
    selected = jobs[:_MAX_LINES]
    evaluations = 0
    for key in ("removal_delta", "max_roll_delta"):
        if key == "removal_delta":
            variants = [(row, target, removed) for row, target, removed, _ in selected]
        else:
            variants = [
                (row, target, upgraded)
                for row, target, _, upgraded in selected
                if upgraded is not None and row["removal_delta"] is not None
            ]
        if not variants:
            continue
        payload = [{"targetSlot": target, "itemText": text} for _, target, text in variants]
        batch = service.bridge.call(
            "diff_items_batch",
            {"slot": slot, "items": payload, "fields": _FIELDS},
        )
        evaluations += len(variants)
        for (row, _, _), result in zip(variants, batch["results"], strict=True):
            _measure(row, key, result)

    for item in items:
        lines = item["lines"]
        lines.sort(key=lambda row: (row["score"] is None, -row["score"] if row["score"] else 0))
        for row in reversed(lines):
            if row["score"] is not None and row["must_not_remove"] is False:
                row["weakest"] = True
                break
    return {
        "slot": slot,
        "evaluations": evaluations,
        "skipped_by_limit": sum(1 + (j[3] is not None) for j in jobs) - evaluations,
        "items": items,
    }
