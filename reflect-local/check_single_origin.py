#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self-proving gate verifying sole build origin matches stamped mirror archive."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = Path(os.path.dirname(THIS_DIR))
sys.path.insert(0, str(REPO_ROOT / "zreflect"))
sys.path.insert(0, str(REPO_ROOT / "tools"))

import i18n  # noqa: E402
from gate import finish, main_selftest_or, meta, sha256_file  # noqa: E402
from workspace import paper_dir  # noqa: E402

PAPER_ROOT = paper_dir(REPO_ROOT)

RULES = json.loads((Path(THIS_DIR) / "paper_rules.json").read_text(encoding="utf-8"))
STEM = str(RULES["stem"])
TAR_NAME = "paper_repro_archive.tar.gz"
DELIVERABLES = (f"{STEM}.docx", f"{STEM}.pdf")
MANIFEST_LINE_RE = re.compile(r"^([0-9a-f]{64})\s+\*?(.+)$")


def _archive_root() -> Path:
    val = os.environ.get("PAPER_RELEASE_ROOT") or str(RULES.get("release_root", ""))
    return Path(val) if val else PAPER_ROOT / "release_mirror"


def _fact_str(facts: dict[str, object], key: str) -> str:
    entry = facts.get(key)
    val = entry.get("value") if isinstance(entry, dict) else entry
    return "" if val is None else str(val).strip()


def check_mirror_hashes(
    origin_hashes: dict[str, str],
    mirror_hashes: dict[str, str],
    label: str,
) -> list[str]:
    """Compare live origin SHA-256 map against mirror SHA-256 map."""
    issues: list[str] = []
    for key, want in origin_hashes.items():
        got = mirror_hashes.get(key, "")
        if not got:
            issues.append(f"{label}: missing mirrored file {key}")
        elif got != want:
            issues.append(f"{label}: hash drift for {key} (origin={want[:12]} mirror={got[:12]})")
    for extra in sorted(set(mirror_hashes) - set(origin_hashes)):
        issues.append(f"{label}: unexpected extra entry {extra}")
    return issues


def check_no_loose_proc_entries(
    entries: list[str],
    tar_name: str = TAR_NAME,
) -> list[str]:
    """Fail if `报告资料/制作过程归档/` lacks `tar_name` or contains any loose duplicate entry."""
    issues: list[str] = []
    if tar_name not in entries:
        issues.append(f"制作过程归档: missing required archive {tar_name}")
    for name in sorted(entries):
        if name != tar_name:
            issues.append(f"制作过程归档: forbidden loose duplicate entry {name!r}")
    return issues


