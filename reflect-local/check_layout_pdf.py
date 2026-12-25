#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self-proving PDF layout QA gate for blank, orphan, split-ref, page-count, and DPI checks."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import pymupdf

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = Path(os.path.dirname(THIS_DIR))
sys.path.insert(0, str(REPO_ROOT / "zreflect"))
sys.path.insert(0, str(REPO_ROOT / "tools"))

from gate import finish, main_selftest_or, meta  # noqa: E402
from workspace import paper_dir  # noqa: E402

PAPER_ROOT = paper_dir(REPO_ROOT)
RULES = json.loads((Path(THIS_DIR) / "paper_rules.json").read_text(encoding="utf-8"))
PDF_PATH = PAPER_ROOT / f"{RULES['stem']}.pdf"
FACTS_PATH = REPO_ROOT / "FACTS.json"

HEADER_TEXT = str(RULES.get("header_text", ""))
BODY_START_IDX = 4  # PDF page 5+ (0-indexed); excludes cover, abstracts, and TOC
MIN_PAGE_CHARS = 30
MIN_BODY_CHARS = 250
MIN_IMAGE_PT = 25.0
MIN_IMAGE_DPI = 120.0

RE_PAGE_NUM = re.compile(r"^(?:\d+|[IVXLCDM]+)$")
RE_REF_ENTRY = re.compile(r"^\[\d+\]\s")
RE_APPA_HEADING = re.compile(r"^附录\s*A(?:\s|$)")
RE_APPB_HEADING = re.compile(r"^附录\s*B(?:\s|$)")
RE_TOC_LEADER = re.compile(r"[.…·]{2,}\s*\d+\s*$")
RE_TOC_ENTRY = re.compile(r"^(.*?)\s*[.…·]{2,}\s*([IVXLCDM]+|\d+)\s*$")


def _page_lines(page: pymupdf.Page) -> list[str]:
    return [ln.strip() for ln in page.get_text("text").splitlines() if ln.strip()]


def _all_pages_lines(doc: pymupdf.Document) -> list[list[str]]:
    return [_page_lines(page) for page in doc]


def _is_hf_line(line: str) -> bool:
    return line == HEADER_TEXT or bool(RE_PAGE_NUM.match(line))


def _strip_header_footer(lines: list[str]) -> list[str]:
    start = 0
    while start < len(lines) and _is_hf_line(lines[start]):
        start += 1
    end = len(lines)
    while end > start and _is_hf_line(lines[end - 1]):
        end -= 1
    return lines[start:end]


def _non_ws_len(lines: list[str]) -> int:
    return sum(len("".join(ln.split())) for ln in lines)


def _is_heading(line: str, pattern: re.Pattern[str]) -> bool:
    return bool(pattern.match(line)) and not RE_TOC_LEADER.search(line)


def _find_page_index(
    pages_lines: list[list[str]],
    predicate: Callable[[str], bool],
    start_idx: int = 0,
) -> int | None:
    for idx in range(start_idx, len(pages_lines)):
        if any(predicate(ln) for ln in pages_lines[idx]):
            return idx
    return None


def _drawn_images(page: pymupdf.Page) -> list[dict]:
    out: list[dict] = []
    for info in page.get_image_info():
        x0, y0, x1, y1 = info["bbox"]
        if x1 > x0 and y1 > y0:
            out.append(info)
    return out


def _extract_hf_page_num(lines: list[str]) -> str | None:
    i = 0
    while i < len(lines) and _is_hf_line(lines[i]):
        if RE_PAGE_NUM.match(lines[i]):
            return lines[i]
        i += 1
    j = len(lines) - 1
    while j >= i and _is_hf_line(lines[j]):
        if RE_PAGE_NUM.match(lines[j]):
            return lines[j]
        j -= 1
    return None


def _check_front_pages(pages_lines: list[list[str]]) -> list[str]:
    issues: list[str] = []
    p1_num = _extract_hf_page_num(pages_lines[0])
    if p1_num is not None:
        issues.append(f"p1: cover page must be unnumbered, found {p1_num!r}")
    expected_pages = [
        (1, "I", "摘要"),
        (2, "II", "Abstract"),
        (3, "III", "目录"),
        (4, "1", "第1章"),
    ]
    for idx, exp_num, exp_label in expected_pages:
        got_num = _extract_hf_page_num(pages_lines[idx])
        if got_num != exp_num:
            issues.append(
                f"p{idx + 1} ({exp_label}): expected page number {exp_num!r}, got {got_num!r}"
            )
        joined = "".join("".join(ln.split()) for ln in _strip_header_footer(pages_lines[idx]))
        if exp_label not in joined:
            issues.append(f"p{idx + 1}: expected heading marker {exp_label!r} on page")
    return issues


