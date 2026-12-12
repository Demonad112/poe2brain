# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from poe2brain.cli import app
from poe2brain.config import get_pob2_dir
from poe2brain.knowledge.db import GamedataDB
from poe2brain.mcp import common, pob_tools, trade_tools
from poe2brain.models.builds import BuildStats, DewateredAudit, HcRipAuditReport, WhatIfReport
from poe2brain.pob import BuildService, Pob2Bridge
from poe2brain.pob import encounters as enc
from poe2brain.pob.optimizer import PassiveNodeUpgrade


def test_catalog_benchmarks_are_separate_from_hits() -> None:
    service = Mock()
    stats = BuildStats(phys_max_hit=12000, chaos_immune=True, effective_dps=500)
    result = enc.boss_check(service, "test", "Xesht", stats)
    assert result["encounter"] == "Twisted Domain"
    assert result["hc_slam_benchmark"]["meets_target"]
    assert result["verdict"] is result["boss_life"] is result["time_to_kill_seconds"] is None
    assert result["sustainable_pinnacle_dps"] == 500
    assert [h["damage_type"] for h in result["hits"]] == ["physical", "chaos", "lightning"]
    assert all(h["base_hit"] is h["survives"] is h["fix"] is None for h in result["hits"])
    assert result["max_hits"]["lightning"] is None
    assert enc.boss_check(service, "test", "The Arbiter of Ash", stats)["boss"] == "Arbiter of Ash"
    assert enc.boss_check(service, "test", "Zarokh", stats)["hc_slam_benchmark"]["target"] == 6000
    service.what_if.assert_not_called()


def test_trial_verdict_and_partial_improvement() -> None:
    service = Mock()
    stats = BuildStats(phys_max_hit=3000)
    trials = Mock()
    trials.sekhema_zarokh.verdict = "high_risk"
    service._scratch_slot.return_value = nullcontext("probe")
    service.rank_passive_upgrades.return_value = [
        PassiveNodeUpgrade(node_id=1, name="Test", path_node_ids=[1], full_path_delta=25)
    ]
    service.what_if.return_value = WhatIfReport(
        baseline_stats=stats, after_stats=BuildStats(phys_max_hit=3025)
    )
    check = enc.boss_check(service, "test", "Zarokh", stats, trials)
    assert check["hc_trial_verdict"] == "high_risk" and check["verdict"] is None
    fix = check["hc_slam_benchmark"]["fix"]
    assert not fix["meets_target"] and fix["after"] == 3025


def test_synthetic_lethal_hit_uses_cheapest_confirmed_path(monkeypatch) -> None:
    spec = {
        "name": "Test",
        "encounter": "Fixture",
        "life": 5000,
        "hits": [("A", "fire", 100), ("B", "cold", 99), ("C", "chaos", 200)],
    }
    monkeypatch.setattr(enc, "pinnacle_encounter", lambda name: spec)
    service = Mock()
    service._scratch_slot.return_value = nullcontext("probe")
    service.rank_passive_upgrades.return_value = [
        PassiveNodeUpgrade(
            node_id=i, name=str(i), path_node_ids=list(range(1, i + 1)), full_path_delta=i * 10
        )
        for i in (3, 1, 2)
    ]
    stats = BuildStats(fire_max_hit=100, cold_max_hit=100, chaos_immune=True, effective_dps=200)
    service.what_if.side_effect = [
        WhatIfReport(baseline_stats=stats, after_stats=BuildStats(fire_max_hit=value))
        for value in (100, 120)
    ]
    result = enc.boss_check(service, "test", "Test", stats)
    assert result["verdict"] == "lethal"
    assert result["time_to_kill_seconds"] == 25
    assert [h["survives"] for h in result["hits"]] == [False, True, True]
    assert result["hits"][0]["fix"] == {
        "notable": "2",
        "points": 2,
        "path_node_ids": [1, 2],
        "before": 100,
        "after": 120,
        "meets_target": True,
    }
    assert service.what_if.call_count == 2
    service.what_if.assert_called_with(slot="probe", alloc_node_ids=[1, 2])
    service.rank_passive_upgrades.assert_called_with(slot="probe", stat="FireMaximumHitTaken")
    spec["hits"] = [("B", "cold", 99)]
    assert enc.boss_check(service, "test", "Test", stats)["verdict"] == "survives_known_hits"
    assert enc.boss_check(service, "test", "Test", BuildStats())["time_to_kill_seconds"] is None


