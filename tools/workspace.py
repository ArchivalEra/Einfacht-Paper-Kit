# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared workspace resolver (single source of truth: papers/registry.json)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

REGISTRY_REL = Path("papers/registry.json")


def repo_root(start: Path | None = None) -> Path:
    """Locate the workspace root containing papers/registry.json."""
    cur = (start or Path(__file__)).resolve()
    if cur.is_file():
        cur = cur.parent
    for cand in (cur, *cur.parents):
        if (cand / REGISTRY_REL).is_file():
            return cand
    raise FileNotFoundError(f"Could not locate {REGISTRY_REL} above {cur}")


def load_registry(root: Path | None = None) -> dict[str, Any]:
    r = root or repo_root()
    return json.loads((r / REGISTRY_REL).read_text(encoding="utf-8"))


def active_paper_slug(root: Path | None = None, slug: str | None = None) -> str:
    env_slug = os.environ.get("SCI_PAPER", "").strip()
    if slug:
        return slug
    if env_slug:
        return env_slug
    reg = load_registry(root)
    return str(reg["active_default"])


def paper_dir(root: Path | None = None, slug: str | None = None) -> Path:
    r = root or repo_root()
    reg = load_registry(r)
    s = active_paper_slug(r, slug)
    if s not in reg["papers"]:
        raise KeyError(f"Unknown paper slug {s!r}; registered: {sorted(reg['papers'])}")
    return r / reg["papers"][s]["dir"]


def load_paper_manifest(root: Path | None = None, slug: str | None = None) -> dict[str, Any]:
    pdir = paper_dir(root, slug)
    return json.loads((pdir / "paper.json").read_text(encoding="utf-8"))


def shared_raw_dir(root: Path | None = None) -> Path:
    r = root or repo_root()
    reg = load_registry(r)
    return r / reg.get("shared_raw_dir", "shared_raw")


def openxml_tool_dir(root: Path | None = None) -> Path:
    r = root or repo_root()
    return r / "tools" / "openxml_tool"


def link_shared_raw(sha256: str, dest: Path, root: Path | None = None) -> Path:
    """Hardlink a SHA-256 verified object from shared_raw/ into a paper's raw/ directory."""
    r = root or repo_root()
    sr = shared_raw_dir(r)
    manifest = json.loads((sr / "manifest.json").read_text(encoding="utf-8"))
    objs = manifest.get("objects", {})
    if sha256 not in objs:
        raise KeyError(f"SHA-256 {sha256} not found in shared_raw/manifest.json")
    src = sr / objs[sha256]["object_path"]
    actual = hashlib.sha256(src.read_bytes()).hexdigest()
    if actual != sha256:
        raise ValueError(f"shared_raw integrity mismatch for {sha256}: got {actual}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    os.link(src, dest)
    return dest