def _join_toc_lines(lines: list[str]) -> list[str]:
    merged: list[str] = []
    for ln in lines:
        if (
            merged
            and "".join(merged[-1].split()) != "目录"
            and not RE_TOC_ENTRY.match(merged[-1])
        ):
            merged[-1] = merged[-1] + ln
        else:
            merged.append(ln)
    return merged


def _check_toc_entries(toc_lines: list[str]) -> list[str]:
    toc_map: dict[str, str] = {}
    for ln in _join_toc_lines(_strip_header_footer(toc_lines)):
        m = RE_TOC_ENTRY.match(ln)
        if m:
            toc_map["".join(m.group(1).split())] = m.group(2)
    issues = [
        f"p4 TOC {key!r}: expected {exp_pg!r}, got {toc_map.get(key)!r}"
        for key, exp_pg in [("摘要", "I"), ("Abstract", "II"), ("目录", "III")]
        if toc_map.get(key) != exp_pg
    ]
    ch1_pg = next((v for k, v in toc_map.items() if k.startswith("第1章")), None)
    if ch1_pg != "1":
        issues.append(f"p4 TOC '第1章*': expected '1', got {ch1_pg!r} (parsed={toc_map!r})")
    return issues


def check_front_matter_numbering(doc: pymupdf.Document) -> list[str]:
    if len(doc) < 5:
        return [f"expected >=5 pages for front-matter numbering check, got {len(doc)}"]
    pages_lines = _all_pages_lines(doc)
    return _check_front_pages(pages_lines) + _check_toc_entries(pages_lines[3])


def check_no_blank_pages(doc: pymupdf.Document) -> list[str]:
    issues: list[str] = []
    for idx, page in enumerate(doc):
        nchars = len("".join(page.get_text("text").split()))
        nimgs = len(_drawn_images(page))
        if nchars < MIN_PAGE_CHARS and nimgs < 1:
            issues.append(f"p{idx + 1}: blank page (non-ws chars={nchars}, drawn images={nimgs})")
    return issues


def check_no_orphan_pages(doc: pymupdf.Document) -> list[str]:
    pages_lines = _all_pages_lines(doc)
    appb_idx = _find_page_index(
        pages_lines,
        lambda ln: _is_heading(ln, RE_APPB_HEADING),
        start_idx=BODY_START_IDX,
    )
    end_idx = len(doc) if appb_idx is None else appb_idx
    issues: list[str] = []
    for idx in range(BODY_START_IDX, end_idx):
        body_chars = _non_ws_len(_strip_header_footer(pages_lines[idx]))
        if body_chars < MIN_BODY_CHARS:
            issues.append(
                f"p{idx + 1}: orphan body page (non-ws chars={body_chars} < {MIN_BODY_CHARS})"
            )
    return issues


def check_no_split_refs(doc: pymupdf.Document) -> list[str]:
    pages_lines = _all_pages_lines(doc)
    ref_start = _find_page_index(pages_lines, lambda ln: "".join(ln.split()) == "参考文献")
    if ref_start is None:
        return ["missing '参考文献' heading page"]
    appa_idx = _find_page_index(
        pages_lines,
        lambda ln: _is_heading(ln, RE_APPA_HEADING),
        start_idx=ref_start + 1,
    )
    end_idx = len(doc) if appa_idx is None else appa_idx
    issues: list[str] = []
    for idx in range(ref_start + 1, end_idx):
        body = _strip_header_footer(pages_lines[idx])
        if body and not RE_REF_ENTRY.match(body[0]):
            issues.append(f"p{idx + 1}: split bibliography entry starts with {body[0][:40]!r}")
    return issues


def check_page_count_matches_facts(
    doc: pymupdf.Document,
    facts_path: Path | None = FACTS_PATH,
) -> list[str]:
    if facts_path is None or not facts_path.is_file():
        return []
    try:
        data = json.loads(facts_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"unreadable FACTS.json ({facts_path.name}): {exc}"]
    expected = data.get("facts", {}).get("docx_pages", {}).get("value")
    if not isinstance(expected, int) or isinstance(expected, bool):
        return ["FACTS.json missing integer facts.docx_pages.value"]
    if len(doc) != expected:
        return [f"PDF page count={len(doc)} != FACTS docx_pages={expected}"]
    return []


