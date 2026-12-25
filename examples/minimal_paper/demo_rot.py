#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blast-test demonstrating 3 conclusion-rot scenarios caught by Einfacht-Paper-Kit."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
KIT_ROOT = SCRIPT_DIR.parents[1]
sys.path.insert(0, str(KIT_ROOT / "tools"))
sys.path.insert(0, str(SCRIPT_DIR / "scripts"))

from assembly import render_fact_template  # noqa: E402
from run_pipeline import run_pipeline  # noqa: E402


def _run_gate(ws: Path, gate_name: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, str(ws / "reflect-local" / gate_name)],
        cwd=ws,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _rewrite_docx_text(docx_path: Path, old: str, new: str) -> None:
    tmp_path = docx_path.with_suffix(".mut.docx")
    with zipfile.ZipFile(docx_path, "r") as zin, zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                data = data.decode("utf-8").replace(old, new).encode("utf-8")
            zout.writestr(item, data)
    tmp_path.replace(docx_path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Demonstrate 3 conclusion-rot failure modes caught red-handed")
    ap.add_argument("--zreflect", default="", help="Path to upstream Einfacht zreflect/ directory")
    args = ap.parse_args()
    zsrc = Path(args.zreflect).resolve() if args.zreflect else None

    results: list[tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        # Skip LibreOffice here to keep rot blast-test fast; run_pipeline covers PDF in CI.
        pdir = run_pipeline(ws, zsrc, skip_pdf=True)

        # Rot #1: Tamper primary source HTML digit without re-verifying manifest
        src_html = pdir / "raw" / "source_notice.html"
        orig_html = src_html.read_text(encoding="utf-8")
        src_html.write_text(orig_html.replace("98.5%", "91.2%"), encoding="utf-8")
        r1 = _run_gate(ws, "check_raw_sources.py")
        src_html.write_text(orig_html, encoding="utf-8")
        caught1 = r1.returncode != 0 and ("sha-256" in (r1.stdout + r1.stderr).lower() or "quote" in (r1.stdout + r1.stderr).lower())
        results.append(("rot.tampered_raw_source_caught", caught1, (r1.stdout + r1.stderr).strip().replace("\n", " | ")))

        # Rot #2: Bypass template engine and silently hardcode a stale metric in DOCX XML
        docx_path = pdir / "minimal_demo_paper.docx"
        orig_docx = docx_path.read_bytes()
        _rewrite_docx_text(docx_path, "42.50", "99.99")
        r2 = _run_gate(ws, "check_provenance_fixture.py")
        docx_path.write_bytes(orig_docx)
        caught2 = r2.returncode != 0 and "42.50" in (r2.stdout + r2.stderr)
        results.append(("rot.hardcoded_stale_docx_caught", caught2, (r2.stdout + r2.stderr).strip().replace("\n", " | ")))

        # Rot #3: Drop a required key from metrics.json (must raise KeyError, never emit 0/blank)
        metrics = json.loads((pdir / "data" / "metrics.json").read_text(encoding="utf-8"))
        metrics["scalars"].pop("mean_reading")
        try:
            render_fact_template("Mean=[[mean_reading]]", metrics["scalars"], "demo_rot")
            caught3, detail3 = False, "unexpectedly succeeded"
        except KeyError as exc:
            caught3, detail3 = True, str(exc)
        results.append(("rot.missing_metric_key_raises", caught3, detail3))

    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'} | {name} -> {detail[:140]}")
        if not ok:
            failed += 1
    print(f"=== ROT BLAST TEST: {len(results) - failed} PASS / {failed} FAIL ===")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