def _parse_manifest_entries(manifest_text: str, label: str) -> tuple[dict[str, str], list[str]]:
    parsed: dict[str, str] = {}
    issues: list[str] = []
    for lineno, raw in enumerate(manifest_text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        match = MANIFEST_LINE_RE.fullmatch(line)
        if not match:
            issues.append(f"{label}: malformed line {lineno}: {raw!r}")
            continue
        digest, path = match.group(1), match.group(2)
        if path in parsed:
            issues.append(f"{label}: duplicate entry {path}")
        else:
            parsed[path] = digest
    return parsed, issues


def check_manifest_lines(
    manifest_text: str,
    expected: dict[str, str],
    label: str,
) -> list[str]:
    """Verify manifest entries match exact live SHA-256 values with no stale/extra paths."""
    parsed, issues = _parse_manifest_entries(manifest_text, label)
    for path, want in expected.items():
        got = parsed.get(path)
        if got is None:
            issues.append(f"{label}: missing entry {path}")
        elif got != want:
            issues.append(f"{label}: digest mismatch for {path} (want={want[:12]} got={got[:12]})")
    for extra in sorted(set(parsed) - set(expected)):
        issues.append(f"{label}: stale/extra entry {extra}")
    return issues


def check_facts_provenance(
    facts_hashes: dict[str, str],
    origin_hashes: dict[str, str],
) -> list[str]:
    """Verify `FACTS.json` provenance hashes match live origin artifacts."""
    issues: list[str] = []
    for key, live in origin_hashes.items():
        recorded = facts_hashes.get(key, "").strip()
        if not recorded:
            issues.append(f"FACTS.json: missing provenance key {key}")
        elif recorded != live:
            issues.append(
                f"FACTS.json: stale {key} (recorded={recorded[:12]} live={live[:12]})"
            )
    return issues


def _collect_facts_issues() -> tuple[list[str], dict[str, str]]:
    origin_deliv: dict[str, str] = {}
    issues: list[str] = []
    for name in DELIVERABLES:
        path = PAPER_ROOT / name
        if path.is_file():
            origin_deliv[name] = sha256_file(path)
        else:
            issues.append(f"missing origin deliverable: {name}")
    facts_path = REPO_ROOT / "FACTS.json"
    if not facts_path.is_file():
        issues.append("missing FACTS.json")
        return issues, origin_deliv
    raw = json.loads(facts_path.read_text(encoding="utf-8"))
    facts = raw.get("facts", raw) if isinstance(raw, dict) else {}
    facts_hashes = {
        "docx_sha256": _fact_str(facts, "docx_sha256"),
        "pdf_sha256": _fact_str(facts, "pdf_sha256"),
    }
    prov_origin = {
        k: origin_deliv[name]
        for k, name in (("docx_sha256", f"{STEM}.docx"), ("pdf_sha256", f"{STEM}.pdf"))
        if name in origin_deliv
    }
    issues.extend(check_facts_provenance(facts_hashes, prov_origin))
    return issues, origin_deliv


def _safe_sha(path: Path) -> str:
    return sha256_file(path) if path.is_file() else ""


def _collect_mirror_manifest_issues(root: Path) -> list[str]:
    course_dir = root / "课程报告"
    proc_dir = root / "报告资料" / "制作过程归档"
    ts_dir = root / "报告资料" / "时间戳凭据"
    total_dir = ts_dir / "总清单"
    proj_ts_dir = ts_dir / f"01_{STEM}"
    issues: list[str] = []

    sums_path = total_dir / "SHA256SUMS.txt"
    expected_sums = {
        str(course_dir / name): _safe_sha(course_dir / name) for name in DELIVERABLES
    }
    if not sums_path.is_file():
        issues.append("总清单/SHA256SUMS.txt: missing manifest")
    else:
        issues.extend(
            check_manifest_lines(
                sums_path.read_text(encoding="utf-8"), expected_sums, "SHA256SUMS.txt"
            )
        )

    proc_sums_path = total_dir / "PROCESS_SHA256SUMS.txt"
    expected_proc = {
        str(course_dir / TAR_NAME): _safe_sha(course_dir / TAR_NAME),
        str(proc_dir / TAR_NAME): _safe_sha(proc_dir / TAR_NAME),
        str(proj_ts_dir / "process.sha256"): _safe_sha(proj_ts_dir / "process.sha256"),
    }
    if not proc_sums_path.is_file():
        issues.append("总清单/PROCESS_SHA256SUMS.txt: missing manifest")
    else:
        issues.extend(
            check_manifest_lines(
                proc_sums_path.read_text(encoding="utf-8"),
                expected_proc,
                "PROCESS_SHA256SUMS.txt",
            )
        )
    return issues


def _collect_tsa_issues(ts_dir: Path) -> list[str]:
    if os.environ.get("VERIFY_TSA") == "0":
        return []
    verify_sh = ts_dir / "verify.sh"
    if not verify_sh.is_file():
        return ["时间戳凭据/verify.sh: missing verification script"]
    proc = subprocess.run(
        ["bash", str(verify_sh)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        hint = detail[-1] if detail else f"rc={proc.returncode}"
        return [f"时间戳凭据/verify.sh failed (rc={proc.returncode}): {hint}"]
    return []


def collect_issues(archive_root: Path | None = None) -> list[str]:
    """Collect single-origin issues across `paper/` and the external archive mirror."""
    issues, origin_deliv = _collect_facts_issues()
    root = _archive_root() if archive_root is None else archive_root
    if not root.exists():
        return issues

    course_dir = root / "课程报告"
    proc_dir = root / "报告资料" / "制作过程归档"
    mirror_deliv = {name: _safe_sha(course_dir / name) for name in DELIVERABLES}
    issues.extend(check_mirror_hashes(origin_deliv, mirror_deliv, "课程报告"))

    origin_tar = PAPER_ROOT / "dist" / TAR_NAME
    if not origin_tar.is_file():
        issues.append(f"missing origin tarball: dist/{TAR_NAME}")
    else:
        want_tar = {TAR_NAME: sha256_file(origin_tar)}
        issues.extend(
            check_mirror_hashes(want_tar, {TAR_NAME: _safe_sha(course_dir / TAR_NAME)}, "课程报告/tar")
        )
        issues.extend(
            check_mirror_hashes(
                want_tar, {TAR_NAME: _safe_sha(proc_dir / TAR_NAME)}, "制作过程归档/tar"
            )
        )

    proc_entries = [p.name for p in proc_dir.iterdir()] if proc_dir.is_dir() else []
    issues.extend(check_no_loose_proc_entries(proc_entries, TAR_NAME))

    if not (course_dir / "xxx.pdf").is_file():
        issues.append("课程报告/xxx.pdf: reference file missing (must never be deleted)")

    issues.extend(_collect_mirror_manifest_issues(root))
    issues.extend(_collect_tsa_issues(root / "报告资料" / "时间戳凭据"))
    return issues


def run(_argv: list[str]) -> int:
    root = _archive_root()
    issues = collect_issues(root)
    if not issues and not root.exists():
        print(i18n.emit("skip", "mirror root absent"))
        return 0
    return finish(
        "check_single_origin",
        issues,
        "single-origin ok (sole build origin matches stamped mirror with zero duplicate trees)",
    )


def _cases() -> list[tuple[str, object]]:
    h1 = "a" * 64
    h2 = "b" * 64
    h3 = "c" * 64
    good_manifest = f"{h1}  /m/a.docx\n{h2}  /m/a.pdf\n"
    expected_manifest = {"/m/a.docx": h1, "/m/a.pdf": h2}
    return [
        ("mirror.ok", lambda: check_mirror_hashes({"a": h1}, {"a": h1}, "m") == []),
        ("★ mirror.drift", lambda: len(check_mirror_hashes({"a": h1}, {"a": h2}, "m")) == 1),
        ("★ mirror.missing", lambda: len(check_mirror_hashes({"a": h1}, {}, "m")) == 1),
        ("★ mirror.extra", lambda: len(check_mirror_hashes({"a": h1}, {"a": h1, "b": h2}, "m")) == 1),
        ("proc.clean", lambda: check_no_loose_proc_entries([TAR_NAME]) == []),
        ("★ proc.missing_tar", lambda: len(check_no_loose_proc_entries([])) == 1),
        ("★ proc.loose_dir", lambda: len(check_no_loose_proc_entries([TAR_NAME, "scripts"])) == 1),
        (
            "★ proc.loose_files",
            lambda: len(check_no_loose_proc_entries([TAR_NAME, "README_PROCESS.md", "data"])) == 2,
        ),
        ("manifest.ok", lambda: check_manifest_lines(good_manifest, expected_manifest, "M") == []),
        (
            "★ manifest.mismatch",
            lambda: len(check_manifest_lines(f"{h3}  /m/a.docx\n{h2}  /m/a.pdf\n", expected_manifest, "M")) == 1,
        ),
        (
            "★ manifest.missing",
            lambda: len(check_manifest_lines(f"{h1}  /m/a.docx\n", expected_manifest, "M")) == 1,
        ),
        (
            "★ manifest.stale_extra",
            lambda: len(check_manifest_lines(f"{good_manifest}{h3}  /m/old.pdf\n", expected_manifest, "M")) == 1,
        ),
        (
            "★ manifest.duplicate",
            lambda: len(check_manifest_lines(f"{good_manifest}{h1}  /m/a.docx\n", expected_manifest, "M")) == 1,
        ),
        (
            "★ manifest.malformed",
            lambda: len(check_manifest_lines("not-a-sha  /m/a.docx\n", {"/m/a.docx": h1}, "M")) == 2,
        ),
        (
            "facts.ok",
            lambda: check_facts_provenance({"docx_sha256": h1}, {"docx_sha256": h1}) == [],
        ),
        (
            "★ facts.stale",
            lambda: len(check_facts_provenance({"docx_sha256": h2}, {"docx_sha256": h1})) == 1,
        ),
        (
            "★ facts.missing",
            lambda: len(check_facts_provenance({}, {"docx_sha256": h1})) == 1,
        ),
    ]


GATE = meta(
    "Single-origin release gate",
    "verify sole build origin matches stamped mirror archive with zero duplicate source trees",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_single_origin", _cases, run))
