# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from poe2brain.cli import app
from poe2brain.mcp import common
from poe2brain.mcp.pob_tools import poe2_pob_export, poe2_pob_import_local
from poe2brain.models.builds import BuildStats, DewateredAudit
from poe2brain.pob.leveling_pack import build_ggg_milestone_pack
from poe2brain.pob.slot_sync import execute_slots_sync


@pytest.fixture(autouse=True)
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "cache"
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("POE2BRAIN_NO_UPDATE_CHECK", "1")
    monkeypatch.setenv("POE2BRAIN_NO_AUTO_UPDATE", "1")
    (root / "pob_slots").mkdir(parents=True)
    return root


def cli(*args: str) -> dict:
    result = CliRunner().invoke(app, [*args, "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def test_revision_snapshots_and_diffs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc = Mock()
    monkeypatch.setattr(common, "get_build_service", lambda: svc)
    hydrate = Mock()
    monkeypatch.setattr(common, "ensure_pob_slot_loaded", hydrate)
    stats = BuildStats(main_skill="Spark")
    svc.audit_build.return_value = DewateredAudit(raw_stats=stats, sustainable_pinnacle_stats=stats)
    group = {
        "index": 1,
        "enabled": True,
        "mainActiveSkillName": "Spark",
        "weaponSet1": True,
        "weaponSet2": False,
        "weaponSet3": False,
        "gems": [
            {"name": "Spark", "level": 1, "enabled": True, "isSupport": False},
            {"name": "Rapid Casting I", "level": 1, "enabled": True, "isSupport": True},
        ],
    }
    summary = {
        "character": {"className": "Sorceress"},
        "skills": {"socketGroups": [group]},
        "tree": {
            "allocatedNodeIds": [1, 2],
            "notables": [],
            "keystones": [],
            "ascendancyNodes": [],
        },
        "items": [],
        "raw_pob_stats": {"Life": 120, "SpiritCalculated": False, "Spirit": 0},
    }
    svc.inspect_build.return_value = summary
    xml = (
        '<PathOfBuilding2><Tree activeSpec="2"><Spec><URL>inactive</URL></Spec>'
        "<Spec><URL> https://example.org/tree </URL></Spec></Tree></PathOfBuilding2>"
    )
    pack = build_ggg_milestone_pack({"name": "Spark"})
    svc.export_build.side_effect = [json.dumps(pack), xml] * 2
    plan = tmp_path / "plan.json"
    steps = [{"recommended_action": "<step>"}]
    plan.write_text(json.dumps({"policy_steps": steps}))
    saved = cli(
        "guide", "save", "电火花", "--slot", "ref", "--notes", "<script>bad", "--craft", str(plan)
    )
    hydrate.assert_called_once_with(svc, "ref")
    assert saved["revision"] == 1
    html = Path(saved["html_path"]).read_text(encoding="utf-8")
    assert "&lt;script&gt;bad" in html and "&lt;step&gt;" in html and "Rapid Casting I" in html
    assert html.count("<script>") == 1
    params = {"fmt": "guide", "guide_name": "电火花"}
    assert "error" in poe2_pob_export(**params, guide_action="diff")
    group["gems"].pop()
    summary["items"].append(
        {"slot": "Ring 1", "name": "Gold Ring", "raw": "Rarity: NORMAL\nGold Ring"}
    )
    summary["raw_pob_stats"]["Life"] = 130
    summary["tree"]["allocatedNodeIds"] = [2, 3]
    assert poe2_pob_export(**params, craft={"steps": ["practice"]})["revision"] == 2
    monkeypatch.setattr(common, "get_build_service", lambda: pytest.fail("unexpected PoB call"))
    first = poe2_pob_export(**params, revision=1)
    assert first["milestones"] == pack["milestones"]
    assert first["tree_url"] == "https://example.org/tree"
    assert first["stats"]["Spirit"] is None and first["stats"]["TotalEHP"] is None
    assert first["craft_steps"] == steps and first["gear"] == []
    assert cli("guide", "show", "电火花")["craft_steps"] == ["practice"]
    assert cli("guide", "list")["guides"] == [{"name": "电火花", "revisions": [1, 2]}]
    assert cli("guide", "list", "电火花")["revisions"] == [1, 2]
    changes = cli("guide", "diff", "电火花", "--rev", "1", "--rev", "2")
    assert changes["skills"]["1"]["before"]["gems"][1]["isSupport"]
    assert changes["gear"]["Ring 1"]["before"] is None
    assert changes["passives"]["added"] == [3] and changes["passives"]["removed"] == [1]
    assert changes["stats"] == {"Life": {"before": 120, "after": 130}}
    assert cli("guide", "diff", "电火花") == changes
    assert poe2_pob_export(**params, revision=2, diff=1)["passives"]["added"] == [1]
    for fmt in ("html", "json"):
        out = tmp_path / f"export.{fmt}"
        cli("guide", "export", "电火花", "--rev", "1", "--out", str(out))
        assert out.read_bytes() == Path(saved[fmt + "_path"]).read_bytes()
    assert poe2_pob_export(**params, guide_action="html", revision=1)["exported"] == html
    assert "error" in poe2_pob_export(**params, revision=99)
    assert "error" in poe2_pob_export(fmt="guide", guide_name="../outside", revision=1)


def test_sync_round_trip_and_version_history(tmp_path: Path, cache: Path, monkeypatch) -> None:
    peer = tmp_path / "local repo"
    source = cache / "pob_slots/main.xml"
    source.write_bytes(b"one")
    for key in (
        "guides/A/1/guide.json",
        "guides/A/1/guide.html",
        "checkpoints/level.xml",
        "pob_slots/cn/main.xml",
        "http/unrelated.json",
    ):
        path = cache / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"data")
    push = cli("pob", "slots", "sync", "--to", str(peer))
    assert len(push["copied"]) == 5 and not push["conflicts"]
    assert not (peer / "poe2brain/http").exists()
    assert (tmp_path / "config/poe2brain/slots_sync.json").is_file()
    assert not poe2_pob_export(sync_to=str(peer))["copied"]
    source.write_bytes(b"two")
    push = poe2_pob_export(sync_to=str(peer))
    assert push["copied"][0]["previous"] == hashlib.sha256(b"one").hexdigest()
    assert push["copied"][0]["sha256"] == hashlib.sha256(b"two").hexdigest()
    other = tmp_path / "second"
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(other))
    assert not poe2_pob_import_local(sync_from=str(peer))["conflicts"]
    assert (other / "pob_slots/main.xml").read_bytes() == b"two"
    assert (other / "pob_slots/cn/main.xml").read_bytes() == b"data"
    assert (other / "checkpoints/level.xml").read_bytes() == b"data"
    assert {p.read_bytes() for p in (other / "checkpoints/main").glob("*.xml")} == {b"one", b"two"}
    assert cli("guide", "list", "A")["revisions"] == [1]
    assert cli("pob", "slots")["persisted_slots"] == ["main"]
    (other / "pob_slots/main.xml").write_bytes(b"three")
    execute_slots_sync(to=peer)
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(cache))
    assert "pob_slots/main.xml" in execute_slots_sync(to=peer)["skipped"]
    cli("pob", "slots", "sync", "--from", str(peer))
    assert source.read_bytes() == b"three"


