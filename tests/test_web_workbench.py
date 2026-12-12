# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Exercise the studio dispatcher against a warm, direct PoB2 process without network sockets."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from poe2brain.config import get_pob2_dir, get_pob_slot_snapshot_path
from poe2brain.http import Poe2HttpClient
from poe2brain.ninja.xml_inspector import decode_pob2_code_to_xml
from poe2brain.pob import BuildService, Pob2Bridge
from poe2brain.upgrade_auditor import get_example_build
from poe2brain.web_app import AuditWebEngine, create_audit_http_server
from poe2brain.web_workbench import _summary

HEADERS = {"Content-Type": "application/json"}


@pytest.fixture(scope="module")
def service(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BuildService]:
    def fetch(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://pobb.in/fixture/raw"
        return httpx.Response(200, text=get_example_build("amazon").pob_code)

    client = Poe2HttpClient(sync_transport=httpx.MockTransport(fetch))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("POE2BRAIN_POB2_DIR", str(get_pob2_dir()))
        patch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path_factory.mktemp("workbench")))
        with BuildService(
            bridge=Pob2Bridge(use_daemon=False, auto_bootstrap=False),
            owns_bridge=True,
            http_client=client,
        ) as svc:
            yield svc
        client.close()


@pytest.fixture
def engine(service: BuildService) -> AuditWebEngine:
    return AuditWebEngine(service=service, default_live_trade=False)


def post(engine: AuditWebEngine, action: str, status: int = 200, **params: Any) -> dict:
    response = engine.handle_request(
        "POST", "/api/workbench/" + action, HEADERS, json.dumps(params).encode()
    )
    data = response.json()
    assert response.status == status, data.get("error")
    assert data["ok"] == (status == 200)
    return data


def test_load_build_claims_only_fully_unselected_fixed_rewards(
    service: BuildService, unclaimed_campaign_code: str
) -> None:
    loaded = service.load_build(unclaimed_campaign_code)
    assert loaded.spirit_total == loaded.spirit_unreserved == 100
    assert any("level >= 65" in w for w in loaded.import_warnings)
    rewards = service.inspect_build()["config"]["questRewards"]
    assert all(q["selected"] == (q["kind"] == "fixed") for q in rewards)

    saved = service.export_build()
    reloaded = service.load_build(saved)
    assert reloaded.spirit_total == loaded.spirit_total
    assert not any("fixed campaign" in w for w in reloaded.import_warnings)

    xml = decode_pob2_code_to_xml(unclaimed_campaign_code)
    early = service.load_build(xml.replace('level="90"', 'level="64"'))
    assert not any("fixed campaign" in w for w in early.import_warnings)
    assert not any(q["selected"] for q in service.inspect_build()["config"]["questRewards"])

    beira = 'name="questAct 1ClearfellBeira" boolean="false"'
    partial = service.load_build(xml.replace(beira, beira.replace("false", "true")))
    assert not any("fixed campaign" in w for w in partial.import_warnings)
    assert sum(q["selected"] for q in service.inspect_build()["config"]["questRewards"]) == 1
    assert partial.life < loaded.life
    assert partial.fire_resist < loaded.fire_resist


def test_load_build_preserves_choice_at_campaign_threshold(
    service: BuildService, unclaimed_campaign_code: str
) -> None:
    xml = decode_pob2_code_to_xml(unclaimed_campaign_code).replace('level="90"', 'level="65"')
    key = "questAct 3Venom CryptsVenom Draught"
    choice = "25% increased Mana Regeneration Rate"
    selected = f'<Input name="{key}" string="{choice}"/>'
    loaded = service.load_build(xml.replace("</ConfigSet>", selected + "</ConfigSet>"))
    assert loaded.spirit_total == 100
    rewards = service.inspect_build()["config"]["questRewards"]
    chosen = [q for q in rewards if q["kind"] == "choice" and q["selected"]]
    assert [(q["key"], q["reward"]) for q in chosen] == [(key, choice)]


def test_workbench_load_restores_campaign_spirit(
    engine: AuditWebEngine, unclaimed_campaign_code: str
) -> None:
    loaded = post(engine, "load", pob_code=unclaimed_campaign_code)
    assert loaded["summary"]["spirit_total"] == loaded["summary"]["spirit_unreserved"] == 100
    assert any("fixed campaign" in w for w in loaded["import_warnings"])
    saved = post(engine, "load", pob_code=loaded["pob_code"])
    assert saved["summary"] == loaded["summary"]
    assert not any("fixed campaign" in w for w in saved["import_warnings"])


