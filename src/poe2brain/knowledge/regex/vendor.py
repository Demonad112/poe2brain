# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from poe2brain.knowledge.db import GamedataDB
from poe2brain.knowledge.regex.builder import build_poe2_regex
from poe2brain.knowledge.regex.catalog import get_mod_catalog, resolve_item_classes
from poe2brain.knowledge.regex.syntax import (
    _STANDARD_TOOLTIP_BOILERPLATE,
    POE2_COMPACT_REGEX_MAX_CHARS,
    compile_minimal_stash_regex,
)
from poe2brain.pob.slots import normalize_slot_name

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


def _needs(build: dict[str, Any], db: GamedataDB) -> dict[str, str]:
    raw = build["raw_pob_stats"]
    needs = {}
    for element in ("Fire", "Cold", "Lightning", "Chaos"):
        gap = raw.get(f"Missing{element}Resist")
        if gap and not (element == "Chaos" and raw.get("ChaosInoculation")):
            needs[f"to {element} Resistance"] = f"{gap:g}% below cap"
    for attr in ("Strength", "Dexterity", "Intelligence"):
        have, need = raw.get(attr[:3]), raw.get("Req" + attr[:3])
        if have is not None and need is not None and need > have:
            needs[f"to {attr}"] = f"Gem or gear requirement short by {need - have:g}"
    needs["increased Movement Speed"] = "Boot mobility"
    if raw["Life"] > 1 and not raw.get("ChaosInoculation"):
        needs["maximum Life"] = "Life pool"
    if raw["EnergyShield"] > 0 and not raw.get("EnergyShieldProtectsMana"):
        needs["maximum Energy Shield"] = "Energy shield pool"
        needs["increased Energy Shield"] = "Local energy shield scaling"

    skill = build["stats"].main_skill
    gem_id = next(
        (
            gem["gemId"]
            for group in build["skills"]["socketGroups"]
            if group["index"] == raw.get("CalculatedSkillGroup")
            for gem in group["gems"]
            if gem["name"] == skill
        ),
        None,
    )
    gem = db.query_one(
        "SELECT tags_json FROM gems WHERE name=? AND gem_kind='active' "
        "ORDER BY id=? DESC, is_live_poe2 DESC, id LIMIT 1",
        (skill, gem_id),
    )
    tags = set(json.loads(gem["tags_json"])) if gem else set()
    for kind in ("Physical", "Cold", "Fire", "Lightning", "Chaos"):
        if kind == raw.get("MainHitDamageType") or kind.lower() in tags:
            needs[f"{kind} Damage"] = f"{skill} damage"
            if "spell" in tags:
                needs[f"Level of all {kind} Spell Skills"] = f"{skill} levels"
    for tag in sorted(tags & {"attack", "melee", "minion", "spell", "projectile", "trap"}):
        needs[f"Level of all {tag.title()} Skills"] = f"{skill} levels"
    return needs


def build_vendor_regex(
    svc: BuildService,
    build: dict[str, Any],
    db: GamedataDB,
    *,
    slot: str,
    equip_slot: str | None,
    max_chars: int,
    test_items: Sequence[str] | None,
) -> dict[str, Any]:
    needs = _needs(build, db)
    if equip_slot:
        equip_slot = normalize_slot_name(equip_slot)
    # Compare typical roll gains across units, retaining the best slot per need.
    slots = [equip_slot] if equip_slot else ["Boots", "Amulet", "Weapon 1", "Ring 1"]
    gains: dict[str, float] = {}
    weights_by_need: dict[str, float] = {}
    for target in slots:
        weights = svc.compute_slot_trade_weights(target, build_slot=slot, metric="balanced")
        for stat in weights.weights:
            if stat.weight <= 0:
                continue
            gain = stat.weight
            if stat.roll_min is not None and stat.roll_max is not None:
                gain *= (stat.roll_min + stat.roll_max) / 2
            for label in needs:
                if label.lower() in stat.stat_label.lower() and gain > gains.get(label, 0):
                    gains[label] = round(gain, 5)
                    weights_by_need[label] = stat.weight

    catalog = get_mod_catalog(db)
    classes = []
    if equip_slot:
        key = equip_slot.split()[0] if equip_slot.startswith("Ring ") else equip_slot
        if key.startswith("Weapon "):
            key = next((i["type"] for i in build["items"] if i["slot"] == equip_slot), "")
        classes, slugs = resolve_item_classes([key])
        if key.startswith(("One Hand ", "Two Hand ")):
            classes, slugs = resolve_item_classes([key + "s"])
        if key == "Shield":
            classes = ["Tower Shields", "Crest Shields", "Targes"]
        if not slugs:
            raise ValueError(f"No vendor item class for {equip_slot}.")
    else:
        slugs = catalog.slugs_for_domain("vendor")
    available = {row.stat_text.lower() for row in catalog.rows_for_slugs(slugs)}
    all_mods = {
        row.stat_text.lower() for row in catalog.rows_for_slugs(catalog.slugs_for_domain("vendor"))
    }
    entries = []
    excluded = []
    for label in sorted(needs, key=lambda k: -gains.get(k, 0)):
        entry = {
            "label": label,
            "reason": needs[label],
            "weight": weights_by_need.get(label),
            "score": gains.get(label),
        }
        if not any(label.lower() in line for line in available):
            excluded.append({**entry, "reason": "Unavailable in the selected normal mod pool"})
            continue
        negatives = [line for line in all_mods if label.lower() not in line]
        token = compile_minimal_stash_regex(
            label, [(label, [label])], [*_STANDARD_TOOLTIP_BOILERPLATE, *negatives]
        ).tokens[0]
        entries.append({**entry, "pattern": token})

    limit = min(max_chars, POE2_COMPACT_REGEX_MAX_CHARS)
    result = build_poe2_regex(
        domain="vendor",
        item_class=classes,
        max_chars=limit,
        db=db,
        test_items=test_items,
        any_match=[f"re:{e['pattern']}" for e in entries],
    )
    packed = {
        token
        for clause in result.clauses
        if clause.kind == "any"
        for token in clause.pattern.split("|")
    }
    included = []
    for entry in entries:
        if entry["pattern"] in packed:
            included.append(entry)
        else:
            excluded.append({**entry, "reason": f"Outside the {limit}-character budget"})
    return {
        **result.model_dump(mode="json", exclude_none=True),
        "slot": slot,
        "equip_slot": equip_slot,
        "included": included,
        "excluded": excluded,
    }
