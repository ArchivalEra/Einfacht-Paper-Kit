#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anti-drift architecture gate for multi-paper structured workspaces."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parent
sys.path.insert(0, str(REPO_ROOT / "zreflect"))

from gate import meta  # noqa: E402

_RULES_PATH = THIS_DIR / "paper_rules.json"
_RULES = json.loads(_RULES_PATH.read_text(encoding="utf-8")) if _RULES_PATH.is_file() else {}
FORBIDDEN_IN_TOOLS = tuple(str(x) for x in _RULES.get("tools_forbidden_terms", ()))
REQUIRED_PAPER_KEYS = ("slug", "dir", "title", "course", "study_root", "template", "status", "manifest")
REQUIRED_MANIFEST_KEYS = ("schema", "slug", "stem", "title", "course", "study_root", "template", "status")


def _check_papers_subdirs(root: Path) -> list[str]:
    issues: list[str] = []
    papers_dir = root / "papers"
    if not papers_dir.is_dir():
        return issues
    for p in sorted(papers_dir.iterdir()):
        if not p.is_dir():
            continue
        if (p / "zreflect").exists():
            issues.append(f"forbidden nested zreflect/ inside papers/{p.name}/")
        if (p / "openxml_tool").exists():
            issues.append(f"forbidden duplicated openxml_tool/ inside papers/{p.name}/")
    return issues


def _check_single_root(root: Path) -> list[str]:
    checks = (
        (not (root / "paper").exists(), "legacy root directory 'paper/' resurrected; papers must live under papers/<slug>/"),
        (not (root / "share_template").exists(), "legacy root directory 'share_template/' resurrected; templates live under tools/templates/"),
        ((root / "zreflect").is_dir(), "missing root zreflect/ directory"),
        ((root / "tools" / "openxml_tool").is_dir(), "missing shared tools/openxml_tool/"),
    )
    issues = [msg for ok, msg in checks if not ok]
    issues.extend(_check_papers_subdirs(root))
    return issues


def _check_registry_entry(root: Path, slug: str, entry: dict) -> list[str]:
    issues = [f"registry entry {slug!r} missing key {k!r}" for k in REQUIRED_PAPER_KEYS if k not in entry]
    pdir = root / str(entry.get("dir", ""))
    mpath = root / str(entry.get("manifest", ""))
    if not pdir.is_dir():
        issues.append(f"registry entry {slug!r} dir missing: {entry.get('dir')}")
    if not mpath.is_file():
        issues.append(f"registry entry {slug!r} manifest missing: {entry.get('manifest')}")
        return issues
    man = json.loads(mpath.read_text(encoding="utf-8"))
    issues.extend(f"{entry.get('manifest')} missing key {k!r}" for k in REQUIRED_MANIFEST_KEYS if k not in man)
    if man.get("slug") != slug:
        issues.append(f"{entry.get('manifest')} slug mismatch: {man.get('slug')!r} != {slug!r}")
    return issues


def _check_registry(root: Path) -> list[str]:
    reg_path = root / "papers" / "registry.json"
    if not reg_path.is_file():
        return ["missing papers/registry.json"]
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    papers = reg.get("papers")
    if not isinstance(papers, dict) or not papers:
        return ["papers/registry.json has empty or invalid 'papers' map"]
    issues: list[str] = []
    active = reg.get("active_default")
    if active not in papers:
        issues.append(f"active_default {active!r} missing from papers/registry.json")
    for slug, entry in sorted(papers.items()):
        issues.extend(_check_registry_entry(root, slug, entry))
    return issues


def _check_shared_raw(root: Path) -> list[str]:
    issues: list[str] = []
    sr = root / "shared_raw"
    mpath = sr / "manifest.json"
    if not mpath.is_file():
        return ["missing shared_raw/manifest.json"]
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    objs = manifest.get("objects")
    if not isinstance(objs, dict) or not objs:
        return ["shared_raw/manifest.json has empty 'objects' map"]
    for sha, obj_meta in sorted(objs.items()):
        rel = str(obj_meta.get("object_path", ""))
        expected_prefix = f"objects/{sha[:2]}/{sha}"
        if not rel.startswith(expected_prefix):
            issues.append(f"shared_raw object path does not match sha256 prefix: {sha[:12]} -> {rel}")
            continue
        fp = sr / rel
        if not fp.is_file():
            issues.append(f"shared_raw object missing on disk: {rel}")
            continue
        actual = hashlib.sha256(fp.read_bytes()).hexdigest()
        if actual != sha:
            issues.append(f"shared_raw sha256 mismatch: {rel} expected={sha[:12]} actual={actual[:12]}")
    return issues


def _check_tools_decoupled(root: Path) -> list[str]:
    issues: list[str] = []
    tools_dir = root / "tools"
    if not tools_dir.is_dir():
        return ["missing tools/ directory"]
    for py in sorted(tools_dir.rglob("*.py")):
        txt = py.read_text(encoding="utf-8", errors="ignore")
        rel = py.relative_to(root)
        for bad in FORBIDDEN_IN_TOOLS:
            if bad in txt:
                issues.append(f"paper-specific literal {bad!r} leaked into {rel}")
    return issues


