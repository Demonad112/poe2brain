# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Compute shopping preferences without replacing the caller's loaded build."""

from __future__ import annotations

from typing import Any

from poe2brain.pob.bridge import Pob2Bridge
from poe2brain.pob.service import BuildService
from poe2brain.pob.slots import ARMOUR_SLOTS, JEWELLERY_SLOTS
from poe2brain.trade.ee2_bundle import EE2Bundle
from poe2brain.trade.item_parser import resolve_slot_or_category


def build_preferences(source: str, category: str | None, bundle: EE2Bundle) -> dict[str, Any]:
    """Use PoB2's marginal gains for the equipped slot, with explicit deficit bonuses."""
    if category and category.startswith("weapon."):
        slot = "Weapon 1"
    elif category in ("armour.shield", "armour.quiver", "armour.focus", "armour.buckler"):
        slot = "Weapon 2"
    else:
        slot = next(
            (
                s
                for s in (*ARMOUR_SLOTS, *JEWELLERY_SLOTS)
                if resolve_slot_or_category(s) == category
            ),
            None,
        )
    if not slot or not category:
        raise ValueError("from_build requires an equipment category, base or slot preset.")
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        character = service.load_build(source)
        raw = service.inspect_build()["raw_pob_stats"]
        measured = service.compute_slot_trade_weights(slot, metric="balanced")

    gaps = {
        element: raw.get(f"Missing{element}Resist")
        for element in ("Fire", "Cold", "Lightning", "Chaos")
        if element != "Chaos" or not raw.get("ChaosInoculation")
    }
    weights: dict[str, float] = {}
    # Scale each resistance point by the current shortfall, up to 4x. Do not also
    # weight individual resistance suffixes already included by these pseudos.
    if not category.startswith("weapon."):
        for element, gap in gaps.items():
            if gap is not None and gap > 0:
                weights[f"pseudo.pseudo_total_{element.lower()}_resistance"] = round(
                    min(100, gap) / 25, 4
                )
    free = raw.get("SpiritUnreserved") if raw.get("SpiritCalculated") else None
    deficit = max(0, -free) if free is not None else None
    if deficit and category in ("armour.chest", "accessory.amulet"):
        weights["explicit:spirit"] = round(min(100, deficit) / 20, 4)
    known = {tid for _, tid, _ in bundle.official_stats_flat}
    for entry in measured.weights:
        if entry.weight <= 0 or entry.stat_id not in known:
            continue
        if "Resistance" in entry.stat_label and "Penetrate" not in entry.stat_label:
            continue
        if "Spirit" in entry.stat_label and "explicit:spirit" in weights:
            continue
        weights[entry.stat_id] = entry.weight
        if len(weights) >= 10:
            break
    if not weights:
        raise ValueError(f"No positive PoB2 trade weights for {slot}. Check the selected build.")
    # Trade2 excludes jewellery and quivers entirely for an attribute range,
    # even a maximum. These bases have no attribute requirements.
    has_attributes = slot not in JEWELLERY_SLOTS and category != "armour.quiver"
    return {
        "slot": slot,
        "skill": character.main_skill,
        "damage_type": raw.get("MainHitDamageType"),
        "missing_resistance": gaps,
        "spirit_deficit": deficit,
        "max_level": character.level,
        "max_str": raw.get("Str") if has_attributes else None,
        "max_dex": raw.get("Dex") if has_attributes else None,
        "max_int": raw.get("Int") if has_attributes else None,
        "min_spirit": deficit if deficit and category == "weapon.sceptre" else None,
        "min_pdps": measured.equipped_physical_dps
        if category.startswith("weapon.") and raw.get("MainHitDamageType") == "Physical"
        else None,
        "weights": weights,
    }
