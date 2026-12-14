# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""PoE2 1.0 native Ascendancy labels, cross-checked against PoE2DB /cn/ and /tw/."""

import json

import pytest
from typer.testing import CliRunner

from poe2brain.cli import app
from poe2brain.filters.coop import get_archetype_filter_context
from poe2brain.i18n import resolve_entity, translate_zh_query
from poe2brain.knowledge import KnowledgeService
from poe2brain.knowledge.patch_deltas import lookup_1_0_delta
from poe2brain.knowledge.tree import load_passive_tree_from_sqlite
from poe2brain.mcp.knowledge_tools import (
    poe2_explain_mechanic,
    poe2_inspect_ascendancy,
    poe2_search_knowledge,
)
from poe2brain.models.builds import BuildStats
from poe2brain.ninja.scoring import resolve_ascendancy_alias
from poe2brain.pob.audit_drift import _detect_pob2_1_0_calc_drift
from poe2brain.pob.guide_xml import _resolve_class_and_ascendancy

# Independent of the runtime alias map. The three differing /cn/ labels are tested below.
CLIENT_NAMES = [
    ("Witch1", "Infernalist", "驱炎使", "獄火師"),
    ("Witch2", "Blood Mage", "命源法师", "血法師"),
    ("Witch3", "Lich", "巫妖", "巫妖"),
    ("Witch3b", "Abyssal Lich", "深渊巫妖", "深淵妖巫"),
    ("Ranger1", "Deadeye", "锐眼", "銳眼"),
    ("Ranger3", "Pathfinder", "追猎者", "追獵者"),
    ("Duelist1", "Master at Arms", "万兵之主", "萬兵之主"),
    ("Duelist2", "Knight", "断罪骁骑", "斷罪驍騎"),
    ("Shadow1", "Assassin", "刺客", "刺客"),
    ("Shadow2", "Infiltrator", "潜伏者", "潛伏者"),
    ("Warrior1", "Titan", "泰坦", "泰坦"),
    ("Warrior2", "Warbringer", "战争使者", "戰爭使者"),
    ("Warrior3", "Smith of Kitava", "奇塔弗匠师", "奇塔弗工匠"),
    ("Sorceress1", "Stormweaver", "风暴编织者", "風暴編織者"),
    ("Sorceress2", "Chronomancer", "塑时术师", "時空幻術師"),
    ("Sorceress3", "Disciple of Varashta", "瓦拉煞的门徒", "瓦拉什塔門徒"),
    ("Huntress1", "Amazon", "亚马逊", "亞馬遜"),
    ("Huntress2", "Spirit Walker", "灵魂行者", "魂靈行者"),
    ("Huntress3", "Ritualist", "仪祭师", "儀式行者"),
    ("Mercenary1", "Tactician", "战术家", "智勇軍師"),
    ("Mercenary2", "Witchhunter", "猎巫人", "女巫獵人"),
    ("Mercenary3", "Gemling Legionnaire", "古灵使徒斗士", "古靈軍團"),
    ("Monk1", "Martial Artist", "武圣", "武聖"),
    ("Monk2", "Invoker", "祈求者", "祈靈者"),
    ("Monk3", "Acolyte of Chayula", "夏乌拉追随者", "夏烏拉侍僧"),
    ("Druid1", "Oracle", "神谕者", "天啟先知"),
    ("Druid2", "Shaman", "萨满", "狂徒薩滿"),
]


@pytest.fixture(scope="module")
def service():
    svc = KnowledgeService()
    try:
        yield svc
    finally:
        svc.db.close()


