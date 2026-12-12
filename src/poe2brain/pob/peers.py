# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Count missing build choices once per peer and measure the most common five locally."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from poe2brain.config import DEFAULT_LEAGUE, get_build_store_path
from poe2brain.models.common import coerce_str_list
from poe2brain.models.ninja import NinjaSnapshotInfo
from poe2brain.ninja.fetchers import _league_family_specs
from poe2brain.ninja.scoring import filter_and_rank_builds, parse_search_query
from poe2brain.ninja.store import BuildStore, normalize_league_slug
from poe2brain.ninja.xml_inspector import inspect_pob2_xml_or_code
from poe2brain.pob.bridge import Pob2BridgeError

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


def local_peers(
    *, league: str = DEFAULT_LEAGUE, limit: int = 15, **filters: Any
) -> list[dict[str, Any]]:
    mode, specs = _league_family_specs(league)
    name, url, _ = specs[mode]
    snapshot = NinjaSnapshotInfo(
        league_name=name,
        league_url=url,
        mode=mode,
        ssf="ssf" in mode,
    )
    if "exclude_uniques" in filters:
        filters["exclude_uniques"] = coerce_str_list(
            filters["exclude_uniques"], split_delimiters=True
        )
    query = parse_search_query(**filters)
    records = BuildStore(get_build_store_path()).load_builds(
        league_slug=normalize_league_slug(name), mode=mode
    )
    return filter_and_rank_builds(records, query, primary_snap=snapshot, limit=limit).top_records


def _choices(
    supports: list[str], uniques: list[str], keystones: list[str], notables: list[str]
) -> set[tuple[str, str]]:
    groups = {"support": supports, "unique": uniques, "keystone": keystones, "notable": notables}
    return {(kind, name) for kind, names in groups.items() for name in names}


def _probe(
    svc: BuildService,
    slot: str,
    kind: str,
    name: str,
    uniques: dict[str, tuple[str, str]],
    supports: dict[str, dict[str, Any]],
    player: dict[str, Any],
) -> dict[str, Any]:
    if kind == "support":
        if name not in supports:
            raise ValueError("No compatible main skill support")
        replace = supports[name].get("replacesGem")
        group = player["skills"]["mainSocketGroup"]
        edit = {"skill_group": group, "op": "add_support", "gem": name}
        if replace:
            edit.update(op="replace_support", gem=replace, support=name)
        result = svc.what_if(slot=slot, gem_edits=[edit])
        return {
            "skill_group": group,
            "replaces": replace,
            "dps_delta": result.effective_dps_delta,
            "ehp_delta": result.total_ehp_delta,
        }
    if kind == "unique":
        if name not in uniques:
            raise ValueError("No peer item text in the local index")
        equipment, text = uniques[name]
        swap = svc.bridge.call(
            "measure_budget_combination",
            {"slot": slot, "items": [{"slot": equipment, "itemText": text}]},
        )
        if reason := swap.get("rejection"):
            raise ValueError(reason)
        return {
            "equipment_slot": equipment,
            "dps_delta": swap["stats"]["EffectiveDPS"] - player["stats"].effective_dps,
            "ehp_delta": swap["stats"]["TotalEHP"] - player["stats"].total_ehp,
        }
    matches = svc.search_passive_nodes(name, node_type=kind.title(), slot=slot)
    node = next(
        (
            n
            for n in matches
            if n["name"] == name and n["pathDist"] is not None and not n["allocated"]
        ),
        None,
    )
    if node is None:
        raise ValueError("No connected path in this spec")
    result = svc.diff_passive_nodes(slot=slot, add_node_ids=[node["id"]], include_path=True)
    return {
        "node_id": node["id"],
        "points": result["netPointDelta"],
        "dps_delta": result["delta"]["EffectiveDPS"],
        "ehp_delta": result["delta"]["TotalEHP"],
    }


def compare_peers(svc: BuildService, slot: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    player = svc.inspect_build(slot)
    own = inspect_pob2_xml_or_code(svc.export_build(slot, fmt="xml"))
    current = _choices(
        own.support_gems,
        own.unique_items,
        own.keystones,
        own.passive_notables + own.ascendancy_notables + own.class_notables,
    )
    counts = Counter()
    uniques = {}
    skipped = 0
    for record in records:
        if any("export_missing_main_skill" in note for note in record.get("notes", [])):
            skipped += 1
            continue
        if record.get("pob_code"):
            build = inspect_pob2_xml_or_code(record["pob_code"])
            if "export_missing_main_skill" in build.notes:
                skipped += 1
                continue
            for name, loadout in build.unique_loadouts.items():
                uniques.setdefault(name, loadout)
            features = _choices(
                build.support_gems,
                build.unique_items,
                build.keystones,
                build.passive_notables + build.ascendancy_notables + build.class_notables,
            )
        else:
            features = _choices(
                record["support_gems"],
                record["unique_items"],
                record["keystones"],
                record["passive_notables"] + record["ascendancy_notables"],
            )
        counts.update(features - current)
    total = len(records) - skipped
    frequencies = [
        {"kind": kind, "name": name, "count": count, "share": count / total}
        for (kind, name), count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    top = frequencies[:5]
    names = {row["name"]: True for row in top if row["kind"] == "support"}
    supports = {}
    if names:
        ranked = svc.bridge.call(
            "list_valid_supports",
            {
                "slot": slot,
                "bestSwap": True,
                "rankByDps": True,
                "supportNames": names,
                "excludeLineageConflicts": True,
            },
        )
        supports = {row["name"]: row for row in ranked["supports"]}
    changes = []
    for row in top:
        try:
            probe = _probe(svc, slot, row["kind"], row["name"], uniques, supports, player)
        except (Pob2BridgeError, ValueError) as exc:
            probe = {"dps_delta": None, "ehp_delta": None, "reason": str(exc)}
        changes.append({**row, **probe})
    changes.sort(
        key=lambda r: (r["dps_delta"] is not None, r["dps_delta"], r["ehp_delta"]), reverse=True
    )
    return {
        "slot": slot,
        "peer_count": total,
        "skipped_peers": skipped,
        "frequencies": frequencies,
        "changes": changes,
    }