def _image_dpi_issue(page_num: int, info: dict) -> str | None:
    x0, y0, x1, y1 = info["bbox"]
    rect_w, rect_h = x1 - x0, y1 - y0
    if rect_w < MIN_IMAGE_PT or rect_h < MIN_IMAGE_PT:
        return None
    img_w = int(info.get("width", 0))
    img_h = int(info.get("height", 0))
    dpi_x = img_w / (rect_w / 72.0)
    dpi_y = img_h / (rect_h / 72.0)
    if dpi_x < MIN_IMAGE_DPI or dpi_y < MIN_IMAGE_DPI:
        return (
            f"p{page_num}: low-DPI image {img_w}x{img_h}px at {rect_w:.1f}x{rect_h:.1f}pt "
            f"(effective {dpi_x:.1f}x{dpi_y:.1f} DPI < {MIN_IMAGE_DPI:.0f})"
        )
    return None


def check_image_dpi(doc: pymupdf.Document) -> list[str]:
    issues: list[str] = []
    for idx, page in enumerate(doc):
        if idx == 0:
            continue
        for info in _drawn_images(page):
            msg = _image_dpi_issue(idx + 1, info)
            if msg is not None:
                issues.append(msg)
    return issues


def collect_issues(
    pdf_path: Path = PDF_PATH,
    facts_path: Path | None = FACTS_PATH,
) -> tuple[list[str], int]:
    if not pdf_path.is_file():
        return [f"missing pdf: {pdf_path.name}"], 0
    with pymupdf.open(pdf_path) as doc:
        issues: list[str] = []
        issues.extend(check_front_matter_numbering(doc))
        issues.extend(check_no_blank_pages(doc))
        issues.extend(check_no_orphan_pages(doc))
        issues.extend(check_no_split_refs(doc))
        issues.extend(check_page_count_matches_facts(doc, facts_path))
        issues.extend(check_image_dpi(doc))
        return issues, len(doc)


def _add_text_page(doc: pymupdf.Document, lines: list[str]) -> pymupdf.Page:
    page = doc.new_page(width=595, height=842)
    y = 60.0
    for ln in lines:
        page.insert_text((50, y), ln, fontname="china-s", fontsize=10)
        y += 14.0
    return page


def _png_bytes(width: int, height: int) -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.clear_with(200)
    return pix.tobytes("png")


def _build_clean_doc() -> pymupdf.Document:
    filler = ["正文测试段落内容足够长以通过孤页阈值校验。" for _ in range(15)]
    doc = pymupdf.open()
    cover = _add_text_page(doc, ["电气工程前沿技术专题课程报告", "绿电直连数据中心容量结算研究" * 2])
    cover.insert_image(pymupdf.Rect(50, 120, 250, 220), stream=_png_bytes(100, 50))  # cover exempt
    _add_text_page(doc, [HEADER_TEXT, "I", "摘要", *["中文摘要正文测试内容。" for _ in range(4)]])
    _add_text_page(doc, [HEADER_TEXT, "II", "Abstract", *["summary text line" for _ in range(4)]])
    _add_text_page(
        doc,
        [
            HEADER_TEXT,
            "III",
            "目 录",
            "摘要............I",
            "Abstract............II",
            "目 录............III",
            "第1章 示例章节............1",
            "附录A 可复现参数............4",
            "附录B 核心代码............5",
        ],
    )
    body = _add_text_page(doc, [HEADER_TEXT, "1", "第1章 示例章节", *filler])
    body.insert_image(pymupdf.Rect(350, 150, 446, 246), stream=_png_bytes(400, 400))  # 300 DPI
    _add_text_page(
        doc,
        [HEADER_TEXT, "2", "参考文献", *["[1] 示例文献条目完整测试内容。" for _ in range(16)]],
    )
    _add_text_page(
        doc,
        [HEADER_TEXT, "3", *["[2] 完整参考文献条目起始内容。" for _ in range(16)]],
    )
    _add_text_page(doc, [HEADER_TEXT, "4", "附录A 可复现计算规范", *filler])
    _add_text_page(doc, [HEADER_TEXT, "5", "附录B 核心代码", "short appendix B"])
    return doc


