#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self-proving Taklamakan anti-regression gate for Round 24 prose and metadata hygiene."""

from __future__ import annotations

import json
import os
import re
import sys
import zipfile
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
DOCX_PATH = PAPER_ROOT / f"{RULES['stem']}.docx"

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"

PROSE_STYLES = ("正文段落", "摘要正文", "图表注释")
EN_ABS_MIN_WORDS = 120
EN_ABS_MAX_WORDS = 250

# Use ASCII word boundaries so tokens embedded inside CJK prose are still caught
# (Python's \b treats CJK ideographs as word characters).
_AB = r"(?<![A-Za-z0-9_])"
_AE = r"(?![A-Za-z0-9_])"

JARGON_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("R8-LP", re.compile(rf"{_AB}R8-LP{_AE}")),
    ("R8", re.compile(rf"{_AB}R8{_AE}")),
    ("R13", re.compile(rf"{_AB}R13{_AE}")),
    ("R15", re.compile(rf"{_AB}R15(?:\.[123])?{_AE}")),
    ("R1m", re.compile(rf"{_AB}R1m{_AE}")),
    ("R1h", re.compile(rf"{_AB}R1h{_AE}")),
    ("NO-GC", re.compile(rf"{_AB}NO-GC{_AE}")),
    ("GC-OK", re.compile(rf"{_AB}GC-OK{_AE}")),
    ("term_soc_val_037", re.compile(rf"{_AB}term_soc_val_037{_AE}")),
    ("term_mult", re.compile(rf"{_AB}term_mult{_AE}")),
    ("simPgPcu", re.compile(rf"{_AB}simPgPcu{_AE}")),
    ("sim_year", re.compile(rf"{_AB}sim_year{_AE}")),
    ("PropAlloc", re.compile(rf"{_AB}PropAlloc{_AE}")),
    ("n_glpk_fail", re.compile(rf"{_AB}n_glpk_fail{_AE}")),
    ("warning off", re.compile(r"warning\s+off", re.IGNORECASE)),
    ("status=0", re.compile(rf"{_AB}status=0{_AE}")),
    ("fail=290", re.compile(rf"{_AB}fail=290{_AE}")),
    ("over=36", re.compile(rf"{_AB}over=36{_AE}")),
    ("GridCh", re.compile(rf"{_AB}GridCh{_AE}")),
    ("cap_fee", re.compile(rf"{_AB}cap_fee{_AE}")),
    ("lb(iM)", re.compile(rf"{_AB}lb\(iM\)")),
    ("ub(ig)", re.compile(rf"{_AB}ub\(ig\)")),
    ("h_idx", re.compile(rf"{_AB}h_idx{_AE}")),
    ("77.05 s", re.compile(r"77\.05\s*s")),
    ("归档 n=30", re.compile(r"归档\s*n\s*=\s*30")),
    ("备忘值", re.compile(r"备忘值")),
    ("预排稿", re.compile(r"预排稿")),
    ("旧R1h", re.compile(r"旧R1h")),
    ("旧LP", re.compile(r"旧LP")),
    ("二手汇总", re.compile(r"二手汇总")),
)

BANNED_GLUE_PHRASES: tuple[str, ...] = (
    "彻底消除",
    "由此可见",
    "值得注意的是",
    "综上所述",
    "并非LP主动",
    "循环归因",
    "骤然塌缩",
    "不含任何本地配置",
    "内部脚手架",
    "干净课程提交版",
    "已移除warning off",
    "fixing a terminal-index duplication bug",
    "eliminated earlier peak inflation",
)

RE_APPB_HEADING = re.compile(r"^附录\s*B(?:\s|$|[^A-Za-z0-9_])")
RE_MATH_ARG = re.compile(r"(?<=[A-Za-z0-9_])\([A-Za-z0-9]{1,3}\)")
OPEN_PARENS = frozenset("（(［")
CLOSE_PARENS = frozenset("）)］")


def _style_map(styles_xml: ET.Element) -> dict[str, str]:
    out: dict[str, str] = {}
    for st in styles_xml.iter(f"{W_NS}style"):
        sid = st.get(f"{W_NS}styleId") or ""
        nm = st.find(f"{W_NS}name")
        out[sid] = (nm.get(f"{W_NS}val") if nm is not None else sid) or sid
    return out


