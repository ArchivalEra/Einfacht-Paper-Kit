# Einfacht-Paper-Kit

[![CI](https://github.com/ArchivalEra/Einfacht-Paper-Kit/actions/workflows/ci.yml/badge.svg)](https://github.com/ArchivalEra/Einfacht-Paper-Kit/actions/workflows/ci.yml)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL--3.0--or--later-blue.svg)](LICENSE)
[![Powered by Einfacht](https://img.shields.io/badge/Powered%20by-Einfacht%20(MPL--2.0)-2ea44f.svg)](https://github.com/ArchivalEra/Einfacht)
[![declauded](https://raw.githubusercontent.com/delip/declauded/main/declauded.svg)](https://github.com/delip/declauded)

English | [中文](README.zh.md)

Framework-only reproducible academic paper pipeline and verification gates. **No real papers, datasets, institutional assets, or copyrighted primary sources are included.**

## Pipeline

Every reported number flows through one deterministic chain. Formatting checks alone cannot detect stale hardcoded numbers; this chain blocks drift at the source, extraction, assembly, and artifact stages.

```mermaid
flowchart TD
  A["raw source + CSV"] --> B["compute.py — derived log"]
  B --> C["export_metrics.py — require_match -> metrics.json"]
  C --> D["tools/assembly.py — [[key|filter]] + assemble_table"]
  D --> E["tables_assembled.json + DOCX + LibreOffice PDF"]
  E --> F["reflect-local/check_*.py"]
  F --> G["SHA256SUMS + tar.gz (clean unpack check)"]
```

## Run the Synthetic Demo

Requires Python 3.11+, `python-docx`, `pymupdf`, `pillow`, LibreOffice (`soffice`), and a local checkout of [Einfacht](https://github.com/ArchivalEra/Einfacht) (`zreflect/`).

```bash
# Full end-to-end run: source -> metrics -> assembly -> DOCX/PDF -> live gates -> verified tarball
python3 examples/minimal_paper/scripts/run_pipeline.py --zreflect /path/to/Einfacht/zreflect

# Blast test: mutates raw source, DOCX XML, and metrics.json; each must fail non-zero
python3 examples/minimal_paper/demo_rot.py --zreflect /path/to/Einfacht/zreflect
```

What `demo_rot.py` triggers:
- Altered digit in `raw/source_notice.html` → `check_raw_sources.py` exits non-zero (SHA-256 / quote mismatch).
- Hardcoded stale metric in built DOCX XML → `check_provenance_fixture.py` exits non-zero (missing expected value).
- Deleted key in `data/metrics.json` → `tools.assembly.render_fact_template` raises `KeyError`.

## Layout

| Path | Role |
|---|---|
| `tools/` | `assembly.py`, `workspace.py`, `new_paper.py`, `check-license-l2.py` (offline SPDX/OSADL/ORT L1–L8 validator from [Static-Contract](https://github.com/ArchivalEra/Static-Contract)), and `openxml_tool/`. |
| `reflect-local/` | Generic `check_*.py` gates (lineage, raw hashes, caption sequence, PDF layout, typography, leak hygiene, workspace structure, doc paths), `hook.py`, and example JSON configs. |
| `examples/minimal_paper/` | Self-contained synthetic sensor-calibration demo (`run_pipeline.py`, `demo_rot.py`, JSON schemas). |
| `.github/workflows/ci.yml` | Automated matrix across `ubuntu-latest`, `windows-latest`, and `macos-latest`. |
| `AGENTS.md`, `skills/` | Contributor boundaries and manual failure-delta cheatsheet (`/einfacht-paper-kit`). |

## Pairing with Einfacht

Install upstream [Einfacht](https://github.com/ArchivalEra/Einfacht) (`zreflect/`) into your own paper workspace alongside these files, and optionally pair with [Einfacht-Approver](https://github.com/PlumHelper/Einfacht-Approver) for out-of-band approval receipts. Do not vendor-fork `zreflect/` into this repo; follow upstream setup docs directly.

## Licensing

- **Framework code** (`reflect-local/`, `tools/`, `.github/`, `examples/*/scripts/`, `examples/*/demo_rot.py`): **[GNU AGPL-3.0-or-later](LICENSE)** (unmodified OSI text). Running this code as a network service carries source-disclosure obligations under §13.
- **Documentation & schema examples** (`*.md`, `*.json`, synthetic data): **CC-BY-4.0** ([`LICENSES/CC-BY-4.0.txt`](LICENSES/CC-BY-4.0.txt)).
- **License contract (L1–L8, fail-closed)**: [licenses.json](licenses.json), verified offline by `python3 tools/check-license-l2.py --base .`.

## Stance

The [`declauded`](https://github.com/delip/declauded) badge states the author's personal stance only. The legal license governing the framework code is the unmodified GNU AGPL-3.0-or-later text in [LICENSE](LICENSE).
