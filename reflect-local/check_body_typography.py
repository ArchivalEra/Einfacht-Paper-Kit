#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self-proving gate enforcing body-prose typography principles on the built DOCX."""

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
WP_NS = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
BODY_STYLES = ("正文段落", "摘要正文")

RE_CJK = re.compile(r"[\u4e00-\u9fff]")
RE_OP_SPACE = re.compile(
    r"(?:[ \t\u00a0\u2009\u202f]+(?=[=±×÷≤≥≈<>−—–/·+])|(?<=[=±×÷≤≥≈<>−—–/·+])[ \t\u00a0\u2009\u202f]+)"
)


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


def check_body_no_bold(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    smap = _style_map(styles_xml)
    issues: list[str] = []
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        sname = _para_style_name(p, smap)
        if sname not in BODY_STYLES:
            continue
        for r in p.findall(f".//{W_NS}r"):
            rpr = r.find(f"{W_NS}rPr")
            if rpr is None:
                continue
            b = rpr.find(f"{W_NS}b")
            bcs = rpr.find(f"{W_NS}bCs")
            is_b = (b is not None and b.get(f"{W_NS}val") not in ("0", "false")) or (
                bcs is not None and bcs.get(f"{W_NS}val") not in ("0", "false")
            )
            if not is_b:
                continue
            txt = "".join(t.text or "" for t in r.findall(f"{W_NS}t"))
            if txt.strip():
                issues.append(f"P{idx} ({sname}) has bold run: {txt[:30]!r}")
    return issues


def _check_body_autospace_styles(styles_xml: ET.Element) -> list[str]:
    issues: list[str] = []
    seen_styles: set[str] = set()
    for st in styles_xml.iter(f"{W_NS}style"):
        nm_el = st.find(f"{W_NS}name")
        nm = (nm_el.get(f"{W_NS}val") if nm_el is not None else st.get(f"{W_NS}styleId")) or ""
        if nm not in BODY_STYLES:
            continue
        seen_styles.add(nm)
        ppr = st.find(f"{W_NS}pPr")
        for tag in ("autoSpaceDE", "autoSpaceDN"):
            el = ppr.find(f"{W_NS}{tag}") if ppr is not None else None
            if el is None or el.get(f"{W_NS}val") not in ("0", "false"):
                issues.append(f"style {nm!r} missing <w:{tag} w:val=\"0\"/>")
    for missing in sorted(set(BODY_STYLES) - seen_styles):
        issues.append(f"missing style definition: {missing!r}")
    return issues


def _check_body_op_spaces(doc_xml: ET.Element, smap: dict[str, str]) -> list[str]:
    issues: list[str] = []
    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        sname = _para_style_name(p, smap)
        if sname not in BODY_STYLES:
            continue
        raw = "".join(t.text or "" for t in p.iter(f"{W_NS}t"))
        if not RE_CJK.search(raw):
            continue
        for m in RE_OP_SPACE.finditer(raw):
            ctx = raw[max(0, m.start() - 10) : min(len(raw), m.end() + 10)]
            issues.append(f"P{idx} ({sname}) symbol space {m.group(0)!r} in ...{ctx}...")
    return issues


def check_body_no_symbol_spaces(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    smap = _style_map(styles_xml)
    issues = _check_body_autospace_styles(styles_xml)
    issues.extend(_check_body_op_spaces(doc_xml, smap))
    return issues


def check_body_no_inline_omml(doc_xml: ET.Element) -> list[str]:
    parent_map = {child: parent for parent in doc_xml.iter() for child in parent}
    issues: list[str] = []
    for idx, om in enumerate(doc_xml.iter(f"{M_NS}oMath"), 1):
        parent = parent_map.get(om)
        if parent is None or parent.tag != f"{M_NS}oMathPara":
            txt = "".join(t.text or "" for t in om.iter(f"{M_NS}t"))
            issues.append(f"inline oMath #{idx} outside oMathPara: {txt[:40]!r}")
    return issues


def _check_ppr_clean(ppr: ET.Element | None, label: str) -> list[str]:
    if ppr is None:
        return []
    issues: list[str] = []
    sp = ppr.find(f"{W_NS}spacing")
    if sp is not None and sp.get(f"{W_NS}lineRule") == "exact":
        issues.append(f"{label} has forbidden lineRule='exact'")
    ind = ppr.find(f"{W_NS}ind")
    if ind is not None and ind.get(f"{W_NS}firstLine") not in (None, "0"):
        issues.append(f"{label} has forbidden firstLine={ind.get(f'{W_NS}firstLine')}")
    return issues


def check_normal_and_inline_images(doc_xml: ET.Element, styles_xml: ET.Element) -> list[str]:
    """Ensure Normal stays clean (no exact lineRule / firstLine) and drawings are wp:inline with SINGLE + 0 indent."""
    issues: list[str] = []
    for st in styles_xml.iter(f"{W_NS}style"):
        sid = st.get(f"{W_NS}styleId") or ""
        nm_el = st.find(f"{W_NS}name")
        nm = (nm_el.get(f"{W_NS}val") if nm_el is not None else sid) or sid
        if nm != "Normal" and sid != "Normal":
            continue
        issues.extend(_check_ppr_clean(st.find(f"{W_NS}pPr"), "Normal style"))

    anchors = list(doc_xml.iter(f"{WP_NS}anchor"))
    if anchors:
        issues.append(f"document contains {len(anchors)} forbidden wp:anchor drawing(s)")

    for idx, p in enumerate(doc_xml.iter(f"{W_NS}p"), 1):
        if p.find(f".//{W_NS}drawing") is None:
            continue
        issues.extend(_check_ppr_clean(p.find(f"{W_NS}pPr"), f"P{idx} drawing paragraph"))
    return issues


def _load_xmls(docx_path: Path) -> tuple[ET.Element, ET.Element]:
    with zipfile.ZipFile(docx_path) as zf:
        return (
            ET.fromstring(zf.read("word/document.xml")),
            ET.fromstring(zf.read("word/styles.xml")),
        )


def collect_issues(mode: str = "all") -> list[str]:
    if not DOCX_PATH.exists():
        return [f"missing docx: {DOCX_PATH.name}"]
    doc_xml, styles_xml = _load_xmls(DOCX_PATH)
    issues: list[str] = []
    if mode in ("all", "bold"):
        issues.extend(check_body_no_bold(doc_xml, styles_xml))
    if mode in ("all", "spaces"):
        issues.extend(check_body_no_symbol_spaces(doc_xml, styles_xml))
    if mode in ("all", "omml"):
        issues.extend(check_body_no_inline_omml(doc_xml))
    if mode in ("all", "images"):
        issues.extend(check_normal_and_inline_images(doc_xml, styles_xml))
    return issues


def _mk_styles(auto_zero: bool = True) -> ET.Element:
    extra = '<w:autoSpaceDE w:val="0"/><w:autoSpaceDN w:val="0"/>' if auto_zero else ""
    parts = [f'<w:styles xmlns:w="{W_NS[1:-1]}">']
    for nm in BODY_STYLES:
        parts.append(f'<w:style w:type="paragraph" w:styleId="{nm}"><w:name w:val="{nm}"/><w:pPr>{extra}</w:pPr></w:style>')
    parts.append("</w:styles>")
    return ET.fromstring("".join(parts))


def _mk_doc(inner: str) -> ET.Element:
    return ET.fromstring(f'<w:document xmlns:w="{W_NS[1:-1]}" xmlns:m="{M_NS[1:-1]}"><w:body>{inner}</w:body></w:document>')


def _cases() -> list[tuple[str, object]]:
    good_styles = _mk_styles(auto_zero=True)
    bad_styles = _mk_styles(auto_zero=False)
    clean_p = '<w:p><w:pPr><w:pStyle w:val="正文段落"/></w:pPr><w:r><w:rPr><w:b w:val="0"/></w:rPr><w:t>功率为100 MW，k=2.00/2.28。</w:t></w:r></w:p>'
    bold_p = '<w:p><w:pPr><w:pStyle w:val="正文段落"/></w:pPr><w:r><w:rPr><w:b/></w:rPr><w:t>加粗文字</w:t></w:r></w:p>'
    space_p = '<w:p><w:pPr><w:pStyle w:val="正文段落"/></w:pPr><w:r><w:t>比值2.00 / 2.28。</w:t></w:r></w:p>'
    disp_eq = '<w:p><m:oMathPara><m:oMath><m:r><m:t>E=mc</m:t></m:r></m:oMath></m:oMathPara></w:p>'
    inl_eq = '<w:p><w:pPr><w:pStyle w:val="正文段落"/></w:pPr><m:oMath><m:r><m:t>MW</m:t></m:r></m:oMath></w:p>'
    norm_clean = ET.fromstring(f'<w:styles xmlns:w="{W_NS[1:-1]}"><w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:spacing w:lineRule="auto"/><w:ind w:firstLine="0"/></w:pPr></w:style></w:styles>')
    norm_bad = ET.fromstring(f'<w:styles xmlns:w="{W_NS[1:-1]}"><w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:spacing w:lineRule="exact" w:line="440"/><w:ind w:firstLine="480"/></w:pPr></w:style></w:styles>')
    img_ok = f'<w:p><w:pPr><w:spacing w:lineRule="auto"/><w:ind w:firstLine="0"/></w:pPr><w:r><w:drawing><wp:inline xmlns:wp="{WP_NS[1:-1]}"/></w:drawing></w:r></w:p>'
    img_anchor = f'<w:p><w:r><w:drawing><wp:anchor xmlns:wp="{WP_NS[1:-1]}"/></w:drawing></w:r></w:p>'
    return [
        ("bold.clean", lambda: check_body_no_bold(_mk_doc(clean_p), good_styles) == []),
        ("★ bold.caught", lambda: len(check_body_no_bold(_mk_doc(bold_p), good_styles)) == 1),
        ("spaces.clean", lambda: check_body_no_symbol_spaces(_mk_doc(clean_p), good_styles) == []),
        ("★ spaces.op_caught", lambda: len(check_body_no_symbol_spaces(_mk_doc(space_p), good_styles)) == 2),
        ("★ spaces.autospace_missing", lambda: len(check_body_no_symbol_spaces(_mk_doc(clean_p), bad_styles)) == 4),
        ("omml.display_ok", lambda: check_body_no_inline_omml(_mk_doc(disp_eq)) == []),
        ("★ omml.inline_caught", lambda: len(check_body_no_inline_omml(_mk_doc(inl_eq))) == 1),
        ("images.clean", lambda: check_normal_and_inline_images(_mk_doc(img_ok), norm_clean) == []),
        ("★ images.normal_bad_caught", lambda: len(check_normal_and_inline_images(_mk_doc(img_ok), norm_bad)) == 2),
        ("★ images.anchor_caught", lambda: len(check_normal_and_inline_images(_mk_doc(img_anchor), norm_clean)) == 1),
    ]


def run(argv: list[str]) -> int:
    mode = "all"
    if len(argv) >= 2 and argv[0] == "--check" and argv[1] in ("bold", "spaces", "omml", "images", "all"):
        mode = argv[1]
    elif argv:
        print("Usage: check_body_typography.py [--check bold|spaces|omml|images|all] [--selftest]", file=sys.stderr)
        return 2
    issues = collect_issues(mode)
    return finish(
        f"check_body_typography[{mode}]",
        issues,
        f"body typography ok ({mode})",
    )


GATE = meta(
    "Body typography gate",
    "verify body prose has no bold runs, no operator spaces or autoSpaceDE/DN, and no inline OMML",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_body_typography", _cases, run))