def test_waystone_spawn_weights_and_missing_data() -> None:
    with GamedataDB() as db:
        for tier, bounds in [(1, [10, 14]), (6, [15, 19]), (15, [20, 25]), (16, [26, 30])]:
            assert enc._map_rolls(db, tier)["waystone_more_life_pct"] == bounds
        with pytest.raises(ValueError, match="Waystone tier"):
            enc._map_rolls(db, 17)
        rolls = enc._map_rolls(db, 15)
    assert rolls["tablet_effectiveness_pct"] == [10, 15]
    monster = {"level": 80, "life": 100, "mapLifeMultiplier": 1, "hits": {"fire": 100}}
    row = enc._monster_row(BuildStats(fire_max_hit=119), monster, rolls, "normal")
    assert row["hits_to_kill"] is row["hits_with_life_roll"] is None
    assert row["incoming"]["cold"]["survives"] is None
    assert row["incoming"]["fire"]["survives"] is True
    assert row["incoming"]["fire"]["survives_max_damage_roll"] is False
    monster["averageHit"] = 40
    row = enc._monster_row(BuildStats(), monster, rolls, "normal")
    assert row["hits_to_kill"] == 3 and row["hits_with_life_roll"] == [3, 4]


def test_cli_and_mcp_share_offline_checks(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("POE2BRAIN_NO_UPDATE_CHECK", "1")
    monkeypatch.setenv("POE2BRAIN_NO_AUTO_UPDATE", "1")
    service = Mock()
    stats = BuildStats(phys_max_hit=15000, effective_dps=10)
    service.audit_hc_rip_risks.return_value = HcRipAuditReport(
        dewatered_audit=DewateredAudit(
            raw_stats=BuildStats(effective_dps=999), sustainable_pinnacle_stats=stats
        )
    )
    service._scratch_slot.return_value = nullcontext("probe")
    service.set_config.return_value = stats
    service.bridge.call.return_value = {
        "level": 80,
        "life": 100,
        "averageHit": 45,
        "mapLifeMultiplier": 1,
        "hits": {"physical": 100},
    }
    monkeypatch.setattr(common, "get_build_service", lambda: service)
    monkeypatch.setattr(common, "ensure_pob_slot_loaded", Mock())
    monkeypatch.setattr(common, "get_economy_service", lambda: pytest.fail("live prices"))
    runner = CliRunner()
    boss = pob_tools.poe2_pob_hc_audit(boss="Trialmaster", slot="ref")["boss_check"]
    assert boss["sustainable_pinnacle_dps"] == 10
    assert "boss_check" not in pob_tools.poe2_pob_hc_audit()
    assert boss["hc_trial_verdict"] is None
    cli = runner.invoke(app, ["pob", "boss-check", "Trialmaster", "--slot", "ref", "--json"])
    assert cli.exit_code == 0, cli.output
    assert json.loads(cli.stdout)["hits"] == boss["hits"]
    report = trade_tools.poe2_farming_strategy(map_tier=15)
    assert report["slot"] == "main" and report["monster_level"] is None
    cli = runner.invoke(app, ["pob", "map-check", "--tier", "15", "--json"])
    assert cli.exit_code == 0, cli.output
    assert json.loads(cli.stdout)["rarities"] == report["rarities"]
    assert report["rarities"]["normal"]["hits_to_kill"] == 3
    for rarity in ("magic", "rare", "unique"):
        assert report["rarities"][rarity]["hits_to_kill"] is None


def test_direct_pob_map_and_read_only_boss(tmp_path, monkeypatch) -> None:
    runtime = get_pob2_dir()
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    fixture = Path(__file__).parents[1] / "benchmarks" / "fixtures" / "amazon_ice_shot.xml"
    with (
        BuildService(
            bridge=Pob2Bridge(pob2_dir=runtime, use_daemon=False, auto_bootstrap=False),
            owns_bridge=True,
        ) as service,
        GamedataDB() as db,
    ):
        stats = service.load_build(fixture.read_text(), slot="test")
        boss = enc.boss_check(service, "test", "Gozen", stats)
        assert "Rustbowl" in boss["encounter"] and boss["hits"] is None
        with pytest.raises(LookupError):
            enc.boss_check(service, "test", "unknown boss", stats)
        report = enc.map_check(service, db, "test", 15)
        normal = report["rarities"]["normal"]
        assert normal["average_hit"] > 0 and normal["hits_to_kill"] >= 1
        assert normal["incoming"]["physical"]["base_hit"] > 0
        assert "Irradiated" in report["tablet_rules"]
        assert service.get_stats(slot="test").effective_dps == pytest.approx(stats.effective_dps)