def _para_style_name(p: ET.Element, smap: dict[str, str]) -> str:
    ppr = p.find(f"{W_NS}pPr")
    ps = ppr.find(f"{W_NS}pStyle") if ppr is not None else None
    if ps is None:
        return "Normal"
    sid = ps.get(f"{W_NS}val") or "Normal"
    return smap.get(sid, sid)


def _is_heading1(sname: str) -> bool:
    return sname.lower().replace(" ", "") == "heading1"


def _para_text(p: ET.Element) -> str:
    return "".join(t.text or "" for t in p.iter(f"{W_NS}t"))


def _iter_table_items(
    tbl: ET.Element,
    t_idx: int,
    smap: dict[str, str],
) -> list[tuple[str, str, ET.Element, str]]:
    items: list[tuple[str, str, ET.Element, str]] = []
    for r_idx, tr in enumerate(tbl.findall(f"{W_NS}tr"), 1):
        for c_idx, tc in enumerate(tr.findall(f"{W_NS}tc"), 1):
            for cp_idx, cp in enumerate(tc.findall(f".//{W_NS}p"), 1):
                sname = _para_style_name(cp, smap)
                txt = _para_text(cp)
                items.append((f"T{t_idx}R{r_idx}C{c_idx}P{cp_idx}", sname, cp, txt))
    return items


def _iter_pre_appb_items(
    doc_xml: ET.Element,
    styles_xml: ET.Element,
) -> list[tuple[str, str, ET.Element, str]]:
    """Return [(loc, style_name, p_elem, text), ...] for all body paragraphs & table cells before Appendix B."""
    smap = _style_map(styles_xml)
    body = doc_xml.find(f"{W_NS}body")
    if body is None:
        return []
    items: list[tuple[str, str, ET.Element, str]] = []
    p_idx = 0
    t_idx = 0
    for child in body:
        if child.tag == f"{W_NS}p":
            p_idx += 1
            sname = _para_style_name(child, smap)
            txt = _para_text(child)
            if _is_heading1(sname) and RE_APPB_HEADING.match(txt.strip()):
                break
            items.append((f"P{p_idx}", sname, child, txt))
        elif child.tag == f"{W_NS}tbl":
            t_idx += 1
            items.extend(_iter_table_items(child, t_idx, smap))
    return items


def _snippet(text: str, start: int, end: int, pad: int = 12) -> str:
    lo = max(0, start - pad)
    hi = min(len(text), end + pad)
    return text[lo:hi].replace("\n", " ")


