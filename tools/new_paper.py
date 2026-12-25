#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scaffold a new isolated paper directory under papers/<slug>/ and register it."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

SLUG_RE = re.compile(r"^[0-9]{4}-[a-z0-9][a-z0-9-]*$")
REQUIRED_DIRS = ("raw", "data", "figures", "scripts", "dist")


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def scaffold_paper(
    root: Path,
    slug: str,
    title: str,
    course: str,
    template: str = "default",
    study_root: str = "",
    activate: bool = False,
) -> Path:
    if not SLUG_RE.match(slug):
        raise ValueError(f"Invalid slug {slug!r}; expected YYYY-lowercase-slug")
    reg_path = root / "papers" / "registry.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    if slug in reg["papers"]:
        raise FileExistsError(f"Paper slug already registered: {slug}")
    tpl_dir = root / "tools" / "templates" / template
    if not tpl_dir.is_dir():
        raise FileNotFoundError(f"Unknown template: {template}")

    pdir = root / "papers" / slug
    for sub in REQUIRED_DIRS:
        (pdir / sub).mkdir(parents=True, exist_ok=True)

    resolved_study = study_root or f"release_mirror/{course}"
    manifest = {
        "schema": 1,
        "slug": slug,
        "stem": title,
        "title": title,
        "course": course,
        "study_root": resolved_study,
        "template": template,
        "status": "draft",
        "archive_path": "dist/paper_repro_archive.tar.gz",
        "archive_excludes": ["README_REPRO.md", "raw", "dist", "audit_renders"],
        "octave_scripts": [],
        "deliverables": [f"{title}.docx", f"{title}.pdf"],
        "raw_dir": "raw",
        "data_dir": "data",
        "figures_dir": "figures",
        "scripts_dir": "scripts",
    }
    _write_json(pdir / "paper.json", manifest)
    (pdir / "scripts" / "README.md").write_text(
        f"# {slug}\n\n- Title: {title}\n- Course: {course}\n- Template: {template}\n",
        encoding="utf-8",
    )

    reg["papers"][slug] = {
        "slug": slug,
        "dir": f"papers/{slug}",
        "title": title,
        "course": course,
        "study_root": resolved_study,
        "template": template,
        "status": "draft",
        "manifest": f"papers/{slug}/paper.json",
    }
    if activate:
        reg["active_default"] = slug
    _write_json(reg_path, reg)
    return pdir


def run_selftest() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        (tmp / "tools" / "templates" / "default").mkdir(parents=True)
        _write_json(
            tmp / "papers" / "registry.json",
            {
                "schema": 1,
                "active_default": "2026-base",
                "shared_raw_dir": "shared_raw",
                "shared_raw_manifest": "shared_raw/manifest.json",
                "tools_dir": "tools",
                "papers": {},
            },
        )
        pdir = scaffold_paper(tmp, "2027-smoke-demo", "Smoke Demo Paper", "DemoCourse")
        assert (pdir / "paper.json").is_file()
        for sub in REQUIRED_DIRS:
            assert (pdir / sub).is_dir()
        reg = json.loads((tmp / "papers" / "registry.json").read_text(encoding="utf-8"))
        assert "2027-smoke-demo" in reg["papers"]
        assert reg["active_default"] == "2026-base"
        try:
            scaffold_paper(tmp, "bad_slug", "X", "C")
        except ValueError:
            pass
        else:
            raise AssertionError("bad slug should fail")
        try:
            scaffold_paper(tmp, "2027-smoke-demo", "Dup", "C")
        except FileExistsError:
            pass
        else:
            raise AssertionError("duplicate slug should fail")
    print("SELFTEST OK: new_paper.py 4/4 PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Create a new isolated paper under papers/<slug>/")
    ap.add_argument("slug", nargs="?", help="Paper slug in YYYY-lowercase-slug format")
    ap.add_argument("--title", default="", help="Paper title / output stem")
    ap.add_argument("--course", default="", help="Project or course folder name")
    ap.add_argument("--template", default="default", help="Template under tools/templates/")
    ap.add_argument("--study-root", default="", help="Explicit mirror directory")
    ap.add_argument("--activate", action="store_true", help="Set as registry active_default")
    ap.add_argument("--selftest", action="store_true", help="Run isolated scaffold selftest")
    args = ap.parse_args()
    if args.selftest:
        return run_selftest()
    if not args.slug or not args.title or not args.course:
        ap.error("slug, --title, and --course are required unless --selftest is given")
    root = Path(__file__).resolve().parent.parent
    pdir = scaffold_paper(
        root,
        args.slug,
        args.title,
        args.course,
        template=args.template,
        study_root=args.study_root,
        activate=args.activate,
    )
    print(f"SCAFFOLDED: {pdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