def check_workspace(root: Path = REPO_ROOT) -> list[str]:
    issues: list[str] = []
    issues.extend(_check_single_root(root))
    issues.extend(_check_registry(root))
    issues.extend(_check_shared_raw(root))
    issues.extend(_check_tools_decoupled(root))
    return issues


def _make_clean_tmp_workspace(tmp: Path) -> None:
    (tmp / "zreflect").mkdir()
    (tmp / "tools" / "openxml_tool").mkdir(parents=True)
    (tmp / "tools" / "templates" / "default").mkdir(parents=True)
    (tmp / "tools" / "ok.py").write_text("X = 1\n", encoding="utf-8")
    pdir = tmp / "papers" / "2026-demo"
    pdir.mkdir(parents=True)
    man = {
        "schema": 1,
        "slug": "2026-demo",
        "stem": "Demo",
        "title": "Demo",
        "course": "DemoCourse",
        "study_root": "/tmp/demo",
        "template": "default",
        "status": "draft",
    }
    (pdir / "paper.json").write_text(json.dumps(man), encoding="utf-8")
    reg = {
        "schema": 1,
        "active_default": "2026-demo",
        "shared_raw_dir": "shared_raw",
        "shared_raw_manifest": "shared_raw/manifest.json",
        "tools_dir": "tools",
        "papers": {
            "2026-demo": {
                "slug": "2026-demo",
                "dir": "papers/2026-demo",
                "title": "Demo",
                "course": "DemoCourse",
                "study_root": "/tmp/demo",
                "template": "default",
                "status": "draft",
                "manifest": "papers/2026-demo/paper.json",
            }
        },
    }
    (tmp / "papers" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
    payload = b"demo-raw"
    sha = hashlib.sha256(payload).hexdigest()
    obj = tmp / "shared_raw" / "objects" / sha[:2] / f"{sha}.txt"
    obj.parent.mkdir(parents=True)
    obj.write_bytes(payload)
    srm = {"schema": 1, "objects": {sha: {"sha256": sha, "object_path": f"objects/{sha[:2]}/{sha}.txt"}}}
    (tmp / "shared_raw" / "manifest.json").write_text(json.dumps(srm), encoding="utf-8")


def run_selftest() -> int:
    cases = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _make_clean_tmp_workspace(tmp)
        cases.append(("clean.ok", check_workspace(tmp) == []))
        (tmp / "paper").mkdir()
        cases.append(("legacy_paper_caught", any("paper/" in x for x in check_workspace(tmp))))
        (tmp / "paper").rmdir()
        (tmp / "papers" / "2026-demo" / "zreflect").mkdir()
        cases.append(("nested_zreflect_caught", any("nested zreflect" in x for x in check_workspace(tmp))))
        (tmp / "papers" / "2026-demo" / "zreflect").rmdir()
        probe = FORBIDDEN_IN_TOOLS[0] if FORBIDDEN_IN_TOOLS else "example-private-slug"
        (tmp / "tools" / "leak.py").write_text(f"S = '{probe}'\n", encoding="utf-8")
        saved_forbidden = globals()["FORBIDDEN_IN_TOOLS"]
        globals()["FORBIDDEN_IN_TOOLS"] = (probe,)
        cases.append(("tools_leak_caught", any(probe in x for x in check_workspace(tmp))))
        globals()["FORBIDDEN_IN_TOOLS"] = saved_forbidden
        (tmp / "tools" / "leak.py").unlink()
        sr_file = next((tmp / "shared_raw" / "objects").rglob("*.txt"))
        sr_file.write_bytes(b"corrupted")
        cases.append(("shared_raw_corrupt_caught", any("sha256 mismatch" in x for x in check_workspace(tmp))))
    failed = [name for name, ok in cases if not ok]
    for name, ok in cases:
        print(f"{'PASS' if ok else 'FAIL'} | {name}")
    print(f"=== {len(cases) - len(failed)} PASS / {len(failed)} FAIL ===")
    return 1 if failed else 0


def main() -> int:
    if "--selftest" in sys.argv:
        return run_selftest()
    issues = check_workspace(REPO_ROOT)
    if issues:
        print(f"check_workspace_arch FAILED ({len(issues)} issues):")
        for msg in issues:
            print(f"  - {msg}")
        return 1
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "new_paper.py"), "--selftest"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(f"new_paper.py --selftest failed: {proc.stdout}{proc.stderr}")
        return 1
    print("workspace arch ok (single zreflect, registry valid, shared_raw verified, tools decoupled, scaffold ok)")
    return 0


GATE = meta(
    "Workspace architecture gate",
    "verify single root zreflect, valid papers/registry.json, SHA-256 shared_raw, decoupled tools/, and working new_paper.py scaffold",
    runs_at="commit",
)


if __name__ == "__main__":
    sys.exit(main())
