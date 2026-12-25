---
name: einfacht-paper-kit
description: >
  Manual failure-delta cheatsheet for paper pipelines and gates in this kit.
  Invoke with `/einfacht-paper-kit` when editing `tools/assembly.py`,
  `reflect-local/check_*.py`, `examples/minimal_paper/`, or debugging gate
  failures across Linux, Windows, and macOS.
disable-model-invocation: true
---

# Paper Kit Failure Delta

Non-obvious traps only. See `AGENTS.md` for repo boundaries and `README.md` for architecture.

## Standing Gotchas

- **Anti-rot lineage**: Never hardcode derived numbers directly inside a DOCX builder; route them through `tools/assembly.py` (`require_match` -> `render_fact_template` -> `assemble_table`). Formatting gates stay green while hardcoded prose silently rots or attaches to the wrong table/figure.
- **`assemble_table` width & refs**: Default `total_width_mm=152.0` fails on any sum drift `>1e-6 mm`; pass `total_width_mm` explicitly for non-152 mm layouts. `required_ref_keys` scans rows + `note` for literal `@<key>`.
- **`FACTS.json` nesting**: `check_layout_pdf.py` reads `facts.docx_pages.value` (nested under `"facts"`). Flat `{"docx_pages": 7}` fails even when the count matches.
- **`check_caption_sequence.py` traps**:
  - `图表注释` style is excluded from reference counts — citing a figure/table only inside a figure/table note still fails as `unreferenced caption`.
  - Never insert `<w:noBreakHyphen/>` to stop `表3-1` / `图4-2` wraps: `_para_text` reads `<w:t>` only and collapses `表3-1` to `表31`. Tighten preceding text by 1–2 chars instead.
- **`check_layout_pdf.py` & `check_taklamakan.py` traps**:
  - Reference pages also enforce `MIN_BODY_CHARS=250`; a single short reference entry triggers an orphan-page failure.
  - Parentheses around an equation ref inside outer parens (`（见式（1-1））`) trigger `nested paren depth=2`; write `，见式（1-1）`.
  - `HEADER_TEXT` loads from `paper_rules.json` (`header_text`); leaving it empty disables header-line stripping.
- **3-OS portability (`Linux` / `Windows` / `macOS`)**:
  - Set `PYTHONUTF8=1` on subprocess calls so Windows never crashes on CP936/GBK decoding.
  - Isolate LibreOffice with `-env:UserInstallation=<temp-dir-file-uri>` to prevent profile lock collisions in CI.
  - Prefer `html_strip` (`check_raw_sources.py`), `PyMuPDF` (`check_layout_pdf.py`), and `verify_sha256sums` (`tools/assembly.py`) over external `pdftotext`/`sha256sum` binaries.
- **Selftest & SPDX traps**:
  - Keep `check_doc_paths.py --selftest` anchored on a universal root file (`README.md`), never a consumer-only filename.
  - Updating SPDX headers in `tools/openxml_tool/` requires editing **both** `Program.cs` and `openxml_tool.csproj`.

## Blast-Test & Gate Commands

```bash
ruff check reflect-local tools examples
python3 tools/assembly.py --selftest
python3 examples/minimal_paper/demo_rot.py --zreflect <path-to-zreflect>
```
