# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from poe2brain.cli import app
from poe2brain.config import get_build_store_path, get_pob2_dir, get_pob_slot_snapshot_path
from poe2brain.knowledge.tree import load_passive_tree_from_sqlite
from poe2brain.mcp import common
from poe2brain.mcp.pob_tools import (
    poe2_pob_compare,
    poe2_pob_export,
    poe2_pob_what_if,
)
from poe2brain.mcp.trade_tools import poe2_plan_upgrades
from poe2brain.models.trade import BudgetOffer
from poe2brain.ninja.store import BuildStore
from poe2brain.pob import BuildService, Pob2Bridge
from poe2brain.pob.budget import plan_budget_upgrades


@pytest.fixture(scope="module")
def direct():
    bridge = Pob2Bridge(pob2_dir=get_pob2_dir(), auto_bootstrap=False, use_daemon=False)
    with BuildService(bridge=bridge, owns_bridge=True) as service:
        service.create_character("Sorceress", "Stormweaver", level=85, slot="base")
        service.set_gem_links(["Spark 10/0"], slot="base")
        yield service


@pytest.fixture
def player(direct, tmp_path, monkeypatch):
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("POE2BRAIN_BUILD_STORE_PATH", str(tmp_path / "peers.sqlite"))
    monkeypatch.setattr(common, "get_build_service", lambda: direct)
    direct.clone_slot("base", "main")
    common.save_pob_slot_snapshot(direct, "main")
    return direct


def test_cross_slot_combat_presets_and_cli(player):
    player.clone_slot("main", "boss")
    player.set_config(
        {"enemyIsBoss": "None", "usePowerCharges": True, "conditionEnemyShocked": True},
        custom_mods="100% increased Spell Damage",
        slot="boss",
    )
    common.save_pob_slot_snapshot(player, "boss")
    saved = poe2_pob_what_if(slot="boss", preset_save="mapping")
    assert saved["config"]["conditionEnemyShocked"] is True
    assert saved["config"]["usePowerCharges"] is True
    assert saved["config"]["enemyIsBoss"] == "None"
    assert not any(k.startswith("quest") or k == "customMods" for k in saved["config"])
    result = CliRunner().invoke(app, ["pob", "preset", "list", "--json"])
    assert json.loads(result.stdout)["presets"] == ["mapping"]
    before = get_pob_slot_snapshot_path().read_bytes()
    preview = poe2_pob_what_if(preset_apply="mapping")
    assert preview["rolled_back"] and preview["effective_dps_delta"] != 0
    assert get_pob_slot_snapshot_path().read_bytes() == before
    assert player.inspect_build()["config"]["input"]["enemyIsBoss"] == "Pinnacle"
    applied = poe2_pob_what_if(preset_apply="mapping", apply=True)
    assert applied["applied"] and applied["config_diff"] == preview["config_diff"]
    assert applied["effective_dps_delta"] == pytest.approx(preview["effective_dps_delta"])
    assert applied["total_ehp_delta"] == pytest.approx(preview["total_ehp_delta"])
    assert get_pob_slot_snapshot_path().read_bytes() != before
    assert player.inspect_build()["config"]["customMods"] == ""
    assert poe2_pob_what_if(preset_apply="unknown")["ok"] is False


def _ring(number, name, *mods):
    return BudgetOffer(
        slot=f"Ring {number}",
        listing_id=name,
        item_text="\n".join(["Rarity: RARE", name, "Gold Ring", "Implicits: 0", *mods]),
    )


def test_owned_floor_repair_and_infeasible_baseline(player):
    before = player.get_stats()
    offers = [
        _ring(1, "Spark Loop", "50% increased Lightning Damage"),
        _ring(1, "Ember Loop", "+40% to Fire Resistance"),
        _ring(2, "Storm Coil", "10% increased Lightning Damage"),
        _ring(2, "Ember Coil", "+40% to Fire Resistance", "+50 to maximum Life"),
    ]
    floors = {"Life": before.life, "FireResist": before.fire_resist + 30, "ChaosResist": 0}
    report = poe2_plan_upgrades(offers=offers, floors=floors)
    (plan,) = report["plans"]
    assert [p["listing_id"] for p in plan["picks"]] == ["Spark Loop", "Ember Coil"]
    assert plan["spent_exalted"] == 0
    (check,) = report["floor_checks"]
    assert check["binding_constraints"] == [
        {"stat": "FireResist", "minimum": floors["FireResist"], "actual": before.fire_resist}
    ]
    assert check["repair"]["substitutions"] == [
        {"slot": "Ring 2", "from": "Storm Coil", "to": "Ember Coil"}
    ]
    assert check["repair"]["stats"]["ChaosResist"] == 0
    impossible = plan_budget_upgrades(player, slot="main", offers=offers, floors={"Life": 1e8})
    assert impossible.plans == [] and impossible.floor_checks[0]["repair"] is None
    with pytest.raises(ValueError, match="Unknown"):
        plan_budget_upgrades(player, slot="main", offers=offers, floors={"NotAStat": 1})
    assert player.get_stats() == before