def test_workbench_edits_export_and_restore_snapshots(
    engine: AuditWebEngine, service: BuildService
) -> None:
    saved = get_pob_slot_snapshot_path("candidate")
    saved.parent.mkdir(parents=True, exist_ok=True)
    original = decode_pob2_code_to_xml(get_example_build("amazon").pob_code)
    saved.write_text(original, encoding="utf-8")
    service.create_character("Warrior", "Titan", level=55, slot="caller")
    caller = service.get_stats("caller")
    start = post(engine, "load", slot="candidate")
    assert start["main_skill"] == "Ice Shot"
    assert start["summary"]["main_skill_dps"] > 0
    assert start["summary"]["spirit_total"] >= start["summary"]["spirit_unreserved"]
    assert len(start["summary"]) == 10

    def edit(state: dict, **change: Any) -> dict:
        result = post(engine, "edit", pob_code=state["pob_code"], edit=change)
        assert result["before"] == pytest.approx(state["summary"])
        for key, value in result["summary"].items():
            assert result["delta"][key] == pytest.approx(value - state["summary"][key])
        return result

    route = post(engine, "path", pob_code=start["pob_code"], path_to="Clean Shot")["path"]
    assert route["point_cost"] > 0 and route["path_node_ids"][-1] == route["node_id"]
    allocated = edit(start, op="toggle_passive", path_to=route["node_id"])
    assert allocated["path"] == route
    assert allocated["delta"]["main_skill_dps"] != 0
    removed = edit(allocated, op="toggle_passive", path_to="Clean Shot")
    assert removed["path"]["path_node_ids"] == [] and removed["path"]["point_cost"] == 0

    # Removing the target leaves its travel nodes allocated even if DPS stays flat.
    remaining = post(engine, "path", pob_code=removed["pob_code"], path_to=route["node_id"])
    assert remaining["path"]["path_node_ids"] == [route["node_id"]]

    equipped = edit(
        allocated,
        op="equip",
        equip_slot="Ring 1",
        item_text=(
            "Item Class: Rings\nRarity: Rare\nTest Loop\nIron Ring\n--------\n"
            "Item Level: 80\n--------\nAdds 1 to 4 Physical Damage to Attacks (implicit)\n"
            "--------\n+100 to maximum Life\n+30% to Fire Resistance"
        ),
    )
    assert "Test Loop" in equipped["items"]["Ring 1"]
    assert equipped["delta"]["life"] != 0
    swapped = edit(equipped, op="replace_support", gem="Ice Bite II", support="Rapid Attacks I")
    assert any(g["name"] == "Rapid Attacks I" and g["isSupport"] for g in swapped["gems"])
    assert not any(g["name"] == "Ice Bite II" for g in swapped["gems"])
    changed = edit(swapped, op="set", gem="Ice Shot", level=19, quality=0)
    assert changed["delta"]["main_skill_dps"] != 0
    exported = post(engine, "load", pob_code=changed["pob_code"])
    assert exported["summary"] == pytest.approx(changed["summary"])
    assert exported["items"] == equipped["items"]
    gem = next(g for g in exported["gems"] if g["name"] == "Ice Shot")
    assert (gem["level"], gem["quality"]) == (19, 0)
    assert post(engine, "load", pob_code=equipped["pob_code"])["gems"] == start["gems"]
    slots = service.list_slots()
    assert slots["activeSlot"] == "caller"
    assert all(not entry["slot"].startswith("__") for entry in slots["slots"])
    assert service.get_stats("caller") == caller
    assert saved.read_text(encoding="utf-8") == original


def test_url_import_and_failed_edit_leave_no_scratch(engine: AuditWebEngine, service: BuildService):
    loaded = post(engine, "load", pob_code="https://pobb.in/fixture")
    assert loaded["main_skill"] == "Ice Shot"
    before = service.list_slots()
    post(
        engine,
        "edit",
        422,
        pob_code=loaded["pob_code"],
        edit={"op": "replace_support", "gem": "Ice Bite II", "support": "Rapid Casting I"},
    )
    post(engine, "path", 422, pob_code=loaded["pob_code"], path_to="Projectile Damage")
    assert service.list_slots() == before


def test_workbench_local_only_and_request_contract(engine: AuditWebEngine, tmp_path: Path):
    with pytest.raises(ValueError, match="localhost"):
        create_audit_http_server("0.0.0.0", 0)
    page = engine.handle_request("GET", "/?lang=zh", {}).text()
    assert "构筑工作台" in page and "Build workbench" in page and "wb-undo" in page
    for action in ("load", "edit", "path"):
        path = "/api/workbench/" + action
        assert engine.handle_request("GET", path, {}).status == 405
        assert engine.handle_request("POST", path, {}, b"{}").status == 415
        assert engine.handle_request("POST", path, HEADERS, b"{").status == 400
        assert engine.handle_request("POST", path, HEADERS, b"x" * 524289).status == 413
    file = tmp_path / "build.xml"
    file.write_text(decode_pob2_code_to_xml(get_example_build("amazon").pob_code))
    post(engine, "load", 422, pob_code=str(file))
    post(engine, "load", 422, slot="../build")
    post(engine, "load", 422, slot="main", pob_code="example:amazon")
    post(engine, "load", 422, pob_code="http://127.0.0.1/private")
    post(engine, "edit", 422, pob_code="example:amazon", edit={"op": "delete_slot"})
    post(
        engine,
        "edit",
        422,
        pob_code="example:amazon",
        edit={"op": "set", "gem": "Ice Shot", "skill_group": 2, "level": 19},
    )


def test_workbench_preserves_gaps_and_selected_skill_dps():
    from poe2brain.models.builds import BuildStats

    summary = _summary(
        {
            "stats": BuildStats(main_skill="Spark"),
            "raw_pob_stats": {
                "FullDPS": 1000,
                "PlayerSkillDPS": 200,
                "SpiritCalculated": False,
                "Spirit": 0,
                "FireResist": 0,
            },
        }
    )
    assert summary["main_skill_dps"] == 200
    assert summary["fire_resist"] == 0
    assert summary["life"] is summary["total_ehp"] is summary["spirit_total"] is None
