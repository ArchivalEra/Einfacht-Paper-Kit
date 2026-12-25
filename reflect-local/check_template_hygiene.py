#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self-proving gate locking GB/T SI unit spacing and source .doc template hygiene."""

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
WP_NS = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
M_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"

PROSE_STYLES = ("正文段落", "摘要正文", "图表题注", "图表注释")
RE_INVIS = re.compile(r"[\u00a0\u2000-\u200f\u202f\u205f\u2060\u3000\ufeff]")
RE_UNI_SUP = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]")
RE_HALF_EQ = re.compile(r"式\(\d+-\d+\)")
RE_URL_OR_FILE = re.compile(
    r"(?:https?://\S+|\b[\w./-]+\.(?:csv|txt|py|m|pdf|docx|tar|gz|zip|json|png)\b)"
)
_SI_MULTI = r"(?:kV|MW|GW|MVA|kVA|Mvar|Gvar|kWh|MWh|GWh|TWh|kA|Hz|ms|min|cm|mm|km|℃|pu|μs|mH|mF)"
_SI_ALL = r"(?:kV|MW|GW|MVA|kVA|Mvar|Gvar|kWh|MWh|GWh|TWh|kA|Hz|ms|min|cm|mm|km|℃|pu|μs|mH|mF|m²|m³|s|h|m|t)"
RE_MISS_SI = re.compile(rf"(?<![A-Za-z0-9/·\-_])(\d+(?:\.\d+)?)({_SI_MULTI})(?![A-Za-z0-9_])")
RE_MISS_SI_H = re.compile(r"(?<![A-Za-z0-9/·\-_])(\d+(?:\.\d+)?)(h|s)(?![A-Za-z0-9_=])")
RE_DBL_SI = re.compile(rf"(\d+(?:\.\d+)?)(?:[ ]{{2,}})({_SI_ALL})(?![A-Za-z0-9_])")
RE_BAD_PCT_SP = re.compile(r"\d[ ]+[%‰°]")
RE_ABS_LIST = re.compile(r"(?:（[1-9]）|\([1-9]\))")
RE_CONCL_LIST = re.compile(r"^(?:第[一二三四五六七八九十]+[，、]|（[1-9]）|\([1-9]\))")
RE_EN_PREFIX = re.compile(r"^[A-Za-z]")

CHECK_MODES = (
    "invisible",
    "si_spaces",
    "alignment",
    "styles",
    "eq_brackets",
    "unicode_sup",
    "images_width",
    "listing",
    "all",
)


def _style_maps(styles_xml: ET.Element) -> tuple[dict[str, str], dict[str, ET.Element]]:
    smap: dict[str, str] = {}
    by_name: dict[str, ET.Element] = {}
    for st in styles_xml.iter(f"{W_NS}style"):
        sid = st.get(f"{W_NS}styleId") or ""
        nm_el = st.find(f"{W_NS}name")
        nm = (nm_el.get(f"{W_NS}val") if nm_el is not None else sid) or sid
        smap[sid] = nm
        by_name[nm] = st
        by_name[nm.lower()] = st
    return smap, by_name


def _para_style(p: ET.Element, smap: dict[str, str]) -> str:
    ppr = p.find(f"{W_NS}pPr")
    ps = ppr.find(f"{W_NS}pStyle") if ppr is not None else None
    if ps is None:
        return "Normal"
    sid = ps.get(f"{W_NS}val") or "Normal"
    return smap.get(sid, sid)


def _para_text(p: ET.Element) -> str:
    return "".join(t.text or "" for t in p.iter(f"{W_NS}t"))


def _eff_align(p: ET.Element, sname: str, by_name: dict[str, ET.Element]) -> str:
    ppr = p.find(f"{W_NS}pPr")
    jc = ppr.find(f"{W_NS}jc") if ppr is not None else None
    if jc is not None and jc.get(f"{W_NS}val"):
        return jc.get(f"{W_NS}val") or "left"
    st = by_name.get(sname)
    sppr = st.find(f"{W_NS}pPr") if st is not None else None
    sjc = sppr.find(f"{W_NS}jc") if sppr is not None else None
    return (sjc.get(f"{W_NS}val") if sjc is not None else None) or "left"


def _int_attr(el: ET.Element | None, attr: str) -> int | None:
    if el is None:
        return None
    val = el.get(f"{W_NS}{attr}")
    return int(val) if val and val.lstrip("-").isdigit() else None


def _is_bold_el(rpr: ET.Element | None) -> bool:
    if rpr is None:
        return False
    b = rpr.find(f"{W_NS}b")
    return b is not None and b.get(f"{W_NS}val") not in ("0", "false")


