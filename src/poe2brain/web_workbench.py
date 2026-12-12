# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""Per-request PoB2 workbench. The browser owns the exported snapshots and undo stack."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from poe2brain.config import get_pob_slot_snapshot_path
from poe2brain.pob.service import BuildService
from poe2brain.pob.slots import EQUIPMENT_SLOTS
from poe2brain.upgrade_auditor import _load_source_into_scratch

MAX_POB_CODE_CHARS = 400_000
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Code = Annotated[Text, Field(max_length=MAX_POB_CODE_CHARS)]


class LoadRequest(BaseModel, extra="forbid"):
    pob_code: Code | None = None
    slot: Text | None = None


class PathRequest(BaseModel, extra="forbid"):
    pob_code: Code
    path_to: Text | int


class TogglePassive(BaseModel, extra="forbid"):
    op: Literal["toggle_passive"]
    path_to: Text | int


class EquipItem(BaseModel, extra="forbid"):
    op: Literal["equip"]
    equip_slot: Text
    item_text: Text


class GemChange(BaseModel, extra="forbid"):
    op: Literal["set", "replace_support"]
    gem: Text
    level: int | None = None
    quality: int | None = None
    support: Text | None = None


class EditRequest(BaseModel, extra="forbid"):
    pob_code: Code
    edit: TogglePassive | EquipItem | GemChange = Field(discriminator="op")


WORKBENCH_ROUTES = {
    "/api/workbench/load": LoadRequest,
    "/api/workbench/path": PathRequest,
    "/api/workbench/edit": EditRequest,
}


def _summary(build: dict[str, Any]) -> dict[str, float | None]:
    # Read the raw output so absent metrics stay null. FullDPS can include other groups.
    raw = build["raw_pob_stats"]
    actors = (raw.get("PlayerSkillDPS"), raw.get("MinionSkillDPS"))
    return {
        "main_skill_dps": max((v for v in actors if v is not None), default=None)
        if build["stats"].main_skill
        else None,
        "total_ehp": raw.get("TotalEHP"),
        "life": raw.get("Life"),
        "energy_shield": raw.get("EnergyShield"),
        "fire_resist": raw.get("FireResist"),
        "cold_resist": raw.get("ColdResist"),
        "lightning_resist": raw.get("LightningResist"),
        "chaos_resist": raw.get("ChaosResist"),
        "spirit_total": raw.get("Spirit") if raw.get("SpiritCalculated") else None,
        "spirit_unreserved": raw.get("SpiritUnreserved") if raw.get("SpiritCalculated") else None,
    }


def _passive_path(svc: BuildService, slot: str, target: str | int) -> dict[str, Any]:
    result = svc._search_tree_nodes(slot=slot, path_to=target)
    return {
        **result["matches"][0],
        "path_node_ids": result["path_node_ids"],
        "point_cost": result["point_cost"],
    }


def execute_workbench(
    svc: BuildService, req: LoadRequest | PathRequest | EditRequest
) -> dict[str, Any]:
    source = req.pob_code
    active = svc.list_slots()["activeSlot"]
    origin = active
    if isinstance(req, LoadRequest):
        if (source is None) == (req.slot is None):
            raise ValueError("Supply exactly one PoB code, URL or saved slot.")
        if req.slot:
            snapshot = get_pob_slot_snapshot_path(req.slot)
            if snapshot.is_file():
                source = snapshot.read_text(encoding="utf-8")
            else:
                origin = req.slot

    with svc._scratch_slot(origin, prefix="web", restore_slot=active) as slot:
        if source is not None:
            _load_source_into_scratch(
                svc,
                source,
                scratch_slot=slot,
                allow_file_paths=False,
                allow_remote_urls=isinstance(req, LoadRequest),
            )
        if isinstance(req, PathRequest):
            return {"path": _passive_path(svc, slot, req.path_to)}

        build = svc.inspect_build(slot)
        summary = _summary(build)
        result: dict[str, Any] = {}
        if isinstance(req, LoadRequest):
            result["import_warnings"] = build["stats"].import_warnings
        if isinstance(req, EditRequest):
            edit = req.edit
            if isinstance(edit, TogglePassive):
                route = _passive_path(svc, slot, edit.path_to)
                result["path"] = route
                nodes = route["path_node_ids"]
                if nodes is None:
                    raise ValueError("This passive is unreachable from the current tree.")
                report = svc.what_if(
                    slot=slot,
                    apply=True,
                    alloc_node_ids=nodes,
                    dealloc_node_ids=None if nodes else [route["node_id"]],
                )
            elif isinstance(edit, EquipItem):
                if edit.equip_slot not in EQUIPMENT_SLOTS:
                    raise ValueError("Unknown equipment slot.")
                report = svc.what_if(
                    slot=slot, apply=True, equip_items={edit.equip_slot: edit.item_text}
                )
            else:
                group = build["skills"]["mainSocketGroup"]
                change = edit.model_dump(exclude_none=True)
                report = svc.what_if(
                    slot=slot, apply=True, gem_edits=[{"skill_group": group, **change}]
                )
            if not report.applied:
                raise ValueError(" ".join(report.no_op_reasons))
            build = svc.inspect_build(slot)
            before = summary
            summary = _summary(build)
            result.update(
                before=before,
                delta={
                    k: value - before[k] if value is not None and before[k] is not None else None
                    for k, value in summary.items()
                },
            )
        skills = build["skills"]
        gems = [
            {k: gem[k] for k in ("name", "level", "quality", "isSupport")}
            for group in skills["socketGroups"]
            if group["isMainSkill"]
            for gem in group["gems"]
        ]
        return {
            **result,
            "pob_code": svc.export_build(slot, fmt="code"),
            "main_skill": build["stats"].main_skill,
            "skill_group": skills["mainSocketGroup"],
            "gems": gems,
            "items": {item["slot"]: item["name"] for item in build["items"]},
            "summary": summary,
        }
