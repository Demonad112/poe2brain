# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Read-only encounter checks using the local knowledge catalog and PoB2."""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING, Any

from poe2brain.knowledge.inspectors.companions import pinnacle_encounter
from poe2brain.pob.hc_audit import SLAM_MAX_HIT_TARGET, ZAROKH_PHYS_TARGET

if TYPE_CHECKING:
    from poe2brain.knowledge.db import GamedataDB
    from poe2brain.models.builds import BuildStats, TrialReadinessReport
    from poe2brain.pob.service import BuildService


def _max_hits(stats: BuildStats) -> dict[str, float | None]:
    return {
        "physical": stats.phys_max_hit or None,
        "fire": stats.fire_max_hit or None,
        "cold": stats.cold_max_hit or None,
        "lightning": stats.lightning_max_hit or None,
        "chaos": stats.chaos_max_hit or None,
    }


def _survives(size: float | None, limit: float | None, immune: bool) -> bool | None:
    if size is None:
        return None
    if immune:
        return True
    return size < limit if limit is not None else None


def _passive_fix(
    service: BuildService, slot: str, kind: str, current: float, target: float
) -> dict[str, Any] | None:
    """Minimize points among PoB's ranked notable paths. Show partial progress separately."""
    with service._scratch_slot(slot, prefix="boss", dewater=True, restore_slot=slot) as probe:
        paths = service.rank_passive_upgrades(slot=probe, stat=f"{kind.title()}MaximumHitTaken")
        # Verify projected successes cheapest-first. For unreachable targets verify the
        # strongest improvement instead of repeating every unsuccessful path in what-if.
        candidates = [p for p in paths if current + p.full_path_delta >= target]
        candidates.sort(key=lambda n: (len(n.path_node_ids), -n.full_path_delta))
        if paths and not candidates:
            candidates = [max(paths, key=lambda n: n.full_path_delta)]
        best = None
        for node in candidates:
            result = service.what_if(slot=probe, alloc_node_ids=node.path_node_ids)
            before = _max_hits(result.baseline_stats)[kind]
            after = _max_hits(result.after_stats)[kind]
            if after is None or before is None or after <= before:
                continue
            if best is None or after > best["after"]:
                best = {
                    "notable": node.name,
                    "path_node_ids": node.path_node_ids,
                    "points": len(node.path_node_ids),
                    "before": before,
                    "after": after,
                    "meets_target": after >= target,
                }
            if after >= target:
                break
        return best


def _resolve_boss(service: BuildService, name: str) -> dict[str, Any]:
    spec = pinnacle_encounter(name)
    if spec:
        return spec
    query = name.strip().casefold().removeprefix("the ")
    maps = service.bridge.call("map_bosses", {})
    matches = [boss for boss in maps if query == boss.casefold().removeprefix("the ")]
    if not matches:
        matches = [
            boss for boss in maps if boss.casefold().removeprefix("the ").startswith(query + ",")
        ]
    if len(matches) != 1:
        raise LookupError(f"Expected one PoE2 pinnacle or map boss for {name!r}. Matches {matches}")
    boss = matches[0]
    return {"name": boss, "encounter": ", ".join(sorted(set(maps[boss])))}


def boss_check(
    service: BuildService,
    slot: str,
    boss: str,
    stats: BuildStats,
    trials: TrialReadinessReport | None = None,
) -> dict[str, Any]:
    spec = _resolve_boss(service, boss)
    limits = _max_hits(stats)
    life = spec.get("life")
    dps = stats.effective_dps or None
    hits = []
    for attack, kind, size in spec.get("hits", ()):
        survives = _survives(size, limits[kind], kind == "chaos" and stats.chaos_immune)
        hits.append(
            {
                "name": attack,
                "damage_type": kind,
                "base_hit": size,
                "max_hit_taken": limits[kind],
                "survives": survives,
                "fix": _passive_fix(service, slot, kind, limits[kind], math.floor(size) + 1)
                if survives is False
                else None,
            }
        )
    verdict = None
    if any(hit["survives"] is False for hit in hits):
        verdict = "lethal"
    elif hits and all(hit["survives"] for hit in hits):
        verdict = "survives_known_hits"

    benchmark = None
    key = spec.get("boss_key")
    trial_verdict = None
    if trials and key == "zarokh":
        trial_verdict = trials.sekhema_zarokh.verdict
    elif trials and key == "trialmaster":
        trial_verdict = trials.trial_of_chaos.verdict
    if key in ("arbiter_of_ash", "xesht", "trialmaster", "zarokh"):
        target = ZAROKH_PHYS_TARGET if key == "zarokh" else SLAM_MAX_HIT_TARGET
        physical = limits["physical"]
        meets = physical >= target if physical is not None else None
        benchmark = {
            "damage_type": "physical",
            "target": target,
            "meets_target": meets,
            "fix": _passive_fix(service, slot, "physical", physical, target)
            if meets is False
            else None,
        }
    return {
        "slot": slot,
        "boss": spec["name"],
        "encounter": spec["encounter"],
        "verdict": verdict,
        "boss_life": life,
        "sustainable_pinnacle_dps": dps,
        "time_to_kill_seconds": life / dps if life and dps else None,
        "max_hits": limits,
        "chaos_immune": stats.chaos_immune,
        "hits": hits or None,
        "hc_slam_benchmark": benchmark,
        "hc_trial_verdict": trial_verdict,
        "notes": [
            "The local boss catalog and PoB2 WorldAreas lack verified life and hit sizes.",
            "HC slam targets are safety thresholds. Trial verdicts cover the whole trial.",
            "Each damage type is checked separately. Mixed-hit survival is unknown.",
            "What-if tests ranked notable paths by point cost. Partial gains miss the target.",
        ],
    }


