# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Compare older PoB2 calculations and build entities with the 1.0 patch rules."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from poe2brain.config import normalize_language_code
from poe2brain.i18n import get_locale_catalog
from poe2brain.i18n.resolver import is_zh_language
from poe2brain.i18n.slang import ASCENDANCY_ZH_ALIASES
from poe2brain.models.builds import (
    ActiveSkillTelemetry,
    BuildStats,
    StrippedPobFlag,
    UnmodeledMechanicWarning,
)
from poe2brain.pob.audit_patch_rules import (
    _OFFICIAL_1_0_SOURCE_NOTE_EN,
    _OFFICIAL_1_0_SOURCE_NOTE_ZH,
    _POB2_1_0_CHANGED_SUPPORTS,
    _POB2_1_0_CHANGED_UNIQUES,
    _POB2_1_0_REMOVED_SUPPORTS,
)
from poe2brain.pob.hc_audit import _to_zh_locale

_RADIUS_JEWEL_NEEDLES: tuple[str, ...] = (
    "against the darkness",
    "from nothing",
    "time-lost",
    "controlled metamorphosis",
    "heroic tragedy",
)

_NON_MARTIAL_WEAPON_TYPES: frozenset[str] = frozenset(
    {
        "wand",
        "staff",
        "sceptre",
        "focus",
        "shield",
        "tower shield",
        "crest shield",
        "round shield",
        "targe",
        "buckler",
        "quiver",
    }
)

_OFFHAND_NON_WEAPON_TYPES: frozenset[str] = frozenset(
    {
        "shield",
        "tower shield",
        "crest shield",
        "round shield",
        "targe",
        "buckler",
        "focus",
        "quiver",
    }
)

_FLAT_WEAPON_CRIT_RE = re.compile(
    r"(?im)^\s*(?:\{[^}]+\}\s*)*\+\d+(?:\.\d+)?%\s+to\s+Critical\s+Hit\s+Chance\s*$"
)
_BELT_THREE_CHARMS_RE = re.compile(
    r"(?im)(?:\+\s*3\s+charm\s+slots?|has\s+3\s+charm\s+slots?)"
)


def is_pob2_1_0_calc_drift_active(
    *,
    loaded_tree_version: str | None = None,
    has_native_1_0_data: bool | None = None,
    pob2_src_dir: Path | None = None,
) -> bool:
    """Return True until upstream PoB2 ships native 1.0 `.datc64` exports in `src/Data/`.

    Decoupled from `TreeData/1_0/tree.lua` (upstream PoB2 `#2699`/`#2707` shipped the
    1.0 passive tree ahead of 1.0 `.datc64` gems, items, uniques, and formulas).
    """
    if has_native_1_0_data is not None:
        return not bool(has_native_1_0_data)
    from poe2brain.pob.bridge import has_native_pob2_1_0_data
    from poe2brain.setup.updater import parse_version_tuple

    if loaded_tree_version:
        tree_ver = loaded_tree_version.strip()
        if tree_ver and parse_version_tuple(tree_ver)[:2] < (1, 0):
            return True
    return not has_native_pob2_1_0_data(pob2_src_dir=pob2_src_dir)


_TWO_HAND_MARTIAL_TYPES: frozenset[str] = frozenset(
    {
        "two handed mace",
        "two hand mace",
        "quarterstaff",
        "crossbow",
        "two handed sword",
        "two hand sword",
        "two handed axe",
        "two hand axe",
    }
)

_GLOVE_CRIT_DMG_RE = re.compile(r"(?im)critical\s+(?:damage\s+bonus|strike\s+multiplier)")
_QUIVER_ELE_FLAT_RE = re.compile(
    r"(?im)adds\s+\d+\s+to\s+\d+\s+(?:fire|cold|lightning)\s+damage\s+to\s+attacks"
)
_CASTER_PLUS_LEVEL_RE = re.compile(
    r"(?im)\+\d+\s+to\s+level\s+of\s+all\s+(?:(?:fire|cold|lightning|chaos|physical|minion)\s+)?spell\s+skills"
)
_CROSSBOW_RELOAD_SPEED_RE = re.compile(
    r"(?im)\d+%\s+increased\s+(?:crossbow\s+)?reload\s+speed"
)
_ITEM_QUALITY_LINE_RE = re.compile(r"(?im)^\s*Quality:\s*\+?(\d+)%?")
_RAKE_SKILL_RE = re.compile(r"(?i)\brake\b")
_BREACH_MAX_QUALITY_RE = re.compile(
    r"(?im)(?:\+\d+%\s+to\s+maximum\s+quality|essence\s+of\s+the\s+breach)"
)
_EMPOWER_SOURCE_NEEDLES: tuple[str, ...] = (
    "ancestral cry",
    "infernal cry",
    "seismic cry",
    "intimidating cry",
    "fortifying cry",
    "warcry",
    "mana tempest",
    "barrage",
    "empowered",
)

_OVERLAY_MODELED_UNIQUE_NEEDLES: frozenset[str] = frozenset(
    {
        "rathpith globe",
        "the brass dome",
        "tangletongue",
        "the ordained",
        "seed of cataclysm",
        "palm of the dreamer",
        "sacred flame",
        "guiding palm of the",
        "alpha's howl",
        "pragmatism",
        "doedre's tenure",
        "coward's legacy",
        "reverie",
        "runeseeker's call",
        "doryani's prototype",
    }
)


