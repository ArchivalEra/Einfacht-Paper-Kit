# AGENTS.md

Framework-only repository for reproducible academic paper pipelines and self-proving verification gates. **Zero real paper content belongs here.** For architecture diagrams, quickstart, and component descriptions, read [README.md](README.md) (do not duplicate tables here).

## Repository Map

- `tools/assembly.py`: Anti-rot lineage core (`require_match`, `render_fact_template`, `assemble_table`, cross-platform `SHA256SUMS`).
- `tools/workspace.py`, `tools/new_paper.py`, `tools/openxml_tool/`: Multi-paper registry resolver, scaffolder, and .NET OpenXML fixer/validator (no `bin/`/`obj/`).
- `reflect-local/`: 11 generic `check_*.py` gates, `hook.py`, `paper_rules.example.json`, `principles.example.json`.
- `examples/minimal_paper/`: Runnable synthetic end-to-end demo (`scripts/run_pipeline.py`) and 3-scenario rot blast test (`demo_rot.py`).
- `.github/workflows/ci.yml`: 3-OS CI matrix (`ubuntu-latest`, `windows-latest`, `macos-latest`).
- `skills/einfacht-paper-kit/SKILL.md`: Manual failure-delta cheatsheet (`/einfacht-paper-kit`).

## Standing Red Lines

1. **Framework only**: Never commit real papers, drafts, copyrighted sources (`raw/`), institutional logos, or local paths (`/home/`, `/mnt/hdd/`).
2. **No single-paper coupling**: Never hardcode paper slugs, headers, blacklists, or paths in `tools/` or `reflect-local/check_*.py`; read from `paper_rules.json` or env vars (`PAPER_RELEASE_ROOT`, `SCI_PAPER`).
3. **No hardcoded metrics**: Every derived number in generated prose or tables must flow through `tools/assembly.py` (`require_match` -> `render_fact_template` / `assemble_table` -> `tables_assembled.json`).
4. **Pure licenses**: Code is unmodified GNU `AGPL-3.0-or-later` (`LICENSE`); docs and JSON schemas are `CC-BY-4.0`; `licenses.json` (`schema: "l2.1"`) is verified offline by `python3 tools/check-license-l2.py --base .`. The `declauded` badge is stance only — never modify `LICENSE`.
5. **No vendored upstream suites**: Never commit a pinned copy of `zreflect/` into this repository.

## Verify Changes

```bash
ruff check reflect-local tools examples
python3 tools/assembly.py --selftest && python3 tools/new_paper.py --selftest
python3 examples/minimal_paper/scripts/run_pipeline.py --zreflect <path-to-zreflect>
python3 examples/minimal_paper/demo_rot.py --zreflect <path-to-zreflect>
```
