# Einfacht-Paper-Kit

[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL--3.0--or--later-blue.svg)](LICENSE)
[![Built for Einfacht](https://img.shields.io/badge/Powered%20by-Einfacht-MPL--2.0-2ea44f.svg)](https://github.com/ArchivalEra/Einfacht)
[![No Claude](https://img.shields.io/badge/No-Claude-d73a4a.svg)](#stance)

**Framework-only** reproducible academic paper verification kit built as a flagship consumer showcase for [Einfacht](https://github.com/ArchivalEra/Einfacht) and [Einfacht-Approver](https://github.com/PlumHelper/Einfacht-Approver).

> **Zero content included.** This repository ships **only** generic verification gates, workspace scaffolding, OpenXML tooling, and minimal configuration schemas — **no** papers, drafts, datasets, figures, institutional logos, or third-party copyrighted PDFs.

## What Problem Does It Solve?

When coding agents edit manuscripts, simulation scripts, and build pipelines, subtle regressions slip through:
- a deleted section leaves `Figure 4-1 → Figure 4-3` gaps or unreferenced tables;
- a "fix" silently moves a citation onto the wrong number or injects an internal debug tag (`NO-GC`, `TBD`, `/home/...`);
- the delivered PDF drifts from the archived tarball or `FACTS.json`;
- a front-matter tweak pushes `Abstract` off Roman page `I` or splits a bibliography entry across pages.

`Einfacht-Paper-Kit` turns those failure modes into **self-proving, commit-time gates** guarded by `Einfacht`'s out-of-band Ed25519 approval loop.

```mermaid
flowchart LR
  A["Compute scripts<br/>(Octave / Python)"] --> B["Derived logs & CSVs"]
  B --> C["FACTS.json"]
  C --> D["DOCX / PDF builder"]
  D --> E["reflect-local/check_*.py<br/>(11 generic gates)"]
  E --> F["Stamped release mirror<br/>& SHA256SUMS tarball"]
  G["Einfacht (zreflect/)<br/>+ Einfacht-Approver"] -. "pins gates, rules &<br/>ANCHORS.json" .-> E
```

## Repository Contents

| Path | Purpose |
|---|---|
| `reflect-local/check_caption_sequence.py` | Enforces contiguous per-chapter Figure/Table/Equation numbering, catches duplicates, dangling refs, and unreferenced captions (excluding `图表注释` notes). |
| `reflect-local/check_layout_pdf.py` | Verifies unnumbered cover, Roman front matter (`Abstract = I`, `II`, `III`), Arabic body start `1`, TOC sync, no blank/orphan pages, no split bibliography entries, and image DPI. |
| `reflect-local/check_body_typography.py` | Checks zero bold body prose, symbol spacing, zero inline OMML outside display equations, and `wp:inline` images. |
| `reflect-local/check_template_hygiene.py` | Validates DOCX template styles, spacing, and formatting invariants. |
| `reflect-local/check_taklamakan.py` | Catches leaked iteration tags, solver debug labels, and blacklist phrases in reader-facing prose. |
| `reflect-local/check_provenance_fixture.py` | Traces claims end-to-end: `script → log → formula → FACTS.json → DOCX`. |
| `reflect-local/check_raw_sources.py` | Checks SHA-256 integrity and verification status of primary source manifests without bundling copyrighted originals. |
| `reflect-local/check_octave_inputs.py` | Rejects silenced warnings, hardcoded local paths, and stale/failed solver logs. |
| `reflect-local/check_single_origin.py` | Verifies the sole build origin matches the published release mirror with zero duplicate trees. |
| `reflect-local/check_workspace_arch.py` | Prevents nested `zreflect/`, unregistered paper directories, or domain terms leaking into `tools/`. |
| `reflect-local/check_doc_paths.py` | Ensures documentation path references resolve to real files. |
| `reflect-local/hook.py` | Pre-commit hook adapter bridging Git and `Einfacht`. |
| `tools/workspace.py` & `tools/new_paper.py` | Multi-paper workspace resolver and isolated scaffold CLI (`papers/<slug>/`). |
| `tools/openxml_tool/` | .NET OpenXML fixer & Office 2021 schema validator (`bin/`/`obj/` excluded). |
| `examples/minimal_paper/` | Minimal JSON schema templates only (zero paper content). |

## Quickstart

1. Install upstream [`Einfacht`](https://github.com/ArchivalEra/Einfacht) (`zreflect/`) into your paper workspace root (do **not** vendor-fork `zreflect/`; keep it upgradeable via `trust.py --upgrade`).
2. Copy the framework files from this repository (`reflect-local/`, `tools/`, `ruff.toml`) into your workspace.
3. Copy templates:
   ```bash
   cp knobs.example.json knobs.json
   cp reflect-local/paper_rules.example.json reflect-local/paper_rules.json
   cp reflect-local/principles.example.json reflect-local/principles.json
   mkdir -p papers && cp examples/minimal_paper/registry.json papers/registry.json
   python3 tools/new_paper.py 2027-my-paper --title "My Paper" --course "MyCourse"
   ```
4. Pair with [`Einfacht-Approver`](https://github.com/PlumHelper/Einfacht-Approver) for out-of-band Ed25519 receipts on any change to `reflect-local/check_*.py`, `knobs.json`, or `principles.json`.
5. Run any gate's built-in negative self-tests:
   ```bash
   python3 reflect-local/check_caption_sequence.py --selftest
   python3 tools/new_paper.py --selftest
   ```

## Customization

All domain-specific settings live in your consumer repo's `reflect-local/paper_rules.json`:
- `stem`: output DOCX/PDF filename stem
- `header_text`: running header string checked by `check_layout_pdf.py`
- `release_root`: optional mirror directory (or pass `PAPER_RELEASE_ROOT` env var)
- `blacklist`: forbidden phrases/retired numbers caught by `check_taklamakan.py`
- `tools_forbidden_terms`: paper-specific words banned from `tools/` by `check_workspace_arch.py`

## Licensing

- **Framework code** (`reflect-local/`, `tools/`, `.github/`): **[GNU AGPL-3.0-or-later](LICENSE)** — unmodified OSI-approved license text. Note that `Einfacht` and `Einfacht-Approver` are licensed separately under `MPL-2.0` (compatible with AGPL-3.0+ combinations).
- **Documentation & schema examples** (`*.md`, `*.json`, `*.toml`, `examples/`): **CC-BY-4.0**.
- Machine-readable mappings live in [REUSE.toml](REUSE.toml).

## Stance

The **No Claude** badge above states the author's personal stance only; the legal license governing the framework code is the unmodified GNU AGPL-3.0-or-later text in [LICENSE](LICENSE).
