#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Layer 1 primary-source binding gate verifying raw/ hashes and exact quotes."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
import zlib
from pathlib import Path
from typing import Any

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = Path(os.path.dirname(THIS_DIR))
sys.path.insert(0, str(REPO_ROOT / "zreflect"))
sys.path.insert(0, str(REPO_ROOT / "tools"))

from gate import finish, main_selftest_or, meta, sha256_file  # noqa: E402
from workspace import paper_dir  # noqa: E402

PAPER_ROOT = paper_dir(REPO_ROOT)

MANIFEST_PATH = Path(THIS_DIR) / "raw_sources.json"
PDFTOTEXT_BIN = "/usr/bin/pdftotext"

VALID_STATUSES = ("text_verified", "image_sha_pinned", "assumed", "pending_archive")
VALID_MEDIA_TYPES = ("pdf", "html", "png", "none")
VALID_EXTRACT_MODES = ("pdftotext", "html_strip", "manual_read", None)

RE_FORBIDDEN_ABS_PATH = re.compile(r"/(?:home|mnt|tmp)/|/\.t3/")
RE_HEX64 = re.compile(r"^[0-9a-f]{64}$")
RE_SCRIPT = re.compile(r"(?is)<script[^>]*>.*?</script>")
RE_STYLE = re.compile(r"(?is)<style[^>]*>.*?</style>")
RE_COMMENT = re.compile(r"(?s)<!--.*?-->")
RE_TAG = re.compile(r"(?s)<[^>]+>")
RE_WS = re.compile(r"\s+")

MIN_HTML_CHARS = 100
REQUIRED_KEYS = (
    "id",
    "ref_id",
    "title",
    "url",
    "media_type",
    "status",
    "source_file",
    "source_sha256",
    "locator",
    "extract_mode",
    "verbatim_quote",
    "manual_quote",
)


def normalize_text(text: str) -> str:
    """Normalize text via Unicode NFKC + whitespace collapse only (never alter digits, '.', or '%')."""
    return RE_WS.sub(" ", unicodedata.normalize("NFKC", text)).strip()


def extract_html_text(path: Path) -> str:
    """Decode HTML, strip scripts/styles/comments/tags, unescape entities, and normalize."""
    raw = path.read_bytes()
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        content = raw.decode("gb18030", errors="replace")
    content = RE_SCRIPT.sub(" ", content)
    content = RE_STYLE.sub(" ", content)
    content = RE_COMMENT.sub(" ", content)
    content = RE_TAG.sub(" ", content)
    content = html.unescape(content)
    return normalize_text(content)


def _extract_pdf_pymupdf(path: Path) -> tuple[str | None, str | None]:
    try:
        import pymupdf
    except ImportError:
        return None, "missing pdftotext binary and pymupdf is not installed"
    try:
        with pymupdf.open(str(path)) as doc:
            raw = "\n".join(page.get_text("text") for page in doc)
    except Exception as exc:
        return None, f"pymupdf failed: {exc}"
    norm = normalize_text(raw)
    if not norm:
        return None, "pymupdf returned empty text (scanned or unreadable PDF)"
    return norm, None


