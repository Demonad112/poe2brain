# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Measure individual equipped modifier lines against the unchanged PoB build."""

from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import TYPE_CHECKING, Any

from poe2brain.knowledge.db import GamedataDB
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

_MAX_EVALUATIONS = 80
_GAPS = tuple("Missing" + key for key in _RESISTS)
_METRICS = ("CombinedDPS", "TotalEHP", *_GAPS)
_FIELDS = [*_METRICS, *_ATTRIBUTES, *("Req" + key for key in _ATTRIBUTES)]


def _max_roll(db: GamedataDB, base: str, mod: ParsedMod) -> str | None:
    """Stay within the matched base, pool, side and mod type, including hybrid lines."""
    from poe2brain.cli._fast_trade import (
        _get_tier_regexes,
        _normalize_mod_template_and_bounds,
        _pool_priority,
    )

    template, values = _normalize_mod_template_and_bounds(mod.raw_text)
    rows = db.query_all(
        """
        SELECT best.source_pool, best.display_tier, best.stat_text FROM mod_tiers current
        JOIN mod_tiers best USING (base_group_slug, source_pool, affix_side, mod_type)
        WHERE current.base_group_slug = (
            SELECT poe2db_slug FROM base_items WHERE name = ? COLLATE NOCASE
            ORDER BY is_live_poe2 DESC LIMIT 1
        ) AND current.source_pool IN ('normal','essence','perfect_essence','desecrated','veiled')
          AND current.affix_side = ?
          AND current.affix_name = ? AND current.display_tier = ?
        ORDER BY best.display_tier
        """,
        (base, mod.affix_side, mod.affix_name, mod.display_tier),
    )
    # The best available tier for a specific base and mod type can be numbered above 1.
    for row in sorted(rows, key=lambda r: _pool_priority(r["source_pool"], mod.domain)):
        for line in re.split(r"[;\n]", row["stat_text"]):
            target, bounds = _normalize_mod_template_and_bounds(line)
            if (
                target == template
                and bounds
                and all(high >= value for (_, high), (_, value) in zip(bounds, values, strict=True))
            ):
                return _get_tier_regexes()["range_paren"].sub(r"\g<hi>", line.strip())
    return None


def _item_lines(
    db: GamedataDB, item: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[tuple[int, dict[str, Any], str, str]]]:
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
    first_upgrade = True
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
            "max_roll": None,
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
        candidates.append((1, row, "removal_delta", removed))
        if mod and row["display_tier"] is not None:
            best = _max_roll(db, item["baseName"], mod)
            row["max_roll"] = best
            if best and best != text:
                variant = raw.splitlines()
                variant[position] = variant[position].removesuffix(original) + best
                priority = 1 if first_upgrade else 2
                candidates.append((priority, row, "max_roll_delta", "\n".join(variant)))
                first_upgrade = False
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
    with GamedataDB(auto_sync=False) as db:
        for item in gear:
            lines, candidates = _item_lines(db, item)
            items.append({"equipment_slot": item["slot"], "name": item["name"], "lines": lines})
            for priority, row, key, text in candidates:
                payload = {"targetSlot": item["slot"], "itemText": text}
                jobs.append((priority, row, key, payload))

    # Share the budget across slots. Include one upgrade per item alongside
    # removals before spending the remaining budget on further upgrades.
    jobs.sort(key=lambda job: (job[0], job[1]["group"] == "rune", job[1]["index"]))
    selected = jobs[:_MAX_EVALUATIONS]
    if selected:
        batch = service.bridge.call(
            "diff_items_batch",
            {"slot": slot, "items": [job[3] for job in selected], "fields": _FIELDS},
        )
        for (_, row, key, _), result in zip(selected, batch["results"], strict=True):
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
        "evaluations": len(selected),
        "skipped_by_limit": len(jobs) - len(selected),
        "items": items,
    }
