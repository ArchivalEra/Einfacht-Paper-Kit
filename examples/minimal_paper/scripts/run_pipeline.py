#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cross-platform end-to-end pipeline runner for examples/minimal_paper.

Runs the full anti-rot chain:
  raw/source_notice.html + data/samples.csv
    -> compute.py -> data/demo_metrics.txt
    -> export_metrics.py (require_match) -> data/metrics.json
    -> build_demo_docx.py (render_fact_template + assemble_table -> tables_assembled.json)
    -> LibreOffice PDF conversion
    -> FACTS.json + raw_sources.json + provenance_fixture.json
    -> live gates (raw_sources, provenance, caption_sequence, body_typography, taklamakan, layout_pdf)
    -> SHA256SUMS + dist/paper_repro_archive.tar.gz + clean unpack checksum check
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[3]
DEMO_SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT / "tools"))

from assembly import (  # noqa: E402
    sha256_file,
    verify_sha256sums,
    write_json_deterministic,
    write_sha256sums,
)


def find_soffice() -> str:
    """Locate LibreOffice/soffice cross-platform (Linux, Windows, macOS)."""
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for cand in (
        Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
    ):
        if cand.is_file():
            return str(cand)
    raise FileNotFoundError("LibreOffice (soffice) not found in PATH or standard install locations")


