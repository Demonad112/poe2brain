# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from poe2brain.pob import BuildService, Pob2Bridge
from poe2brain.pob.gear_score import execute_gear_score
from poe2brain.pob.optimization import _gaps, execute_optimization
from poe2brain.pob.upgrades import _mod_fit, _parse_pob_item_mods


@pytest.fixture(scope="module")
def ice_shot() -> Iterator[BuildService]:
    code = (Path(__file__).parent / "fixtures" / "iceshot_code.txt").read_text().strip()
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        service.load_build(code)
        yield service


def test_relative_gaps_keep_absolute_targets_and_unknowns() -> None:
    stats = dict(
        Str=45,
        ReqStr=48,
        Dex=80,
        ReqDex=70,
        Int=60,
        ReqInt=50,
        ManaUnreserved=8,
        ManaCost=10,
        ManaPerSecondCost=20,
        ManaRegenRecovery=12,
        SpiritUnreserved=-2,
        Life=100,
        MissingFireResist=5,
        MissingColdResist=0,
        MissingLightningResist=0,
    )
    deficits = _gaps(stats, None, False, True)
    assert _gaps(stats, None, False, True, deficits) == {}
    assert _gaps(dict(stats, Str=46, ManaCost=9), 110, True, True, deficits) == {
        "Life": 10,
        "Fire": 5,
    }
    worse = dict(
        stats, ReqStr=49, Dex=69, ManaCost=11, ManaPerSecondCost=25, SpiritUnreserved=-5, Int=None
    )
    assert _gaps(worse, None, False, True, deficits) == {
        "Str": 1,
        "Dex": 1,
        "Int": None,
        "Mana": 1,
        "ManaRegenRecovery": 4,
        "Spirit": 3,
    }


def test_ice_shot_optimizers_preserve_existing_deficits(ice_shot: BuildService) -> None:
    original = ice_shot.export_build(fmt="xml")
    supports = execute_optimization(ice_shot, slot="main", mode="supports", max_evals=16)
    baseline = supports["baseline_deficits"]
    assert baseline["Str"] == 3 and baseline["ManaRegenRecovery"] > 0
    assert supports["best"]["links"][0] == "Ice Shot"
    assert not supports["unmet_constraints"]

    respec = execute_optimization(ice_shot, slot="main", mode="respec", max_evals=12)
    assert respec["baseline_deficits"] == {"Str": 3}
    assert all(not respec[key]["unmet_constraints"] for key in ("greedy", "improved"))

    joint = execute_optimization(ice_shot, slot="main", mode="joint", max_evals=16)
    assert joint["baseline_deficits"] == baseline
    assert joint["changes"] and joint["net_gain"] > 0
    assert not joint["unmet_constraints"]
    for after in (supports["best"]["after"], joint["after"]):
        assert after["ReqStr"] - after["Str"] <= baseline["Str"]
        assert (
            after["ManaPerSecondCost"] * 0.8 - after["ManaRegenRecovery"]
            <= baseline["ManaRegenRecovery"]
        )
    assert ice_shot.export_build(fmt="xml") == original


def test_ice_shot_rare_tiers_and_max_rolls(ice_shot: BuildService) -> None:
    gear = ice_shot.inspect_build("main", include_item_raw=True)["items"]
    rares = {item["slot"]: item["raw"] for item in gear if "Rarity: RARE" in item["raw"]}
    report = execute_gear_score(ice_shot)
    items = {item["equipment_slot"]: item["lines"] for item in report["items"]}
    explicit = []
    assert len(rares) == 9
    for slot in rares:
        lines = items[slot]
        explicit.extend(r for r in lines if r["group"] in {"explicit", "crafted", "desecrated"})
        (weakest,) = (r for r in lines if r["weakest"])
        assert weakest["score"] == min(r["score"] for r in lines if r["must_not_remove"] is False)
    assert len(explicit) == 53
    resolved = [r for r in explicit if r["display_tier"] is not None]
    assert len(resolved) >= 0.70 * len(explicit)
    for row in resolved:
        assert 0 <= row["roll_percentile"] <= 100
        assert row["removal_delta"] is not None
        assert row["max_roll"] is not None
        assert row["max_roll_delta"] is not None

    bow = {r["text"]: r for r in items["Weapon 1"]}
    physical = bow["188% increased Physical Damage"]
    assert not physical["weakest"]
    assert physical["display_tier"] == 3
    assert physical["roll_percentile"] == 64.3
    assert physical["max_roll"] == "258% increased Physical Damage"
    assert physical["max_roll_delta"]["CombinedDPS"] > 0
    assert bow["+76 to Accuracy Rating"]["display_tier"] == 5
    parsed = _parse_pob_item_mods(rares["Weapon 1"])
    assert parsed.prefix_count == parsed.suffix_count == 3
    fit = next(_mod_fit(m) for m in parsed.mods if m.raw_text == physical["text"])
    for key in ("display_tier", "roll_percentile", "max_roll"):
        assert fit[key] == physical[key]

    chest = {r["text"]: r for r in items["Body Armour"]}
    assert chest["+39 to Evasion Rating"]["max_roll"] == "+50 to Evasion Rating"
    assert chest["+12 to maximum Energy Shield"]["display_tier"] == 2
    assert chest["35% increased Evasion and Energy Shield"]["roll_percentile"] == 40
    assert chest["+152 to Evasion Rating"]["max_roll"] == "+161 to Evasion Rating"


@pytest.mark.parametrize("accuracy", ["", "+9999 to Accuracy Rating", "+76 to Accuracy Rating"])
def test_merged_roll_needs_unambiguous_evidence(accuracy: str) -> None:
    # 190 can be T3 or T2 when combined with the T5 accuracy hybrid.
    parsed = _parse_pob_item_mods(
        "Rarity: RARE\nTrial\nGuardian Bow\nItem Level: 77\nImplicits: 0\n"
        f"190% increased Physical Damage\n{accuracy}"
    )
    fit = _mod_fit(parsed.mods[0])
    assert fit["display_tier"] is fit["roll_percentile"] is fit["max_roll"] is None
