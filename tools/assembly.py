#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generic extraction, template interpolation, table assembly, and checksum helpers.

Implements the anti-rot middle layer:
    raw source -> compute log -> require_match -> metrics.json
               -> render_fact_template / assemble_table -> tables_assembled.json -> DOCX/PDF
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

FACT_TOKEN_RE = re.compile(r"\[\[([A-Za-z0-9_]+)(?:\|([A-Za-z0-9_]+))?\]\]")
CHECKSUM_LINE_RE = re.compile(r"^([0-9a-f]{64})  (.+)$")


def sha256_file(path: Path) -> str:
    """Return lowercase hex SHA-256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require_match(pattern: str, text: str, label: str, flags: int = 0) -> re.Match[str]:
    """Match a required regex against a compute log; fail loudly if missing or drifted."""
    match = re.search(pattern, text, flags)
    if match is None:
        raise ValueError(f"Extraction failed for {label!r}: pattern not found: {pattern!r}")
    return match


def _format_with_commas(val: str) -> str:
    sign = ""
    s = val
    if s.startswith(("-", "+")):
        sign, s = s[0], s[1:]
    if "." in s:
        int_part, frac_part = s.split(".", 1)
        return f"{sign}{int(int_part):,}.{frac_part}"
    return f"{sign}{int(s):,}"


_FILTERS = {
    "comma": _format_with_commas,
    "m4": lambda v: f"{float(v) / 100.0:.4f}",
    "uminus": lambda v: v.replace("-", "\u2212"),
    "pct2": lambda v: f"{float(v) * 100.0:.2f}",
    "noplus": lambda v: v.lstrip("+"),
    "f2": lambda v: f"{float(v):.2f}",
}


def _apply_filter(key: str, flt: str | None, val: str, label: str) -> str:
    if flt is None:
        return val
    fn = _FILTERS.get(flt)
    if fn is None:
        raise ValueError(f"{label}: unknown filter {flt!r} for key {key!r}")
    return fn(val)


def render_fact_template(tpl: str, facts_map: dict[str, Any], label: str) -> str:
    """Substitute [[key]] and [[key|filter]] tokens strictly; fail loudly on unknown/unresolved tokens."""

    def _repl(match: re.Match[str]) -> str:
        key, flt = match.group(1), match.group(2)
        if key not in facts_map:
            raise KeyError(f"{label}: unknown fact key {key!r}")
        return _apply_filter(key, flt, str(facts_map[key]), label)

    rendered = FACT_TOKEN_RE.sub(_repl, tpl)
    if "[[" in rendered or "]]" in rendered:
        raise ValueError(f"{label}: unresolved template token in rendered output: {rendered!r}")
    return rendered


def _check_required_refs(
    table_id: str,
    rows: list[list[str]],
    note: str | None,
    required_ref_keys: tuple[str, ...],
) -> None:
    if not required_ref_keys:
        return
    blob = "\n".join([" ".join(r) for r in rows] + [note or ""])
    for rk in required_ref_keys:
        if f"@{rk}" not in blob:
            raise ValueError(f"{table_id}: missing required citation @{rk}")


def assemble_table(
    assembled: dict[str, dict[str, Any]],
    table_id: str,
    caption: str,
    headers: list[str],
    rows: list[list[str]],
    widths_mm: list[float],
    alignments: list[str],
    *,
    total_width_mm: float = 152.0,
    note: str | None = None,
    required_ref_keys: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Validate table schema, width budget, and required citations; record deterministically."""
    ncols = len(headers)
    if ncols == 0 or len(widths_mm) != ncols or len(alignments) != ncols:
        raise ValueError(f"{table_id}: header/width/alignment count mismatch")
    if abs(sum(widths_mm) - total_width_mm) > 1e-6:
        raise ValueError(f"{table_id}: widths sum to {sum(widths_mm):.4f} != {total_width_mm:.4f} mm")
    if any(len(row) != ncols for row in rows):
        raise ValueError(f"{table_id}: row cell count mismatch (expected {ncols})")
    _check_required_refs(table_id, rows, note, required_ref_keys)
    entry: dict[str, Any] = {
        "caption": caption,
        "headers": headers,
        "widths_mm": widths_mm,
        "alignments": alignments,
        "row_count": len(rows),
        "rows": rows,
        "note": note,
    }
    assembled[table_id] = entry
    return entry