@pytest.mark.parametrize("internal_id,en,cn,tw", CLIENT_NAMES)
def test_client_ascendancies(service, internal_id, en, cn, tw):
    tree = load_passive_tree_from_sqlite()
    expected = tree.ascendancies[en]
    assert expected.internal_id == internal_id
    assert service.inspect_ascendancy(internal_id).primary.name == en
    for label in {cn, tw}:
        assert resolve_entity(label, category="ascendancy") == en
        assert translate_zh_query(f"{label}升华").startswith(en + " ")
        assert tree.get_ascendancy(label) is expected
        detail = service.inspect_ascendancy(label).primary
        assert detail.name == en and detail.internal_id == internal_id
        assert detail.notables and any(n.stats for n in detail.notables)
        hit = service.search(label, limit=1)[0]
        assert (hit.kind, hit.title, hit.id) == ("ascendancy", en, internal_id)
        assert hit.metadata["locales"] == {"zh-CN": cn, "zh-TW": tw}
        assert hit.metadata["notable_names"] == detail.notable_names
        assert service.explain_mechanic(label).facts
        assert resolve_ascendancy_alias(label) == en
        ctx = get_archetype_filter_context(label)
        assert (ctx.class_name, ctx.ascendancy_name) == (expected.class_name, en)
        assert ctx.weapon_filter_classes


@pytest.mark.parametrize(
    "query",
    [
        "万兵之主",
        "萬兵之主",
        "武器大师",
        "Master at Arms",
        "The Master at Arms",
        "万兵之主升华",
        "决斗者万兵之主流血双手剑",
    ],
)
def test_master_at_arms_real_nodes_and_facts(query):
    cli = CliRunner().invoke(app, ["wiki", "ascendancy", query, "--json"])
    assert cli.exit_code == 0
    for result in (json.loads(cli.stdout), poe2_inspect_ascendancy(name_or_class=query)):
        primary = result["primary"]
        assert primary["internal_id"] == "Duelist1"
        assert primary["name"] == "Master at Arms"
        assert len(primary["notables"]) == 28
        lessons = next(n for n in primary["notables"] if n["name"] == "Lessons in War")
        assert lessons["node_id"] == 635 and lessons["choice_options"]
    assert poe2_search_knowledge(query=query, limit=1)["results"][0]["id"] == "Duelist1"
    facts = poe2_explain_mechanic(topic=query)["facts"]
    assert any("Master at Arms" in fact["poe2_live_rule"] for fact in facts)


def test_alias_context_and_stage(service):
    assert service.search("武器大师", category="passive")[0].title == "Weapon Master"
    assert service.inspect_ascendancy("暗影刺客").matched_kind == "class"
    assert service.inspect_ascendancy("暗影 刺客").primary.name == "Assassin"
    assert service.inspect_ascendancy("深淵妖巫昇華").primary.name == "Abyssal Lich"
    for label, en in [
        ("兵器大师", "Master at Arms"),
        ("武器大师", "Master at Arms"),
        ("骑士", "Knight"),
        ("潜行者", "Infiltrator"),
        ("渗透者", "Infiltrator"),
        ("武术家", "Martial Artist"),
        ("靈行者", "Spirit Walker"),
        ("深淵巫妖", "Abyssal Lich"),
    ]:
        assert service.inspect_ascendancy(label).primary.name == en
        for stage in ("leveling", "endgame"):
            ctx = get_archetype_filter_context(label, stage=stage)
            assert ctx.ascendancy_name == en
    assert _resolve_class_and_ascendancy("决斗者", "万兵之主")[:2] == ("Duelist", "Master at Arms")
    assert "Two Hand Swords" in get_archetype_filter_context("萬兵之主").weapon_filter_classes


def test_new_ascendancy_patch_aliases_and_localized_warnings():
    for internal_id, en, cn, tw in CLIENT_NAMES:
        if internal_id not in {
            "Duelist1",
            "Duelist2",
            "Shadow1",
            "Shadow2",
            "Huntress2",
            "Witch3b",
            "Monk1",
        }:
            continue
        for lang, label in (("zh-CN", cn), ("zh-TW", tw)):
            delta = lookup_1_0_delta(label, "ascendancy")
            assert delta.name.removeprefix("The ") == en
            warnings = _detect_pob2_1_0_calc_drift(
                BuildStats(ascendancy_name=label),
                None,
                loaded_tree_version="1_0",
                has_native_1_0_data=False,
                lang=lang,
            )
            assert any("ascendancy" in w.code and label in w.reason for w in warnings)


def test_create_localized_duelist_slot(shared_pob_service):
    stats = shared_pob_service.create_character("决斗者", "万兵之主", slot="localized_duelist")
    assert (stats.class_name, stats.ascendancy_name) == ("Duelist", "Master at Arms")