@pytest.mark.parametrize("pull", [True, False])
@pytest.mark.parametrize(
    "key",
    [
        "pob_slots/main.xml",
        "pob_slots/main.checkpoints.json",
        "pob_slots/cn/main.checkpoints.json",
        "guides/A/2/guide.json",
        "checkpoints/A.xml",
    ],
)
def test_both_changed_keep_both(tmp_path: Path, cache: Path, pull: bool, key: str) -> None:
    peer = tmp_path / "sync"
    local, remote = cache / key, peer / "poe2brain" / key
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(b"base")
    execute_slots_sync(to=peer)
    local.write_bytes(b"mine")
    remote.write_bytes(b"theirs")
    opts = {"source": peer} if pull else {"to": peer}
    for _ in range(2):
        (conflict,) = execute_slots_sync(**opts)["conflicts"]
        assert conflict["path"] == key
        assert conflict["base"] == hashlib.sha256(b"base").hexdigest()
        assert Path(conflict["incoming_copy"]).read_bytes() == (b"theirs" if pull else b"mine")
        assert Path(conflict["existing_copy"]).read_bytes() == (b"mine" if pull else b"theirs")
        assert local.read_bytes() == b"mine" and remote.read_bytes() == b"theirs"
    local.write_bytes(b"theirs")
    assert not execute_slots_sync(**opts)["conflicts"]


def test_first_sync_collision_and_path_boundaries(cache: Path, tmp_path: Path) -> None:
    peer = tmp_path / "folder"
    dest = peer / "poe2brain/pob_slots"
    dest.mkdir(parents=True)
    (dest / "main.xml").write_bytes(b"existing")
    (cache / "pob_slots/main.xml").write_bytes(b"incoming")
    assert execute_slots_sync(to=peer)["conflicts"][0]["base"] is None
    assert (dest / "main.xml").read_bytes() == b"existing"
    with pytest.raises(ValueError, match="exactly one"):
        execute_slots_sync(to=peer, source=peer)
    with pytest.raises(ValueError, match="separate"):
        execute_slots_sync(to=cache)
    with pytest.raises(ValueError, match="No poe2brain"):
        execute_slots_sync(source=tmp_path / "absent")


def test_delete_and_edit_conflict_and_restore(tmp_path: Path, cache: Path) -> None:
    peer = tmp_path / "peer"
    local, remote = cache / "pob_slots/main.xml", peer / "poe2brain/pob_slots/main.xml"
    local.write_bytes(b"one")
    execute_slots_sync(to=peer)
    local.unlink()
    execute_slots_sync(to=peer)
    assert remote.read_bytes() == b"one"
    execute_slots_sync(source=peer)
    assert local.read_bytes() == b"one"
    local.unlink()
    remote.write_bytes(b"two")
    assert execute_slots_sync(to=peer)["conflicts"][0]["source"] is None
    assert execute_slots_sync(source=peer)["conflicts"][0]["destination"] is None
    assert remote.read_bytes() == b"two" and not local.exists()