def _detect_pob2_1_0_calc_drift(
    sust_stats: BuildStats,
    skills_block: Mapping[str, Any] | None,
    *,
    raw_pob_stats: Mapping[str, Any] | None = None,
    items: Sequence[Mapping[str, Any]] = (),
    tree_info: Mapping[str, Any] | None = None,
    buff_provenance: Mapping[str, Sequence[str]] | None = None,
    stripped_flags: Sequence[StrippedPobFlag] = (),
    active_skill_telemetry: ActiveSkillTelemetry | None = None,
    config_input: Mapping[str, Any] | None = None,
    quality_clamped_items: Sequence[Mapping[str, Any]] = (),
    loaded_tree_version: str | None = None,
    has_native_1_0_data: bool | None = None,
    patch_overlay: str = "1.0",
    lang: str | None = None,
) -> list[UnmodeledMechanicWarning]:
    """Emit auto-disabling pre-1.0 PoB2 -> 1.0.0 calc-drift warnings (official GGG 1.0.0 PN)."""
    tree_ver = loaded_tree_version or (
        str(tree_info.get("treeVersion") or "").strip() if isinstance(tree_info, Mapping) else None
    )
    if not is_pob2_1_0_calc_drift_active(
        loaded_tree_version=tree_ver,
        has_native_1_0_data=has_native_1_0_data,
    ):
        return []

    overlay_active = str(patch_overlay or "off").strip().lower() == "1.0"
    raw_stats_map = raw_pob_stats or {}
    dot_dps = float(
        raw_stats_map.get("TotalDotDPS")
        or raw_stats_map.get("TotalDot")
        or raw_stats_map.get("FullDotDPS")
        or 0.0
    )
    sorcery_aegis_val = max(
        float(raw_stats_map.get("sharedElementalAegis") or 0.0),
        float(raw_stats_map.get("sharedAegis") or 0.0),
    )

    asc_name = (sust_stats.ascendancy_name or "").strip()
    asc_name = ASCENDANCY_ZH_ALIASES.get(asc_name, asc_name)
    asc_low = asc_name.lower().removeprefix("the ")
    zh = is_zh_language(lang)
    labels = get_locale_catalog().en_to_locale[normalize_language_code(lang)] if zh else {}
    asc = labels.get("ascendancy", {})
    classes = labels.get("class", {})

    def _loc(en_text: str, zh_text: str) -> str:
        note = _OFFICIAL_1_0_SOURCE_NOTE_ZH if zh else _OFFICIAL_1_0_SOURCE_NOTE_EN
        return _to_zh_locale(f"{zh_text} {note}", lang) if zh else f"{en_text} [{note}]"

    out: list[UnmodeledMechanicWarning] = []
    seen_codes: set[str] = set()

    def _emit(
        code: str,
        skill_or_item: str,
        severity: Literal["high", "medium", "info"],
        en_reason: str,
        zh_reason: str,
        *,
        modeled_by_overlay: bool = False,
    ) -> None:
        if code in seen_codes:
            return
        seen_codes.add(code)
        eff_sev: Literal["high", "medium", "info"] = (
            "info" if (modeled_by_overlay and overlay_active) else severity
        )
        if modeled_by_overlay and overlay_active:
            en_reason = f"[Modeled by Lua patch_1_0_overlay] {en_reason}"
            zh_reason = f"[已由 Lua patch_1_0_overlay 实时建模] {zh_reason}"
        out.append(
            UnmodeledMechanicWarning(
                code=code,
                skill_or_item=skill_or_item,
                severity=eff_sev,
                reason=_loc(en_reason, zh_reason),
            )
        )

    cfg = config_input or {}
    prov = buff_provenance or {}
    observed_skills: list[str] = []
    enabled_supports: list[str] = []
    if sust_stats.main_skill:
        observed_skills.append(sust_stats.main_skill)
    observed_skills.extend(sust_stats.active_skills)
    if isinstance(skills_block, Mapping):
        for grp in skills_block.get("socketGroups") or ():
            if not isinstance(grp, Mapping) or not grp.get("enabled", True):
                continue
            for key in ("label", "mainActiveSkillName", "mainActiveSkill", "sourceItemName"):
                val = str(grp.get(key) or "").strip()
                if val:
                    observed_skills.append(val)
            for gem in grp.get("gems") or ():
                if not isinstance(gem, Mapping) or not gem.get("enabled", True):
                    continue
                gname = str(gem.get("name") or gem.get("nameSpec") or "").strip()
                if not gname:
                    continue
                observed_skills.append(gname)
                if gem.get("isSupport"):
                    enabled_supports.append(gname)

    all_nodes_low: set[str] = {
        n.strip().lower()
        for n in (*sust_stats.keystones, *sust_stats.notables, *sust_stats.ascendancy_notables)
        if n
    }
    if isinstance(tree_info, Mapping):
        for bucket in ("keystones", "notables", "ascendancyNodes"):
            for nd in tree_info.get(bucket) or ():
                nm = (
                    str(nd.get("name") or "").strip().lower()
                    if isinstance(nd, Mapping)
                    else str(nd or "").strip().lower()
                )
                if nm:
                    all_nodes_low.add(nm)

    observed_skills_low = [s.lower() for s in observed_skills]
    item_labels: list[tuple[Mapping[str, Any], str, str]] = []
    for it in items:
        if not isinstance(it, Mapping):
            continue
        title = str(it.get("name") or it.get("title") or it.get("baseName") or "").strip()
        comb = (
            f"{it.get('name') or ''} {it.get('title') or ''} "
            f"{it.get('baseName') or ''} {it.get('type') or ''}"
        ).lower()
        item_labels.append((it, title, comb))

    # 1. Withered on Chaos Hit build (without Withering Disintegration) + exact de-inflation math
    wither_stacks: int | None = None
    for cfg_key in ("multiplierWitheredStackCount",):
        raw_v = cfg.get(cfg_key)
        if isinstance(raw_v, (int, float)) and raw_v > 0:
            wither_stacks = min(10, max(1, int(round(float(raw_v)))))
    if wither_stacks is None:
        for sf in stripped_flags:
            if "withered" in sf.flag.lower() and isinstance(sf.raw_value, (int, float)):
                if float(sf.raw_value) > 0:
                    wither_stacks = min(10, max(1, int(round(float(sf.raw_value)))))
                    break
    has_wither_source = (
        wither_stacks is not None
        or any(
            nd in s
            for s in observed_skills_low
            for nd in ("withering presence", "withering touch", "dark effigy", "chaotic freeze")
        )
        or any("wither" in k.lower() for k in prov)
        or any("wither" in nd for nd in all_nodes_low)
    )
    has_withering_disintegration = (
        "withering disintegration" in all_nodes_low or "withering collapse" in all_nodes_low
    )
    has_blackflame = any("blackflame" in comb for _, _, comb in item_labels)
    chaos_hit_signals = (
        "hexblast",
        "dark pact",
        "chaos bolt",
        "essence drain",
        "contagion",
        "profane ritual",
        "impending doom",
        "chayula",
        "original sin",
        "void",
        "chaos",
    )
    is_chaos_hit_build = (
        sust_stats.total_dps > 0.0
        and (dot_dps <= 0.0 or sust_stats.total_dps >= dot_dps)
        and (
            wither_stacks is not None
            or any(sig in s for s in observed_skills_low for sig in chaos_hit_signals)
            or any(sig in comb for _, _, comb in item_labels for sig in ("original sin", "ming's"))
            or "chayula" in asc_low
        )
    )
    if (
        has_wither_source
        and is_chaos_hit_build
        and not has_withering_disintegration
        and not has_blackflame
    ):
        eff_stacks = wither_stacks if wither_stacks is not None else 10
        deinflate_factor = 1.0 / (1.0 + 0.05 * eff_stacks)
        loss_pct = (1.0 - deinflate_factor) * 100.0
        _emit(
            "pob2_1_0_drift_withered_chaos_hit",
            f"Withered ({eff_stacks} stacks)",
            "high",
            f"1.0 rewrites Withered from +5% Chaos Damage taken to +5% Damage over Time taken "
            f"(max 10 = +50% DoT). Without the 'Withering Disintegration' keystone (which bans "
            f"all DoT), Chaos Hits gain 0% from Withered — raw PoB2 0.5.5 Chaos Hit DPS would "
            f"de-inflate by {deinflate_factor:.3f}x (-{loss_pct:.1f}% at {eff_stacks} stacks).",
            f"1.0 将死亡凋零由「承受混沌伤害提高 5%/层」改为「承受持续伤害（DoT）提高 5%/层」。"
            f"未点出「凋零瓦解（Withering Disintegration）」核心天赋（点出后无法造成 DoT）时，"
            f"混沌击中吃不到凋零增伤——未开 1.0 叠加层时 PoB2 0.5.5 混沌击中秒伤需按 "
            f"{deinflate_factor:.3f}x（{eff_stacks} 层约 -{loss_pct:.1f}%）折算。",
            modeled_by_overlay=True,
        )

    # 2. Critical Weakness (+1% flat TOTAL max 10, 8s vs 0.5.5 +0.5% BASE max 20 = +10% BASE, 4s)
    cw_stacks = cfg.get("enemyCriticalWeaknessStacks")
    has_cw = (
        bool(cfg.get("conditionEnemyCriticalWeakness"))
        or (isinstance(cw_stacks, (int, float)) and float(cw_stacks) > 0)
        or "CriticalWeakness" in prov
        or any("criticalweakness" in sf.flag.lower() for sf in stripped_flags)
        or any(
            nd in s
            for s in observed_skills_low
            for nd in ("eye of winter", "malice", "effigy of cruelty", "critical weakness")
        )
        or any("effigy of cruelty" in comb for _, _, comb in item_labels)
    )
    if has_cw:
        _emit(
            "pob2_1_0_drift_critical_weakness",
            "Critical Weakness",
            "high",
            "PoB2 0.5.5 scales Critical Weakness as +0.5% BASE Crit Chance per stack (max 20 = "
            "+10% BASE, 4s, multiplied by % inc crit), whereas 1.0 changes it to +1% FLAT TOTAL "
            "Crit Chance per stack (unscaled by % inc crit, max 10 = +10% flat total, 8s).",
            "PoB2 0.5.5 将暴击弱点按 +0.5% 基础暴击率×20 层"
            "（+10% 基础暴击并吃百分比暴击缩放，4 秒）计算；"
            "1.0 改为每层 +1% 最终总暴击率（不吃百分比缩放，上限 10 层 = +10% 固定暴击，8 秒）。",
            modeled_by_overlay=True,
        )

    # 3. Totem builds: player pays Mana/Life per Totem skill use & shared cooldowns
    totem_limit = active_skill_telemetry.totem_limit if active_skill_telemetry else 0
    totem_match = next(
        (
            s
            for s in observed_skills
            if any(
                nd in s.lower()
                for nd in ("totem", "ballista", "mortar cannon", "dark effigy")
            )
        ),
        None,
    )
    if totem_limit > 0 or totem_match is not None:
        _emit(
            "pob2_1_0_drift_totem_cost_cd",
            totem_match or f"Totem (limit {totem_limit})",
            "high",
            "PoB2 0.5.5 mana_sustainable omits 1.0's rule that the player must pay Mana/Life "
            "cost EACH time a Totem uses a skill AND Totems share your skill cooldowns "
            "(plus consume player Charges/Infusions).",
            "PoB2 0.5.5 的耗蓝续航计算未包含 1.0 新规：图腾每次施放技能都会扣除玩家自身魔力/生命，"
            "且图腾共享玩家技能冷却（并会消耗玩家能量球/灌注）。",
        )

    # 4. Non-unique Martial Weapon with legacy flat +% to Critical Hit Chance
    for it, title, _comb in item_labels:
        slot_nm = str(it.get("slot") or "")
        if not slot_nm.startswith("Weapon"):
            continue
        if str(it.get("rarity") or "").strip().upper() == "UNIQUE":
            continue
        itype = str(it.get("type") or "").strip().lower()
        bname = str(it.get("baseName") or "").strip().lower()
        if itype in _NON_MARTIAL_WEAPON_TYPES or any(
            nw in bname
            for nw in ("wand", "staff", "sceptre", "focus", "shield", "buckler", "quiver")
        ):
            continue
        raw_txt = str(it.get("raw") or "")
        if raw_txt and _FLAT_WEAPON_CRIT_RE.search(raw_txt):
            _emit(
                "pob2_1_0_drift_legacy_flat_weapon_crit",
                f"{slot_nm} ({title or bname})",
                "medium",
                "Equipped non-unique Martial Weapon has a pre-1.0 flat '+% to Critical Hit Chance' "
                "suffix (T1 +4.41–5%). New 1.0 Martial Weapons roll local '% increased Critical "
                "Hit Chance' (T1 57–66%: 5% base -> 8.3%; 13% Quarterstaff -> 21.58% local weapon "
                "crit only — tree & Jewels lost most % inc Crit Chance).",
                "当前非传奇军用武器带有 1.0 前的固定「+% 暴击率」后缀。"
                "1.0 新掉落/制作武器改为局部「% 提高暴击率」（T1 57–66%）："
                "5% 基底由 10% 降至 8.3%，13% 节杖由 17% 升至 21.58%"
                "（仅限武器局部暴击，天赋树与珠宝大幅削减百分比暴击率）。",
            )
            break

    # 5. Radius Jewels (-30% radius = -51% area, retroactive)
    for it, title, comb in item_labels:
        slot_nm = str(it.get("slot") or "")
        raw_low = str(it.get("raw") or "").lower()
        is_radius_jewel = any(nd in comb or nd in raw_low for nd in _RADIUS_JEWEL_NEEDLES) or (
            ("jewel" in slot_nm.lower() or "jewel" in comb) and "in radius" in raw_low
        )
        if is_radius_jewel:
            atd_extra = (
                " Against the Darkness Spirit per Notable (CN '核心天赋', NOT Keystones) "
                "also drops +8–12 -> +6–8."
                if "against the darkness" in comb or "against the darkness" in raw_low
                else ""
            )
            _emit(
                "pob2_1_0_drift_radius_jewel_shrink",
                title or slot_nm or "Radius Jewel",
                "high",
                "All Radius Jewels suffer a retroactive 30% reduced radius (-51% circle area) "
                f"in 1.0 (affects existing & Unique jewels) — PoB2 0.5.5 counts nodes outside "
                f"the 1.0 circle.{atd_extra}",
                "1.0 所有范围珠宝半径追溯性缩小 30%（覆盖面积减少 51%，影响旧装备与传奇），"
                "PoB2 0.5.5 会多算圈外天赋点（对抗黑暗核心天赋精魂也由 +8–12 降至 +6–8）。",
                modeled_by_overlay=True,
            )
            break

    # 6. Witchhunter Sorcery Ward (32,000 -> 5,000 Elemental/Shared Aegis cap; NOT Runic Ward)
    if (
        "sorcery ward" in all_nodes_low
        or "obsessive rituals" in all_nodes_low
        or any("sorcery ward" in s for s in observed_skills_low)
        or (
            sorcery_aegis_val > 5000.0
            and ("witchhunter" in asc_low or "witch hunter" in asc_low)
        )
    ):
        _emit(
            "pob2_1_0_drift_sorcery_ward",
            "Sorcery Ward",
            "high",
            "Witch Hunter Sorcery Ward max Elemental Barrier (sharedElementalAegis — distinct "
            "from Runic Ward) is slashed from 32,000 -> 5,000 (-84%) in 1.0 — PoB2 0.5.5 EHP "
            "severely overstates Sorcery Ward tankiness.",
            f"{asc.get('Witchhunter')}「法术结界」最大元素屏障上限"
            "（sharedElementalAegis，不同于符文护卫 Runic Ward）"
            "在 1.0 由 32,000 砍至 5,000（-84%），PoB2 0.5.5 面板有效生命严重高估。",
            modeled_by_overlay=True,
        )

    # 7. Infernalist Beidat (25% -> 33% Life Reserved each; all 3 = 99%) & Altered Flesh
    beidat_nodes = [
        nm
        for nm in ("beidat's gaze", "beidat's hand", "beidat's will")
        if nm in all_nodes_low
    ]
    if beidat_nodes:
        cnt = len(beidat_nodes)
        sev_b: Literal["high", "medium"] = "high" if cnt >= 2 else "medium"
        _emit(
            "pob2_1_0_drift_infernalist_beidat",
            f"Infernalist Beidat ({cnt}/3 nodes)",
            sev_b,
            f"Infernalist Beidat's Gaze/Hand/Will Life Reservation increases from 25% -> 33% each "
            f"in 1.0 ({cnt} allocated = {cnt * 25}% -> {cnt * 33}% Life Reserved; all 3 = 99%!).",
            f"{asc.get('Infernalist')}贝达特三连节点生命保留由各 25% 上调至各 33%"
            f"（当前已点 {cnt} 个："
            f"{cnt * 25}% -> {cnt * 33}% 生命保留；三连合计 99% 生命保留！）。",
            modeled_by_overlay=True,
        )
        if cnt >= 3:
            _emit(
                "pob2_1_0_anti_synergy_triple_beidat_99",
                "Infernalist 3x Beidat (99% Life Reserved)",
                "high",
                "LETHAL 1.0 ALERT: All 3 Beidat nodes (Gaze + Hand + Will) now reserve 99% of "
                "Maximum Life (3 x 33%), leaving only 1% unreserved Life (instant rip to Bleed, "
                "Poison, or ES bypass!). Stop at 2 Beidat nodes (66% reserved -> 34% unreserved) "
                "for safe permanent Auto-Low-Life (<=35%).",
                "致命 1.0 警报：同时点满贝达特三连（凝视+之手+意志）在 1.0 会保留 99% 最大生命"
                "（3 x 33%），仅剩 1% 血量（流血/中毒/穿透护盾即秒杀！）。"
                "建议停在 2 个节点（保留 66% -> 剩余 34% 自动常驻濒血）。",
            )
    if "altered flesh" in all_nodes_low:
        _emit(
            "pob2_1_0_drift_altered_flesh",
            "Altered Flesh",
            "medium",
            "Infernalist Altered Flesh changes from 20% Physical taken as Chaos to 15% Physical "
            "taken as Fire in 1.0 (Chayula's Gift gains 20% Phys as Chaos).",
            f"{asc.get('Infernalist')}「异化血肉」在 1.0 由 20% 物转混沌改为 15% 物转火焰"
            "（夏乌拉之赐获得 20% 物转混沌）。",
        )

    # 8. Gas Cloud Ignite auto-detonate removal, Radiant Grief full rework & Necrotic Poison
    gas_match = next(
        (s for s in observed_skills if any(nd in s.lower() for nd in ("gas arrow", "gas grenade"))),
        None,
    )
    has_radiant_grief = any("radiant grief" in comb for _, _, comb in item_labels)
    if gas_match is not None or has_radiant_grief:
        rg_extra_en = (
            " Radiant Grief itself is fully reworked in 1.0: it NO LONGER ignites enemies in "
            "Presence for 200 base Fire — now grants 'Radiance' skill + Light Radius -> Ignite "
            "Mag/Radiance AoE + +30–50 Life (Runemastered lost 30–50% inc Ignite Mag)."
            if has_radiant_grief
            else ""
        )
        rg_extra_zh = (
            "「光辉哀伤」本身在 1.0 也已全面重做：不再点燃周围敌人，改为赋予 Radiance 技能"
            "并将光照范围转化为点燃幅度与技能范围（+30–50 生命）。"
            if has_radiant_grief
            else ""
        )
        _emit(
            "pob2_1_0_drift_gas_cloud_ignite",
            f"{gas_match or 'Gas Cloud'} + Radiant Grief" if has_radiant_grief else str(gas_match),
            "high",
            "Gas Clouds NO LONGER detonate when touching Ignited enemies in 1.0 (requires manual "
            f"detonator or Necrotic Poison cloud play).{rg_extra_en}",
            "1.0 毒气云不再在接触被点燃敌人时自动引爆"
            f"（需手动引爆或改走坏死中毒云）。{rg_extra_zh}",
        )

    necrotic_match = next(
        (
            s
            for s in observed_skills
            if any(nd in s.lower() for nd in ("gas arrow", "plague bearer", "gas grenade"))
        ),
        None,
    ) or next(
        (
            title or comb
            for _, title, comb in item_labels
            if "splinter of lorrata" in comb or "quatl's molt" in comb
        ),
        None,
    )
    if necrotic_match is not None:
        _emit(
            "pob2_1_0_drift_necrotic_poison",
            str(necrotic_match),
            "medium",
            "1.0 introduces Necrotic Poison (ignores max Poison stack limit) and caps Gas Clouds "
            "at 1 single Necrotic Poison per target while in cloud (no repeat cloud stacking). "
            "Plague Bearer is unscalable and inflicts Necrotic Poison; Splinter of Lorrata makes "
            "your Poisons Necrotic (instead of infinite regular stacks).",
            "1.0 新增「坏死中毒（Necrotic Poison）」（不计入最大中毒层数上限），"
            "并限制毒气云对同一目标仅施加 1 层坏死中毒（不再重复叠毒）；"
            "瘟疫使徒不可缩放且施加坏死中毒。",
        )

    # 9. Removed / deleted / converted 1.0 supports
    removed_hits: list[str] = []
    for sup in enabled_supports:
        low = sup.lower().strip()
        if low in _POB2_1_0_REMOVED_SUPPORTS:
            removed_hits.append(f"{sup} ({_POB2_1_0_REMOVED_SUPPORTS[low]})")
    if removed_hits:
        _emit(
            "pob2_1_0_drift_removed_support",
            ", ".join(removed_hits[:3]),
            "high",
            f"Equipped support gem(s) removed/deleted/converted in 1.0: {'; '.join(removed_hits)}.",
            f"已装备的辅助宝石在 1.0 移除、删除或转换：{'; '.join(removed_hits)}。",
        )

    # 10. Reworked 1.0 supports & skills
    all_skill_and_sup = [*enabled_supports, *observed_skills]
    for needle, code, sev_s, en_msg, zh_msg in _POB2_1_0_CHANGED_SUPPORTS:
        matched_lbl = next((s for s in all_skill_and_sup if needle in s.lower()), None)
        if matched_lbl is not None:
            if code == "pob2_1_0_drift_rakiatas_flow":
                has_empower = any(
                    ep in s for s in observed_skills_low for ep in _EMPOWER_SOURCE_NEEDLES
                ) or any(ep in nd for nd in all_nodes_low for ep in _EMPOWER_SOURCE_NEEDLES)
                if not has_empower:
                    linked_active = sust_stats.main_skill or "non-Empowered skill"
                    if isinstance(skills_block, Mapping):
                        for grp in skills_block.get("socketGroups") or ():
                            if not isinstance(grp, Mapping) or not grp.get("enabled", True):
                                continue
                            g_list = [
                                g
                                for g in (grp.get("gems") or ())
                                if isinstance(g, Mapping) and g.get("enabled", True)
                            ]
                            if any(
                                "rakiata's flow"
                                in str(g.get("name") or g.get("nameSpec") or "").lower()
                                for g in g_list
                            ):
                                act_g = next(
                                    (
                                        str(g.get("name") or g.get("nameSpec") or "").strip()
                                        for g in g_list
                                        if not g.get("isSupport")
                                        and "rakiata's flow"
                                        not in str(g.get("name") or g.get("nameSpec") or "").lower()
                                    ),
                                    None,
                                )
                                if act_g:
                                    linked_active = act_g
                                break
                    en_msg = (
                        f"Rakiata's Flow is linked to '{linked_active}' with no Empower source "
                        "detected — 1.0 restricts Rakiata's Flow to Empowered Spells or Attacks "
                        "ONLY (pivot to an Empower rotation, Invoker Sunder my Enemies..., or "
                        "The Pandemonius vs Frozen; PoB2 0.5.5 still inverts resists on all hits)."
                    )
                    zh_msg = (
                        f"拉基亚塔的流光（Rakiata's Flow）链接在未检测到强化来源的"
                        f"「{linked_active}」上——1.0 锁死仅辅助强化法术或攻击"
                        f"（请改用强化循环、{asc.get('Invoker')}暴击无视抗"
                        "或 The Pandemonius 冰冻反抗；"
                        "PoB2 0.5.5 仍会对非强化技能生效）。"
                    )
            _emit(code, matched_lbl, sev_s, en_msg, zh_msg)

    rake_match = next(
        (s for s in observed_skills if _RAKE_SKILL_RE.search(s)),
        None,
    )
    if rake_match is not None:
        _emit(
            "pob2_1_0_drift_rake_bleed",
            rake_match,
            "high",
            "Rake loses '100% more Magnitude of Bleeding Inflicted' in 1.0 (offsetting the "
            "global 15% -> 30% Bleed buff) and shifts from 0.4s Total Attack Time -> 0.4s Added "
            "Attack Time (Quality buffed to up to 40% more damage by distance travelled).",
            "斜掠（Rake）在 1.0 移除「100% 总增流血幅度」（抵消全局流血翻倍），"
            "并将 0.4 秒总攻击时间改为 0.4 秒附加攻击时间（品质加强至最高 40% 距离总增伤害）。",
        )

    # Channelling skills whose cost now scales with Attack Speed (1.0 bugfix)
    chan_match = next(
        (
            s
            for s in observed_skills
            if any(
                nd in s.lower()
                for nd in ("gathering storm", "perfect strike", "shield charge", "oil barrage")
            )
        ),
        None,
    )
    if chan_match is not None:
        _emit(
            "pob2_1_0_drift_channel_as_cost",
            chan_match,
            "medium",
            f"1.0 fixes {chan_match} channelling cost to scale with Attack Speed — high-AS "
            "setups will drain substantially more Mana than PoB2 0.5.5 reports.",
            f"1.0 修复 {chan_match} 持续引导消耗随攻速缩放，高攻速构筑实际耗蓝远高于 PoB2 0.5.5。",
        )

    # 11. Aldur's Legacy Socket-Bound / same-name Unique ban & Rune of Liberation / Belt +3 Charm
    for it, title, comb in item_labels:
        rarity = str(it.get("rarity") or "").strip().upper()
        runes = [str(r or "").strip() for r in (it.get("runes") or ())]
        raw_low = str(it.get("raw") or "").lower()
        if (
            any("legacy of " in r.lower() for r in runes)
            or "legacy of hoghunt" in raw_low
            or "legacy of wanderlust" in raw_low
            or "legacy of ascetic" in raw_low
            or "runeseeker's call" in comb
            or "aldur's legacy" in comb
            or "aldur's legacies" in comb
        ):
            same_name_hint = (
                " Aldur's Legacy Runes can NO LONGER be socketed into the same Unique that "
                "created them."
                if rarity == "UNIQUE"
                else ""
            )
            _emit(
                "pob2_1_0_drift_aldurs_legacies",
                title or ", ".join(runes[:2]) or "Aldur's Legacy",
                "medium",
                f"1.0 restricts Aldur's Legacy Runes (now Socket-Bound — banned in Martial "
                f"Artist Runic Meridian Tattoos):{same_name_hint} Legacy of Runeseeker's Call "
                "75% -> 65% (Runeseeker's Call Wand 200% -> 100%), Legacy of Hoghunt +5% -> +3% "
                "crit, Legacy of Wanderlust -> 66% reduced Slowing Potency.",
                f"1.0 调整奥尔杜遗产（Aldur's Legacy）符文"
                f"（新增插槽绑定，禁止镶入{asc.get('Martial Artist')}经脉纹身）："
                "禁止再镶嵌回原传奇装备，符文追寻者召唤魔杖 200%->100%（遗产符文 75%->65%），"
                "猪猎遗产暴击 +5%->+3%，旅途遗产改为减速效能降低 66%。",
            )
            break

    for it, title, _comb in item_labels:
        slot_nm = str(it.get("slot") or "")
        raw_txt = str(it.get("raw") or "")
        runes_low = " ".join(str(r or "").lower() for r in (it.get("runes") or ()))
        if (
            (slot_nm == "Belt" and _BELT_THREE_CHARMS_RE.search(raw_txt))
            or "liberation rune" in runes_low
            or "rune of liberation" in runes_low
            or "swift alloy" in raw_txt.lower()
        ):
            _emit(
                "pob2_1_0_drift_charm_slots_liberation",
                title or slot_nm or "Charm Slots / Rune of Liberation",
                "info",
                "1.0 raises max Charm Slots 3 -> 6, BUT Belt implicits drop +1–3 -> +1–2 Charm "
                "Slots, Swift Alloy loses Flask Charges/s on Belts, and Rune of Liberation "
                "(renamed from Rune of Acrobatics) grants +1 Charm Slot in a Weapon socket.",
                "1.0 护符上限升至 6 槽，但腰带基底由 +1–3 砍至 +1–2 槽，"
                "迅捷合金移除腰带每秒药剂充能，"
                "解放符文（Rune of Liberation）需占武器插槽提供 +1 护符槽。",
                modeled_by_overlay=True,
            )
            break

    # 12. Reworked 1.0 Uniques
    for needle, code, sev_u, en_msg, zh_msg in _POB2_1_0_CHANGED_UNIQUES:
        matched_u = next(
            (title or needle for _, title, comb in item_labels if needle in comb),
            None,
        )
        if matched_u is not None:
            _emit(
                code,
                matched_u,
                sev_u,
                en_msg,
                zh_msg,
                modeled_by_overlay=(needle in _OVERLAY_MODELED_UNIQUE_NEEDLES),
            )

    # 13. Targes -> Parry & Dual Wield avg AS & Max Charges
    weapon_1 = next(
        (it for it, _, _ in item_labels if str(it.get("slot") or "") == "Weapon 1"), None
    )
    weapon_2 = next(
        (it for it, _, _ in item_labels if str(it.get("slot") or "") == "Weapon 2"), None
    )
    if weapon_2 is not None:
        w2_type = str(weapon_2.get("type") or "").strip().lower()
        w2_base = str(weapon_2.get("baseName") or "").strip().lower()
        w2_title = str(weapon_2.get("name") or weapon_2.get("baseName") or "Weapon 2").strip()
        if (
            "targe" in w2_base
            or "round shield" in w2_base
            or w2_type in ("targe", "round shield")
        ) and (
            any("raise shield" in s for s in observed_skills_low)
            or any("parry" in s for s in observed_skills_low)
        ):
            _emit(
                "pob2_1_0_drift_round_shield_parry",
                w2_title,
                "medium",
                "1.0 splits Shields into Tower Shields / Crest Shields / Targes: Targes now "
                "grant 'Parry' instead of 'Raise Shield' (both scale levels 1–20; Parry gains "
                "Added Phys from both Armour and Evasion).",
                "1.0 盾牌三分（塔盾 / 纹章盾 / 轻圆盾 Targes）：轻圆盾改为赋予「招架（Parry）」"
                "而非「举盾」（均随 1–20 级缩放）。",
                modeled_by_overlay=True,
            )
        elif (
            weapon_1 is not None
            and w2_type not in _OFFHAND_NON_WEAPON_TYPES
            and not any(oh in w2_base for oh in ("shield", "targe", "buckler", "focus", "quiver"))
        ):
            _emit(
                "pob2_1_0_drift_dual_wield_as",
                f"Dual Wield ({weapon_1.get('baseName') or 'Weapon 1'} + {w2_title})",
                "info",
                "1.0 Dual Wield simultaneous-hit attacks always use the AVERAGE Attack Speed of "
                "both weapons and deal two separate hits (offhand stat-stick AS tricks removed).",
                "1.0 双持同时击中攻击固定取两把武器的平均攻速"
                "并造成两次独立击中（副手白板拉攻速失效）。",
            )

    if "embrace the night" in all_nodes_low:
        _emit(
            "pob2_1_0_drift_embrace_the_night",
            "Embrace the Night",
            "high",
            "Embrace the Night enforces 'You have no Spirit' — strictly mutually exclusive with "
            "Blink (60 Spirit), Ghost Dance (30 Spirit), Heralds (30 Spirit each), and all Spirit "
            "reservations — in exchange for 100 + 10/level Nightguard (1,000 at Lv90) reserving "
            "incoming damage for 5s before Life/ES.",
            "拥抱黑夜（Embrace the Night）强制「你没有精魂」——与闪现（60 精魂）、鬼舞（30 精魂）、"
            "捷光环（各 30 精魂）等所有精魂保留严格互斥——换取 100+10/级夜卫（90 级 1,000）"
            "在 5 秒内优先保留所受伤害。",
            modeled_by_overlay=True,
        )

    if "pain attunement" in all_nodes_low:
        _emit(
            "pob2_1_0_drift_pain_attunement",
            "Pain Attunement",
            "high",
            "Pain Attunement is completely reworked in 1.0: 'Deal 20% more Damage for 8 seconds "
            "when you are Hit by an Enemy when on Low Life' AND 'Hits against you have 50% more "
            "Critical Damage Bonus' (removed 0.5.5 Full-Life -30% / Low-Life +30% Crit Dmg).",
            "苦痛灵曲在 1.0 全面重做：濒血被敌人击中后 8 秒总增 20% 伤害，"
            "且敌人对你暴击伤害加成总增 50%（移除 0.5.5 满血/濒血暴伤词缀）。",
            modeled_by_overlay=True,
        )

    # 13b. 50% Item Quality Cap (post/683: item quality > 50% clamped to 50%)
    over_quality_items: list[str] = []
    for cl in quality_clamped_items:
        if isinstance(cl, Mapping):
            slot_lbl = str(cl.get("slot") or "Item")
            nm_lbl = str(cl.get("name") or "")
            orig_q = cl.get("originalQuality")
            over_quality_items.append(
                f"{slot_lbl} ({nm_lbl}: {orig_q}% -> 50%)"
                if nm_lbl
                else f"{slot_lbl} ({orig_q}% -> 50%)"
            )
    if not over_quality_items:
        for it, title, _comb in item_labels:
            q_val = 0
            raw_q = it.get("quality")
            if isinstance(raw_q, (int, float)) and not isinstance(raw_q, bool):
                q_val = int(raw_q)
            if q_val <= 50:
                m_q = _ITEM_QUALITY_LINE_RE.search(str(it.get("raw") or ""))
                if m_q:
                    q_val = max(q_val, int(m_q.group(1)))
            if q_val > 50:
                slot_nm = str(it.get("slot") or "Item")
                over_quality_items.append(f"{slot_nm} ({title or slot_nm}: {q_val}% -> 50%)")
    if over_quality_items:
        _emit(
            "pob2_1_0_drift_quality_cap_50",
            ", ".join(over_quality_items[:3]),
            "medium",
            f"1.0 enforces a 50% cap on item Quality (clamped {'; '.join(over_quality_items[:4])}; "
            "external skill quality grants such as Gemling remain unaffected).",
            f"1.0 将装备品质上限封顶为 50%（已钳位 {'、'.join(over_quality_items[:4])}；"
            "宝石林等外部技能品质加成不受影响）。",
            modeled_by_overlay=True,
        )

    if any(k in prov for k in ("PowerCharges", "FrenzyCharges", "EnduranceCharges")) or any(
        k in cfg and cfg[k]
        for k in ("usePowerCharges", "useFrenzyCharges", "useEnduranceCharges")
    ):
        _emit(
            "pob2_1_0_drift_max_charges",
            "Charges (Power/Frenzy/Endurance)",
            "medium",
            "1.0 removes all '+1 Maximum Charge' passives from the tree (old '+2' Notables -> +1) "
            "and strips Gemling 20% charge-retention gem quality; verify max Charge assumptions.",
            "1.0 移除天赋树所有 +1 最大能量球小点（原 +2 大点砍至 +1）并削弱宝石林不消耗球品质，"
            "请核对 PoB2 中的最大能量球层数假设。",
        )

    # 14. Item affix & base-type 1.0 reworks (Caster +Level Prefix, 2H 1.3x/-9%, Glove Crit,
    #     Quiver Ele Flat, Fox Idol Body Armour, Socket-Bound Tattoos, Crossbow reload 2x fix,
    #     Sanctification 78-122%, Companion caps)
    for it, title, _comb in item_labels:
        slot_nm = str(it.get("slot") or "")
        itype = str(it.get("type") or "").strip().lower()
        bname = str(it.get("baseName") or "").strip().lower()
        raw_txt = str(it.get("raw") or "")
        raw_low = raw_txt.lower()
        runes_low = [str(r or "").strip().lower() for r in (it.get("runes") or ())]

        if (
            itype in ("wand", "staff", "focus")
            or any(c in bname for c in ("wand", "staff", "focus"))
        ) and (
            _CASTER_PLUS_LEVEL_RE.search(raw_txt) or "increased spell damage" in raw_low
        ):
            _emit(
                "pob2_1_0_drift_caster_weapon_prefix",
                f"{slot_nm} ({title or bname})",
                "high",
                "1.0 moves Caster Weapon/Focus '+Level of Spell Skills' from Suffix -> Prefix and "
                "lowers caps (Staff +4 all / +5 tag, Wand +3 all / +4 tag, Focus +1 all), while "
                "converting '% increased Spell/Type Damage' Prefixes to '% More Damage' "
                "(values TBD).",
                "1.0 将法杖/魔杖/法器「+法术等级」由后缀移至前缀并下调上限"
                "（法杖 +4/+5、魔杖 +3/+4、法器 +1），"
                "同时将前缀百分比法伤/元素伤改为「% 总增伤害」。",
            )
        if slot_nm.startswith("Weapon") and (
            itype in _TWO_HAND_MARTIAL_TYPES
            or any(
                th in bname
                for th in ("quarterstaff", "crossbow", "maul", "greathammer", "greatclub")
            )
        ):
            _emit(
                "pob2_1_0_drift_two_hand_rebalance",
                f"{slot_nm} ({title or bname})",
                "medium",
                "1.0 rebalances 2H Martial Weapons (Quarterstaves, 2H Maces, Crossbows) from "
                "~1.4x -> ~1.3x 1H base damage and lowers 2H Phys/Ele Added Damage explicits "
                "by 9%.",
                "1.0 将双手军用武器（节杖、双手锤、弩）基准伤害由约 1.4x 回调至 1.3x 单手，"
                "且双手物理/元素点伤显性词缀下调 9%。",
            )
        if (itype == "crossbow" or "crossbow" in bname) and (
            _CROSSBOW_RELOAD_SPEED_RE.search(raw_txt)
            or any("reload" in nd for nd in all_nodes_low)
            or any(
                "rapid shot" in s or "galvanic" in s or "shockburst" in s
                for s in observed_skills_low
            )
        ):
            _emit(
                "pob2_1_0_drift_crossbow_reload_fix",
                f"{slot_nm} ({title or bname})",
                "medium",
                "1.0 fixes a bug where Crossbow 'increased Reload Speed' applied 2x its intended "
                "benefit — real reload throughput on high-reload-speed builds drops vs 0.5.5.",
                "1.0 修复弩「提高装填速度」生效 2 倍的漏洞，高装填速度构筑实战装填效率低于 0.5.5。",
            )
        if slot_nm == "Gloves" and _GLOVE_CRIT_DMG_RE.search(raw_txt):
            _emit(
                "pob2_1_0_drift_glove_crit_swap",
                f"Gloves ({title or bname})",
                "medium",
                "1.0 REMOVES Critical Damage Bonus from Gloves and replaces it with Critical Hit "
                "Chance — legacy Gloves with Crit Damage Bonus cannot be rolled on new 1.0 bases.",
                "1.0 移除手套「暴击伤害加成」词缀并改为可掷出「暴击率」。",
            )
        if (itype == "quiver" or "quiver" in bname) and _QUIVER_ELE_FLAT_RE.search(raw_txt):
            _emit(
                "pob2_1_0_drift_quiver_ele_flat",
                f"{slot_nm} ({title or bname})",
                "medium",
                "1.0 REMOVES flat Fire/Cold/Lightning Added Damage to Attacks (Cremating / "
                "Entombing / Electrocuting) from Quivers and trims T1 Bow Dmg (51–58% -> 41–45%) "
                "& Proj Speed (42–46% -> 36–40%).",
                "1.0 移除箭袋火焰/冰霜/闪电攻击点伤前缀，"
                "并下调 T1 弓伤（51–58%->41–45%）与投射物速度。",
            )
        has_wisdom_of_the_maji = "wisdom of the maji" in all_nodes_low
        if (
            slot_nm == "Body Armour"
            and ("fox idol" in runes_low or "fox idol" in raw_low)
            and not has_wisdom_of_the_maji
        ):
            _emit(
                "pob2_1_0_drift_fox_idol_body",
                f"Body Armour Fox Idol ({title or bname})",
                "medium",
                "1.0 changes Fox Idol so non-Shaman builds (without Wisdom of the Maji) NO LONGER "
                "gain Fox Idol's own Bonded Modifier (+5% to Quality of all Skills) when socketed "
                "into Body Armour (other Idols in the same Body Armour still receive their Bonded "
                "modifiers).",
                f"1.0 修改狐狸雕像镶入胸甲时对非{asc.get('Shaman')}构筑"
                "（未点出马吉之智）不再触发自身的羁绊词缀"
                "（全技能品质 +5%），但同件胸甲中其余雕像仍可正常触发羁绊词缀。",
                modeled_by_overlay=True,
            )
        if "breach ring" in bname and (
            _BREACH_MAX_QUALITY_RE.search(raw_txt)
            or (
                isinstance(it.get("quality"), (int, float))
                and not isinstance(it.get("quality"), bool)
                and int(it.get("quality") or 0) > 50
            )
        ):
            _emit(
                "pob2_1_0_anti_synergy_breach_ring_essence",
                f"{slot_nm} ({title or bname})",
                "medium",
                "CRAFTING ANTI-SYNERGY: Applying Essence of the Breach (+20% Maximum Quality "
                "Fractured Prefix) to a Breach Ring (40% native cap) wastes 10% quality + a "
                "Prefix & Fracture slot because 1.0 hard-caps on-item Quality at 50% (reach 50% "
                "on Breach Rings with a single +10% Vaal Catalysing Infuser instead; save Essence "
                "of the Breach for non-Breach Rings/Amulets).",
                "制作反联动警告：对裂隙戒指（原生上限 40%）使用裂隙精华（+20% 最大品质断裂前缀）"
                "会被 1.0 的 50% 装备品质硬上限截断，白白浪费 10% 品质、1 个前缀与断裂位"
                "（裂隙戒直接拍 +10% 瓦尔催化注能器即可满 50%，裂隙精华留给非裂隙戒指/项链）。",
            )
        if "sanctified" in raw_low:
            _emit(
                "pob2_1_0_drift_sanctification_range",
                f"{slot_nm} ({title or bname})",
                "info",
                "1.0 fixes Sanctification modifier scaling roll range to 78%–122% (was bugged at "
                "80%–120% in 0.5.5).",
                "1.0 修复圣化（Sanctification）词缀数值缩放范围为 78%–122%"
                "（0.5.5 曾错误限制在 80%–120%）。",
            )
        if any(r == "astrid's creativity" or r.startswith("legacy of ") for r in runes_low) and (
            "martial artist" in asc_low
            or "runic meridian" in " ".join(all_nodes_low)
        ):
            _emit(
                "pob2_1_0_drift_socket_bound_tattoo",
                f"Socket-Bound Rune ({title or slot_nm})",
                "high",
                "1.0 makes Aldur's Legacy Runes and Astrid's Creativity 'Socket-Bound' — they "
                "CANNOT be socketed into Martial Artist Runic Meridian Tattoos "
                "(reclaim via /reclaimsocketboundtattooedrunes).",
                "1.0 将奥尔杜遗产符文与 Astrid's Creativity 设为「插槽绑定（Socket-Bound）」，"
                f"不可再镶入{asc.get('Martial Artist')}经脉纹身槽位。",
                modeled_by_overlay=True,
            )

    if any(
        ("companion" in s or "tame beast" in s) and "hellhound" not in s
        for s in observed_skills_low
    ):
        _emit(
            "pob2_1_0_drift_companion_caps",
            "Companion",
            "medium",
            "1.0 fixes Companion defensive caps to 75% base Max Resistances (was 90% — 2.5x "
            "elemental damage taken) and 50% base Max Block (was 100%), with a dedicated 15s "
            "Companion revival timer (vs 7.5s for non-Companion Minions; Loyal Hellhound is no "
            "longer a Companion; consider the new Emergency Aid Keystone).",
            "1.0 修复伙伴基础最大抗性上限为 75%（原 90%，元素承伤 2.5 倍）、基础最大格挡上限为 "
            "50%（原 100%），且伙伴独立复活计时为 15 秒（普通召唤物 7.5 秒；"
            "忠诚地狱犬不再占用伙伴；可搭配新基石「紧急救助 Emergency Aid」）。",
        )

    # 14a. Verified 1.0 Anti-Synergy Checks:
    #      - Coward's Legacy + Pain Attunement without Crit Immunity (HC rip alert!)
    #      - Pragmatism + Legacy of Elevore / Mind Phylacteries / Bijouborne / Shaman Sacred Flow
    custom_mods_low = str(cfg.get("customMods") or "").lower()
    has_cowards_legacy = any("coward's legacy" in comb for _, _, comb in item_labels)
    has_pain_attunement = (
        "pain attunement" in all_nodes_low or "pain attunement" in custom_mods_low
    )
    has_crit_immunity = (
        any("the brass dome" in comb for _, _, comb in item_labels)
        or any(
            "take no extra damage from critical" in str(it.get("raw") or "").lower()
            for it, _, _ in item_labels
        )
        or "take no extra damage from critical" in custom_mods_low
        or float(raw_stats_map.get("CritExtraDamageTaken") or 0.0) <= -100.0
    )
    if has_cowards_legacy and has_pain_attunement and not has_crit_immunity:
        _emit(
            "pob2_1_0_anti_synergy_cowards_pain_attunement",
            "Coward's Legacy + Pain Attunement (No Crit Immunity)",
            "high",
            "HC RIP ALERT: Coward's Legacy (permanent Low Life + self-Despair -Chaos Res) paired "
            "with reworked 1.0 Pain Attunement ('Hits against you have 50% more Critical Damage "
            "Bonus') WITHOUT Critical Hit Immunity invites sudden one-shots! Add Crit Immunity "
            "(The Brass Dome, Gemling Red Gem Studded, or Smith of Kitava) or drop "
            "Pain Attunement.",
            "专家模式暴毙警报：懦夫之遗（常驻濒血 + 自挂绝望降混抗）搭配 1.0 重做苦痛灵曲"
            "（「敌人对你的击中拥有 50% 总增暴击伤害加成」）且缺少暴击免疫极易瞬间暴毙！"
            f"请补充暴击免疫（黄铜穹顶、古灵红辅、{asc.get('Smith of Kitava')}）或洗掉苦痛灵曲。",
        )

    has_pragmatism_item = any(
        "pragmatism" in comb or "charms cannot be used" in str(it.get("raw") or "").lower()
        for it, _, comb in item_labels
    )
    if has_pragmatism_item:
        prag_conflicts: list[str] = []
        if any(
            "legacy of elevore" in comb
            or "legacy of elevore" in str(it.get("raw") or "").lower()
            or any("legacy of elevore" in str(r or "").lower() for r in (it.get("runes") or ()))
            for it, _, comb in item_labels
        ):
            prag_conflicts.append("Legacy of Elevore (auto-use Charm on Deflect bricked)")
        if "mind phylacteries" in all_nodes_low:
            prag_conflicts.append("Mind Phylacteries (Ritualist active-Charm trigger bricked)")
        if any(
            "bijouborne" in comb or "bijouborne" in str(it.get("raw") or "").lower()
            for it, _, comb in item_labels
        ):
            prag_conflicts.append("Bijouborne (active-Charm trigger bricked)")
        if "wisdom of the maji" in all_nodes_low and any(
            any("rune of liberation" in str(r or "").lower() for r in (it.get("runes") or ()))
            for it, _, _ in item_labels
        ):
            prag_conflicts.append("Rune of Liberation Shaman-Bonded Charm charge recovery")
        equipped_charms_cnt = sum(
            1 for it, _, _ in item_labels if str(it.get("slot") or "").startswith("Charm")
        )
        if "sacred flow" in all_nodes_low and equipped_charms_cnt > 0:
            prag_conflicts.append(
                f"Shaman Sacred Flow ({equipped_charms_cnt} equipped Charm(s) forfeit "
                f"-{equipped_charms_cnt * 40} base Spirit)"
            )
        if prag_conflicts:
            conflict_txt = "; ".join(prag_conflicts)
            _emit(
                "pob2_1_0_anti_synergy_pragmatism_charms",
                f"Pragmatism vs {', '.join(c.split(' (', 1)[0] for c in prag_conflicts[:3])}",
                "high",
                f"DEAD-MOD ANTI-SYNERGY: Pragmatism enforces 'Charms cannot be used' (and "
                f"requires equipped Charms for Wildwood Empowerment), breaking/conflicting with: "
                f"{conflict_txt}.",
                f"废词反联动警告：实用主义胸甲写死「护符无法主动使用」（且需插满护符触发林地增益），"
                f"导致以下效果失效或互斥：{conflict_txt}。",
            )

    # 14b. Spectres / Tamed Beasts scaling bugfixes, Purity Sceptre support-Spirit fix,
    #      Crossbow Grenade 1-CD barrage, Ballista/Mortar -35% Life, Molten Fissures -70%,
    #      and Whirling Slash / Assault AS-movement down-scaling (post/683).
    spectre_beast_match = next(
        (
            s
            for s in observed_skills
            if any(
                nd in s.lower()
                for nd in ("bind spectre", "summon spectre", "spectre:", "tame beast", "companion:")
            )
        ),
        None,
    )
    if spectre_beast_match is not None:
        _emit(
            "pob2_1_0_drift_spectre_tamed_beast",
            spectre_beast_match,
            "high",
            "1.0 applies two major Spectre/Tamed Beast damage bugfixes: (1) Spell damage and flat "
            "added Attack damage scaling drop ~25% less at Lv10, ~55% less at Lv20, and ~70% less "
            "at Lv30 (Spell Spectres receive no offset); (2) high-power Attack Spectres/Beasts "
            "now properly scale flat added Attack damage (Quadrillas +100% more, Mighty Silverfist "
            "+363% more!), while tamed Silverfist/Zekoa/Quadrilla Sergeant base Crit drops "
            "25% -> 15% and loses extra Crit Damage.",
            "1.0 对幽魂与驯服野兽应用两项重大伤害修复：（1）法术与攻击点伤缩放约在 10/20/30 级分别"
            "降低 25%/55%/70%（法术幽魂无补偿）；（2）高威能攻击幽魂/野兽现正确获得攻击点伤加成"
            "（Quadrillas +100% 总增、Mighty Silverfist +363% 总增），同时驯服猿类基础暴击由 "
            "25% 降至 15% 并移除额外暴伤。",
        )

    purity_names = ("purity of fire", "purity of ice", "purity of lightning", "impurity")
    purity_linked_label: str | None = None
    has_socket_groups = isinstance(skills_block, Mapping) and bool(skills_block.get("socketGroups"))
    if has_socket_groups:
        assert isinstance(skills_block, Mapping)
        for grp in skills_block.get("socketGroups") or ():
            if not isinstance(grp, Mapping) or not grp.get("enabled", True):
                continue
            grp_gems = [
                g
                for g in (grp.get("gems") or ())
                if isinstance(g, Mapping) and g.get("enabled", True)
            ]
            grp_has_sup = any(g.get("isSupport") for g in grp_gems)
            if not grp_has_sup:
                continue
            grp_active_lbl = next(
                (
                    str(g.get("name") or g.get("nameSpec") or "").strip()
                    for g in grp_gems
                    if not g.get("isSupport")
                    and str(g.get("name") or g.get("nameSpec") or "").strip().lower()
                    in purity_names
                ),
                None,
            )
            if grp_active_lbl is None:
                cand_main = str(grp.get("mainActiveSkillName") or grp.get("label") or "").strip()
                if cand_main.lower() in purity_names:
                    grp_active_lbl = cand_main
            if grp_active_lbl is not None:
                purity_linked_label = grp_active_lbl
                break
    else:
        purity_linked_label = next(
            (s for s in observed_skills if s.strip().lower() in purity_names),
            None,
        )
    if purity_linked_label is not None:
        _emit(
            "pob2_1_0_drift_purity_support_spirit",
            purity_linked_label,
            "high",
            f"1.0 fixes a bug where Support Gems adding Spirit Reservation were ignored when "
            f"socketed into {purity_linked_label} — linked Spirit-reserving supports now reserve "
            "Spirit normally (PoB2 0.5.5 omits this reservation without the 1.0 overlay).",
            f"1.0 修复了镶嵌在 {purity_linked_label} 中的精魂保留辅助宝石被忽略的漏洞——"
            "所连精魂辅助现正常保留精魂（未开启 1.0 叠加层时 PoB2 0.5.5 会漏算该保留）。",
            modeled_by_overlay=True,
        )

    grenade_match = next(
        (s for s in observed_skills if "grenade" in s.lower()),
        None,
    )
    if grenade_match is not None:
        _emit(
            "pob2_1_0_drift_grenade_cooldown_barrage",
            grenade_match,
            "high",
            "1.0 Crossbow Grenade overhaul: Grenades now consume 1 Cooldown charge per grenade "
            "fired, and additional grenades fire as a quick barrage instead of simultaneously "
            "alongside each other (also Crossbow ammo skills now pay costs on use and reload in "
            "the background).",
            "1.0 弩榴弹重做：每发射 1 颗榴弹消耗 1 次冷却充能，额外榴弹改为快速连射（弹幕）而非"
            "并排齐射（且弩弹药技能改为使用时付费并支持后台装填）。",
        )

    xbow_totem_match = next(
        (
            s
            for s in observed_skills
            if any(
                nd in s.lower() for nd in ("artillery ballista", "siege ballista", "mortar cannon")
            )
        ),
        None,
    )
    if xbow_totem_match is not None:
        _emit(
            "pob2_1_0_drift_crossbow_totem_life",
            xbow_totem_match,
            "medium",
            "1.0 gives Artillery Ballista, Siege Ballista, and Mortar Cannon 35% less Life "
            "(Mortar Cannon also inherits its socketed Grenade Cooldown, fixes limit 2 -> 1, "
            "extends duration 8s -> 12s, and costs 50% less Mana).",
            "1.0 使炮击弩炮、攻城弩炮与迫击炮图腾生命总降 35%（迫击炮同时继承镶嵌榴弹冷却、"
            "修复上限为 1、持续 8->12 秒且耗蓝减半）。",
        )

    fissure_match = next(
        (
            s
            for s in observed_skills
            if any(
                nd in s.lower()
                for nd in (
                    "volcanic fissure",
                    "forge hammer",
                    "molten fissure",
                    "fury of the mountain",
                )
            )
        ),
        None,
    )
    if fissure_match is not None:
        _emit(
            "pob2_1_0_drift_molten_fissures",
            fissure_match,
            "high",
            "1.0 Molten Fissures overhaul: separate fissures can now multi-hit the same target "
            "on simultaneous aftershocks, BUT minimum aftershock interval rises 0.2s -> 0.5s AND "
            "all skills creating Molten Fissures deal 70% less damage with Aftershocks.",
            "1.0 熔岩裂隙改动：多条独立裂隙余震现可同时命中同一目标，但余震最小间隔由 0.2 秒延长至 "
            "0.5 秒，且所有制造熔岩裂隙的技能余震伤害总降 70%。",
        )

    whirling_match = next(
        (
            s
            for s in observed_skills
            if any(nd in s.lower() for nd in ("whirling slash", "whirling assault"))
        ),
        None,
    )
    if whirling_match is not None:
        _emit(
            "pob2_1_0_drift_whirling_as_movement",
            whirling_match,
            "medium",
            "1.0 scales animation-driven skill movement distance DOWN with skill use speed "
            "(ending high-AS Whirling movement zoom) and fixes Whirling Slash close-target "
            "overshoot; Whirling Assault also changes 1.0s Total -> 1.5s Added Attack Time and "
            "loses Attack Speed quality & per-level AoE.",
            "1.0 下调高攻速对动画位移距离的加成（终结高攻速旋风斩/突袭赶路），并修复旋风斩近点位移"
            "过远问题；旋风突袭同时改为 1.5 秒附加攻击时间并移除攻速品质与每级范围加成。",
        )

    # 15. Key 1.0 Ascendancy Reworks & Rebalances across the 19 changed existing ascendancies
    if asc_low == "blood mage" or any(
        nd in all_nodes_low for nd in ("gore spike", "blood barbs", "sanguine tides")
    ):
        _emit(
            "pob2_1_0_drift_ascendancy_blood_mage",
            "Blood Mage (1.0 Rework)",
            "high",
            "Blood Mage is heavily reworked in 1.0: Gore Spike is REMOVED; Blood Barbs loses "
            "Elemental Bleed and grants Exsanguinate (Phys/CB); Sanguine Tides reworked into "
            "Blood Reservoir (requires Vitality Siphon); new Dominion of Blood node.",
            f"{asc.get('Blood Mage')}在 1.0 大幅重做：移除「血棘（Gore Spike）」，"
            "「血刺」失去元素流血改为赋予放血术，「血潮」重做为血库储存回复。",
        )
    elif asc_low == "infernalist" and any(
        nd in all_nodes_low
        for nd in (
            "bringer of flame",
            "grinning immolation",
            "seething body",
            "pyromantic pact",
            "loyal hellhound",
        )
    ):
        _emit(
            "pob2_1_0_drift_ascendancy_infernalist",
            "Infernalist (1.0 Rework)",
            "high",
            "Infernalist 1.0 removes Bringer of Flame, Grinning Immolation & Seething Body; "
            "reworks Pyromantic Pact (+5% Extra Fire + Mana-cost/High-Mana Fire skill); Loyal "
            "Hellhound is no longer a Companion; adds Infernal Covenant (Beidat / Ghorr / K'Tash).",
            f"{asc.get('Infernalist')}在 1.0 移除烈焰使者、狞笑献祭与沸腾之躯，"
            "重做焰魔契约，地狱猎犬不再占用伙伴栏，"
            "新增三选一狱火盟约（贝达特/戈尔/克塔什）。",
        )
    elif asc_low == "abyssal lich" or "umbral well" in all_nodes_low:
        _emit(
            "pob2_1_0_drift_ascendancy_abyssal_lich",
            "Abyssal Lich (Umbral Well Rework)",
            "high",
            "Abyssal Lich rewrites ALL 8 Umbral Well soul bonuses in 1.0 (Frost Mages 35% max ES "
            "-> 10% Extra Cold, Storm Mages 25% Spell Dmg -> 20% Mana Regen, Reavers 6% Skill "
            "Speed -> 20% Impale Mag, Clerics -> 15% max ES, Warriors -> 10% increased Block "
            "chance) — PoB2 0.5.5 stats are invalid without the 1.0 overlay.",
            f"{asc.get('Abyssal Lich')}在 1.0 重写了全部 8 项「暗影之井」灵魂加成"
            "（冰法 35% 护盾改为 10% 额外冰、"
            "电法法伤改为回蓝、收割者技能速度改为穿刺幅度、牧师 15% 护盾等），"
            "未开 1.0 叠加层时 PoB2 0.5.5 面板已失效。",
            modeled_by_overlay=True,
        )
    elif asc_low == "disciple of varashta" or "instruments of power" in all_nodes_low:
        _emit(
            "pob2_1_0_drift_varashta_instruments_of_power",
            "Disciple of Varashta (Instruments of Power)",
            "medium",
            "1.0 bugfix applies Disciple of Varashta's Instruments of Power ('50% reduced bonuses "
            "gained from Equipped Focus') to socketed Focus Augments (Runes/Soul Cores/Idols) and "
            "Focus Energy Shield (same rule applies to Arcane Archery Wand augments).",
            f"1.0 修复{asc.get('Disciple of Varashta')}「力量之器（装备法器提供的加成降低 50%）」"
            "现同步减半法器插槽符文/"
            "灵魂核心与法器基础护盾（奥术箭术对魔杖插槽符文同理）。",
            modeled_by_overlay=True,
        )
    elif "chayula" in asc_low or "inner turmoil" in all_nodes_low:
        _emit(
            "pob2_1_0_drift_ascendancy_chayula",
            "Acolyte of Chayula (1.0 Rework)",
            "high",
            "Acolyte of Chayula removes Inner Turmoil & Volatility completely in 1.0; Chayula's "
            "Gift gains 20% Phys taken as Chaos; Unravelling becomes 4-choice (Chaos Freeze/"
            "Ignite/Shock); adds Order of the Keepers & Shared Teachings.",
            f"{asc.get('Acolyte of Chayula')}在 1.0 彻底移除「内心动荡」"
            "与「动荡（Volatility）」机制，"
            "夏乌拉之赐新增 20% 物转混沌。",
        )
    elif asc_low == "martial artist" or "way of the stone" in all_nodes_low:
        _emit(
            "pob2_1_0_drift_ascendancy_martial_artist",
            "Martial Artist (Way of the Stone Nerf)",
            "high",
            "Martial Artist 'Way of the Stone' (Fist of Stone) is heavily nerfed in 1.0: Base "
            "Crit +3% -> +2%, Attack AoE 32% -> 22%, Faster ES Recharge 55% -> 33%, and ALL "
            "per-1-level mods cut in half to per-2-levels "
            "(plus Hollow Form cannot gain Power Charges).",
            f"{asc.get('Martial Artist')}「磐石之道」在 1.0 遭重砍："
            "基础暴击 +3%->+2%、范围 32%->22%、护盾充能 55%->33%，"
            "且全部每级缩放减半为每 2 级生效。",
        )
    elif asc_low == "oracle" and (
        "forced outcome" in all_nodes_low or "first sting" in all_nodes_low
    ):
        _emit(
            "pob2_1_0_drift_ascendancy_oracle",
            "Oracle (Forced Outcome / First Sting)",
            "high",
            "Oracle 'Forced Outcome' Inevitable Crits penalty deepens from 30% -> 50% less Crit "
            "Damage Bonus per missed crit (big PoB2 0.5.5 DPS overstatement on non-capped crit!); "
            "'First Sting' Poison Mag drops 80% -> 30% (chance 30% -> 50%).",
            f"{asc.get('Oracle')}「必然结果」每次未暴击损失暴伤由 30% 加重至 50%"
            "（非满暴构筑 PoB2 0.5.5 严重虚高）。",
        )
    elif "gemling" in asc_low and "advanced thaumaturgy" in all_nodes_low:
        _emit(
            "pob2_1_0_drift_ascendancy_gemling",
            "Gemling Legionnaire (Advanced Thaumaturgy)",
            "high",
            "Gemling 'Advanced Thaumaturgy' rewrites 78 skills' alt-quality bonuses in 1.0 "
            "(Arc 3% -> 2% more/remaining Chain, Frost Wall 400% -> 100% Ice Crystal Life, "
            "Cast on Critical 20% -> 10% Crit, Snap 100% CDR -> 20% more AoE, "
            "Projected Mirage/Feral Invocation 40% -> 20% Reservation Efficiency, Barrage/Charged "
            "Staff charge-keep 20% -> 10%).",
            f"{asc.get('Gemling Legionnaire')}「高阶奇术」在 1.0 重写了 78 个技能的品质加成"
            "（电弧每剩余连锁 3%->2%、"
            "冰墙血量 400%->100%、暴击施法暴击 20%->10%、激变改为 20% 总增范围、"
            "精魂保留效率 40%->20% 等）。",
        )
    elif asc_low == "invoker":
        _emit(
            "pob2_1_0_drift_ascendancy_invoker",
            "Invoker (1.0 Rebalance)",
            "medium",
            "Invoker 1.0 converts Elemental Expression from a Spell -> ATTACK (100% Phys->Ele), "
            "buffs I am the Blizzard/Thunder 10% -> 15% Extra, buffs Unbound Avatar 40% -> 50% "
            "more Elemental Damage while Unbound + all damage contributes to Shock/Ignite/Chill/"
            "Freeze (removed old more ailment chance/buildup; modeled by 1.0 Lua overlay), and "
            "reduces '...and Protect me from Harm' Evasion penalty 35% -> 25%.",
            f"{asc.get('Invoker')}在 1.0 将「元素显现」由法术改为攻击，"
            "冰/雷节点 10%->15% 额外，无羁化身加强至 "
            "50% 总增元素伤且全部伤害可触发感电/点燃/冰缓/冰冻（移除旧异常几率/累积加成，"
            "已由 1.0 Lua 叠加层建模），并减轻护甲闪避节点惩罚 35%->25%。",
        )
    elif asc_low in (
        "warbringer",
        "smith of kitava",
        "titan",
        "pathfinder",
        "tactician",
        "spirit walker",
        "ritualist",
    ):
        asc_notes_en = {
            "warbringer": (
                "Warbringer 1.0 buffs Turtle Charm (20% -> 15% blocked dmg taken), "
                "Wooden Wall (20% -> 30% hit dmg to Totem), small Block nodes (6% -> 8%), "
                "and Answered Call Ancestral Spirits."
            ),
            "smith of kitava": (
                "Smith of Kitava 1.0 buffs Heat of the Forge (Fire Spell on Hit 20–400% "
                "inc dmg, quality 30% Energy) and Manifest Weapon (+50% more dmg)."
            ),
            "titan": (
                "Titan 1.0 buffs Earthbreaker Slam Aftershock chance from 25% -> 35% Surpassing."
            ),
            "pathfinder": (
                "Pathfinder 1.0 buffs Running Assault (30% -> 40% less MS penalty), "
                "Sustainable Practices (50% -> 60% Eva->Ele DR), and all 4 Concoctions."
            ),
            "tactician": (
                "Tactician 1.0 reworks Whoever Pays Best to double max Glory storage "
                "(1-per-type Banner is now baseline)."
            ),
            "spirit walker": (
                "Spirit Walker 1.0 updates Unique Tamed Beasts and rebalances Primal "
                "Bounty (+5–8% Extra Cold, 20–25% proj speed)."
            ),
            "ritualist": (
                "Ritualist 1.0 reworks Blood Boil (Corrupted Lifeforce) around stored "
                "Corrupted Blood (0.2–0.3% CB as Phys/s + 2% Max Life CB on kill)."
            ),
        }
        asc_notes_zh = {
            "warbringer": (
                f"{asc.get('Warbringer')} 1.0 加强龟甲护符（15%）、木墙（30%）、"
                "小点格挡（8%）与先祖之魂。"
            ),
            "smith of kitava": (
                f"{asc.get('Smith of Kitava')} 1.0 大幅加强熔炉之热（最高 400% 增伤）"
                "与具现武器（50% 总增）。"
            ),
            "titan": f"{asc.get('Titan')} 1.0 将大地粉碎者余震几率由 25% 提升至 35% 超越几率。",
            "pathfinder": (
                f"{asc.get('Pathfinder')} 1.0 加强疾走突袭（40%）、可持续策略"
                "（60% 闪避转元素减伤）与全部 4 种药剂。"
            ),
            "tactician": (
                f"{asc.get('Tactician')} 1.0 将「谁给钱多」改为双倍最大荣耀上限"
                "（各类型 1 旗帜现为基础规则）。"
            ),
            "spirit walker": f"{asc.get('Spirit Walker')} 1.0 调整传奇驯服野兽并重平衡原始恩赐"
            "（新增 5–8% 额外冰伤）。",
            "ritualist": f"{asc.get('Ritualist')} 1.0 围绕新版储存腐化之血重做「血沸」。",
        }
        _emit(
            f"pob2_1_0_drift_ascendancy_{asc_low.replace(' ', '_')}",
            f"{sust_stats.ascendancy_name} (1.0 Rebalance)",
            "info",
            asc_notes_en[asc_low],
            asc_notes_zh[asc_low],
        )
    elif asc_low in ("master at arms", "master-at-arms", "knight", "assassin", "infiltrator"):
        asc_key = "master_at_arms" if asc_low in ("master at arms", "master-at-arms") else asc_low
        alloc_asc_names: list[str] = list(sust_stats.ascendancy_notables or ())
        if isinstance(tree_info, Mapping):
            for entry in tree_info.get("ascendancyNodes") or ():
                nm = (
                    str(entry.get("name") or "").strip()
                    if isinstance(entry, Mapping)
                    else str(entry).strip()
                )
                if nm and nm not in alloc_asc_names:
                    alloc_asc_names.append(nm)
        alloc_low_set = {nm.lower() for nm in alloc_asc_names}

        redtext_triage: dict[str, tuple[tuple[str, ...], str, str]] = {
            "master_at_arms": (
                (
                    "Manifold Master",
                    "Molten Offering",
                    "Mountain's Favour",
                    "Tsoatha's Blessing",
                    "Forged in Pain",
                    "Heat Mirage",
                    "Deadly Current",
                    "Lightning Strikes",
                    "The Storm Lord",
                    "Avalanche",
                    "Myriad Flurry",
                    "One with Winter",
                    "From the Ashes",
                ),
                (
                    "Master at Arms (1.0 Duelist) has red-text notables not yet modeled in "
                    "upstream PoB2 `.datc64` (PoB2 v0.25.0 natively models the 3rd Weapon Set "
                    "from Manifold Master, while free Weapon Mastery choice passives, thrown-"
                    "weapon 30% Fire/Cold/Lightning additions on Molten Offering / Mountain's "
                    "Favour / Tsoatha's Blessing, and Warband Conduit/Tempest/Strike triggers "
                    "remain unmodeled — simple stats like +15% Block, 10% Spirit, and 20% CDR "
                    "parse normally)."
                ),
                (
                    f"{asc.get('Master at Arms')}（1.0 {classes.get('Duelist')}）"
                    "包含上游 PoB2 `.datc64` 暂未建模的红字核心天赋"
                    "（PoB2 v0.25.0 已原生支持 Manifold Master 第 3 武器组，但免费武器专精选择、"
                    "投掷武器 30% 附加火/冰/电伤以及战帮导管/风暴/打击触发机制暂未建模——基础"
                    "数值词缀如 +15% 格挡、10% 精魂、20% 冷却恢复可正常计算）。"
                ),
            ),
            "knight": (
                (
                    "Honourbound",
                    "Oathsworn",
                    "Righteous Bastion",
                    "Lead the Crusade",
                    "Esteemed Mentor",
                    "Glorious Entrance",
                ),
                (
                    "Knight (1.0 Duelist) relies on new 1.0 skills and Valour/Guard mechanics "
                    "absent from upstream PoB2 `.datc64`: Honourbound (Valour + Honourbound "
                    "Blade), Esteemed Mentor (Summon Squire), Glorious Entrance (Liberator's "
                    "Chariot), Oathsworn (Shrine buff on Honourbound), Righteous Bastion (Guard "
                    "for 4s = 25% of Damage Blocked), and Lead the Crusade (3 Glory/2s) — sheet "
                    "DPS/EHP omits those granted skills and Guard buffer."
                ),
                (
                    f"{asc.get('Knight')}（1.0 {classes.get('Duelist')}）"
                    "依赖 PoB2 `.datc64` 未收录的 1.0 技能与勇武/护卫机制："
                    "Honourbound（勇武与 Honourbound Blade）、Summon Squire、Liberator's Chariot、"
                    "Oathsworn（圣坛增益）、Righteous Bastion（格挡伤害 25% 转 4 秒护卫）与 "
                    "Lead the Crusade（每 2 秒 3 荣耀）——面板秒伤/有效生命未计入这些技能与护卫。"
                ),
            ),
            "assassin": (
                (
                    "Prospero's Blade",
                    "Lethal Venom",
                    "Into the Shadows",
                    "First Blood",
                    "Marked for Death",
                    "Dark Fortune",
                    "Soul Collector",
                    "Reaper's Touch",
                ),
                (
                    "Assassin (1.0 Shadow) contains unmodeled 1.0 mechanics in upstream PoB2 "
                    "`.datc64`: Prospero's Blade (Soul Contracts + up to 2 Prospero's Coins), "
                    "granted skills (Into the Shadows, Bloodstalker, Assassin's Mark), Dark "
                    "Fortune (3 Darkness/s + Shadowcloak), Soul Collector (Killstreak), and "
                    "Lethal Venom (Poisons deal damage 30% faster; max 1 non-Necrotic Poison; "
                    "50% chance on expiry to re-inflict as Necrotic Poison with unscalable 16s "
                    "duration; Reaper's Touch 15% more vs Rare/Unique parses while its kill stacks "
                    "are unmodeled)."
                ),
                (
                    f"{asc.get('Assassin')}（1.0 {classes.get('Shadow')}）"
                    "包含上游 PoB2 `.datc64` 暂未建模的 1.0 机制：Prospero's "
                    "Blade（灵魂契约与最多 2 枚金币）、赐予技能（Into the Shadows / Bloodstalker / "
                    "Assassin's Mark）、Dark Fortune（暗影斗篷）、Soul Collector（连杀层数）以及 "
                    "Lethal Venom（中毒伤害加快 30% 且 50% 复发为 16 秒不可缩放死灵中毒；Reaper's "
                    "Touch 对稀有/传奇 15% 总增可解析，击杀层数未建模）。"
                ),
            ),
            "infiltrator": (
                (
                    "Target: Cadigan's Forge",
                    "Target: Maligaro's Workshop",
                    "Target: The Lord's Labyrinth",
                    "Perfect Crime",
                    "Stolen Sight",
                    "Leave No Trace",
                    "Expert Planning",
                ),
                (
                    "Infiltrator (1.0 Shadow) has heist-target red-text notables not yet modeled "
                    "in upstream PoB2 `.datc64`: Target: Cadigan's Forge (+1 max Runic Ward per "
                    "5 Armour/Evasion & +2 per 5 ES on Body Armour + 100% Runic Ward Cost "
                    "Efficiency & no Reservation on chosen skill), Target: Maligaro's Workshop "
                    "(Spectral Impales + Chaos Extraction Neurotoxin), Target: The Lord's "
                    "Labyrinth (Dart Traps on Hazard detonation), Perfect Crime (20% Hit damage "
                    "taken by nearest Shade + Scapegoat), Stolen Sight, and Leave No Trace "
                    "(Area Fire Detonators + 20% more detonated damage; Expert Planning 30% CDR "
                    "parses while Non-Instant Cooldown Skills +1 Cooldown Use is unmodeled)."
                ),
                (
                    f"{asc.get('Infiltrator')}（1.0 {classes.get('Shadow')}）"
                    "包含上游 PoB2 `.datc64` 暂未建模的劫盗目标红字天赋："
                    "Target: Cadigan's Forge（胸甲每 5 护甲/闪避 +1、每 5 护盾 +2 最大符文结界，"
                    "所选技能 100% 结界消耗效率且无保留）、Target: Maligaro's Workshop（幽灵穿刺"
                    "与神经毒素）、Target: The Lord's Labyrinth（危险引爆触发飞镖陷阱）、Perfect "
                    "Crime（20% 击中伤害由最近暗影分身承担 + Scapegoat）、Stolen Sight 与 Leave "
                    "No Trace（非持续火焰范围引爆 +20% 总增；Expert Planning 30% 冷却恢复可解析，"
                    "+1 冷却使用次数未建模）。"
                ),
            ),
        }
        tracked_notables, base_en, base_zh = redtext_triage[asc_key]
        matched_notables = [nm for nm in tracked_notables if nm.lower() in alloc_low_set]
        if matched_notables:
            alloc_suffix_en = f" Allocated red-text notables: {', '.join(matched_notables)}."
            alloc_suffix_zh = f" 当前已点红字核心天赋：{'、'.join(matched_notables)}。"
        else:
            alloc_suffix_en = ""
            alloc_suffix_zh = ""
        _emit(
            f"pob2_1_0_redtext_ascendancy_{asc_key}",
            f"{sust_stats.ascendancy_name} (1.0 Red-Text Triage)",
            "info",
            base_en + alloc_suffix_en,
            base_zh + alloc_suffix_zh,
        )

    return out