def _case_clean_ok() -> bool:
    with _build_clean_doc() as doc:
        return (
            not check_front_matter_numbering(doc)
            and not check_no_blank_pages(doc)
            and not check_no_orphan_pages(doc)
            and not check_no_split_refs(doc)
            and not check_page_count_matches_facts(doc, None)
            and not check_image_dpi(doc)
        )


def _case_cover_numbered() -> bool:
    with _build_clean_doc() as doc:
        doc[0].insert_text((290, 810), "I", fontname="china-s", fontsize=10)
        return any("cover page must be unnumbered" in x for x in check_front_matter_numbering(doc))


def _case_abstract_not_roman_i() -> bool:
    with _build_clean_doc() as doc:
        doc.delete_page(1)
        _add_text_page(doc, [HEADER_TEXT, "II", "摘要", "中文摘要正文测试内容。"])
        doc.move_page(len(doc) - 1, 1)
        return any("p2 (摘要)" in x for x in check_front_matter_numbering(doc))


def _case_toc_stale_page() -> bool:
    with _build_clean_doc() as doc:
        doc.delete_page(3)
        _add_text_page(
            doc,
            [
                HEADER_TEXT,
                "III",
                "目 录",
                "摘要............II",
                "Abstract............III",
                "目 录............IV",
                "第1章 示例章节............1",
            ],
        )
        doc.move_page(len(doc) - 1, 3)
        issues = check_front_matter_numbering(doc)
        return any("p4 TOC '摘要'" in x for x in issues) and any("p4 TOC '目录'" in x for x in issues)


def _case_blank_page() -> bool:
    with pymupdf.open() as doc:
        _add_text_page(
            doc,
            ["有内容的页面内容明显超过三十个非空白字符用于对照测试。", "补充第二行文本确保字符数充足。"],
        )
        doc.new_page(width=595, height=842)
        return len(check_no_blank_pages(doc)) == 1


def _case_orphan_body_page() -> bool:
    with _build_clean_doc() as doc:
        doc.delete_page(4)
        _add_text_page(doc, [HEADER_TEXT, "1", "short orphan"])
        doc.move_page(len(doc) - 1, 4)
        return len(check_no_orphan_pages(doc)) == 1


def _case_split_ref() -> bool:
    with _build_clean_doc() as doc:
        doc.delete_page(6)
        _add_text_page(doc, [HEADER_TEXT, "3", "https://example.org/continued-entry"])
        # Move split ref page back before Appendix A (index 6)
        doc.move_page(len(doc) - 1, 6)
        return len(check_no_split_refs(doc)) == 1


def _case_page_count_drift() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        facts_p = Path(tmp) / "FACTS.json"
        facts_p.write_text(json.dumps({"facts": {"docx_pages": {"value": 99}}}), encoding="utf-8")
        with _build_clean_doc() as doc:
            return len(check_page_count_matches_facts(doc, facts_p)) == 1


def _case_low_dpi_image() -> bool:
    with _build_clean_doc() as doc:
        doc[4].insert_image(pymupdf.Rect(200, 150, 344, 294), stream=_png_bytes(100, 100))  # 50 DPI
        return len(check_image_dpi(doc)) == 1


def _cases() -> list[tuple[str, Callable[[], bool]]]:
    return [
        ("layout.clean_ok", _case_clean_ok),
        ("★ layout.cover_numbered_caught", _case_cover_numbered),
        ("★ layout.abstract_not_roman_i_caught", _case_abstract_not_roman_i),
        ("★ layout.toc_stale_page_caught", _case_toc_stale_page),
        ("★ layout.blank_page_caught", _case_blank_page),
        ("★ layout.orphan_body_page_caught", _case_orphan_body_page),
        ("★ layout.split_ref_caught", _case_split_ref),
        ("★ layout.page_count_drift_caught", _case_page_count_drift),
        ("★ layout.low_dpi_image_caught", _case_low_dpi_image),
    ]


def run(argv: list[str]) -> int:
    if argv:
        print("Usage: check_layout_pdf.py [--selftest]", file=sys.stderr)
        return 2
    issues, page_count = collect_issues()
    return finish(
        "check_layout_pdf",
        issues,
        f"pdf layout ok ({page_count} pages; front I-III pinned, no blank/orphan/split-ref/drift/low-dpi)",
    )


GATE = meta(
    "PDF layout QA gate",
    "verify cover unnumbered + Abstract=I/EN=II/TOC=III/Ch1=1 (and TOC labels), no blank/orphan pages, no split bibliography entries, exact page count vs FACTS.json, and >=120 DPI embedded images",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_layout_pdf", _cases, run))
