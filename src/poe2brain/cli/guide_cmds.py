# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from poe2brain.cli.common import JsonOpt, _run_cli, console
from poe2brain.mcp.pob_tools import execute_guide

guide_app = typer.Typer(no_args_is_help=True)
Revision = Annotated[int | None, typer.Option("--rev", help="Revision number (default latest).")]


@guide_app.command("save")
def save(
    name: str,
    slot: str = "main",
    notes: str | None = None,
    craft: Annotated[Path | None, typer.Option(help="Craft plan or practice session JSON.")] = None,
    json_output: JsonOpt = False,
) -> None:
    """Save a new revision as JSON and a standalone HTML guide."""
    _run_cli(
        json_output,
        lambda: execute_guide(
            "save",
            name,
            slot=slot,
            notes=notes,
            craft=json.loads(craft.read_bytes()) if craft else None,
        ),
        lambda r: typer.echo(f"Saved {name} r{r['revision']}\n{r['html_path']}\n{r['json_path']}"),
    )


@guide_app.command("list")
def list_guides(
    name: Annotated[str | None, typer.Argument()] = None, json_output: JsonOpt = False
) -> None:
    """List saved guides and their revisions."""

    def render(data: dict[str, Any]) -> None:
        rows = data["guides"] if name is None else [data]
        if not rows:
            typer.echo("No guides saved.")
        for row in rows:
            revisions = ", ".join(str(n) for n in row["revisions"]) or "none"
            typer.echo(f"{row['name']} · revisions {revisions}")

    _run_cli(json_output, lambda: execute_guide("list", name), render)


@guide_app.command("show")
def show(name: str, rev: Revision = None, json_output: JsonOpt = False) -> None:
    """Read a saved revision without loading PoB2."""

    def render(guide: dict[str, Any]) -> None:
        typer.echo(f"{name} r{guide['revision']} · {guide['slot']} · {guide['saved_at']}")
        if guide["notes"]:
            typer.echo(guide["notes"])
        for group in guide["skills"]:
            typer.echo(" → ".join(g["name"] for g in group["gems"]))
        for item in guide["gear"]:
            typer.echo(f"{item['slot']} · {item['name']}")
        typer.echo(guide["tree_url"] or "Tree URL unavailable")
        typer.echo(" → ".join(m["label"] for m in guide["milestones"]))
        if guide["craft_steps"]:
            console.print(guide["craft_steps"])
        console.print(guide["stats"])

    _run_cli(json_output, lambda: execute_guide("show", name, revision=rev), render)


@guide_app.command("diff")
def compare(
    name: str,
    rev: Annotated[
        list[int] | None, typer.Option("--rev", help="Repeat for both revisions.")
    ] = None,
    json_output: JsonOpt = False,
) -> None:
    """Compare skills, gear, passives and stats. Defaults to the latest two revisions."""
    if rev and len(rev) > 2:
        raise typer.BadParameter("Supply at most two --rev values.")
    _run_cli(
        json_output,
        lambda: execute_guide(
            "diff",
            name,
            revision=rev[0] if rev else None,
            diff=rev[1] if rev and len(rev) == 2 else None,
        ),
        console.print,
    )


@guide_app.command("export")
def export(
    name: str,
    out: Annotated[Path, typer.Option("--out", help="New .html or .json file.")],
    rev: Revision = None,
    json_output: JsonOpt = False,
) -> None:
    """Copy a saved revision for sharing."""
    _run_cli(
        json_output,
        lambda: execute_guide("export", name, revision=rev, out=out),
        lambda r: typer.echo(r["out"]),
    )