def write_json_deterministic(path: Path, payload: dict[str, Any]) -> None:
    """Write UTF-8 JSON with stable formatting and trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_sha256sums(root: Path, rel_paths: list[str], out_name: str = "SHA256SUMS") -> Path:
    """Generate a POSIX-style SHA256SUMS manifest for relative paths under root."""
    lines: list[str] = []
    for rel in sorted(set(rel_paths)):
        fp = root / rel
        if not fp.is_file():
            raise FileNotFoundError(f"Cannot hash missing file: {fp}")
        lines.append(f"{sha256_file(fp)}  {Path(rel).as_posix()}")
    out_path = root / out_name
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return out_path


def verify_sha256sums(root: Path, manifest_name: str = "SHA256SUMS") -> list[str]:
    """Cross-platform verifier for SHA256SUMS; returns list of error strings (empty on pass)."""
    manifest = root / manifest_name
    if not manifest.is_file():
        return [f"missing manifest: {manifest_name}"]
    errors: list[str] = []
    for idx, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        match = CHECKSUM_LINE_RE.match(line)
        if not match:
            errors.append(f"line {idx}: malformed checksum line")
            continue
        expected, rel = match.group(1), match.group(2)
        target = root / rel
        if not target.is_file():
            errors.append(f"missing file: {rel}")
            continue
        actual = sha256_file(target)
        if actual != expected:
            errors.append(f"sha256 mismatch: {rel}")
    return errors


def _expect_raises(fn: Any, exc_type: type[BaseException]) -> bool:
    try:
        fn()
    except exc_type:
        return True
    return False


def run_selftest() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        sample = tmp / "a.txt"
        sample.write_text("mean=42.50\n", encoding="utf-8")
        write_sha256sums(tmp, ["a.txt"])
        tamper_ok = verify_sha256sums(tmp) == []
        sample.write_text("mean=99.00\n", encoding="utf-8")
        tamper_caught = any("mismatch" in e for e in verify_sha256sums(tmp))
    assembled: dict[str, dict[str, Any]] = {}
    cases = [
        ("match.ok", require_match(r"mean=([0-9.]+)", "mean=42.50", "mean").group(1) == "42.50"),
        ("match.missing_raises", _expect_raises(lambda: require_match(r"max=([0-9.]+)", "mean=42.50", "max"), ValueError)),
        ("tpl.filters", render_fact_template("[[n|comma]] / [[x|noplus]] / [[y|uminus]]", {"n": "1234.5", "x": "+6.2", "y": "-3.1"}, "t") == "1,234.5 / 6.2 / \u22123.1"),
        ("tpl.unknown_key_raises", _expect_raises(lambda: render_fact_template("[[missing]]", {"a": "1"}, "t"), KeyError)),
        ("tpl.unresolved_raises", _expect_raises(lambda: render_fact_template("[[a] extra]]", {"a": "1"}, "t"), ValueError)),
        (
            "table.ok",
            assemble_table(assembled, "t1", "Table 1", ["A", "B"], [["1", "2 @ref1"]], [76.0, 76.0], ["c", "c"], required_ref_keys=("ref1",))["row_count"] == 1,
        ),
        (
            "table.bad_width_raises",
            _expect_raises(lambda: assemble_table({}, "t1", "T", ["A", "B"], [["1", "2"]], [50.0, 50.0], ["c", "c"]), ValueError),
        ),
        (
            "table.missing_ref_raises",
            _expect_raises(lambda: assemble_table({}, "t1", "T", ["A", "B"], [["1", "2"]], [76.0, 76.0], ["c", "c"], required_ref_keys=("ref1",)), ValueError),
        ),
        ("checksum.ok", tamper_ok),
        ("checksum.tamper_caught", tamper_caught),
    ]
    failed = [name for name, ok in cases if not ok]
    for name, ok in cases:
        print(f"{'PASS' if ok else 'FAIL'} | {name}")
    print(f"=== {len(cases) - len(failed)} PASS / {len(failed)} FAIL ===")
    return 1 if failed else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(run_selftest())
    print("Usage: python3 tools/assembly.py --selftest", file=sys.stderr)
    sys.exit(2)
