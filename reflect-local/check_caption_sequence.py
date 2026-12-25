#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self-proving gate checking figure/table/equation caption continuity and cross-references."""

from __future__ import annotations

import json
import os
import re
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.etree import ElementTree as ET

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = Path(os.path.dirname(THIS_DIR))
sys.path.insert(0, str(REPO_ROOT / "zreflect"))
sys.path.insert(0, str(REPO_ROOT / "tools"))

from gate import finish, main_selftest_or, meta  # noqa: E402
from workspace import paper_dir  # noqa: E402

PAPER_ROOT = paper_dir(REPO_ROOT)
RULES = json.loads((Path(THIS_DIR) / "paper_rules.json").read_text(encoding="utf-8"))
DEFAULT_DOCX = PAPER_ROOT / f"{RULES['stem']}.docx"

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"

RE_FIG_CAP = re.compile(r"^图\s*(\d+)-(\d+)([a-z]?)(?=\s|$|[^\dA-Za-z])")
RE_TBL_CAP = re.compile(r"^表\s*(\d+)-(\d+)([a-z]?)(?=\s|$|[^\dA-Za-z])")
RE_EQ_NUM = re.compile(r"[（(]\s*(\d+)-(\d+)([a-z]?)\s*[）)]")
RE_FIG_REF = re.compile(r"图\s*(\d+-\d+[a-z]?)")
RE_TBL_REF = re.compile(r"表\s*(\d+-\d+[a-z]?)")
RE_EQ_REF = re.compile(r"式[（(]\s*(\d+-\d+[a-z]?)\s*[）)]")


def _style_map(styles_xml: ET.Element) -> dict[str, str]:
    out: dict[str, str] = {}
    for st in styles_xml.iter(f"{W_NS}style"):
        sid = st.get(f"{W_NS}styleId") or ""
        nm_el = st.find(f"{W_NS}name")
        out[sid] = (nm_el.get(f"{W_NS}val") if nm_el is not None else sid) or sid
    return out


def _para_style(p: ET.Element, smap: dict[str, str]) -> str:
    ppr = p.find(f"{W_NS}pPr")
    ps = ppr.find(f"{W_NS}pStyle") if ppr is not None else None
    if ps is None:
        return "Normal"
    sid = ps.get(f"{W_NS}val") or "Normal"
    return smap.get(sid, sid)


def _para_text(p: ET.Element) -> str:
    return "".join(t.text or "" for t in p.iter(f"{W_NS}t"))


def _check_seq(kind: str, entries: list[tuple[int, int, str]]) -> list[str]:
    by_ch: dict[int, list[tuple[int, str]]] = {}
    for ch, num, suf in entries:
        by_ch.setdefault(ch, []).append((num, suf))
    issues: list[str] = []
    for ch in sorted(by_ch):
        issues.extend(_check_chapter_seq(kind, ch, by_ch[ch]))
    return issues


def _check_chapter_seq(kind: str, ch: int, seq: list[tuple[int, str]]) -> list[str]:
    issues: list[str] = []
    seen: set[str] = set()
    prev_base = 0
    for num, suf in seq:
        lbl = f"{kind}{ch}-{num}{suf}"
        if lbl in seen:
            issues.append(f"duplicate {lbl}")
        seen.add(lbl)
        if prev_base == 0 and num != 1:
            issues.append(f"{kind} chapter {ch} starts at {num} (expected 1): {lbl}")
        elif num < prev_base:
            issues.append(f"{kind} out-of-order: {lbl} after {ch}-{prev_base}")
        elif num > prev_base + 1:
            issues.append(f"{kind} numbering gap: {lbl} (missing {ch}-{prev_base + 1})")
        prev_base = max(prev_base, num)
    return issues


def _collect_eqs(doc_xml: ET.Element) -> list[tuple[int, int, str]]:
    eqs: list[tuple[int, int, str]] = []
    seen_p: set[ET.Element] = set()
    for tr in doc_xml.iter(f"{W_NS}tr"):
        if tr.find(f".//{M_NS}oMathPara") is None:
            continue
        seen_p.update(tr.iter(f"{W_NS}p"))
        row_txt = "".join(t.text or "" for t in tr.iter(f"{W_NS}t"))
        for me in RE_EQ_NUM.finditer(row_txt):
            eqs.append((int(me.group(1)), int(me.group(2)), me.group(3)))
    for p in doc_xml.iter(f"{W_NS}p"):
        if p in seen_p or p.find(f".//{M_NS}oMathPara") is None:
            continue
        for me in RE_EQ_NUM.finditer(_para_text(p)):
            eqs.append((int(me.group(1)), int(me.group(2)), me.group(3)))
    return eqs


