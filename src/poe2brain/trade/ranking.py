# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Budgeted equipment searches and ranking of the sampled asks."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from poe2brain.models.trade import TradeListing
from poe2brain.trade.ee2_bundle import EE2Bundle, get_default_bundle
from poe2brain.trade.item_parser import resolve_slot_or_category

if TYPE_CHECKING:
    from poe2brain.trade.trade2_client import Trade2Client, TradeSearchResponse

_LIFE = "pseudo.pseudo_total_life"
_RES = "pseudo.pseudo_total_resistance"
_MOVE = "explicit.stat_2250533757"
# Relative shopping preferences, expressed in points per unit. PoB weights take precedence.
_DEFENCE = {_LIFE: 1, _RES: 2}
_RANGE = re.compile(r"\((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\)")
_UNIQUE_PRIORITY = (
    "increased Magnitude of Poison",
    "increased Movement Speed",
    "chance to Poison on Hit",
    "Leeches",
    "to Level of all",
    "to maximum Life",
    "increased Attack Speed",
    "increased Cast Speed",
    "to Accuracy Rating",
    "to Evasion Rating",
)


def _unique_roll(name: str, bundle: EE2Bundle) -> tuple[str | None, str | None]:
    """Select a variable, beneficial roll from synced text. Fixed lines cannot break ties."""
    from poe2brain.knowledge.db import GamedataDB

    with GamedataDB(auto_sync=False) as db:
        row = db.query_one(
            "SELECT slot_category, explicits_json FROM uniques WHERE name = ? COLLATE NOCASE "
            "AND is_live_poe2 = 1",
            (name,),
        )
    if not row:
        return None, None
    category = resolve_slot_or_category(row["slot_category"])
    mods = json.loads(row["explicits_json"])
    by_text = bundle.official_stats_by_domain["explicit"]
    for phrase in _UNIQUE_PRIORITY:
        for mod in mods:
            if phrase not in mod or not any(float(a) < float(b) for a, b in _RANGE.findall(mod)):
                continue
            template = _RANGE.sub("#", mod).removeprefix("+")
            if template == "# to Evasion Rating" and category == "armour.chest":
                return category, "ev"
            if ids := by_text.get(template):
                return category, ids[0]
    return category, None


def price_filter(query: Mapping[str, Any]) -> dict[str, Any]:
    return query.get("filters", {}).get("trade_filters", {}).get("filters", {}).get("price", {})


def budget_sort(
    query: dict[str, Any], *, category: str | None = None, bundle: EE2Bundle | None = None
) -> dict[str, str]:
    """Add one soft scoring group when needed. Never replace explicit stat requirements."""
    if price_filter(query).get("max") is None:
        return {"price": "asc"}
    groups = query.setdefault("stats", [])
    for index, group in enumerate(groups):
        if group["type"] == "weight" and group["filters"]:
            return {f"statgroup.{index}": "desc"}
    filters = query["filters"]
    equipment = filters.get("equipment_filters", {}).get("filters", {})
    for key in ("pdps", "edps", "dps", "es", "ev", "ar"):
        if "min" in equipment.get(key, {}):
            return {key: "desc"}
    types = filters.get("type_filters", {}).get("filters", {})
    category = category or types.get("category", {}).get("option")
    roll = None
    if isinstance(query.get("name"), str):
        unique_category, roll = _unique_roll(query["name"], bundle or get_default_bundle())
        category = category or unique_category
    if isinstance(query.get("type"), str):
        hits = (bundle or get_default_bundle()).find_item(query["type"], namespace="ITEM")
        if hits:
            base = hits[0]
            category = category or resolve_slot_or_category(
                base.get("craftable", {}).get("category")
            )
            defences = {"es", "ar", "ev"}.intersection(base.get("armour", {}))
            if (
                len(defences) == 1
                and not query.get("name")
                and not any(g["filters"] for g in groups)
            ):
                return {defences.pop(): "desc"}
    if category in ("weapon.bow", "weapon.crossbow"):
        return {"pdps": "desc"}
    if roll == "ev":
        return {"ev": "desc"}
    if roll:
        weights = {roll: 1}
    elif category in ("weapon.wand", "weapon.staff", "weapon.sceptre") and any(
        g["filters"] and g["type"] != "not" for g in groups
    ):
        # Spellcasters can have no attack panel. Prefer requested spell levels and damage.
        weights = {
            "explicit.stat_124131830": 35,
            "explicit.stat_2974417149": 1,
            "explicit.stat_2891184298": 3,
        }
    elif category and category.startswith("weapon") and category != "weapon.sceptre":
        return {"dps": "desc"}
    elif query.get("name"):
        return {"price": "asc"}
    elif category == "armour.quiver":
        weights = {
            "explicit.stat_1202301673": 40,
            "explicit.stat_681332047": 4,
            "explicit.stat_3032590688": 3,
        }
    elif category == "armour.boots":
        weights = {_MOVE: 5, **_DEFENCE}
    elif category and category.startswith(("armour.", "accessory.")):
        weights = _DEFENCE
    else:
        return {"price": "asc"}

    # Prefer the requested numeric rolls over generic slot defaults.
    requested = {
        f["id"]: round(100 / f["value"]["min"], 4)
        for g in groups
        if g["type"] in ("and", "count")
        for f in g["filters"]
        if f.get("value", {}).get("min", 0) > 0
        and "option" not in f["value"]
        and "|" not in f["id"]
    }
    floor = 1 if roll else 60
    if requested and not roll:
        weights = requested
    elif not roll:
        # Added damage alternatives share units, so their mean rolls can be summed.
        flat = {
            "explicit.stat_3032590688",
            "explicit.stat_1573130764",
            "explicit.stat_4067062424",
            "explicit.stat_1754445556",
        }
        damage = {
            f["id"]: 1
            for g in groups
            if g["type"] in ("and", "count")
            for f in g["filters"]
            if f["id"] in flat
        }
        if damage:
            weights = damage
            floor = 1
    groups[:] = [g for g in groups if g["filters"]]
    if len(groups) >= 3:
        return {"stat." + next(iter(weights)): "desc"}
    # For generic gear a single decent roll can qualify. A unique needs only its variable stat.
    groups.insert(
        0,
        {
            "type": "weight",
            "value": {"min": floor},
            "filters": [
                {"id": tid, "value": {"weight": weight}} for tid, weight in weights.items()
            ],
        },
    )
    return {"statgroup.0": "desc"}


