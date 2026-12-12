# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

_RULES = (
    "Call poe2_status first. Honor its game_realm and configured lang. Ask if realm is unset. "
    "For cn use names_zh and skip international ladder and market calls. "
    "Never guess numbers. Cite tool outputs and report missing values as None.\n"
)


def register_prompts(server: FastMCP, profile: str) -> None:
    full = profile == "full"

    @server.prompt()
    def build_review(pob_or_url: str) -> str:
        """Audit a PoB build and rank three fixes by measured impact."""
        measure = (
            "Test each change separately with poe2_pob_what_if(apply=false)."
            if full
            else "Measure socket and support changes with poe2_pob_optimize_runes and "
            "poe2_pob_supports."
        )
        return (
            f"{_RULES}Run poe2_pob_load(source={pob_or_url!r}), then poe2_pob_audit(full=true) "
            "on the same build. Read defense_layers for avoidance, mitigation and recovery. "
            "Check resists, Spirit and life/ES before damage. "
            f"{measure} Rank the top 3 fixes with before/after stat deltas and tradeoffs."
        )

    @server.prompt()
    def league_starter(goal: str, budget: str, hardcore: bool) -> str:
        """Choose a league starter and outline its leveling plan."""
        preset = "hc_tank" if hardcore else "league_start"
        snapshot = "poe2_ninja_snapshots" if full else "the search result's snapshot"
        return (
            f"{_RULES}Choose a starter for {goal!r} within {budget!r}, hardcore={hardcore}. "
            f"On international, check {snapshot} for freshness and compare "
            f"poe2_ninja_search results using preset='{preset}' in the matching league. "
            "For cn use poe2_search_knowledge and player-supplied builds. "
            "Weigh survival and gear dependence. Run poe2_explain_mechanic on the chosen skill. "
            "Justify one pick and give a leveling plan with skills, supports, gear priorities "
            "and the transition to maps."
        )

    @server.prompt()
    def gear_upgrade(slot: str, budget_divines: float) -> str:
        """Rank affordable upgrades for an equipment slot on the loaded build."""
        evaluate = (
            "Measure each candidate with poe2_pob_eval_item using item_text and price_exalted. "
            if full
            else ""
        )
        return (
            f"{_RULES}Upgrade equip_slot={slot!r} on the loaded build for up to "
            f"{budget_divines} Divine. Use Exalted=1.0. On international, multiply the budget "
            "by divine_exalted from poe2_currency_price(query='rates'), then run "
            "poe2_find_upgrades with that max_exalted. Ask for an Exalted cap if the rate "
            "is missing. For cn request the cap and priced item offers. "
            f"{evaluate}Run poe2_plan_upgrades with the Exalted cap in budgets and either "
            "offers or equip_slots. Rank by stat gain per Exalted and flag defensive losses."
        )

    @server.prompt()
    def craft_plan(base: str, target_mods: str, budget: str) -> str:
        """Plan a craft for target modifiers and a spending limit."""
        level = (
            "Find the best item level with poe2_craft_sweetspot and check poe2_craft_odds "
            "at that ilvl. "
            if full
            else "Ask for the item level. Use the full profile for optimal level and hit odds. "
        )
        return (
            f"{_RULES}Use base={base!r} and target={target_mods!r} throughout. "
            f"{level}Run poe2_craft_plan at the same ilvl. For cn use offline_prices=true "
            "and ask for local prices. Compare expected cost with the budget of "
            f"{budget!r}. Give ordered steps, hit odds where available and a stop condition."
        )