def _collect_captions(doc_xml: ET.Element, smap: dict[str, str]) -> tuple[
    list[tuple[int, int, str]],
    list[tuple[int, int, str]],
    list[tuple[int, int, str]],
]:
    figs: list[tuple[int, int, str]] = []
    tbls: list[tuple[int, int, str]] = []
    for p in doc_xml.iter(f"{W_NS}p"):
        if _para_style(p, smap) != "图表题注":
            continue
        txt = _para_text(p).strip()
        mf = RE_FIG_CAP.match(txt)
        mt = RE_TBL_CAP.match(txt)
        if mf:
            figs.append((int(mf.group(1)), int(mf.group(2)), mf.group(3)))
        elif mt:
            tbls.append((int(mt.group(1)), int(mt.group(2)), mt.group(3)))
    return figs, tbls, _collect_eqs(doc_xml)


def _label_set(entries: list[tuple[int, int, str]]) -> set[str]:
    out = {f"{ch}-{num}{suf}" for ch, num, suf in entries}
    out.update(f"{ch}-{num}" for ch, num, _ in entries)
    return out


def _xref_hits(idx: int, txt: str, targets: tuple[tuple[str, str, re.Pattern[str], set[str]], ...]) -> list[str]:
    hits: list[str] = []
    for kind, suffix, rx, valid in targets:
        for m in rx.finditer(txt):
            if m.group(1) not in valid:
                hits.append(f"P{idx} dangling {kind} ref: {kind}{m.group(1)}{suffix}")
    return hits


def _check_xrefs(
    doc_xml: ET.Element,
    smap: dict[str, str],
    fig_set: set[str],
    tbl_set: set[str],
    eq_set: set[str],
    figs: list[tuple[int, int, str]],
    tbls: list[tuple[int, int, str]],
) -> list[str]:
    targets = (
        ("图", "", RE_FIG_REF, fig_set),
        ("表", "", RE_TBL_REF, tbl_set),
        ("式（", "）", RE_EQ_REF, eq_set),
    )
    issues: list[str] = []
    seen_fig: set[str] = set()
    seen_tbl: set[str] = set()
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        style = _para_style(p, smap)
        if style in ("参考文献", "图表题注"):
            continue
        txt = _para_text(p)
        issues.extend(_xref_hits(idx, txt, targets))
        if style != "图表注释":
            seen_fig.update(m.group(1) for m in RE_FIG_REF.finditer(txt))
            seen_tbl.update(m.group(1) for m in RE_TBL_REF.finditer(txt))
    for ch, num, suf in figs:
        lbl = f"{ch}-{num}{suf}"
        if lbl not in seen_fig:
            issues.append(f"unreferenced caption: 图{lbl}")
    for ch, num, suf in tbls:
        lbl = f"{ch}-{num}{suf}"
        if lbl not in seen_tbl:
            issues.append(f"unreferenced caption: 表{lbl}")
    return issues