def _map_rolls(db: GamedataDB, tier: int) -> dict[str, Any]:
    stone = db.query_one(
        "SELECT tags_json FROM base_items WHERE name = ? AND is_live_poe2 = 1",
        (f"Waystone (Tier {tier})",),
    )
    if stone is None:
        raise ValueError(f"Unknown Waystone tier {tier}.")
    rows = db.query_all(
        """
        SELECT DISTINCT stat.value AS roll FROM mod_tiers m, json_each(m.stats_json) stat
        WHERE (m.base_group_slug = 'Waystones'
            AND stat.value ->> 'id' IN ('map_monsters_damage_+%', 'map_monsters_life_+%')
            AND EXISTS (
                SELECT 1 FROM json_each(m.spawn_weights_json) w
                WHERE w.value ->> 'weight' > 0
                  AND w.value ->> 'tag' IN (SELECT value FROM json_each(?))
            ))
        OR (m.base_group_slug LIKE '%_Tablet' AND stat.value ->> 'id' = 'map_monster_potency_+%')
        """,
        (stone["tags_json"],),
    )
    rolls = {}
    for row in rows:
        roll = json.loads(row["roll"])
        rolls[roll["id"]] = [roll["min"], roll["max"]]
    return {
        "waystone_more_life_pct": rolls.get("map_monsters_life_+%"),
        "waystone_increased_damage_pct": rolls.get("map_monsters_damage_+%"),
        "tablet_effectiveness_pct": rolls.get("map_monster_potency_+%"),
    }


def _monster_row(
    stats: BuildStats, monster: dict[str, Any], rolls: dict[str, Any], rarity: str
) -> dict[str, Any]:
    average = monster.get("averageHit") or None
    life = None
    if rarity == "normal" and monster.get("life") and monster.get("mapLifeMultiplier"):
        life = math.floor(monster["life"] * monster["mapLifeMultiplier"])
    damage_roll = rolls["waystone_increased_damage_pct"]
    incoming = {}
    for kind, limit in _max_hits(stats).items():
        size = monster["hits"].get(kind) or None
        immune = kind == "chaos" and stats.chaos_immune
        incoming[kind] = {
            "base_hit": size,
            "max_hit_taken": limit,
            "survives": _survives(size, limit, immune),
            "survives_max_damage_roll": _survives(
                size * (100 + damage_roll[1]) / 100, limit, immune
            )
            if size and damage_roll
            else None,
        }
    life_roll = rolls["waystone_more_life_pct"]
    return {
        "pob_enemy_level": monster["level"],
        "average_hit": average,
        "life": life,
        "hits_to_kill": math.ceil(life / average) if life and average else None,
        "hits_with_life_roll": [
            math.ceil(life * (100 + pct) / (100 * average)) for pct in life_roll
        ]
        if life and average and life_roll
        else None,
        "incoming": incoming,
    }


def map_check(service: BuildService, db: GamedataDB, slot: str, tier: int) -> dict[str, Any]:
    rolls = _map_rolls(db, tier)
    rows = {
        kind: {"life": None, "hits_to_kill": None, "incoming": None}
        for kind in ("normal", "magic", "rare", "unique")
    }
    with service._scratch_slot(slot, prefix="map", dewater=True, restore_slot=slot) as probe:
        for rarity, preset in (("normal", "None"), ("unique", "Boss")):
            stats = service.set_config(
                {"enemyIsBoss": preset, "conditionEnemyRareOrUnique": False}, slot=probe
            )
            monster = service.bridge.call("map_monster", {"slot": probe})
            rows[rarity] = _monster_row(stats, monster, rolls, rarity)
    effects = db.query_all(
        "SELECT term, definition_clean FROM keywords WHERE term IN ('Irradiated', "
        "'Monster Effectiveness') ORDER BY id"
    )
    return {
        "slot": slot,
        "tier": tier,
        "monster_level": None,
        "tablet_rules": {row["term"]: row["definition_clean"] for row in effects},
        "possible_modifiers": rolls,
        "rarities": rows,
        "notes": [
            "Waystone tiers determine available rolls. Destination levels are unverified.",
            "Reference estimates use PoB2 enemy levels, normal base life and standard boss "
            "defaults for unique hits. Each damage type is tested alone.",
            "Hits use the main skill's average direct hit. Magic/rare scaling and unique life "
            "are unavailable.",
            "Life and damage rolls are independent scenarios. No Tablet is assumed equipped.",
        ],
    }
