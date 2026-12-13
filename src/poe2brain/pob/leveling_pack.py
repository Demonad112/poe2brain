# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Multi-milestone Act 1 -> Endgame GGG `.build` leveling pack generator.

Prunes an exported official GGG `.build` JSON loadout into progressive, connected
Act 1 -> Act 3 -> Act 6 -> Early Maps -> Endgame milestones using shortest-path
BFS from the class start node on the passive tree graph.
"""

from __future__ import annotations

import copy
import re
import sqlite3
from collections import Counter, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from poe2brain.knowledge.tree import PassiveTree
    from poe2brain.pob.service import BuildService


@dataclass(frozen=True)
class BuildMilestoneSpec:
    id: str
    label: str
    target_level: int
    max_main_passives: int | None
    max_ascendancy_passives: int | None
    max_supports: int | None
    max_gem_level: int | None


DEFAULT_BUILD_MILESTONES: tuple[BuildMilestoneSpec, ...] = (
    BuildMilestoneSpec(
        id="act1",
        label="Act 1 (Lv 16)",
        target_level=16,
        max_main_passives=16,
        max_ascendancy_passives=0,
        max_supports=2,
        max_gem_level=5,
    ),
    BuildMilestoneSpec(
        id="act3",
        label="Act 3 (Lv 40)",
        target_level=40,
        max_main_passives=42,
        max_ascendancy_passives=2,
        max_supports=3,
        max_gem_level=11,
    ),
    BuildMilestoneSpec(
        id="act6",
        label="Act 6 / Cruel (Lv 62)",
        target_level=62,
        max_main_passives=68,
        max_ascendancy_passives=4,
        max_supports=3,
        max_gem_level=15,
    ),
    BuildMilestoneSpec(
        id="early_maps",
        label="Early Maps (Lv 78)",
        target_level=78,
        max_main_passives=88,
        max_ascendancy_passives=6,
        max_supports=4,
        max_gem_level=18,
    ),
    BuildMilestoneSpec(
        id="endgame",
        label="Endgame (Full)",
        target_level=95,
        max_main_passives=None,
        max_ascendancy_passives=None,
        max_supports=None,
        max_gem_level=None,
    ),
)

_GEM_LEVEL_RE = re.compile(r"\bLevel\s+(\d+)\b", re.IGNORECASE)


def _bfs_order_within_allocated(
    allocated_ids: set[int],
    start_ids: Sequence[int],
    tree: PassiveTree,
) -> list[int]:
    """Return allocated node IDs ordered by BFS distance from `start_ids` within the subgraph."""
    visited: set[int] = set()
    ordered: list[int] = []
    queue: deque[int] = deque()

    for sid in start_ids:
        if sid in tree.nodes and sid not in visited:
            visited.add(sid)
            queue.append(sid)

    while queue:
        cur = queue.popleft()
        if cur in allocated_ids:
            ordered.append(cur)
        for nxt in sorted(tree.adjacency.get(cur, ())):
            if nxt in visited:
                continue
            if nxt in allocated_ids or (nxt in tree.nodes and tree.nodes[nxt].is_class_start):
                visited.add(nxt)
                queue.append(nxt)

    # Append any allocated nodes unreachable from start (e.g. anointed / from-nothing / jewel jump)
    for nid in sorted(allocated_ids):
        if nid not in visited:
            ordered.append(nid)
    return ordered


def _cap_skill_for_milestone(
    skill: Mapping[str, Any],
    *,
    max_supports: int | None,
    max_gem_level: int | None,
) -> dict[str, Any]:
    out = copy.deepcopy(dict(skill))
    if max_supports is not None and isinstance(out.get("support_skills"), list):
        out["support_skills"] = list(out["support_skills"])[:max_supports]
    if max_gem_level is not None and isinstance(out.get("additional_text"), str):

        def _clamp_lvl(m: re.Match[str]) -> str:
            lvl = int(m.group(1))
            return f"Level {min(lvl, max_gem_level)}"

        out["additional_text"] = _GEM_LEVEL_RE.sub(_clamp_lvl, out["additional_text"])
    return out


def _load_string_id_map(tree: PassiveTree) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for nid, node in tree.nodes.items():
        rk = str(getattr(node, "raw_key", "") or "").strip()
        if rk and not rk.isdigit():
            mapping[rk] = nid
            mapping[rk.lower()] = nid
    src = getattr(tree, "source_path", None)
    if isinstance(src, Path) and src.is_file() and src.suffix.lower() in (".sqlite", ".db"):
        try:
            with sqlite3.connect(src) as conn:
                for row in conn.execute(
                    "SELECT node_id, string_id FROM passive_nodes "
                    "WHERE string_id IS NOT NULL AND string_id != ''"
                ):
                    nid_i = int(row[0])
                    sid_s = str(row[1]).strip()
                    if sid_s:
                        mapping[sid_s] = nid_i
                        mapping[sid_s.lower()] = nid_i
        except sqlite3.Error:
            pass
    return mapping


def build_ggg_milestone_pack(
    base_doc: Mapping[str, Any],
    *,
    class_name: str = "",
    tree: PassiveTree | None = None,
    string_id_to_node_id: Mapping[str, int] | None = None,
    milestones: Sequence[BuildMilestoneSpec] = DEFAULT_BUILD_MILESTONES,
) -> dict[str, Any]:
    """Generate progressive Act 1 -> Endgame GGG `.build` JSON loadouts from a base export."""
    base_name = str(base_doc.get("name") or "Unnamed Build").strip() or "Unnamed Build"
    author = str(base_doc.get("author") or "poe2brain")
    base_asc = str(base_doc.get("ascendancy") or "").strip()
    raw_passives = list(base_doc.get("passives") or [])
    raw_skills = [s for s in (base_doc.get("skills") or []) if isinstance(s, Mapping)]
    raw_inventory = copy.deepcopy(list(base_doc.get("inventory_slots") or []))

    # Partition allocated passives into main-tree vs ascendancy-tree and order via BFS.
    main_ordered_entries: list[dict[str, Any]] = []
    asc_ordered_entries: list[dict[str, Any]] = []

    if tree is not None and raw_passives:
        by_string_id: dict[str, int] = _load_string_id_map(tree)
        if string_id_to_node_id:
            for k, v in string_id_to_node_id.items():
                by_string_id[str(k)] = int(v)
                by_string_id[str(k).lower()] = int(v)

        entry_by_nid: dict[int, dict[str, Any]] = {}
        unmatched_main: list[dict[str, Any]] = []
        main_nids: set[int] = set()
        asc_nids: set[int] = set()

        for item in raw_passives:
            entry = (
                dict(item)
                if isinstance(item, Mapping)
                else {"id": str(item), "weapon_set": 0}
            )
            sid = str(entry.get("id") or "").strip()
            nid = by_string_id.get(sid) or by_string_id.get(sid.lower())
            if nid is None or nid not in tree.nodes:
                unmatched_main.append(entry)
                continue
            entry_by_nid[nid] = entry
            node = tree.nodes[nid]
            if node.ascendancy_name:
                asc_nids.add(nid)
            else:
                main_nids.add(nid)

        class_starts: list[int] = []
        if class_name:
            cid_start = tree._class_start_by_name.get(class_name)
            if cid_start is not None:
                class_starts.append(cid_start)
        if not class_starts:
            class_starts = [
                nid for nid, nd in tree.nodes.items() if nd.is_class_start
            ]

        # The planner stores an internal ID (Ranger3), the tree uses a name (Pathfinder).
        asc_starts = [
            asc.start_node_id
            for asc in tree.ascendancies.values()
            if asc.start_node_id is not None
            and (
                not base_asc
                or base_asc.casefold() in {asc.name.casefold(), (asc.internal_id or "").casefold()}
            )
        ]

        for nid in _bfs_order_within_allocated(main_nids, class_starts, tree):
            if nid in entry_by_nid:
                main_ordered_entries.append(entry_by_nid[nid])
        main_ordered_entries.extend(unmatched_main)

        for nid in _bfs_order_within_allocated(asc_nids, asc_starts, tree):
            if nid in entry_by_nid:
                asc_ordered_entries.append(entry_by_nid[nid])
    else:
        for item in raw_passives:
            entry = (
                dict(item)
                if isinstance(item, Mapping)
                else {"id": str(item), "weapon_set": 0}
            )
            sid = str(entry.get("id") or "")
            if sid.lower().startswith("ascendancy"):
                asc_ordered_entries.append(entry)
            else:
                main_ordered_entries.append(entry)

    milestone_rows: list[dict[str, Any]] = []
    for spec in milestones:
        if spec.max_main_passives is None:
            kept_main = copy.deepcopy(main_ordered_entries)
        else:
            kept_main = copy.deepcopy(main_ordered_entries[: spec.max_main_passives])

        if spec.max_ascendancy_passives is None:
            kept_asc = copy.deepcopy(asc_ordered_entries)
        elif spec.max_ascendancy_passives <= 0:
            kept_asc = []
        else:
            kept_asc = copy.deepcopy(asc_ordered_entries[: spec.max_ascendancy_passives])

        milestone_skills = [
            _cap_skill_for_milestone(
                sk,
                max_supports=spec.max_supports,
                max_gem_level=spec.max_gem_level,
            )
            for sk in raw_skills
        ]
        # Keep Endgame gear verbatim; omit high-endgame gear hints on Act 1-6 campaign loadouts
        # while preserving all weapon/early slots when Endgame or Early Maps.
        milestone_inv = (
            copy.deepcopy(raw_inventory)
            if spec.max_main_passives is None or spec.target_level >= 75
            else []
        )
        milestone_build: dict[str, Any] = {
            "name": f"{base_name} — {spec.label}",
            "author": author,
            "description": (
                f"{spec.label} leveling milestone ({len(kept_main)} main passives"
                + (f", {len(kept_asc)} ascendancy" if kept_asc else "")
                + ")."
            ),
            **({"ascendancy": base_asc} if base_asc else {}),
            "passives": kept_main + kept_asc,
            "skills": milestone_skills,
            "inventory_slots": milestone_inv,
        }
        milestone_rows.append(
            {
                "id": spec.id,
                "label": spec.label,
                "target_level": spec.target_level,
                "passive_count": len(kept_main),
                "ascendancy_passive_count": len(kept_asc),
                "max_supports": spec.max_supports,
                "build": milestone_build,
            }
        )

    return {
        "format": "ggg_build_pack",
        "schema_version": 1,
        "base_name": base_name,
        "class_name": class_name,
        **({"ascendancy": base_asc} if base_asc else {}),
        "total_passives": len(main_ordered_entries) + len(asc_ordered_entries),
        "milestones": milestone_rows,
    }


def _level_requirements(summary: dict[str, Any]) -> list[dict[str, Any]]:
    requirements = [
        {
            "kind": "gear",
            "slot": item["slot"],
            "name": item["name"],
            "required_level": item["requiredLevel"],
        }
        for item in summary["items"]
    ]
    for group in summary["skills"]["socketGroups"]:
        if group["enabled"]:
            requirements.extend(
                {
                    "kind": "support" if gem["isSupport"] else "gem",
                    "name": gem["name"],
                    "skill_group": group["index"],
                    "gem_level": gem["level"],
                    "required_level": gem["requiredLevel"],
                }
                for gem in group["gems"]
                if gem["enabled"]
            )
    return sorted(requirements, key=lambda r: (r["required_level"] is None, r["required_level"]))


def _connected_paths(
    graph: dict[int, dict[str, Any]],
    chosen: set[int],
    remaining: set[int],
    limit: int,
) -> list[tuple[int, ...]]:
    """Consider the next point and routes through travel nodes to a notable or leaf."""
    queue = deque((node, ()) for node in sorted(chosen))
    seen = set(chosen)
    paths = []
    while queue:
        node, path = queue.popleft()
        children = sorted((set(graph[node]["links"]) & remaining) - seen)
        end = len(path) == limit or graph[node]["type"] in ("Notable", "Keystone")
        if path and (len(path) == 1 or end or not children):
            paths.append(path)
        if path and end:
            continue
        for child in children:
            seen.add(child)
            queue.append((child, (*path, child)))
    return paths


def build_leveling_order(service: BuildService, slot: str) -> dict[str, Any]:
    """Measure connected prefixes of the target spec with PoB at each band level."""
    from poe2brain.knowledge.db import GamedataDB

    summary = service.inspect_build(slot)
    spec_nodes = service.bridge.call("leveling_graph", {"slot": slot})["nodes"]
    graph = {n["id"]: n for n in spec_nodes}
    chosen = {i for i, n in graph.items() if n["type"] in ("ClassStart", "AscendClassStart")}
    remaining = graph.keys() - chosen
    asc = {i for i, n in graph.items() if n["ascendancy"]}
    granted = set()
    with GamedataDB() as db:
        rewards = [
            dict(row)
            for row in db.query_all(
                "SELECT act_label, area, area_level, source, reward_kind, stat_text, quest_points "
                "FROM quest_rewards WHERE quest_points > 0 OR reward_kind LIKE '%trial%' "
                "OR area LIKE '%trial%' OR source LIKE '%trial%' ORDER BY area_level, quest_key"
            )
        ]
    end_level = max(summary["character"]["level"], DEFAULT_BUILD_MILESTONES[-1].target_level)
    # Area levels are planning estimates. Award quest points only after the named encounter.
    levels = list(range(2, end_level + 1))
    quest_levels = [r["area_level"] for r in rewards for _ in range(r["quest_points"])]
    levels.extend(quest_levels)
    levels.sort()
    bands = []
    weapon_points = Counter()
    spent = asc_spent = 0
    last_level = 1
    previous = 0
    with service._scratch_slot(slot, prefix="leveling", restore_slot=slot) as work:

        def measure(path: tuple[int, ...]) -> dict[str, float]:
            # Keep PoB's original node variants and weapon set assignments.
            return service.diff_passive_nodes(
                slot=work, remove_node_ids=sorted(remaining.difference(path))
            )["after"]

        for spec in DEFAULT_BUILD_MILESTONES:
            level = spec.target_level if spec.max_main_passives is not None else end_level
            band_rewards = [r for r in rewards if previous < r["area_level"] <= level]
            steps = []
            bands.append(
                {
                    "id": spec.id,
                    "target_level": level,
                    "quest_rewards": band_rewards,
                    "trial_rewards": [
                        r
                        for r in band_rewards
                        if "trial" in (r["area"] + r["source"] + r["reward_kind"]).lower()
                    ],
                    "passives": steps,
                }
            )
            previous = level
            if not remaining:
                continue
            service.bridge.call("set_level", {"slot": work, "level": level})
            before = measure(())
            asc_cap = spec.max_ascendancy_passives
            if asc_cap is None:
                asc_cap = len(asc)
            quest_cap = sum(q <= level for q in quest_levels)
            for is_asc, limit in (
                (False, sum(lv <= level for lv in levels) - spent),
                (True, asc_cap - asc_spent),
            ):
                if is_asc and not asc_cap:
                    continue
                while remaining:
                    pool = (remaining & asc) if is_asc else remaining - asc
                    # PoB charges only the largest weapon set allocation against the total.
                    # Paired points and free choices remain available at the band limit.
                    if limit == 0:
                        largest = max(weapon_points.values(), default=0)
                        pool = {
                            i
                            for i in pool
                            if graph[i]["free"]
                            or (
                                graph[i]["weaponSet"]
                                and weapon_points[graph[i]["weaponSet"]] < largest
                            )
                        }
                    paths = _connected_paths(graph, chosen - granted, pool, max(1, limit))
                    # A jewel grants access to a node, but does not open a new path from it.
                    jumps = {i for i in pool if chosen.intersection(graph[i]["grants"])}
                    jumps -= {p[0] for p in paths}
                    paths.extend((i,) for i in sorted(jumps))
                    paths.extend((i,) for i in sorted(pool) if graph[i]["freeEntry"])
                    scores = []
                    for path in paths:
                        sets = weapon_points.copy()
                        sets.update(graph[i]["weaponSet"] for i in path if graph[i]["weaponSet"])
                        if max(sets.values(), default=0) > quest_cap:
                            continue
                        after = measure(path)
                        cost = sum(not graph[i]["free"] for i in path)
                        dps = after["EffectiveDPS"] - before["EffectiveDPS"]
                        ehp = after["TotalEHP"] - before["TotalEHP"]
                        scores.append((not cost, dps / (cost or 1), ehp / (cost or 1), path, after))
                    if not scores:
                        break
                    free, dps, ehp, path, after = max(scores, key=lambda row: row[:3])
                    for node in path:
                        info = graph[node]
                        if node in jumps:
                            granted.add(node)
                        mode = info["weaponSet"]
                        paired = mode and weapon_points[mode] < max(
                            weapon_points.values(), default=0
                        )
                        if mode:
                            last_level = max(last_level, quest_levels[weapon_points[mode]])
                            weapon_points[mode] += 1
                        if not info["free"] and not paired:
                            limit -= 1
                            if is_asc:
                                asc_spent += 1
                            else:
                                last_level = max(last_level, levels[spent])
                                spent += 1
                        steps.append(
                            {
                                "node_id": node,
                                "name": info["name"],
                                "weapon_set": info["weaponSet"],
                                "granted_by": min(chosen.intersection(info["grants"]))
                                if node in jumps
                                else None,
                                "level": None if is_asc else last_level,
                                "ascendancy": is_asc,
                                "path": path,
                                "dps_per_point": None if free else dps,
                                "ehp_per_point": None if free else ehp,
                            }
                        )
                    remaining.difference_update(path)
                    chosen.update(path)
                    before = after
    return {
        "format": "leveling_order",
        "slot": slot,
        "bands": bands,
        "tree_version": summary["tree"]["treeVersion"],
        "equipment_order": _level_requirements(summary),
        "unrouted_node_ids": sorted(remaining),
        "basis": "PoB target gear and gems at each band level. Rank by path DPS per point, "
        "then EHP per point. Quest timing uses area levels. Ascendancy steps require "
        "trial points at the indicated milestone, with no assumed trial level.",
    }