def extract_pdf_text(path: Path) -> tuple[str | None, str | None]:
    """Extract normalized PDF text via pdftotext (if available) or PyMuPDF fallback."""
    pdftotext_bin = PDFTOTEXT_BIN if os.path.isfile(PDFTOTEXT_BIN) else shutil.which("pdftotext")
    if not pdftotext_bin:
        return _extract_pdf_pymupdf(path)
    proc = subprocess.run(
        [pdftotext_bin, str(path), "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        return None, f"pdftotext failed (rc={proc.returncode}): {err}"
    norm = normalize_text(proc.stdout or "")
    if not norm:
        return None, "pdftotext returned empty text (scanned or unreadable PDF)"
    return norm, None


def _is_nonempty_str(val: Any) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _safe_raw_path(repo_root: Path, rel: str) -> tuple[Path | None, str | None]:
    if not rel.startswith("raw/"):
        return None, f"source_file must start with 'raw/', got {rel!r}"
    if "\\" in rel or os.path.isabs(rel):
        return None, f"source_file must be a POSIX relative path under raw/, got {rel!r}"
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None, f"source_file contains invalid path segment: {rel!r}"
    resolved_root = (repo_root / "raw").resolve()
    candidate = (repo_root / rel).resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError:
        return None, f"source_file escapes raw/: {rel!r}"
    return candidate, None


def _check_pdf_quote(eid: str, entry: dict[str, Any], repo_root: Path, norm_quote: str, mode: str) -> list[str]:
    issues = [f"{eid}: text_verified pdf must use extract_mode='pdftotext'"] if mode != "pdftotext" else []
    full, file_issues = _check_entry_file_and_sha(eid, entry, repo_root, b"%PDF-")
    issues.extend(file_issues)
    if full is None or file_issues:
        return issues
    extracted, err = extract_pdf_text(full)
    if err is not None:
        return [*issues, f"{eid}: {err}"]
    if extracted is not None and norm_quote not in extracted:
        return [*issues, f"{eid}: verbatim_quote not found in pdftotext output: {norm_quote!r}"]
    return issues


def _check_html_quote(eid: str, entry: dict[str, Any], repo_root: Path, norm_quote: str, mode: str) -> list[str]:
    issues = [f"{eid}: text_verified html must use extract_mode='html_strip'"] if mode != "html_strip" else []
    full, file_issues = _check_entry_file_and_sha(eid, entry, repo_root, None)
    issues.extend(file_issues)
    if full is None or file_issues:
        return issues
    extracted = extract_html_text(full)
    if len(extracted) < MIN_HTML_CHARS:
        return [*issues, f"{eid}: stripped HTML too short ({len(extracted)} chars < {MIN_HTML_CHARS}; possible SPA empty shell)"]
    if norm_quote not in extracted:
        return [*issues, f"{eid}: verbatim_quote not found in stripped HTML: {norm_quote!r}"]
    return issues


def _validate_text_entry(
    eid: str,
    entry: dict[str, Any],
    repo_root: Path,
    media: str,
    mode: str,
) -> list[str]:
    issues = [f"{eid}: text_verified requires non-empty locator"] if not _is_nonempty_str(entry.get("locator")) else []
    vq = entry.get("verbatim_quote")
    if not _is_nonempty_str(vq):
        return [*issues, f"{eid}: text_verified requires non-empty verbatim_quote"]
    norm_quote = normalize_text(vq)
    handler = {"pdf": _check_pdf_quote, "html": _check_html_quote}.get(media)
    if handler is None:
        return [*issues, f"{eid}: text_verified requires media_type 'pdf' or 'html', got {media!r}"]
    return [*issues, *handler(eid, entry, repo_root, norm_quote, mode)]


def _check_entry_id(idx: int, entry: dict[str, Any], seen_ids: set[str]) -> tuple[str, list[str]]:
    eid = entry.get("id")
    if not _is_nonempty_str(eid):
        return f"entry#{idx}", [f"entry #{idx}: missing non-empty string 'id'"]
    if eid in seen_ids:
        return eid, [f"{eid}: duplicate id"]
    seen_ids.add(eid)
    return eid, []


def _validate_entry(
    idx: int,
    entry: object,
    repo_root: Path,
    seen_ids: set[str],
    registered_files: set[str],
    counts: dict[str, int],
) -> list[str]:
    if not isinstance(entry, dict):
        return [f"entry #{idx}: must be a JSON object"]
    eid, issues = _check_entry_id(idx, entry, seen_ids)
    missing_keys = [k for k in REQUIRED_KEYS if k not in entry]
    if missing_keys:
        return [*issues, f"{eid}: missing required keys {missing_keys}"]
    issues.extend(f"{eid}: missing non-empty '{k}'" for k in ("ref_id", "title") if not _is_nonempty_str(entry.get(k)))
    status, media, mode = entry.get("status"), entry.get("media_type"), entry.get("extract_mode")
    if status not in VALID_STATUSES:
        return [*issues, f"{eid}: invalid status {status!r}"]
    counts[status] += 1
    if media not in VALID_MEDIA_TYPES or mode not in VALID_EXTRACT_MODES:
        return [*issues, f"{eid}: invalid media_type/extract_mode ({media!r}, {mode!r})"]
    src_rel = entry.get("source_file")
    if _is_nonempty_str(src_rel):
        registered_files.add(src_rel)
    if status == "text_verified":
        return [*issues, *_validate_text_entry(eid, entry, repo_root, media, mode)]
    if status == "image_sha_pinned":
        return [*issues, *_validate_image_entry(eid, entry, repo_root, media, mode)]
    return [*issues, *_validate_unarchived_entry(eid, entry, status)]


def _validate_image_entry(eid: str, entry: dict[str, Any], repo_root: Path, media: str, mode: str) -> list[str]:
    issues: list[str] = []
    if media != "png":
        issues.append(f"{eid}: image_sha_pinned requires media_type='png', got {media!r}")
    if mode != "manual_read":
        issues.append(f"{eid}: image_sha_pinned requires extract_mode='manual_read'")
    for k in ("locator", "manual_quote"):
        if not _is_nonempty_str(entry.get(k)):
            issues.append(f"{eid}: image_sha_pinned requires non-empty {k}")
    _full, file_issues = _check_entry_file_and_sha(eid, entry, repo_root, b"\x89PNG\r\n\x1a\n")
    return [*issues, *file_issues]


def _validate_unarchived_entry(eid: str, entry: dict[str, Any], status: str) -> list[str]:
    issues: list[str] = []
    if not _is_nonempty_str(entry.get("note")):
        issues.append(f"{eid}: {status} requires non-empty note")
    for k in ("source_file", "source_sha256"):
        if entry.get(k) is not None:
            issues.append(f"{eid}: {status} must have {k}=null")
    return issues


def _verify_file_bytes(eid: str, src_rel: str, full: Path, exp_sha: Any, expected_magic: bytes | None) -> list[str]:
    issues: list[str] = []
    if expected_magic is not None and full.open("rb").read(len(expected_magic)) != expected_magic:
        issues.append(f"{eid}: magic bytes mismatch for {src_rel}")
    if not _is_nonempty_str(exp_sha) or not RE_HEX64.match(exp_sha):
        return [*issues, f"{eid}: missing or invalid 64-char lowercase hex source_sha256"]
    actual_sha = sha256_file(str(full))
    if actual_sha != exp_sha:
        issues.append(f"{eid}: SHA-256 mismatch for {src_rel} (expected {exp_sha[:12]}..., got {actual_sha[:12]}...)")
    return issues


def _check_entry_file_and_sha(
    eid: str,
    entry: dict[str, Any],
    repo_root: Path,
    expected_magic: bytes | None,
) -> tuple[Path | None, list[str]]:
    src_rel = entry.get("source_file")
    if not _is_nonempty_str(src_rel):
        return None, [f"{eid}: missing source_file"]
    full, path_err = _safe_raw_path(repo_root, src_rel)
    if path_err is not None or full is None:
        return None, [f"{eid}: {path_err}"]
    if not full.is_file():
        return None, [f"{eid}: missing file {src_rel}"]
    return full, _verify_file_bytes(eid, src_rel, full, entry.get("source_sha256"), expected_magic)


def _check_stray_raw_files(repo_root: Path, registered_files: set[str]) -> list[str]:
    raw_dir = repo_root / "raw"
    if not raw_dir.is_dir():
        return ["raw/ directory missing but manifest references raw/ files"] if registered_files else []
    return [
        f"unregistered stray file in raw/: {p.relative_to(repo_root).as_posix()}"
        for p in sorted(raw_dir.rglob("*"))
        if p.is_file() and p.relative_to(repo_root).as_posix() not in registered_files
    ]


def _check_manifest_abs_paths(raw_text: str) -> list[str]:
    m_abs = RE_FORBIDDEN_ABS_PATH.search(raw_text)
    if m_abs is None:
        return []
    lo, hi = max(0, m_abs.start() - 16), min(len(raw_text), m_abs.end() + 24)
    return [f"forbidden absolute path in manifest: ...{raw_text[lo:hi]!r}..."]


def validate_manifest(manifest_path: Path, repo_root: Path) -> tuple[list[str], dict[str, int]]:
    """Validate raw_sources.json against repo_root/raw/. Return (issues, bucket_counts)."""
    counts = dict.fromkeys(VALID_STATUSES, 0)
    if not manifest_path.is_file():
        return [f"missing manifest: {manifest_path.name}"], counts
    raw_text = manifest_path.read_text(encoding="utf-8")
    issues = _check_manifest_abs_paths(raw_text)
    try:
        data = json.loads(raw_text)
    except ValueError as exc:
        return [*issues, f"invalid JSON in {manifest_path.name}: {exc}"], counts
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        return [*issues, "manifest must be a JSON object with a non-empty 'entries' list"], counts
    seen_ids: set[str] = set()
    registered_files: set[str] = set()
    for idx, entry in enumerate(entries, 1):
        issues.extend(_validate_entry(idx, entry, repo_root, seen_ids, registered_files, counts))
    return [*issues, *_check_stray_raw_files(repo_root, registered_files)], counts


def _make_minimal_pdf(text: str) -> bytes:
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET\n".encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _make_minimal_png() -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _write_selftest_fixture(root: Path, mutate_fn=None) -> Path:
    raw = root / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    pdf_bytes = _make_minimal_pdf("Measured ratio 47.85% under 110 kV rule.")
    html_bytes = (
        "<html><head><script>var secret='ignore';</script></head><body>"
        "<p>Official notice verifying that the benchmark average load factor equals 58.17% "
        "for industrial two-part tariff customers at 110 kV and above in Zhejiang province.</p>"
        "</body></html>"
    ).encode("utf-8")
    png_bytes = _make_minimal_png()

    (raw / "doc.pdf").write_bytes(pdf_bytes)
    (raw / "notice.html").write_bytes(html_bytes)
    (raw / "table.png").write_bytes(png_bytes)

    manifest = {
        "schema": 1,
        "entries": [
            {
                "id": "pdf_ok",
                "ref_id": "[1]",
                "title": "Sample PDF",
                "url": "https://example.org/doc.pdf",
                "media_type": "pdf",
                "status": "text_verified",
                "source_file": "raw/doc.pdf",
                "source_sha256": sha256_file(str(raw / "doc.pdf")),
                "locator": "p.1",
                "extract_mode": "pdftotext",
                "verbatim_quote": "47.85%",
                "manual_quote": None,
            },
            {
                "id": "html_ok",
                "ref_id": "[2]",
                "title": "Sample HTML",
                "url": "https://example.org/notice.html",
                "media_type": "html",
                "status": "text_verified",
                "source_file": "raw/notice.html",
                "source_sha256": sha256_file(str(raw / "notice.html")),
                "locator": "para 1",
                "extract_mode": "html_strip",
                "verbatim_quote": "average load factor equals 58.17%",
                "manual_quote": None,
            },
            {
                "id": "png_ok",
                "ref_id": "[3]",
                "title": "Sample PNG",
                "url": None,
                "media_type": "png",
                "status": "image_sha_pinned",
                "source_file": "raw/table.png",
                "source_sha256": sha256_file(str(raw / "table.png")),
                "locator": "Table 14",
                "extract_mode": "manual_read",
                "verbatim_quote": None,
                "manual_quote": "120 000 kVA no-load loss 54.2 kW.",
            },
            {
                "id": "pending_ok",
                "ref_id": "[4]",
                "title": "Pending Source",
                "url": "https://example.org/missing.pdf",
                "media_type": "none",
                "status": "pending_archive",
                "source_file": None,
                "source_sha256": None,
                "locator": None,
                "extract_mode": None,
                "verbatim_quote": None,
                "manual_quote": None,
                "note": "Blocked by HTTP 403.",
            },
            {
                "id": "assumed_ok",
                "ref_id": "[5]",
                "title": "Assumed Parameter",
                "url": None,
                "media_type": "none",
                "status": "assumed",
                "source_file": None,
                "source_sha256": None,
                "locator": None,
                "extract_mode": None,
                "verbatim_quote": None,
                "manual_quote": None,
                "note": "Engineering assumption documented in Section 4.",
            },
        ],
    }
    if mutate_fn is not None:
        mutate_fn(root, manifest)
    mpath = root / "raw_sources.json"
    mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return mpath


def _case_clean_all_tiers() -> bool:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mpath = _write_selftest_fixture(root)
        issues, counts = validate_manifest(mpath, root)
        return (
            issues == []
            and counts == {
                "text_verified": 2,
                "image_sha_pinned": 1,
                "assumed": 1,
                "pending_archive": 1,
            }
        )


def _case_tampered_pdf_sha() -> bool:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def mut(_r: Path, m: dict[str, Any]) -> None:
            m["entries"][0]["source_sha256"] = "0" * 64

        issues, _ = validate_manifest(_write_selftest_fixture(root, mut), root)
        return any("SHA-256 mismatch" in i and "pdf_ok" in i for i in issues)


def _case_mutated_digit_quote() -> bool:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def mut(_r: Path, m: dict[str, Any]) -> None:
            m["entries"][0]["verbatim_quote"] = "48.43%"

        issues, _ = validate_manifest(_write_selftest_fixture(root, mut), root)
        return any("verbatim_quote not found" in i and "48.43%" in i for i in issues)


def _case_spa_empty_html() -> bool:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def mut(r: Path, m: dict[str, Any]) -> None:
            spa = b"<html><body><div id='app'></div><script>" + b"x" * 2000 + b"</script></body></html>"
            (r / "raw" / "notice.html").write_bytes(spa)
            m["entries"][1]["source_sha256"] = sha256_file(str(r / "raw" / "notice.html"))

        issues, _ = validate_manifest(_write_selftest_fixture(root, mut), root)
        return any("SPA empty shell" in i for i in issues)


def _case_leaked_abs_path() -> bool:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def mut(_r: Path, m: dict[str, Any]) -> None:
            m["entries"][3]["note"] = "Previously seen under /tmp/cache/foo.pdf"

        issues_tmp, _ = validate_manifest(_write_selftest_fixture(root, mut), root)
        if not any("forbidden absolute path" in i for i in issues_tmp):
            return False

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def mut2(_r: Path, m: dict[str, Any]) -> None:
            m["entries"][3]["note"] = "Do not leak /home/user/.t3/scratch paths"

        issues_t3, _ = validate_manifest(_write_selftest_fixture(root, mut2), root)
        return any("forbidden absolute path" in i for i in issues_t3)


def _case_unregistered_stray_file() -> bool:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def mut(r: Path, _m: dict[str, Any]) -> None:
            (r / "raw" / "stray_tmp.pdf").write_bytes(b"stray")

        issues, _ = validate_manifest(_write_selftest_fixture(root, mut), root)
        return any("unregistered stray file" in i and "stray_tmp.pdf" in i for i in issues)


def _case_image_sha_mismatch() -> bool:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def mut(_r: Path, m: dict[str, Any]) -> None:
            m["entries"][2]["source_sha256"] = "f" * 64

        issues, _ = validate_manifest(_write_selftest_fixture(root, mut), root)
        return any("SHA-256 mismatch" in i and "png_ok" in i for i in issues)


def _case_pending_with_fake_sha() -> bool:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def mut(_r: Path, m: dict[str, Any]) -> None:
            m["entries"][3]["source_sha256"] = "a" * 64

        issues, _ = validate_manifest(_write_selftest_fixture(root, mut), root)
        return any("pending_archive must have source_sha256=null" in i for i in issues)


def _cases() -> list[tuple[str, object]]:
    return [
        ("clean.all_tiers_and_separate_counts", _case_clean_all_tiers),
        ("★ pdf.tampered_sha_caught", _case_tampered_pdf_sha),
        ("★ pdf.mutated_digit_quote_caught", _case_mutated_digit_quote),
        ("★ html.spa_empty_shell_caught", _case_spa_empty_html),
        ("★ manifest.leaked_abs_path_caught", _case_leaked_abs_path),
        ("★ raw.unregistered_stray_file_caught", _case_unregistered_stray_file),
        ("★ png.image_sha_mismatch_caught", _case_image_sha_mismatch),
        ("★ pending.fake_sha_caught", _case_pending_with_fake_sha),
    ]


def _bucket_line(counts: dict[str, int]) -> str:
    return (
        f"text_verified={counts['text_verified']} "
        f"image_sha_pinned={counts['image_sha_pinned']} "
        f"assumed={counts['assumed']} "
        f"pending_archive={counts['pending_archive']}"
    )


def run(argv: list[str]) -> int:
    if argv:
        print("Usage: check_raw_sources.py [--selftest]", file=sys.stderr)
        return 2
    issues, counts = validate_manifest(MANIFEST_PATH, PAPER_ROOT)
    summary = _bucket_line(counts)
    return finish(
        "check_raw_sources",
        issues,
        f"raw sources ok ({summary})",
    )


GATE = meta(
    "Primary-source binding gate",
    "verify raw/ SHA-256 hashes, exact normalized quotes (pdf/html), pinned PNG hashes, no leaked abs paths, and no stray files",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_raw_sources", _cases, run))