def check_no_round_jargon(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    issues: list[str] = []
    for loc, sname, _p, txt in _iter_pre_appb_items(doc_xml, styles_xml):
        if not txt.strip():
            continue
        for label, pat in JARGON_PATTERNS:
            m = pat.search(txt)
            if m is not None:
                issues.append(f"{loc} ({sname}) leaked jargon {label!r}: ...{_snippet(txt, m.start(), m.end())}...")
    return issues


def _find_nested_paren(txt: str) -> tuple[int, int, str] | None:
    scan_txt = RE_MATH_ARG.sub("", txt)
    depth = 0
    for pos, ch in enumerate(scan_txt):
        if ch in OPEN_PARENS:
            depth += 1
            if depth >= 2:
                return depth, pos, scan_txt
        elif ch in CLOSE_PARENS and depth > 0:
            depth -= 1
    return None


def check_no_nested_parens(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    issues: list[str] = []
    for loc, sname, p, txt in _iter_pre_appb_items(doc_xml, styles_xml):
        if sname not in PROSE_STYLES:
            continue
        if p.find(f".//{M_NS}oMathPara") is not None:
            continue
        if "代码" in txt or "listing" in txt.lower():
            continue
        hit = _find_nested_paren(txt)
        if hit is not None:
            depth, pos, scan_txt = hit
            issues.append(
                f"{loc} ({sname}) nested paren depth={depth}: ...{_snippet(scan_txt, pos, pos + 1, pad=16)}..."
            )
    return issues


def extract_en_abstract(doc_xml: ET.Element, styles_xml: ET.Element) -> str | None:
    smap = _style_map(styles_xml)
    body = doc_xml.find(f"{W_NS}body")
    if body is None:
        return None
    in_en_abs = False
    for child in body:
        if child.tag != f"{W_NS}p":
            continue
        sname = _para_style_name(child, smap)
        txt = _para_text(child).strip()
        if not in_en_abs:
            if txt == "Abstract":
                in_en_abs = True
            continue
        if txt.startswith("Keywords"):
            return None
        if sname == "摘要正文" and txt:
            return txt
    return None


def check_en_abs_concise(doc_xml: ET.Element, styles_xml: ET.Element) -> tuple[list[str], int]:
    en_abs = extract_en_abstract(doc_xml, styles_xml)
    if en_abs is None:
        return ["missing English abstract paragraph (摘要正文 after 'Abstract' heading)"], 0
    words = len(en_abs.split())
    issues: list[str] = []
    if words < EN_ABS_MIN_WORDS or words > EN_ABS_MAX_WORDS:
        issues.append(
            f"English abstract word count={words} outside [{EN_ABS_MIN_WORDS}, {EN_ABS_MAX_WORDS}]"
        )
    return issues, words


def check_no_slop_glue(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    issues: list[str] = []
    for loc, sname, _p, txt in _iter_pre_appb_items(doc_xml, styles_xml):
        if not txt.strip():
            continue
        for phrase in BANNED_GLUE_PHRASES:
            pos = txt.find(phrase)
            if pos >= 0:
                issues.append(
                    f"{loc} ({sname}) banned glue phrase {phrase!r}: ...{_snippet(txt, pos, pos + len(phrase))}..."
                )
    return issues


def _load_xmls(docx_path: Path) -> tuple[ET.Element, ET.Element]:
    with zipfile.ZipFile(docx_path) as zf:
        return (
            ET.fromstring(zf.read("word/document.xml")),
            ET.fromstring(zf.read("word/styles.xml")),
        )


def collect_issues(mode: str = "all") -> tuple[list[str], int | None]:
    if not DOCX_PATH.exists():
        return [f"missing docx: {DOCX_PATH.name}"], None
    doc_xml, styles_xml = _load_xmls(DOCX_PATH)
    issues: list[str] = []
    en_abs_words: int | None = None
    if mode in ("all", "jargon"):
        issues.extend(check_no_round_jargon(doc_xml, styles_xml))
    if mode in ("all", "parens"):
        issues.extend(check_no_nested_parens(doc_xml, styles_xml))
    if mode in ("all", "en_abs"):
        abs_issues, en_abs_words = check_en_abs_concise(doc_xml, styles_xml)
        issues.extend(abs_issues)
    if mode in ("all", "glue"):
        issues.extend(check_no_slop_glue(doc_xml, styles_xml))
    return issues, en_abs_words


def _mk_styles() -> ET.Element:
    names = ("Normal", "Heading 1", "正文段落", "摘要正文", "图表注释")
    parts = [f'<w:styles xmlns:w="{W_NS[1:-1]}">']
    for nm in names:
        sid = nm.replace(" ", "")
        parts.append(f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{nm}"/></w:style>')
    parts.append("</w:styles>")
    return ET.fromstring("".join(parts))


def _mk_doc(inner: str) -> ET.Element:
    return ET.fromstring(
        f'<w:document xmlns:w="{W_NS[1:-1]}" xmlns:m="{M_NS[1:-1]}"><w:body>{inner}</w:body></w:document>'
    )


def _mk_p(style: str, text: str) -> str:
    sid = style.replace(" ", "")
    return f'<w:p><w:pPr><w:pStyle w:val="{sid}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'


def _mk_en_abs(word_count: int) -> ET.Element:
    body_txt = " ".join(f"w{i}" for i in range(word_count))
    inner = (
        _mk_p("Normal", "Abstract\tII")
        + _mk_p("Normal", "Abstract")
        + _mk_p("摘要正文", body_txt)
        + _mk_p("Normal", "Keywords: test")
    )
    return _mk_doc(inner)


def _cases() -> list[tuple[str, object]]:
    styles = _mk_styles()
    jargon_clean = _mk_doc(
        _mk_p("Normal", "附录B GLPK-MPC核心代码\t38")
        + _mk_p("正文段落", "采用IEC R10系列变压器额定容量，模型收敛且不含调试符号。")
        + _mk_p("Heading 1", "附录B GLPK-MPC核心优化构建代码")
        + _mk_p("正文段落", "lb(iM)=0; ub(ig)=100; h_idx=1; status=0;")
    )
    jargon_bad_cjk = _mk_doc(
        _mk_p("正文段落", "对比旧R1h与R15.2结果，设置sim_year参数后仍出现fail=290。")
    )
    jargon_bad_tbl = _mk_doc(
        '<w:tbl><w:tr><w:tc>' + _mk_p("Normal", "NO-GC") + '</w:tc></w:tr></w:tbl>'
    )
    parens_clean = _mk_doc(
        _mk_p("正文段落", "该结果（参见文献[24]和[25–26]）在给定边界下成立。")
        + _mk_p("图表注释", "注：效率为直流侧值（单程0.9274）。")
        + '<w:p><w:pPr><w:pStyle w:val="正文段落"/></w:pPr><w:r><w:t>（（公式跳过））</w:t></w:r><m:oMathPara><m:oMath><m:r><m:t>x</m:t></m:r></m:oMath></m:oMathPara></w:p>'
        + _mk_p("正文段落", "核心代码见附录B（含外层（内层））")
    )
    parens_bad = _mk_doc(
        _mk_p("正文段落", "单程效率（对齐丁浩等（2026）表3）为0.9274。")
    )
    glue_clean = _mk_doc(
        _mk_p("正文段落", "实验表明，在容需比约束下两类计费方案存在明显分界。")
    )
    glue_bad_zh = _mk_doc(
        _mk_p("正文段落", "由此可见，该项修正彻底消除了历史偏差。")
    )
    glue_bad_en = _mk_doc(
        _mk_p("摘要正文", "This revision eliminated earlier peak inflation in winter.")
    )
    return [
        ("jargon.clean_and_appb_exempt", lambda: check_no_round_jargon(jargon_clean, styles) == []),
        ("★ jargon.cjk_embedded_caught", lambda: len(check_no_round_jargon(jargon_bad_cjk, styles)) >= 4),
        ("★ jargon.table_cell_caught", lambda: len(check_no_round_jargon(jargon_bad_tbl, styles)) == 1),
        ("parens.clean_citations_and_skips", lambda: check_no_nested_parens(parens_clean, styles) == []),
        ("★ parens.nested_caught", lambda: len(check_no_nested_parens(parens_bad, styles)) == 1),
        ("en_abs.concise_ok", lambda: check_en_abs_concise(_mk_en_abs(180), styles) == ([], 180)),
        ("★ en_abs.too_long_caught", lambda: len(check_en_abs_concise(_mk_en_abs(251), styles)[0]) == 1),
        ("★ en_abs.too_short_caught", lambda: len(check_en_abs_concise(_mk_en_abs(119), styles)[0]) == 1),
        ("glue.clean", lambda: check_no_slop_glue(glue_clean, styles) == []),
        ("★ glue.zh_caught", lambda: len(check_no_slop_glue(glue_bad_zh, styles)) == 2),
        ("★ glue.en_caught", lambda: len(check_no_slop_glue(glue_bad_en, styles)) == 1),
    ]


def run(argv: list[str]) -> int:
    mode = "all"
    if len(argv) >= 2 and argv[0] == "--check" and argv[1] in ("jargon", "parens", "en_abs", "glue", "all"):
        mode = argv[1]
    elif argv:
        print("Usage: check_taklamakan.py [--check jargon|parens|en_abs|glue|all] [--selftest]", file=sys.stderr)
        return 2
    issues, en_abs_words = collect_issues(mode)
    suffix = f"; en_abs words={en_abs_words}" if en_abs_words is not None else ""
    return finish(
        f"check_taklamakan[{mode}]",
        issues,
        f"taklamakan hygiene ok ({mode}{suffix})",
    )


GATE = meta(
    "Taklamakan hygiene gate",
    "verify no leaked round jargon, no nested parens, concise EN abstract (120-250 words), and no slop glue before Appendix B",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_taklamakan", _cases, run))
