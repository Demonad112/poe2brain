# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Bounded searches over PoB2 scratch builds. Only measured states can win."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from itertools import combinations, islice, zip_longest
from typing import TYPE_CHECKING, Any, Literal

from poe2brain.pob.audit_patch_rules import _POB2_1_0_REMOVED_SUPPORTS
from poe2brain.pob.fix_gaps.parsers import _parse_stat_gains, _score_coverage
from poe2brain.pob.optimizer import _plan_rune_sockets
from poe2brain.pob.tree_ops import _build_passives

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService

type Row = dict[str, Any]
type Trial = Callable[[Row], Row]
_METRICS = (
    "CombinedDPS",
    "TotalEHP",
    "Life",
    "ManaCost",
    "ManaPerSecondCost",
    "ManaRegenRecovery",
    "SpiritUnreserved",
    "Str",
    "Dex",
    "Int",
    "ReqStr",
    "ReqDex",
    "ReqInt",
    "FireResist",
    "ColdResist",
    "LightningResist",
)


def _values(stats: Row) -> Row:
    return {key: stats.get(key) for key in _METRICS}


def _delta(before: Row, after: Row) -> Row:
    return {
        key: after[key] - before[key]
        if before.get(key) is not None and after.get(key) is not None
        else None
        for key in _METRICS
    }


def _gaps(
    stats: Row,
    min_life: int | None,
    cap_resists: bool,
    resources: bool,
    baseline_deficits: Row | None = None,
) -> Row:
    gaps = {}
    allowance = baseline_deficits or {}

    def check(name: str, have: float | None, need: float | None) -> None:
        if have is None or need is None:
            gaps[name] = None
        elif have < need:
            excess = need - have - (allowance.get(name) or 0)
            if excess > 0:
                gaps[name] = excess

    for attr in ("Str", "Dex", "Int"):
        check(attr, stats.get(attr), stats.get("Req" + attr))
    if min_life is not None:
        check("Life", stats.get("Life"), min_life)
    if cap_resists:
        for elem in ("Fire", "Cold", "Lightning"):
            check(elem, 0, stats.get(f"Missing{elem}Resist"))
    if resources:
        check("Spirit", stats.get("SpiritUnreserved"), 0)
        check("Mana", stats.get("ManaUnreserved"), stats.get("ManaCost"))
        # Same sustain criterion as list_valid_supports.
        cost = stats.get("ManaPerSecondCost")
        if cost is None or cost > 0:
            check(
                "ManaRegenRecovery",
                stats.get("ManaRegenRecovery"),
                None if cost is None else cost * 0.8,
            )
    return gaps