def check_invisible(doc_xml: ET.Element) -> list[str]:
    issues: list[str] = []
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        raw = _para_text(p) + "".join(t.text or "" for t in p.iter(f"{M_NS}t"))
        hits = RE_INVIS.findall(raw)
        if hits:
            codes = ",".join(sorted({f"U+{ord(c):04X}" for c in hits}))
            issues.append(f"P{idx} has {len(hits)} invisible char(s): {codes}")
    return issues


def _scrub_code_tokens(text: str) -> str:
    return RE_URL_OR_FILE.sub(" ", text)


def _si_hits_in_text(text: str) -> list[str]:
    cleaned = _scrub_code_tokens(text)
    found: list[str] = []
    for m in RE_MISS_SI.finditer(cleaned):
        found.append(f"missing SI space: {m.group(0)!r}")
    for m in RE_MISS_SI_H.finditer(cleaned):
        found.append(f"missing SI space: {m.group(0)!r}")
    for m in RE_DBL_SI.finditer(cleaned):
        found.append(f"double SI space: {m.group(0)!r}")
    for m in RE_BAD_PCT_SP.finditer(cleaned):
        found.append(f"space before symbol: {m.group(0)!r}")
    return found


def check_si_spaces(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    smap, _ = _style_maps(styles_xml)
    issues: list[str] = []
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        sname = _para_style(p, smap)
        if sname not in PROSE_STYLES:
            continue
        for msg in _si_hits_in_text(_para_text(p)):
            issues.append(f"P{idx} ({sname}) {msg}")
    return issues


def _is_en_abstract_para(sname: str, txt: str) -> bool:
    return sname == "摘要正文" and len(txt) > 80 and bool(RE_EN_PREFIX.match(txt))


def check_alignment(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    smap, by_name = _style_maps(styles_xml)
    issues: list[str] = []
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        sname = _para_style(p, smap)
        txt = _para_text(p).strip()
        if not txt:
            continue
        need_left = (
            txt.startswith(("关键词：", "Keywords:", "Key words:"))
            or _is_en_abstract_para(sname, txt)
        )
        if not need_left:
            continue
        align = _eff_align(p, sname, by_name)
        if align != "left":
            issues.append(f"P{idx} ({sname}) align={align!r}, expected 'left': {txt[:28]!r}")
    return issues


def _check_style_ppr(name: str, ppr: ET.Element | None, spec: dict[str, object]) -> list[str]:
    issues: list[str] = []
    sp = ppr.find(f"{W_NS}spacing") if ppr is not None else None
    line_dxa = spec.get("line_dxa")
    if isinstance(line_dxa, int) and (sp is None or sp.get(f"{W_NS}lineRule") != "exact" or _int_attr(sp, "line") != line_dxa):
        issues.append(f"style {name!r} line != exact {line_dxa / 20:.1f} pt")
    ind = ppr.find(f"{W_NS}ind") if ppr is not None else None
    first_line = spec.get("first_line")
    if isinstance(first_line, int) and _int_attr(ind, "firstLine") != first_line:
        issues.append(f"style {name!r} firstLine != {first_line}")
    left_ind = spec.get("left_ind")
    if isinstance(left_ind, int) and (_int_attr(ind, "left") or 0) != left_ind:
        issues.append(f"style {name!r} left indent != {left_ind}")
    if spec.get("no_hanging") and (_int_attr(ind, "hanging") or 0) != 0:
        issues.append(f"style {name!r} has nonzero hanging indent")
    return issues


def _check_style_spec(by_name: dict[str, ET.Element], name: str, **spec: object) -> list[str]:
    st = by_name.get(name)
    if st is None:
        st = by_name.get(name.lower())
    if st is None:
        return [f"missing style: {name!r}"]
    ppr = st.find(f"{W_NS}pPr")
    rpr = st.find(f"{W_NS}rPr")
    issues = _check_style_ppr(name, ppr, spec)
    sz_half = spec.get("sz_half")
    if isinstance(sz_half, int) and _int_attr(rpr.find(f"{W_NS}sz") if rpr is not None else None, "val") != sz_half:
        issues.append(f"style {name!r} sz != {sz_half / 2:.1f} pt")
    bold = spec.get("bold")
    if isinstance(bold, bool) and _is_bold_el(rpr) != bold:
        issues.append(f"style {name!r} bold != {bold}")
    align = spec.get("align")
    jc = ppr.find(f"{W_NS}jc") if ppr is not None else None
    if isinstance(align, str) and ((jc.get(f"{W_NS}val") if jc is not None else None) or "left") != align:
        issues.append(f"style {name!r} align != {align!r}")
    return issues


def _check_para_line_overrides(doc_xml: ET.Element, smap: dict[str, str]) -> list[str]:
    issues: list[str] = []
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        sname = _para_style(p, smap)
        ppr = p.find(f"{W_NS}pPr")
        sp = ppr.find(f"{W_NS}spacing") if ppr is not None else None
        line_val = _int_attr(sp, "line")
        if sname == "正文段落" and line_val is not None and line_val < 440:
            issues.append(f"P{idx} (正文段落) line override {line_val / 20:.1f} pt < 22.0 pt")
        if sname == "参考文献" and line_val is not None and line_val != 400:
            issues.append(f"P{idx} (参考文献) line override {line_val / 20:.1f} pt != 20.0 pt")
        if idx < 45 and _para_text(p).strip() == "目录":
            issues.append(f"P{idx} TOC heading is '目录', expected '目 录'")
    return issues


def check_styles(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    smap, by_name = _style_maps(styles_xml)
    issues: list[str] = []
    issues.extend(_check_style_spec(by_name, "正文段落", sz_half=24, line_dxa=440, first_line=480))
    issues.extend(_check_style_spec(by_name, "参考文献", sz_half=21, line_dxa=400, no_hanging=True, align="left"))
    issues.extend(_check_style_spec(by_name, "heading 1", sz_half=32, bold=True))
    issues.extend(_check_style_spec(by_name, "heading 2", sz_half=30, bold=True))
    issues.extend(_check_style_spec(by_name, "heading 3", sz_half=28, bold=True))
    issues.extend(_check_style_spec(by_name, "目录-一级", sz_half=24, bold=True, line_dxa=400))
    issues.extend(_check_style_spec(by_name, "目录-二级", sz_half=24, bold=False, line_dxa=400, left_ind=480))
    issues.extend(_check_para_line_overrides(doc_xml, smap))
    return issues


def check_eq_brackets(doc_xml: ET.Element) -> list[str]:
    issues: list[str] = []
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        for m in RE_HALF_EQ.finditer(_para_text(p)):
            issues.append(f"P{idx} half-width equation ref: {m.group(0)!r} (use full-width '式（X-Y）')")
    return issues


def check_unicode_sup(doc_xml: ET.Element) -> list[str]:
    issues: list[str] = []
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        txt = _para_text(p)
        for m in RE_UNI_SUP.finditer(txt):
            ctx = txt[max(0, m.start() - 6) : min(len(txt), m.end() + 6)]
            issues.append(f"P{idx} Unicode superscript {m.group(0)!r} in {ctx!r}")
    return issues


def _printable_width_mm(doc_xml: ET.Element) -> float:
    widths: list[float] = []
    for sect in doc_xml.iter(f"{W_NS}sectPr"):
        pg_sz = sect.find(f"{W_NS}pgSz")
        pg_mar = sect.find(f"{W_NS}pgMar")
        w = _int_attr(pg_sz, "w")
        left = _int_attr(pg_mar, "left")
        right = _int_attr(pg_mar, "right")
        if w and left is not None and right is not None:
            widths.append((w - left - right) / 56.6929)
    return min(widths) if widths else 152.0


def check_images_width(doc_xml: ET.Element) -> list[str]:
    max_mm = _printable_width_mm(doc_xml)
    issues: list[str] = []
    for idx, ext in enumerate(doc_xml.iter(f"{WP_NS}extent"), 1):
        cx = ext.get("cx")
        w_mm = int(cx) / 36000.0 if cx and cx.isdigit() else 0.0
        if w_mm > max_mm + 0.05:
            issues.append(f"image #{idx} width {w_mm:.2f} mm > printable width {max_mm:.1f} mm")
    return issues


def check_listing(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    smap, _ = _style_maps(styles_xml)
    issues: list[str] = []
    in_concl = False
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        sname = _para_style(p, smap)
        txt = _para_text(p).strip()
        if sname.lower() == "heading 1":
            in_concl = "结论" in txt
        if sname == "摘要正文" and RE_ABS_LIST.search(txt):
            issues.append(f"P{idx} (摘要正文) uses checklist numbering")
        if in_concl and sname == "正文段落" and RE_CONCL_LIST.match(txt):
            issues.append(f"P{idx} (结论) starts with list marker: {txt[:20]!r}")
    return issues


def _load_xmls(docx_path: Path) -> tuple[ET.Element, ET.Element]:
    with zipfile.ZipFile(docx_path) as zf:
        return (
            ET.fromstring(zf.read("word/document.xml")),
            ET.fromstring(zf.read("word/styles.xml")),
        )


def _check_dispatch(doc_xml: ET.Element, styles_xml: ET.Element) -> dict[str, Callable[[], list[str]]]:
    return {
        "invisible": lambda: check_invisible(doc_xml),
        "si_spaces": lambda: check_si_spaces(doc_xml, styles_xml),
        "alignment": lambda: check_alignment(doc_xml, styles_xml),
        "styles": lambda: check_styles(doc_xml, styles_xml),
        "eq_brackets": lambda: check_eq_brackets(doc_xml),
        "unicode_sup": lambda: check_unicode_sup(doc_xml),
        "images_width": lambda: check_images_width(doc_xml),
        "listing": lambda: check_listing(doc_xml, styles_xml),
    }


def collect_issues(docx_path: Path = DEFAULT_DOCX, mode: str = "all") -> list[str]:
    if not docx_path.is_file():
        return [f"missing docx: {docx_path.name}"]
    doc_xml, styles_xml = _load_xmls(docx_path)
    dispatch = _check_dispatch(doc_xml, styles_xml)
    targets = tuple(k for k in CHECK_MODES if k != "all") if mode == "all" else (mode,)
    issues: list[str] = []
    for key in targets:
        issues.extend(dispatch[key]())
    return issues


def _mk_styles(
    body_line: int = 440,
    ref_line: int = 400,
    ref_hang: int = 0,
    toc_line: int = 400,
    h1_bold: bool = True,
) -> ET.Element:
    h1_b = "<w:b/>" if h1_bold else '<w:b w:val="0"/>'
    hang_attr = f' w:hanging="{ref_hang}"' if ref_hang else ""
    xml = f"""
    <w:styles xmlns:w="{W_NS[1:-1]}">
      <w:style w:type="paragraph" w:styleId="body"><w:name w:val="正文段落"/>
        <w:pPr><w:spacing w:line="{body_line}" w:lineRule="exact"/><w:ind w:firstLine="480"/></w:pPr>
        <w:rPr><w:sz w:val="24"/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="abs"><w:name w:val="摘要正文"/>
        <w:pPr><w:jc w:val="both"/><w:spacing w:line="400" w:lineRule="exact"/></w:pPr>
        <w:rPr><w:sz w:val="24"/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="ref"><w:name w:val="参考文献"/>
        <w:pPr><w:jc w:val="left"/><w:spacing w:line="{ref_line}" w:lineRule="exact"/><w:ind w:left="0"{hang_attr}/></w:pPr>
        <w:rPr><w:sz w:val="21"/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="h1"><w:name w:val="heading 1"/>
        <w:rPr>{h1_b}<w:sz w:val="32"/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="h2"><w:name w:val="heading 2"/>
        <w:rPr><w:b/><w:sz w:val="30"/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="h3"><w:name w:val="heading 3"/>
        <w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="t1"><w:name w:val="目录-一级"/>
        <w:pPr><w:spacing w:line="{toc_line}" w:lineRule="exact"/></w:pPr>
        <w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="t2"><w:name w:val="目录-二级"/>
        <w:pPr><w:spacing w:line="{toc_line}" w:lineRule="exact"/><w:ind w:left="480"/></w:pPr>
        <w:rPr><w:sz w:val="24"/></w:rPr></w:style>
    </w:styles>
    """
    return ET.fromstring(xml)


def _mk_doc(inner: str, text_w_dxa: int = 8617) -> ET.Element:
    sect = f'<w:sectPr><w:pgSz w:w="{text_w_dxa + 3288}"/><w:pgMar w:left="1701" w:right="1587"/></w:sectPr>'
    return ET.fromstring(
        f'<w:document xmlns:w="{W_NS[1:-1]}" xmlns:wp="{WP_NS[1:-1]}" xmlns:m="{M_NS[1:-1]}">'
        f"<w:body>{inner}{sect}</w:body></w:document>"
    )


def _cases() -> list[tuple[str, Callable[[], bool]]]:
    st_ok = _mk_styles()
    clean_body = (
        '<w:p><w:pPr><w:pStyle w:val="body"/></w:pPr><w:r><w:t>功率100 MW，时长8760 h，式（3-1），见file_15min.csv。</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:jc w:val="left"/></w:pPr><w:r><w:t>关键词：绿电；数据中心</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="abs"/><w:jc w:val="left"/></w:pPr><w:r><w:t>'
        'This report analyzes dual-path green power settlement and storage dispatch over a full year cleanly.'
        "</w:t></w:r></w:p>"
        '<w:p><w:r><w:t>目 录</w:t></w:r></w:p>'
        '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="5040000" cy="1800000"/></wp:inline></w:drawing></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="h1"/></w:pPr><w:r><w:t>第6章 结论</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="body"/></w:pPr><w:r><w:t>双路供电冗余与实际负荷率共同决定最优路径。</w:t></w:r></w:p>'
    )
    return [
        ("clean.all_pass", lambda: not check_invisible(_mk_doc(clean_body))
            and not check_si_spaces(_mk_doc(clean_body), st_ok)
            and not check_alignment(_mk_doc(clean_body), st_ok)
            and not check_styles(_mk_doc(clean_body), st_ok)
            and not check_eq_brackets(_mk_doc(clean_body))
            and not check_unicode_sup(_mk_doc(clean_body))
            and not check_images_width(_mk_doc(clean_body))
            and not check_listing(_mk_doc(clean_body), st_ok)),
        ("★ invisible.word_joiner", lambda: len(check_invisible(_mk_doc("<w:p><w:r><w:t>表1-1\u2060[1]</w:t></w:r></w:p>"))) == 1),
        ("★ si.missing_space", lambda: len(check_si_spaces(_mk_doc('<w:p><w:pPr><w:pStyle w:val="body"/></w:pPr><w:r><w:t>100MW和8760h</w:t></w:r></w:p>'), st_ok)) == 2),
        ("★ si.double_and_pct_space", lambda: len(check_si_spaces(_mk_doc('<w:p><w:pPr><w:pStyle w:val="body"/></w:pPr><w:r><w:t>100  MW与50 %</w:t></w:r></w:p>'), st_ok)) == 2),
        ("★ align.kw_justified", lambda: len(check_alignment(_mk_doc('<w:p><w:pPr><w:jc w:val="both"/></w:pPr><w:r><w:t>Keywords: power, grid</w:t></w:r></w:p>'), st_ok)) == 1),
        ("★ styles.bad_ref_and_body", lambda: len(check_styles(_mk_doc('<w:p><w:r><w:t>目录</w:t></w:r></w:p>'), _mk_styles(body_line=400, ref_line=340, ref_hang=400, h1_bold=False))) >= 5),
        ("★ eq.half_width_caught", lambda: len(check_eq_brackets(_mk_doc("<w:p><w:r><w:t>按式(3-3)计算</w:t></w:r></w:p>"))) == 1),
        ("★ unicode_sup.caught", lambda: len(check_unicode_sup(_mk_doc("<w:p><w:r><w:t>700 W/m²与R²</w:t></w:r></w:p>"))) == 2),
        ("★ image.overflow_caught", lambda: len(check_images_width(_mk_doc('<w:p><w:r><w:drawing><wp:inline><wp:extent cx="5544000" cy="1800000"/></wp:inline></w:drawing></w:r></w:p>'))) == 1),
        ("★ listing.concl_and_abs", lambda: len(check_listing(_mk_doc(
            '<w:p><w:pPr><w:pStyle w:val="abs"/></w:pPr><w:r><w:t>结果：（1）第一条。</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="h1"/></w:pPr><w:r><w:t>第4章 结论</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="body"/></w:pPr><w:r><w:t>第一，核心判断。</w:t></w:r></w:p>'
        ), st_ok)) == 2),
    ]


def _parse_args(argv: list[str]) -> tuple[Path, str] | None:
    docx = DEFAULT_DOCX
    mode = "all"
    i = 0
    while i < len(argv):
        if argv[i] == "--check" and i + 1 < len(argv) and argv[i + 1] in CHECK_MODES:
            mode = argv[i + 1]
            i += 2
        elif argv[i] == "--docx" and i + 1 < len(argv):
            docx = Path(argv[i + 1])
            i += 2
        else:
            return None
    return docx, mode


def run(argv: list[str]) -> int:
    parsed = _parse_args(argv)
    if parsed is None:
        print(f"Usage: check_template_hygiene.py [--docx PATH] [--check {'|'.join(CHECK_MODES)}] [--selftest]", file=sys.stderr)
        return 2
    docx, mode = parsed
    issues = collect_issues(docx, mode)
    return finish(
        f"check_template_hygiene[{mode}]",
        issues,
        f"template hygiene ok ({docx.name}, {mode})",
    )


GATE = meta(
    "Template & GB/T hygiene gate",
    "verify GB/T SI unit spaces, zero invisible chars/Unicode superscripts, source .doc line spacing/styles/alignment, full-width eq refs, image width, and no checklist numbering",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_template_hygiene", _cases, run))
