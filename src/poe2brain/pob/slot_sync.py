# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
"""One-way folder transfers using the last common SHA-256 for each peer and file."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from poe2brain.config import get_cache_dir


def _files(root: Path) -> set[Path]:
    files = set()
    for pattern in (
        "pob_slots/*.xml",
        "pob_slots/cn/*.xml",
        "pob_slots/*.checkpoints.json",
        "pob_slots/cn/*.checkpoints.json",
        "checkpoints/**/*.xml",
        "checkpoints/**/*.json",
        "guides/*/*/guide.json",
        "guides/*/*/guide.html",
    ):
        for path in root.glob(pattern):
            relative = path.relative_to(root)
            if any(part.startswith(".") for part in relative.parts):
                continue
            if relative.parts[0] == "guides" and not path.parent.name.isdecimal():
                continue
            if path.is_file():
                files.add(relative)
    return files


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)


def _version(root: Path, relative: Path, digest: str, data: bytes) -> Path:
    if relative.parts[0] == "pob_slots":
        directory = root / "checkpoints" / relative.relative_to("pob_slots").with_suffix("")
    else:
        directory = root / "sync_versions" / relative
    version = directory / (digest + relative.suffix)
    if version.resolve() != version:
        raise ValueError(f"Refusing to sync through a symlink at {version}")
    if version.exists():
        if version.read_bytes() != data:
            raise ValueError(f"Content hash mismatch at {version}")
    else:
        _write(version, data)
    return version


def execute_slots_sync(*, to: Path | None = None, source: Path | None = None) -> dict[str, Any]:
    if (to is None) == (source is None):
        raise ValueError("Choose exactly one of --to PATH and --from PATH.")
    cache = get_cache_dir()
    folder = (to if to is not None else source).expanduser().resolve()
    peer = folder / "poe2brain"
    if peer.is_symlink() or peer.is_relative_to(cache) or cache.is_relative_to(peer):
        raise ValueError("Choose a separate sync directory outside the local cache.")
    if source is not None and not peer.is_dir():
        raise ValueError(f"No poe2brain sync directory at {folder}")
    peer.mkdir(parents=True, exist_ok=True)
    src, dest = (cache, peer) if to is not None else (peer, cache)
    config_root = os.environ.get("XDG_CONFIG_HOME") or os.environ.get("APPDATA")
    config = (Path(config_root) if config_root else Path.home() / ".config") / "poe2brain"
    state = config / "slots_sync.json"
    settings = json.loads(state.read_bytes()) if state.exists() else {}
    base = settings.setdefault(str(cache), {}).setdefault(str(folder), {})
    copied, conflicts, skipped = [], [], []
    tracked = {p for p in _files(dest) if p.as_posix() in base}
    for relative in sorted(_files(src) | tracked):
        key = relative.as_posix()
        incoming, target = src / relative, dest / relative
        if incoming.resolve() != incoming or target.resolve() != target:
            raise ValueError(f"Refusing to sync through a symlink at {key}")
        previous = base.get(key)
        data = incoming.read_bytes() if incoming.is_file() else None
        current = target.read_bytes() if target.is_file() else None
        new = hashlib.sha256(data).hexdigest() if data is not None else None
        old = hashlib.sha256(current).hexdigest() if current is not None else None
        if new == old:
            base[key] = new
            continue
        if new != previous and old != previous:
            conflict = {"path": key, "base": previous, "source": new, "destination": old}
            if data is not None:
                conflict["incoming_copy"] = str(_version(dest, relative, new, data))
            if current is not None:
                conflict["existing_copy"] = str(_version(dest, relative, old, current))
            conflicts.append(conflict)
            continue
        # Never propagate deletion. An explicit reverse transfer can restore the file.
        if data is None:
            continue
        if new == previous and current is not None:
            skipped.append(key)
            continue
        if current is not None:
            _version(dest, relative, old, current)
        if relative.parts[0] == "pob_slots":
            _version(dest, relative, new, data)
        _write(target, data)
        copied.append({"path": key, "sha256": new, "previous": old})
        base[key] = new

    _write(state, json.dumps(settings, indent=2, sort_keys=True).encode())
    return {
        "direction": "to" if to is not None else "from",
        "folder": str(folder),
        "copied": copied,
        "conflicts": conflicts,
        "skipped": skipped,
    }