def _tree_search(
    service: BuildService,
    slot: str,
    trial: Trial,
    base: Row,
    stat: str,
    points: int,
    budget: int,
    gaps: Callable[[Row], Row],
) -> Row:
    graph, _, summary = _build_passives(service, slot, None)
    tree, char = summary["tree"], summary["character"]
    start = set(tree["allocatedNodeIds"])
    exclusive = {i for ws in (1, 2, 3) for i in tree[f"weaponSet{ws}NodeIds"]}
    # A disconnected node granted by an item cannot serve as a path root.
    shared = {i for i in start if i in graph.nodes and graph.nodes[i].is_class_start}
    shared.update(tree.get("alternateClassStartNodeIds", ()))
    frontier = list(shared)
    while frontier:
        node = frontier.pop()
        adjacent = (graph.adjacency[node] & start & graph.passive_ids) - exclusive - shared
        shared.update(adjacent)
        frontier.extend(adjacent)
    # Count guaranteed level points only. Do not assume quest rewards.
    spare = max(0, char["level"] - 1 - char["passivePointsUsed"])
    eligible = {
        i
        for i in graph.passive_ids
        if not (
            graph.nodes[i].is_free_allocate
            or graph.nodes[i].is_jewel_socket
            or graph.nodes[i].is_multiple_choice
            or graph.nodes[i].is_keystone
        )
    }
    keywords = (
        ("damage", "speed", "critical", "penetrat")
        if stat == "CombinedDPS"
        else ("life", "energy shield", "evasion", "armour", "block", "resistance", "deflect")
    )
    seen = set()
    alternatives = []
    count = 0

    def score(stats: Row) -> tuple:
        missing = gaps(stats)
        return (
            # Repairing an explicit target never justifies a new requirement deficit.
            not missing.keys() & {"Str", "Dex", "Int", "Spirit", "Mana", "ManaRegenRecovery"},
            -len(missing),
            -sum(x if x is not None else float("inf") for x in missing.values()),
            stats[stat],
        )

    def plan(removed: list[int], added: list[int], stats: Row) -> Row:
        return dict(
            removed=removed,
            added=added,
            points=len(removed) + len(added),
            respec_gold=len(removed) * char["goldRespecPerPoint"],
            after=_values(stats),
            net_gain=stats[stat] - base[stat],
            unmet_constraints=gaps(stats),
        )

    def moves(current: Row) -> Iterator[tuple[list[int], list[int]]]:
        removed, added = current["removed"], current["added"]
        left = points - current["points"]
        allocated = (start - set(removed)) | set(added)
        missing = current["unmet_constraints"]
        rem = {k.lower(): v for k, v in missing.items() if v is not None}

        def priority(i: int) -> tuple:
            node = graph.nodes[i]
            text = "\n".join(node.stats)
            res, attr = _parse_stat_gains(text)
            return (
                _score_coverage(res, attr, rem, rem),
                "Life" in missing and "maximum life" in text.lower(),
                any(k in text.lower() for k in keywords),
                node.is_notable,
                -i,
            )

        leaves = sorted(
            (i for i in allocated & shared & eligible if len(graph.adjacency[i] & allocated) == 1),
            key=priority,
        )
        refunds = [[]] if len(added) - len(removed) < spare else []
        if left >= 2 or not refunds:
            refunds.extend([i] for i in leaves)

        # Interleave leaf choices so that a bad first refund cannot monopolise the budget.
        def options(refund: list[int]) -> Iterator[tuple[list[int], list[int]]]:
            kept = allocated - set(refund)
            if any(not (graph.adjacency[i] & kept) for i in added):
                return
            if refund and left == 1:
                yield removed + refund, added
                return
            nearby = graph.reachable_within((kept & shared) | set(added), 1)
            for i in sorted((eligible & nearby.keys()) - start, key=priority, reverse=True):
                yield removed + refund, added + [i]

        for row in zip_longest(*(options(r) for r in refunds)):
            yield from (m for m in row if m is not None)

    def improve(origin: Row, incumbent: Row, limit: int) -> Row:
        nonlocal count
        best = incumbent
        for removed, added in moves(origin):
            if count >= limit:
                break
            expected = (start - set(removed)) | set(added)
            key = frozenset(expected)
            if key in seen:
                continue
            seen.add(key)
            result = trial({"removed": removed, "added": added})
            count += 1
            if set(result["tree"]["allocatedNodeIds"]) != expected:
                continue
            stats = result["stats"]
            if stats.get(stat) is not None:
                candidate = plan(removed, added, stats)
                candidate["_score"] = score(stats)
                if candidate["points"] < points:
                    alternatives.append(candidate)
                if candidate["_score"] > best["_score"]:
                    best = candidate
        return best

    original = plan([], [], base)
    original["_score"] = score(base)
    greedy = original
    history = [original]
    # Greedy steps are either one allocation or a refund and replacement.
    width = max(1, budget * 2 // 3 // max(1, min(points, (points + spare) // 2)))
    while greedy["points"] < points and count < budget:
        nxt = improve(greedy, greedy, min(budget, count + width))
        if nxt is greedy:
            break
        greedy = nxt
        history.append(nxt)
    greedy_count = count
    # Try a different penultimate move even when its immediate effect was
    # neutral or negative (travel nodes). Then revisit untested leaf swaps.
    best = greedy
    branches = sorted(
        (p for p in alternatives if p not in history), key=lambda p: p["_score"], reverse=True
    )
    for prefix in [*branches, *reversed(history)]:
        if count >= budget:
            break
        if prefix["points"] < points:
            best = improve(prefix, best, budget)
    return {
        "greedy": {k: v for k, v in greedy.items() if k != "_score"},
        "improved": {k: v for k, v in best.items() if k != "_score"},
        "greedy_evals": greedy_count,
        "local_evals": count - greedy_count,
    }


def _families(gem: Row) -> set[str]:
    result = set()
    for families in (gem.get("families"), gem["gemFamily"]):
        if families:
            result.update(families if isinstance(families, list) else [families])
    return result


def _links(pool: list[Row], size: int) -> Iterator[tuple[str, ...]]:
    for combo in combinations(pool, size):
        families = [_families(g) for g in combo]
        if len(set().union(*families)) == sum(map(len, families)):
            yield tuple(g["gemId"] for g in combo)


def _support_search(
    service: BuildService,
    slot: str,
    trial: Trial,
    base: Row,
    stat: str,
    budget: int,
    sockets: int,
    max_tier: int | None,
    include_lineage: bool,
    gaps: Callable[[Row], Row],
) -> Row:
    summary = service.bridge.call("get_build_summary", {"slot": slot})
    skills = summary["skills"]
    index = skills["mainSocketGroup"]
    if not index:
        return {"best": None, "reason": "No main skill group"}
    group = skills["socketGroups"][index - 1]
    current = [g for g in group["gems"] if g["isSupport"] and g["enabled"]]
    params = dict(
        slot=slot,
        groupIndex=index,
        includeLineage=include_lineage,
        excludeLineageConflicts=True,
        excludeGems=sorted(_POB2_1_0_REMOVED_SUPPORTS),
        forOptimization=True,
    )
    if max_tier is not None:
        params["maxTier"] = max_tier
    catalog = service.bridge.call("list_valid_supports", params)
    valid = {g["gemId"]: g for g in catalog["supports"]}
    active = catalog["activeSkillName"]
    old = tuple(g["gemId"] for g in current)
    tested: set[tuple[str, ...]] = set()
    count = 0
    best = None

    def evaluate(ids: tuple[str, ...], stats: Row | None = None) -> float:
        nonlocal count, best
        tested.add(tuple(sorted(ids)))
        if stats is None:
            result = trial({"group": index, "supports": ids})
            count += 1
            stats = result.get("stats")
        if not stats or stats.get(stat) is None:
            return -float("inf")
        if not gaps(stats) and (best is None or stats[stat] > best["after"][stat]):
            best = {
                "links": [active, *(valid[i]["name"] for i in ids)],
                "support_ids": list(ids),
                "after": _values(stats),
                "delta": _delta(base, stats),
                "net_gain": stats[stat] - base[stat],
            }
        return stats[stat]

    if not old:
        evaluate(old, base)
    elif budget and len(old) <= sockets and all(i in valid for i in old):
        if len(set(old)) == len(old) and next(_links([valid[i] for i in old], len(old)), None):
            evaluate(old)
    # Screen a diverse set of families using PoB's English effect descriptions.
    # These hints only order the trials. All rankings use complete PoB calculations.
    hints = (
        (
            "boosting",
            "more damage",
            "increasing",
            "faster",
            "cast speed",
            "attack speed",
            "penetrat",
        )
        if stat == "CombinedDPS"
        else ("defence", "life", "shield", "armour", "evasion")
    )

    def priority(g: Row) -> tuple:
        desc = (g.get("description") or "").lower()
        return (g["alreadySocketed"], any(k in desc for k in hints), -len(desc), g["supportTier"])

    candidates = []
    used = set()
    for gem in sorted(valid.values(), key=priority, reverse=True):
        if not used.intersection(_families(gem)):
            candidates.append(gem)
            used.update(_families(gem))
    singles = candidates[: min(14, budget // 3)]
    ranked = []
    for gem in singles:
        ids = (gem["gemId"],)
        ranked.append((base[stat] if ids in tested else evaluate(ids), gem))
    pool = [g for _, g in sorted(ranked, key=lambda x: x[0], reverse=True)]
    pool.extend(candidates[len(pool) : max(5, len(old) + 3)])
    # Interleave pairs and triples even on small budgets. Then fill any remaining
    # sockets and compare full replacements against the existing links.
    sizes = list(range(2, sockets + 1)) or [1]
    sizes = [k for k in sizes if k <= len(pool)]
    combos = zip_longest(*(_links(pool, k) for k in sizes))
    by_size = {}
    for row in combos:
        for ids in row:
            if count >= budget:
                break
            if ids and tuple(sorted(ids)) not in tested:
                evaluate(ids)
                by_size[len(ids)] = by_size.get(len(ids), 0) + 1
        if count >= budget:
            break
    return dict(
        group_index=index,
        current_links=[active, *(g["name"] for g in current)],
        sockets=sockets,
        best=best,
        combinations_by_size=by_size,
        unmet_constraints={} if best else gaps(base),
    )


def execute_optimization(
    service: BuildService,
    *,
    slot: str,
    mode: Literal["respec", "supports", "joint"],
    goal: str = "dps",
    points: int = 4,
    max_evals: int = 64,
    min_life: int | None = None,
    cap_resists: bool = False,
    sockets: int = 5,
    max_tier: int | None = None,
    include_lineage: bool = True,
) -> Row:
    """Preview changes on a disposable clone. Count the baseline and every trial."""
    if goal not in ("dps", "ehp"):
        raise ValueError("goal must be dps or ehp")
    if max_evals < 1 or points < 0 or not 1 <= sockets <= 5:
        raise ValueError("Use max_evals >= 1, points >= 0 and 1–5 support sockets.")
    stat = "CombinedDPS" if goal == "dps" else "TotalEHP"
    count = 0

    active = service.list_slots()["activeSlot"]
    with service._scratch_slot(slot, prefix="opt", restore_slot=active) as scratch:

        def trial(change: Row, keep: bool = False) -> Row:
            nonlocal count
            count += 1
            return service.bridge.call(
                "optimization_trial", {"slot": scratch, "change": change, "keep": keep}
            )

        base = trial({})["stats"]
        # Only implicit requirements get an allowance, fixed across all joint stages.
        resources = mode != "respec"
        baseline_deficits = _gaps(base, None, False, resources)

        def gaps(stats: Row) -> Row:
            return _gaps(stats, min_life, cap_resists, resources, baseline_deficits)

        report = dict(
            slot=slot,
            objective=stat,
            before=_values(base),
            max_evals=max_evals,
            baseline_deficits=baseline_deficits,
        )
        if base[stat] is None:
            return dict(report, evaluations=count, net_gain=None, reason=f"Missing {stat}")
        if mode == "respec":
            plans = _tree_search(
                service, scratch, trial, base, stat, points, max_evals - count, gaps
            )
            return dict(report, **plans, evaluations=count)
        if mode == "supports":
            links = _support_search(
                service,
                scratch,
                trial,
                base,
                stat,
                max_evals - count,
                sockets,
                max_tier,
                include_lineage,
                gaps,
            )
            return dict(report, **links, evaluations=count)

        current = base
        changes = []
        passes = 0
        spent = 0
        stages = {"respec": 0, "supports": 0, "runes": 0, "gem_levels": 0}
        summary = service.bridge.call("get_build_summary", {"slot": scratch})
        main_group = summary["skills"]["mainSocketGroup"]
        # Reserve a final independent calculation and a refresh for each winner.
        while count + 2 < max_evals:
            passes += 1
            prior = len(changes)
            for stage in stages:
                left = max_evals - count - 2
                if left <= 0:
                    break
                start = count
                proposal = None
                if stage == "respec" and spent < points:
                    plans = _tree_search(
                        service,
                        scratch,
                        trial,
                        current,
                        stat,
                        points - spent,
                        min(16, max(1, left // 3)),
                        gaps,
                    )
                    winner = plans["improved"]
                    if winner["net_gain"] > 0 and not winner["unmet_constraints"]:
                        proposal = {k: winner[k] for k in ("added", "removed")}
                        detail = dict(proposal, respec_gold=winner["respec_gold"])
                elif stage == "supports":
                    links = _support_search(
                        service,
                        scratch,
                        trial,
                        current,
                        stat,
                        min(24, max(1, left // 2)),
                        sockets,
                        max_tier,
                        include_lineage,
                        gaps,
                    )
                    if (winner := links["best"]) and winner["net_gain"] > 0:
                        proposal = {"group": main_group, "supports": winner["support_ids"]}
                        detail = {"links": winner["links"], "group": main_group}
                elif stage == "runes":
                    _, items, _, _, _ = _plan_rune_sockets(
                        service, scratch, objective=goal, offline_prices=True
                    )
                    if items:
                        candidate = {"items": items}
                        stats = trial(candidate)["stats"]
                        if (
                            stats[stat] is not None
                            and stats[stat] > current[stat]
                            and not gaps(stats)
                        ):
                            proposal = candidate
                            detail = {
                                "runes": {
                                    slot_name: [
                                        line[5:].strip()
                                        for line in text.splitlines()
                                        if line.startswith("Rune:")
                                    ]
                                    for slot_name, text in items.items()
                                }
                            }
                elif stage == "gem_levels":
                    options = service.bridge.call("gem_level_options", {"slot": scratch})["options"]
                    # Include the next level even when the maximum is too expensive.
                    options.sort(
                        key=lambda g: (
                            g["group"] != main_group,
                            g["level"] != g["before"] + 1,
                            -g["level"],
                        )
                    )
                    highest = current[stat]
                    for option in islice(options, min(10, max(1, left // 2))):
                        stats = trial(option)["stats"]
                        if stats[stat] is not None and stats[stat] > highest and not gaps(stats):
                            highest = stats[stat]
                            proposal = detail = option
                if proposal:
                    result = trial(proposal, keep=True)
                    after = result.get("stats")
                    if (
                        not after
                        or after[stat] is None
                        or after[stat] <= current[stat]
                        or gaps(after)
                    ):
                        raise ValueError(f"PoB did not confirm the {stage} improvement")
                    if stage == "respec":
                        spent += winner["points"]
                    changes.append(dict(stage=stage, change=detail, delta=_delta(current, after)))
                    current = after
                stages[stage] += count - start
            if len(changes) == prior:
                break
        final = trial({}, keep=True)["stats"] if count < max_evals else base
        if final[stat] != current[stat]:
            raise ValueError("Combined PoB verification disagrees with the last step")
        return dict(
            report,
            after=_values(final),
            net_gain=final[stat] - base[stat],
            changes=changes,
            passes=passes,
            stage_evaluations=stages,
            evaluations=count,
            unmet_constraints=gaps(final),
        )