def can_score_publicly(payload: Mapping[str, Any]) -> bool:
    """The count approximation only applies to unconstrained, positive numeric terms."""
    groups = payload["query"]["stats"]
    return bool(
        price_filter(payload["query"]).get("max") is not None
        and payload["sort"] == {"statgroup.0": "desc"}
        and groups
        and groups[0]["type"] == "weight"
        and groups[0]["filters"]
        and "max" not in groups[0].get("value", {})
        and all(
            set(f["value"]) == {"weight"} and f["value"]["weight"] > 0 for f in groups[0]["filters"]
        )
    )


def public_budget_body(payload: dict[str, Any]) -> dict[str, Any]:
    """Compile generated positive weights to a public count query on a copy."""
    body = deepcopy(payload)
    group = body["query"]["stats"][0]
    if group["type"] == "weight":
        # At least one term must contribute >= min_sum / n. Keep caller AND/count groups.
        terms = group["filters"]
        share = group.get("value", {}).get("min", 1) / len(terms)
        group.update(type="count", value={"min": 1})
        for term in terms:
            term["value"] = {"min": max(1, math.floor(share / term["value"]["weight"]))}
        body["sort"] = {"stat." + terms[0]["id"]: "desc"}
    return body


def search_budget(
    trade: Trade2Client, payload: dict[str, Any], *, league: str, securable_only: bool | None = None
) -> tuple[TradeSearchResponse, dict[str, Any]]:
    """Run a generated scoring group within public complexity limits, widening it once."""
    body = public_budget_body(payload)
    wider = deepcopy(body)
    group = payload["query"]["stats"][0]
    if group["type"] == "weight":
        # Try one strong roll first. On sparse markets include balanced rolls that
        # together meet the same sum, which is always enforced after fetching.
        if len(group["filters"]) > 1 and group.get("value", {}).get("min"):
            for term in body["query"]["stats"][0]["filters"]:
                term["value"]["min"] *= 2
    else:
        soft = wider["query"]["stats"][0]
        soft["value"]["min"] = 1
        for term in soft["filters"]:
            term["value"]["min"] = max(1, math.floor(term["value"]["min"] / 2))
    first = trade.search(body, league=league, securable_only=securable_only, sort=body["sort"])
    if first.total >= 3 or first.inexact:
        return first, body
    if wider != body:
        page = trade.search(wider, league=league, securable_only=securable_only, sort=wider["sort"])
        if page.total > first.total:
            return page, wider
    return first, body


def eligible(listing: TradeListing, query: Mapping[str, Any]) -> bool:
    """Recheck mutable listing details after fetch, including the original currency unit."""
    filters = query.get("filters", {})
    trade = filters.get("trade_filters", {}).get("filters", {})
    price = trade.get("price", {})
    currency = price.get("option")
    amount = listing.price_exalted
    if currency == "exalted_divine" and listing.price_currency not in ("exalted", "divine"):
        return False
    if currency and currency != "exalted_divine":
        if listing.price_currency != currency:
            return False
        amount = listing.price_amount
    fee = trade.get("fee", {}).get("max")
    level = filters.get("req_filters", {}).get("filters", {}).get("lvl", {}).get("max")
    corruption = (
        filters.get("misc_filters", {}).get("filters", {}).get("corrupted", {}).get("option")
    )
    return (
        0 < amount <= price.get("max", math.inf)
        and amount >= price.get("min", 0)
        and (query["status"]["option"] != "securable" or listing.is_instant_buyout)
        and (fee is None or (listing.fee is not None and listing.fee <= fee))
        and (level is None or listing.required_level is None or listing.required_level <= level)
        and (corruption is None or str(listing.corrupted).lower() == corruption)
    )