def _convert_docx_to_pdf(docx_path: Path, out_dir: Path) -> Path:
    soffice = find_soffice()
    with tempfile.TemporaryDirectory() as profile_dir:
        profile_uri = Path(profile_dir).resolve().as_uri()
        cmd = [
            soffice,
            f"-env:UserInstallation={profile_uri}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(docx_path),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    pdf_path = out_dir / f"{docx_path.stem}.pdf"
    if not pdf_path.is_file():
        raise RuntimeError(f"Expected PDF not produced: {pdf_path}")
    return pdf_path


def _ensure_zreflect(ws: Path, zreflect_src: Path | None) -> None:
    dst = ws / "zreflect"
    if dst.exists():
        return
    if zreflect_src and zreflect_src.is_dir():
        shutil.copytree(zreflect_src, dst)
        return
    if (KIT_ROOT / "zreflect").is_dir():
        shutil.copytree(KIT_ROOT / "zreflect", dst)
        return
    raise FileNotFoundError("Upstream Einfacht zreflect/ not found; pass --zreflect PATH")


def _prepare_workspace(ws: Path, zreflect_src: Path | None) -> Path:
    ws.mkdir(parents=True, exist_ok=True)
    _ensure_zreflect(ws, zreflect_src)
    shutil.copytree(KIT_ROOT / "reflect-local", ws / "reflect-local", dirs_exist_ok=True)
    shutil.copytree(KIT_ROOT / "tools", ws / "tools", dirs_exist_ok=True)
    shutil.copy2(KIT_ROOT / "knobs.example.json", ws / "knobs.json")

    pdir = ws / "papers" / "2027-minimal-demo"
    for sub in ("raw", "data", "figures", "scripts", "dist"):
        (pdir / sub).mkdir(parents=True, exist_ok=True)
    shutil.copy2(DEMO_SRC / "registry.json", ws / "papers" / "registry.json")
    shutil.copy2(DEMO_SRC / "paper.json", pdir / "paper.json")
    shutil.copy2(DEMO_SRC / "raw" / "source_notice.html", pdir / "raw" / "source_notice.html")
    shutil.copy2(DEMO_SRC / "data" / "samples.csv", pdir / "data" / "samples.csv")
    for fn in ("compute.py", "export_metrics.py", "build_demo_docx.py"):
        shutil.copy2(DEMO_SRC / "scripts" / fn, pdir / "scripts" / fn)

    rules = json.loads((KIT_ROOT / "reflect-local" / "paper_rules.example.json").read_text(encoding="utf-8"))
    rules["stem"] = "minimal_demo_paper"
    rules["ref_heading"] = "\u53c2\u8003\u6587\u732e"
    rules["appendix_prefix"] = "\u9644\u5f55A"
    rules["zh_abs_prefix"] = "\u672c\u6587\u7814\u7a76"
    rules["en_abs_prefix"] = "This report"
    write_json_deterministic(ws / "reflect-local" / "paper_rules.json", rules)
    return pdir


def _write_manifests(ws: Path, pdir: Path, docx_path: Path, pdf_path: Path) -> None:
    import pymupdf

    metrics = json.loads((pdir / "data" / "metrics.json").read_text(encoding="utf-8"))
    scalars = metrics["scalars"]
    with pymupdf.open(str(pdf_path)) as pdf_doc:
        page_count = pdf_doc.page_count
    facts = {
        "schema": 2,
        "facts": {
            "n_samples": {"value": scalars["n_samples"]},
            "mean_reading": {"value": scalars["mean_reading"]},
            "min_reading": {"value": scalars["min_reading"]},
            "max_reading": {"value": scalars["max_reading"]},
            "span_reading": {"value": scalars["span_reading"]},
            "docx_pages": {"value": page_count},
            "docx_sha256": {"value": sha256_file(docx_path)},
            "pdf_sha256": {"value": sha256_file(pdf_path)},
        },
    }
    write_json_deterministic(ws / "FACTS.json", facts)

    raw_src = pdir / "raw" / "source_notice.html"
    raw_manifest = {
        "schema": 1,
        "entries": [
            {
                "id": "demo_html_ref",
                "ref_id": "[1]",
                "title": "Synthetic Sensor Reference Note",
                "url": "https://example.org/synthetic-calibration-spec",
                "media_type": "html",
                "status": "text_verified",
                "source_file": "raw/source_notice.html",
                "source_sha256": sha256_file(raw_src),
                "locator": "para 1",
                "extract_mode": "html_strip",
                "verbatim_quote": "Reference acceptance rate equals 98.5%",
                "manual_quote": None,
            }
        ],
    }
    write_json_deterministic(ws / "reflect-local" / "raw_sources.json", raw_manifest)

    prov = {
        "schema": 1,
        "claims": [
            {
                "id": "demo_mean_reading",
                "section": "Ch1",
                "source_script": "scripts/compute.py",
                "source_log": "data/demo_metrics.txt",
                "log_regex": r"^mean_reading=([0-9.]+)$",
                "facts_key": "mean_reading",
                "doc_substrs": [scalars["mean_reading"]],
            },
            {
                "id": "demo_span_reading",
                "section": "Ch1",
                "source_script": "scripts/compute.py",
                "source_log": "data/demo_metrics.txt",
                "log_regex": r"^span_reading=([0-9.]+)$",
                "facts_key": "span_reading",
                "doc_substrs": [scalars["span_reading"]],
            },
        ],
    }
    write_json_deterministic(ws / "reflect-local" / "provenance_fixture.json", prov)


def _run_gates(ws: Path, *, skip_pdf: bool = False) -> None:
    gates = [
        "check_raw_sources.py",
        "check_provenance_fixture.py",
        "check_caption_sequence.py",
        "check_body_typography.py",
        "check_taklamakan.py",
    ]
    if not skip_pdf:
        gates.append("check_layout_pdf.py")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    for g in gates:
        proc = subprocess.run(
            [sys.executable, str(ws / "reflect-local" / g)],
            cwd=ws,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        print(f"GATE {g}: rc={proc.returncode} {proc.stdout.strip()}{proc.stderr.strip()}")
        if proc.returncode != 0:
            if g == "check_layout_pdf.py":
                import pymupdf

                pdf_path = ws / "papers" / "2027-minimal-demo" / "minimal_demo_paper.pdf"
                if pdf_path.is_file():
                    with pymupdf.open(str(pdf_path)) as doc:
                        if len(doc) >= 4:
                            print(f"DEBUG p4 text: {doc[3].get_text('text')!r}")
            raise RuntimeError(f"Gate failed: {g}\n{proc.stdout}\n{proc.stderr}")


def _pack_and_verify(pdir: Path) -> Path:
    rels = [
        "data/samples.csv",
        "data/demo_metrics.txt",
        "data/metrics.json",
        "data/tables_assembled.json",
        "figures/fig1_samples.png",
        "scripts/compute.py",
        "scripts/export_metrics.py",
        "scripts/build_demo_docx.py",
    ]
    write_sha256sums(pdir, rels)
    tar_path = pdir / "dist" / "paper_repro_archive.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        for rel in [*rels, "SHA256SUMS"]:
            tf.add(pdir / rel, arcname=rel)
    with tempfile.TemporaryDirectory() as td:
        extract_dir = Path(td)
        with tarfile.open(tar_path, "r:gz") as tf:
            tf.extractall(extract_dir, filter="data")
        errs = verify_sha256sums(extract_dir)
        if errs:
            raise RuntimeError(f"Archive checksum verification failed: {errs}")
    print(f"ARCHIVE OK: {tar_path} ({len(rels)} files + SHA256SUMS verified)")
    return tar_path


def run_pipeline(ws: Path, zreflect_src: Path | None = None, *, skip_pdf: bool = False) -> Path:
    pdir = _prepare_workspace(ws, zreflect_src)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    for step_script, arg in (
        ("compute.py", pdir / "data"),
        ("export_metrics.py", pdir / "data"),
        ("build_demo_docx.py", pdir),
    ):
        subprocess.run(
            [sys.executable, str(pdir / "scripts" / step_script), str(arg)],
            cwd=ws,
            env=env,
            check=True,
        )
    docx_path = pdir / "minimal_demo_paper.docx"
    pdf_path = _convert_docx_to_pdf(docx_path, pdir) if not skip_pdf else docx_path
    _write_manifests(ws, pdir, docx_path, pdf_path)
    _run_gates(ws, skip_pdf=skip_pdf)
    _pack_and_verify(pdir)
    return pdir


def main() -> int:
    ap = argparse.ArgumentParser(description="Run full synthetic end-to-end paper verification pipeline")
    ap.add_argument("--workdir", default="", help="Persistent workspace directory (default: temp dir)")
    ap.add_argument("--zreflect", default="", help="Path to upstream Einfacht zreflect/ directory")
    ap.add_argument("--skip-pdf", action="store_true", help="Skip LibreOffice PDF conversion and layout gate")
    args = ap.parse_args()
    zsrc = Path(args.zreflect).resolve() if args.zreflect else None
    if args.workdir:
        run_pipeline(Path(args.workdir).resolve(), zsrc, skip_pdf=args.skip_pdf)
    else:
        with tempfile.TemporaryDirectory() as td:
            run_pipeline(Path(td) / "ws", zsrc, skip_pdf=args.skip_pdf)
    print("PIPELINE OK: raw -> compute -> export -> assembly -> DOCX/PDF -> gates -> archive")
    return 0


if __name__ == "__main__":
    sys.exit(main())