def test_leveling_order_grounded_connected_and_isolated(player):
    player.alloc_passive_nodes([4739, 18845, 44871, 44484])
    player.equip_item(_ring(1, "Ruby Coil", "+25 to maximum Life").item_text, target_slot="Ring 1")
    common.save_pob_slot_snapshot(player, "main")
    before = player.get_stats()
    order = json.loads(poe2_pob_export(fmt="leveling_order")["exported"])
    assert order["tree_version"] == player.inspect_build()["tree"]["treeVersion"]
    assert not order["unrouted_node_ids"]
    first = order["bands"][0]["passives"]
    assert first[0]["node_id"] == 4739 and first[0]["dps_per_point"] > 0
    assert [step["level"] for step in first] == [2, 3, 4]
    tree = load_passive_tree_from_sqlite()
    chosen = {tree._class_start_by_name["Sorceress"]}
    for step in first:
        assert tree.adjacency[step["node_id"]] & chosen
        chosen.add(step["node_id"])
    assert order["bands"][1]["passives"][0]["ascendancy"]
    assert any(r["source"] == "Hinekora" for b in order["bands"] for r in b["trial_rewards"])
    assert any(r["quest_points"] for r in order["bands"][0]["quest_rewards"])
    gear = order["equipment_order"]
    assert {r["kind"] for r in gear} == {"gear", "gem"}
    assert all(r["required_level"] is not None for r in gear)
    assert player.get_stats() == before


def test_local_peer_filter_dedup_skip_and_top_five(player):
    store = BuildStore(get_build_store_path())
    store.upsert_many(
        [
            dict(
                account="a",
                character="one",
                main_skill="Spark",
                support_gems=["Rapid Casting I", "Rapid Casting I"],
                keystones=["Conduit"],
                passive_notables=["Missing node"],
                unique_items=["One", "Two", "Three"],
            ),
            dict(
                account="b", character="two", main_skill="Spark", support_gems=["Rapid Casting I"]
            ),
            dict(
                account="c",
                character="bad",
                main_skill="Spark",
                notes=["export_missing_main_skill: no skill"],
                support_gems=["Other"],
            ),
            dict(account="d", character="other", main_skill="Arc", support_gems=["Other"]),
        ]
    )
    out = poe2_pob_compare(peer_filter={"skill": "Spark"})
    assert (out["peer_count"], out["skipped_peers"]) == (2, 1)
    assert all(r["name"] != "Other" for r in out["frequencies"])
    assert len(out["frequencies"]) == 6 and len(out["changes"]) == 5
    assert out["frequencies"][0]["count"] == 2
    assert out["changes"][0]["name"] == "Rapid Casting I"
    assert out["changes"][0]["dps_delta"] > 0
    assert out["changes"][-1]["dps_delta"] is None
    assert next(r for r in out["changes"] if r["name"] == "Conduit")["points"] > 1


def test_peer_codes_and_mocked_url(player, monkeypatch):
    player.clone_slot("main", "other")
    player.equip_item(
        "Rarity: UNIQUE\nAndvarius\nGold Ring\nImplicits: 0\n+10 to Dexterity\n"
        "-20% to all Elemental Resistances",
        target_slot="Ring 1",
        slot="other",
    )
    code = player.export_build("other")
    peer = SimpleNamespace(pob_code=code, notes=["export_missing_main_skill"])
    monkeypatch.setattr(
        common, "get_ninja_service", lambda: SimpleNamespace(fetch_character=lambda *a, **kw: peer)
    )
    before = player.get_stats()
    result = poe2_pob_compare(peers=[code, "https://pobb.in/example", player.export_build()])
    assert result["peer_count"] == 2 and result["skipped_peers"] == 1
    (change,) = result["changes"]
    assert change["name"] == "Andvarius" and change["share"] == 0.5
    assert change["equipment_slot"] == "Ring 1" and change["ehp_delta"] < 0
    assert player.get_stats() == before
