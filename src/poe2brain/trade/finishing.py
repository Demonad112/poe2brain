# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""One-craft upgrade costs on the actual Trade2 base and occupied affix families."""

from __future__ import annotations

import math
from itertools import product
from typing import Any

from poe2brain.crafting.auto_target import _normalize_pattern
from poe2brain.crafting.mdp_solver import PriceBook
from poe2brain.crafting.pool import LeverEntry, ModPoolEngine, _extract_all_roll_bounds
from poe2brain.models.items import ItemRarity, ModDomain, ParsedItem


def _roll_fraction(text: str, bounds: dict[str, float]) -> float | None:
    """Trade2 compares the average for paired flat damage rolls."""
    rolls = _extract_all_roll_bounds(text)
    low = bounds.get("min", -math.inf)
    high = bounds.get("max", math.inf)
    if not bounds:
        return 1.0
    minimum = sum(a for a, _ in rolls) / len(rolls)
    maximum = sum(b for _, b in rolls) / len(rolls)
    if minimum > high or maximum < low:
        return 0.0
    if low <= minimum and maximum <= high:
        return 1.0
    if not all(a.is_integer() and b.is_integer() for a, b in rolls):
        return None
    ranges = [range(int(a), int(b) + 1) for a, b in rolls]
    return sum(low <= sum(r) / len(r) <= high for r in product(*ranges)) / math.prod(
        map(len, ranges)
    )


def finishing_options(
    engine: ModPoolEngine,
    prices: PriceBook,
    item: ParsedItem,
    label: str,
    bounds: dict[str, float],
    side: str,
    retained: set[str],
) -> tuple[list[dict[str, Any]], str | None]:
    if item.item_level is None:
        return [], "Missing item level"
    if (
        item.corrupted
        or item.sanctified
        or item.mirrored
        or not item.identified
        or item.rarity not in (ItemRarity.RARE, ItemRarity.MAGIC)
    ):
        return [], "Item cannot be finished"
    try:
        state = engine.parse_state_from_item(item)
    except ValueError as exc:
        return [], str(exc)
    if any(m.mod_id.startswith("Unknown_") for m in state.mods) or any(
        m.domain == ModDomain.CRAFTED for m in item.mods
    ):
        return [], "Unresolved existing affix"
    if not (state.has_open_prefix() if side == "prefix" else state.has_open_suffix()):
        return [], f"No open {side}"
    pattern = _normalize_pattern(label)
    if any(_normalize_pattern(m.stat_text) == pattern for m in state.mods):
        return [], "Target family already present"

    # Removal essences must preserve every remaining search requirement.
    protected = {m.mod_id for m in state.mods if _normalize_pattern(m.stat_text) in retained}
    if not retained.issubset({_normalize_pattern(m.stat_text) for m in state.mods}):
        protected = {m.mod_id for m in state.mods}

    options = []

    def add(lever: LeverEntry, probability: float, collateral: float) -> None:
        if probability <= 0:
            return
        unit = prices.price_of(lever)
        options.append(
            {
                "lever": lever.name,
                "hit_probability": probability,
                "collateral_remove_probability": collateral,
                "unit_price_exalted": unit,
                "expected_finish_exalted": unit / probability if unit is not None else None,
            }
        )

    if item.rarity == ItemRarity.RARE:
        exalt = engine.resolve_lever("Exalted Orb")
        probability = 0.0
        for mod in engine.get_mod_tiers(state.base.poe2db_slug, "normal"):
            if mod.affix_side == side and _normalize_pattern(mod.stat_text) == pattern:
                odds = engine.evaluate_action(state, {mod.mod_id}, exalt.name)
                if odds.hit_probability:
                    fraction = _roll_fraction(mod.stat_text, bounds)
                    if fraction is None:
                        return [], "Unknown increment for a partial decimal roll"
                    probability += odds.hit_probability * fraction
        add(exalt, probability, 0.0)

    for category in ("essence", "perfect_or_corrupted_essence"):
        for lever in engine.list_levers(category):
            spec = engine.kernel.operator_for(lever)
            if spec is None or item.rarity not in spec.allowed_rarities:
                continue
            if spec.max_item_level is not None and state.ilvl > spec.max_item_level:
                continue
            forced = engine._lookup_forced_mod_entry(state.base, lever)
            if (
                not forced
                or forced.affix_side != side
                or _normalize_pattern(forced.stat_text) != pattern
            ):
                continue
            odds = engine.evaluate_action(
                state, {forced.mod_id}, lever.name, protected_mod_ids=protected
            )
            fraction = _roll_fraction(forced.stat_text, bounds)
            if fraction is not None:
                add(lever, odds.hit_probability * fraction, odds.collateral_remove_probability)
    options.sort(key=lambda o: o["expected_finish_exalted"] or math.inf)
    return options, None if options else "No eligible craft reaches this roll"