def frontier(points: Sequence[tuple[str, float, float]]) -> set[str]:
    """Return IDs not dominated in (higher gain, lower cost) space, retaining exact ties."""
    best = -math.inf
    ids = set()
    last_price = None
    for lid, gain, price in sorted(points, key=lambda p: (p[2], -p[1])):
        if gain > best or (gain == best and price == last_price):
            ids.add(lid)
            best, last_price = gain, price
    return ids


def _weighted_score(item: Mapping[str, Any], weights: dict[str, float]) -> float | None:
    from poe2brain.trade.stat_matcher import match_mod_line
    from poe2brain.trade.trade2_client import parse_structured_mods

    for entry in item.get("pseudoMods", []):
        text = entry if isinstance(entry, str) else entry.get("description", "")
        if match := re.search(r"Sum: ([+-]?[\d.]+)", text):
            return float(match[1])
    contributions = []
    for mod in parse_structured_mods(item):
        stat = match_mod_line(mod.raw_text, mod.domain)
        if stat is None or stat.value is None:
            continue
        ids = mod.trade_stat_ids or stat.trade_ids
        weight = next((weights[i] for i in ids if i in weights), None)
        if weight is not None:
            contributions.append(weight * stat.value)
        if _LIFE in weights and stat.ref == "# to maximum Life":
            contributions.append(weights[_LIFE] * stat.value)
        if stat.ref == "#% to all Elemental Resistances":
            elements = ["Fire", "Cold", "Lightning"]
        elif re.fullmatch(
            r"#% to (?:Fire|Cold|Lightning|Chaos)"
            r"(?: and (?:Fire|Cold|Lightning|Chaos))? Resistances?",
            stat.ref,
        ):
            elements = stat.ref.removeprefix("#% to ").rsplit(" ", 1)[0].split(" and ")
        else:
            continue
        for element in elements:
            for tid in (_RES, f"pseudo.pseudo_total_{element.lower()}_resistance"):
                if tid in weights:
                    contributions.append(weights[tid] * stat.value)
            if element != "Chaos" and "pseudo.pseudo_total_elemental_resistance" in weights:
                contributions.append(
                    weights["pseudo.pseudo_total_elemental_resistance"] * stat.value
                )
    return round(sum(contributions), 6) if contributions else None


def rank_listings(
    listings: list[TradeListing], raw: Sequence[Mapping[str, Any]], payload: Mapping[str, Any]
) -> list[TradeListing]:
    """Rank a bounded sample by the intended metric, before seller deduplication or slicing."""
    sort = payload["sort"]
    metric = next(iter(sort))
    if sort[metric] != "desc" or metric == "price":
        return listings
    weights = {}
    if metric.startswith("statgroup."):
        group = payload["query"]["stats"][int(metric.split(".")[1])]
        weights = {f["id"]: f["value"]["weight"] for f in group["filters"]}
    elif metric.startswith("stat."):
        weights = {metric[5:]: 1}
    items = {r.get("id") or r["item"].get("id"): r["item"] for r in raw if "item" in r}
    points = []
    for row in listings:
        item = items.get(row.listing_id, {})
        if weights:
            score = _weighted_score(item, weights)
        else:
            score = item.get("extended", {}).get(metric)
            if score is None and metric in ("ar", "es", "ev"):
                from poe2brain.trade.trade2_client import parse_fetch_item

                parsed = parse_fetch_item(item)
                score = {"ar": parsed.armour, "ev": parsed.evasion, "es": parsed.energy_shield}[
                    metric
                ]
        if score is not None:
            row.attribute_score = float(score)
            row.score_per_exalted = round(float(score) / row.price_exalted, 6)
            points.append((row.listing_id, float(score), row.price_exalted))
    if not points:
        return listings
    # A public count search admits matches below the requested sum. Check the sum locally.
    if metric.startswith("statgroup."):
        floor = group.get("value", {}).get("min")
        if floor is not None:
            points = [point for point in points if point[1] >= floor]
            listings = [
                r for r in listings if r.attribute_score is not None and r.attribute_score >= floor
            ]
            if not points:
                return []
    efficient = frontier(points)
    best_value = max(points, key=lambda p: (p[1] / p[2], p[1], -p[2]))
    for row in listings:
        if row.attribute_score is not None:
            row.pareto_optimal = row.listing_id in efficient
            row.best_value = row.listing_id == best_value[0] and best_value[1] > 0
    return sorted(
        listings,
        key=lambda r: (
            r.attribute_score is None,
            -r.attribute_score if r.attribute_score is not None else 0,
            r.price_exalted,
        ),
    )