_CUSTOM_MOD_KEYSTONE_NAMES_1_0: tuple[str, ...] = (
    "Pain Attunement",
    "Unwavering Stance",
    "Dance with Death",
    "Withering Disintegration",
    "Arcane Archery",
    "Indomitable Will",
    "Embrace the Night",
    "Emergency Aid",
    "Trarthan Ingenuity",
)


def _collect_build_1_0_entity_deltas(
    *,
    sust_stats: BuildStats,
    skills_block: Mapping[str, Any] | None,
    items: Sequence[Mapping[str, Any]] = (),
    tree_info: Mapping[str, Any] | None = None,
    config_input: Mapping[str, Any] | None = None,
    unmodeled_1_0_elements: Sequence[str] = (),
    loaded_tree_version: str | None = None,
    has_native_1_0_data: bool | None = None,
) -> list[dict[str, Any]]:
    """Collect concrete PoE2 1.0.0 patch-note deltas for all equipped/allocated build entities."""
    tree_ver = loaded_tree_version or (
        str(tree_info.get("treeVersion") or "").strip() if isinstance(tree_info, Mapping) else None
    )
    if not is_pob2_1_0_calc_drift_active(
        loaded_tree_version=tree_ver,
        has_native_1_0_data=has_native_1_0_data,
    ):
        return []

    from poe2brain.knowledge.patch_deltas import list_1_0_deltas_for_names

    unique_names: list[str] = []
    augment_names: list[str] = []
    base_names: list[str] = []
    for it in items:
        if not isinstance(it, Mapping):
            continue
        rarity = str(it.get("rarity") or "").strip().upper()
        if rarity in ("UNIQUE", "RELIC"):
            title = str(it.get("title") or "").strip()
            if not title:
                raw_nm = str(it.get("name") or "").strip()
                title = raw_nm.split(",", 1)[0].strip() if "," in raw_nm else raw_nm
            if title:
                unique_names.append(title)
        bname = str(it.get("baseName") or "").strip()
        if bname:
            base_names.append(bname)
        for rune in it.get("runes") or ():
            r_clean = str(rune or "").strip()
            if r_clean and r_clean.lower() != "none":
                augment_names.append(r_clean)

    gem_names: list[str] = []
    if sust_stats.main_skill:
        gem_names.append(sust_stats.main_skill)
    gem_names.extend(sust_stats.active_skills)
    if isinstance(skills_block, Mapping):
        for grp in skills_block.get("socketGroups") or ():
            if not isinstance(grp, Mapping) or not grp.get("enabled", True):
                continue
            for gem in grp.get("gems") or ():
                if not isinstance(gem, Mapping) or not gem.get("enabled", True):
                    continue
                gname = str(gem.get("name") or gem.get("nameSpec") or "").strip()
                if gname:
                    gem_names.append(gname)

    keystone_names: list[str] = list(sust_stats.keystones)
    if isinstance(tree_info, Mapping):
        for ks in tree_info.get("keystones") or ():
            nm = str(ks.get("name") or "").strip() if isinstance(ks, Mapping) else str(ks).strip()
            if nm:
                keystone_names.append(nm)
    custom_txt = str((config_input or {}).get("customMods") or "").lower()
    if custom_txt:
        for ks_nm in _CUSTOM_MOD_KEYSTONE_NAMES_1_0:
            if ks_nm.lower() in custom_txt:
                keystone_names.append(ks_nm)

    asc_names: list[str] = []
    if sust_stats.ascendancy_name and sust_stats.ascendancy_name.lower() != "none":
        asc_names.append(sust_stats.ascendancy_name)

    for entry in unmodeled_1_0_elements:
        s = str(entry or "").strip()
        if s.startswith("ascendancy:"):
            orig_asc = s.split(":", 1)[1].split("->", 1)[0].strip()
            if orig_asc:
                asc_names.append(orig_asc)
        elif s.startswith("unknown_gem:"):
            orig_gem = s.split(":", 1)[1].strip()
            if orig_gem:
                gem_names.append(orig_gem)

    buckets: tuple[tuple[str, list[str]], ...] = (
        ("ascendancy", asc_names),
        ("keystone", keystone_names),
        ("unique", unique_names),
        ("gem", gem_names),
        ("augment", augment_names),
        ("base_item", base_names),
    )
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for etype, names in buckets:
        if not names:
            continue
        for delta in list_1_0_deltas_for_names(names, entity_type=etype):
            if delta.id in seen_ids:
                continue
            seen_ids.add(delta.id)
            out.append(
                {
                    "id": delta.id,
                    "entity_type": delta.entity_type,
                    "name": delta.name,
                    "change_type": delta.change_type,
                    "renamed_from": delta.renamed_from,
                    "summary": delta.summary,
                    "pob2_0_5_status": delta.pob2_0_5_status,
                    "source_section": delta.source_section,
                    "source_url": delta.source_url,
                    "patch": delta.patch,
                }
            )
    return out