def check_caption_sequence(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    smap = _style_map(styles_xml)
    figs, tbls, eqs = _collect_captions(doc_xml, smap)
    issues: list[str] = []
    issues.extend(_check_seq("图", figs))
    issues.extend(_check_seq("表", tbls))
    issues.extend(_check_seq("式", eqs))
    issues.extend(
        _check_xrefs(doc_xml, smap, _label_set(figs), _label_set(tbls), _label_set(eqs), figs, tbls)
    )
    return issues


def collect_issues(docx_path: Path = DEFAULT_DOCX) -> list[str]:
    if not docx_path.is_file():
        return [f"missing docx: {docx_path.name}"]
    with zipfile.ZipFile(docx_path) as zf:
        doc_xml = ET.fromstring(zf.read("word/document.xml"))
        styles_xml = ET.fromstring(zf.read("word/styles.xml"))
    return check_caption_sequence(doc_xml, styles_xml)


def _mk_styles() -> ET.Element:
    return ET.fromstring(
        f'<w:styles xmlns:w="{W_NS[1:-1]}">'
        '<w:style w:type="paragraph" w:styleId="cap"><w:name w:val="图表题注"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="body"><w:name w:val="正文段落"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="note"><w:name w:val="图表注释"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="ref"><w:name w:val="参考文献"/></w:style>'
        "</w:styles>"
    )


def _mk_doc(inner: str) -> ET.Element:
    return ET.fromstring(
        f'<w:document xmlns:w="{W_NS[1:-1]}" xmlns:m="{M_NS[1:-1]}"><w:body>{inner}</w:body></w:document>'
    )


def _cases() -> list[tuple[str, Callable[[], bool]]]:
    st = _mk_styles()
    clean = (
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>图4-1 测试</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>图4-2 测试</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表5-1 主表</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表5-1b 附表</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表5-2 二表</w:t></w:r></w:p>'
        '<w:p><m:oMathPara><m:oMath><m:r><m:t>x=1</m:t></m:r></m:oMath></m:oMathPara><w:r><w:t>（3-1）</w:t></w:r></w:p>'
        '<w:p><m:oMathPara><m:oMath><m:r><m:t>y=2</m:t></m:r></m:oMath></m:oMathPara><w:r><w:t>（3-2）</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="body"/></w:pPr><w:r><w:t>见图4-1、图4-2、表5-1、表5-1b、表5-2和式（3-2）。</w:t></w:r></w:p>'
    )
    fig_gap = (
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>图4-1 a</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>图4-3 b</w:t></w:r></w:p>'
    )
    tbl_gap = (
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表4-3 a</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表4-5 b</w:t></w:r></w:p>'
    )
    tbl_dup = (
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表3-1 a</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表3-1 b</w:t></w:r></w:p>'
    )
    eq_gap = (
        '<w:p><m:oMathPara><m:oMath><m:r><m:t>x=1</m:t></m:r></m:oMath></m:oMathPara><w:r><w:t>（3-1）</w:t></w:r></w:p>'
        '<w:p><m:oMathPara><m:oMath><m:r><m:t>x=3</m:t></m:r></m:oMath></m:oMathPara><w:r><w:t>（3-3）</w:t></w:r></w:p>'
    )
    dangling = (
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>图4-1 a</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="body"/></w:pPr><w:r><w:t>见图4-2与表9-9。</w:t></w:r></w:p>'
    )
    unref = (
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>图4-1 a</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表5-1 b</w:t></w:r></w:p>'
    )
    note_only = (
        '<w:p><w:pPr><w:pStyle w:val="cap"/></w:pPr><w:r><w:t>表4-6 a</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="note"/></w:pPr><w:r><w:t>注：见表4-6。</w:t></w:r></w:p>'
    )
    return [
        ("caption.clean_pass", lambda: check_caption_sequence(_mk_doc(clean), st) == []),
        ("★ caption.fig_gap_caught", lambda: any("missing 4-2" in i for i in check_caption_sequence(_mk_doc(fig_gap), st))),
        ("★ caption.tbl_gap_and_start_caught", lambda: len([i for i in check_caption_sequence(_mk_doc(tbl_gap), st) if "unreferenced" not in i]) == 2),
        ("★ caption.tbl_dup_caught", lambda: any("duplicate 表3-1" in i for i in check_caption_sequence(_mk_doc(tbl_dup), st))),
        ("★ caption.eq_gap_caught", lambda: any("missing 3-2" in i for i in check_caption_sequence(_mk_doc(eq_gap), st))),
        ("★ caption.dangling_xref_caught", lambda: len([i for i in check_caption_sequence(_mk_doc(dangling), st) if "dangling" in i]) == 2),
        ("★ caption.unreferenced_caught", lambda: len(check_caption_sequence(_mk_doc(unref), st)) == 2),
        ("★ caption.note_only_unreferenced_caught", lambda: any("unreferenced caption: 表4-6" in i for i in check_caption_sequence(_mk_doc(note_only), st))),
    ]


def run(argv: list[str]) -> int:
    docx = DEFAULT_DOCX
    if len(argv) == 2 and argv[0] == "--docx":
        docx = Path(argv[1])
    elif argv:
        print("Usage: check_caption_sequence.py [--docx PATH] [--selftest]", file=sys.stderr)
        return 2
    issues = collect_issues(docx)
    return finish(
        "check_caption_sequence",
        issues,
        f"caption & xref sequence ok ({docx.name})",
    )


GATE = meta(
    "Caption sequence gate",
    "verify figure/table/equation numbering is contiguous per chapter (no gaps/duplicates) and prose cross-refs point to real captions",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_caption_sequence", _cases, run))
