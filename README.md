# Einfacht-Paper-Kit

[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL--3.0--or--later-blue.svg)](LICENSE)
[![Built for Einfacht](https://img.shields.io/badge/Powered%20by-Einfacht-MPL--2.0-2ea44f.svg)](https://github.com/ArchivalEra/Einfacht)
[![No Claude](https://img.shields.io/badge/No-Claude-d73a4a.svg)](#stance)

**Framework-only** reproducible academic paper pipeline & verification kit built as a flagship consumer showcase for [Einfacht](https://github.com/ArchivalEra/Einfacht) and [Einfacht-Approver](https://github.com/PlumHelper/Einfacht-Approver).

> **Zero real content included.** This repository ships **only** the generic data-lineage & assembly layer, self-proving gates, workspace scaffolding, OpenXML tooling, and a tiny synthetic sensor-calibration demo — **no** papers, drafts, real datasets, institutional logos, or third-party copyrighted PDFs.

## The Core Anti-Rot Pipeline

Downstream formatting checks alone cannot stop rotten conclusions if numbers are copied by hand or silently fall back to stale values. `Einfacht-Paper-Kit` demonstrates the full **source → step → assembly → deliverable → gate** spine:

```mermaid
flowchart LR
  A["raw/source_notice.html<br/>+ data/samples.csv"] --> B["compute.py<br/>data/demo_metrics.txt"]
  B --> C["export_metrics.py<br/>require_match -> metrics.json"]
  C --> D["tools/assembly.py<br/>[[key|filter]] + assemble_table<br/>-> tables_assembled.json"]
  D --> E["build_demo_docx.py<br/>DOCX + LibreOffice PDF"]
  E --> F["6 Live Gates<br/>raw / provenance / caption /<br/>typography / taklamakan / layout_pdf"]
  F --> G["SHA256SUMS + tar.gz<br/>clean unpack verify"]
  H["Einfacht (zreflect/)<br/>+ Einfacht-Approver"] -. "pins gates, rules &<br/>ANCHORS.json" .-> F
```

## See Conclusion-Rot Caught Red-Handed

```bash
# 1. Run the full synthetic end-to-end pipeline (Linux / Windows / macOS)
python3 examples/minimal_paper/scripts/run_pipeline.py --zreflect /path/to/Einfacht/zreflect

# 2. Run the 3-scenario anti-rot blast test
python3 examples/minimal_paper/demo_rot.py --zreflect /path/to/Einfacht/zreflect
```

`demo_rot.py` proves three distinct failure modes fail loudly instead of silently shipping a polished fake paper:
1. **`rot.tampered_raw_source_caught`** — altering a digit in `raw/source_notice.html` without re-verifying fails `check_raw_sources.py`.
2. **`rot.hardcoded_stale_docx_caught`** — bypassing `[[key]]` to hardcode a stale metric in built DOCX XML fails `check_provenance_fixture.py`.
3. **`rot.missing_metric_key_raises`** — dropping a key from `data/metrics.json` crashes `tools.assembly.render_fact_template` with `KeyError` (never emits blank or `0`).

## Repository Contents

| Path | Purpose |
|---|---|
| `tools/assembly.py` | Core anti-rot library: `require_match`, `render_fact_template` (`[[key|filter]]`), `assemble_table` (`widths_mm`, required `@ref` keys, `tables_assembled.json`), and cross-platform `SHA256SUMS` writer/verifier. |
| `examples/minimal_paper/` | Fully runnable synthetic end-to-end demo (`raw/source_notice.html`, `data/samples.csv`, `compute.py`, `export_metrics.py`, `build_demo_docx.py`, `run_pipeline.py`, `demo_rot.py`). |
| `reflect-local/check_caption_sequence.py` | Contiguous per-chapter Figure/Table/Equation numbering, duplicates, dangling refs, and unreferenced captions (excluding `图表注释` notes). |
| `reflect-local/check_layout_pdf.py` | Unnumbered cover, Roman front matter (`Abstract = I`, `II`, `III`), Arabic body start `1`, TOC sync, no blank/orphan pages, no split bibliography entries, and image DPI (`PyMuPDF`). |
| `reflect-local/check_body_typography.py` | Zero bold body prose, symbol spacing, zero inline OMML outside display equations, and `wp:inline` images. |
| `reflect-local/check_template_hygiene.py` | DOCX template styles, spacing, invisible characters, SI spacing, equation width, and image overflow. |
| `reflect-local/check_taklamakan.py` | Catches leaked iteration tags, solver debug labels, nested parens, abstract length bounds, and blacklist phrases. |
| `reflect-local/check_provenance_fixture.py` | Traces claims end-to-end: `script → log → formula → FACTS.json → DOCX`. |
| `reflect-local/check_raw_sources.py` | Checks SHA-256 integrity and verbatim digit quotes in primary source manifests without bundling copyrighted originals. |
| `reflect-local/check_octave_inputs.py` | Rejects silenced warnings, hardcoded local paths, and stale/failed solver logs. |
| `reflect-local/check_single_origin.py` | Verifies the sole build origin matches the published release mirror with zero duplicate trees. |
| `reflect-local/check_workspace_arch.py` | Prevents nested `zreflect/`, unregistered paper directories, or domain terms leaking into `tools/`. |
| `reflect-local/check_doc_paths.py` | Ensures documentation path references resolve to real files. |
| `reflect-local/hook.py` | Pre-commit hook adapter bridging Git and `Einfacht`. |
| `tools/workspace.py` & `tools/new_paper.py` | Multi-paper workspace resolver and isolated scaffold CLI (`papers/<slug>/`). |
| `tools/openxml_tool/` | .NET OpenXML fixer & Office 2021 schema validator (`bin/`/`obj/` excluded). |

## Cross-Platform CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on **`ubuntu-latest`**, **`windows-latest`**, and **`macos-latest`**:
- `ruff check reflect-local tools examples`
- `tools/new_paper.py --selftest` & `tools/assembly.py --selftest`
- All 11 `reflect-local/check_*.py --selftest` (paired with upstream `ArchivalEra/Einfacht`)
- Full `run_pipeline.py` with **real LibreOffice PDF conversion** and `check_layout_pdf.py`
- Full `demo_rot.py` 3-scenario anti-rot blast test

## Quickstart for Your Own Paper

1. Install upstream [`Einfacht`](https://github.com/ArchivalEra/Einfacht) (`zreflect/`) into your workspace root (do **not** vendor-fork `zreflect/`; keep it upgradeable via `trust.py --upgrade`).
2. Copy `reflect-local/`, `tools/`, and `ruff.toml` from this repo into your workspace.
3. Copy templates:
   ```bash
   cp knobs.example.json knobs.json
   cp reflect-local/paper_rules.example.json reflect-local/paper_rules.json
   cp reflect-local/principles.example.json reflect-local/principles.json
   mkdir -p papers && cp examples/minimal_paper/registry.json papers/registry.json
   python3 tools/new_paper.py 2027-my-paper --title "My Paper" --course "MyCourse"
   ```
4. Pair with [`Einfacht-Approver`](https://github.com/PlumHelper/Einfacht-Approver) for out-of-band Ed25519 receipts on changes to `reflect-local/check_*.py`, `knobs.json`, or `principles.json`.

## Licensing

- **Framework code** (`reflect-local/`, `tools/`, `.github/`, `examples/*/scripts/`, `examples/*/demo_rot.py`): **[GNU AGPL-3.0-or-later](LICENSE)** — unmodified OSI-approved license text. Note that `Einfacht` and `Einfacht-Approver` are licensed separately under `MPL-2.0` (compatible with AGPL-3.0+ combinations).
- **Documentation & schema examples** (`*.md`, `*.json`, `*.toml`, synthetic sample data): **CC-BY-4.0**.
- Machine-readable mappings live in [REUSE.toml](REUSE.toml).

## Stance

The **No Claude** badge above states the author's personal stance only; the legal license governing the framework code is the unmodified GNU AGPL-3.0-or-later text in [LICENSE](LICENSE).
