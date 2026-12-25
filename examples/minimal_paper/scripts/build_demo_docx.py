#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Step 3: Assemble derived metrics, tables, and a synthetic figure into a minimal DOCX."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Mm, Pt
from PIL import Image, ImageDraw

KIT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT_ROOT / "tools"))

from assembly import assemble_table, render_fact_template, write_json_deterministic  # noqa: E402

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
HEADER_TEXT = "Example Institution Technical Report"
BODY_STYLE = "\u6b63\u6587\u6bb5\u843d"
ABS_STYLE = "\u6458\u8981\u6b63\u6587"
CAP_STYLE = "\u56fe\u8868\u9898\u6ce8"
NOTE_STYLE = "\u56fe\u8868\u6ce8\u91ca"
REF_STYLE = "\u53c2\u8003\u6587\u732e"
ABS_TITLE = "\u6458\u8981"
TOC_TITLE = "\u76ee\u5f55"
CH1_TITLE = "\u7b2c1\u7ae0 \u5408\u6210\u793a\u4f8b\u4e0e\u8840\u7f18\u95ed\u73af"
REF_TITLE = "\u53c2\u8003\u6587\u732e"
APP_TITLE = "\u9644\u5f55A \u53ef\u590d\u73b0\u8ba1\u7b97\u89c4\u8303"


def _render_sample_chart(csv_path: Path, out_png: Path) -> None:
    """Render a crisp 300-DPI bar chart from data/samples.csv using Pillow only."""
    rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8").splitlines()))
    vals = [float(r["reading"]) for r in rows]
    labels = [r["sample_id"] for r in rows]
    w, h = 1500, 620
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    left, right, top, bottom = 90, 40, 45, 70
    plot_w = w - left - right
    plot_h = h - top - bottom
    vmax = max(vals) * 1.15
    draw.rectangle([left, top, w - right, h - bottom], outline=(60, 70, 85), width=2)
    for frac in (0.25, 0.5, 0.75):
        y = int(top + plot_h * (1.0 - frac))
        draw.line([left, y, w - right, y], fill=(220, 226, 232), width=1)
    bar_slot = plot_w / len(vals)
    bar_w = bar_slot * 0.62
    for idx, (lbl, v) in enumerate(zip(labels, vals, strict=True)):
        x0 = int(left + idx * bar_slot + (bar_slot - bar_w) / 2)
        x1 = int(x0 + bar_w)
        y1 = h - bottom
        y0 = int(top + plot_h * (1.0 - v / vmax))
        draw.rectangle([x0, y0, x1, y1], fill=(42, 114, 178), outline=(28, 76, 122), width=2)
        draw.text((x0 + 6, y1 + 10), lbl, fill=(40, 40, 40))
        draw.text((x0 + 4, max(top + 4, y0 - 18)), f"{v:.1f}", fill=(30, 50, 75))
    mean_v = sum(vals) / len(vals)
    ym = int(top + plot_h * (1.0 - mean_v / vmax))
    draw.line([left, ym, w - right, ym], fill=(196, 56, 48), width=3)
    draw.text((left + 12, top + 10), f"Synthetic calibration samples (mean={mean_v:.2f})", fill=(30, 30, 30))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, dpi=(300, 300))


def _cjk_font() -> str:
    if sys.platform == "win32":
        return "Microsoft YaHei"
    if sys.platform == "darwin":
        return "PingFang SC"
    return "WenQuanYi Zen Hei"


def _apply_style_fonts(style: Any) -> None:
    latin = "Arial" if sys.platform == "win32" else ("Helvetica" if sys.platform == "darwin" else "Liberation Sans")
    cjk = _cjk_font()
    rpr = style.element.get_or_add_rPr()
    old = rpr.find(qn("w:rFonts"))
    if old is not None:
        rpr.remove(old)
    rpr.append(
        parse_xml(
            f'<w:rFonts {nsdecls("w")} w:ascii="{latin}" w:hAnsi="{latin}" w:eastAsia="{cjk}" w:cs="{cjk}"/>'
        )
    )


def _ensure_para_style(doc: Document, name: str, *, autospace_zero: bool = False) -> None:
    if name in doc.styles:
        st = doc.styles[name]
    else:
        st = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    st.font.size = Pt(10.5)
    _apply_style_fonts(st)
    ppr = st.element.get_or_add_pPr()
    if autospace_zero:
        for tag in ("autoSpaceDE", "autoSpaceDN"):
            old = ppr.find(qn(f"w:{tag}"))
            if old is not None:
                ppr.remove(old)
            ppr.append(parse_xml(f'<w:{tag} {nsdecls("w")} w:val="0"/>'))


def _set_section_pgnum(section: Any, *, fmt: str | None = None, start: int | None = None, blank: bool = False) -> None:
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.left_margin = Mm(29)
    section.right_margin = Mm(29)
    section.top_margin = Mm(25)
    section.bottom_margin = Mm(25)
    section.header.is_linked_to_previous = False
    section.footer.is_linked_to_previous = False
    hp = section.header.paragraphs[0]
    hp.text = "" if blank else HEADER_TEXT
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp = section.footer.paragraphs[0]
    fp.text = ""
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if not blank:
        fld = parse_xml(
            f'<w:fldSimple {nsdecls("w")} w:instr="PAGE">'
            f'<w:r><w:t>{start or 1}</w:t></w:r></w:fldSimple>'
        )
        fp._p.append(fld)
    sect_pr = section._sectPr
    old_pg = sect_pr.find(qn("w:pgNumType"))
    if old_pg is not None:
        sect_pr.remove(old_pg)
    if fmt is not None and start is not None:
        pg = OxmlElement("w:pgNumType")
        pg.set(qn("w:fmt"), fmt)
        pg.set(qn("w:start"), str(start))
        sect_pr.append(pg)


def _add_display_eq(doc: Document, expr: str, number: str) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    omath = parse_xml(
        f'<m:oMathPara {nsdecls("m", "w")}>'
        f"<m:oMath><m:r><m:t>{expr}</m:t></m:r></m:oMath>"
        f"</m:oMathPara>"
    )
    p._p.append(omath)
    p.add_run(f"  {number}")


def _add_table(doc: Document, assembled_entry: dict[str, Any]) -> None:
    p_cap = doc.add_paragraph(assembled_entry["caption"], style=CAP_STYLE)
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    headers = assembled_entry["headers"]
    rows = assembled_entry["rows"]
    widths = assembled_entry["widths_mm"]
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    for ci, h in enumerate(headers):
        cell = tbl.rows[0].cells[ci]
        cell.text = h
        cell.width = Mm(widths[ci])
    for ri, row in enumerate(rows, 1):
        for ci, val in enumerate(row):
            cell = tbl.rows[ri].cells[ci]
            cell.text = val
            cell.width = Mm(widths[ci])
    if assembled_entry.get("note"):
        doc.add_paragraph(assembled_entry["note"], style=NOTE_STYLE)


def build_docx(paper_dir: Path, header_text: str = HEADER_TEXT) -> Path:
    global HEADER_TEXT
    HEADER_TEXT = header_text
    data_dir = paper_dir / "data"
    fig_dir = paper_dir / "figures"
    metrics = json.loads((data_dir / "metrics.json").read_text(encoding="utf-8"))
    scalars: dict[str, str] = metrics["scalars"]

    chart_png = fig_dir / "fig1_samples.png"
    _render_sample_chart(data_dir / "samples.csv", chart_png)

    doc = Document()
    _apply_style_fonts(doc.styles["Normal"])
    _ensure_para_style(doc, BODY_STYLE, autospace_zero=True)
    _ensure_para_style(doc, ABS_STYLE, autospace_zero=True)
    _ensure_para_style(doc, CAP_STYLE)
    _ensure_para_style(doc, NOTE_STYLE)
    _ensure_para_style(doc, REF_STYLE)

    # Section 1: unnumbered cover
    _set_section_pgnum(doc.sections[0], blank=True)
    doc.add_paragraph("Minimal Reproducible Demo Paper").alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph("Synthetic Sensor Calibration Pipeline (Einfacht-Paper-Kit)").alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Section 2: front matter (Roman I=ZH Abstract, II=EN Abstract, III=TOC)
    sec_front = doc.add_section(WD_SECTION.NEW_PAGE)
    _set_section_pgnum(sec_front, fmt="upperRoman", start=1)
    doc.add_paragraph(ABS_TITLE)
    doc.add_paragraph(
        render_fact_template(
            "\u672c\u6587\u7814\u7a76\u5408\u6210\u4f20\u611f\u5668\u6821\u51c6\u94fe\u8def\u7684\u7aef\u5230\u7aef\u9632\u8150\u70c2\u590d\u73b0\u9a8c\u8bc1\uff1a"
            "\u5171[[n_samples]]\u4e2a\u6837\u672c\uff0c\u5747\u503c[[mean_reading]]\uff0c"
            "\u6700\u5c0f[[min_reading]]\uff0c\u6700\u5927[[max_reading]]\uff0c\u6781\u5dee[[span_reading]]\u3002",
            scalars,
            "zh_abstract",
        ),
        style=ABS_STYLE,
    )
    doc.add_page_break()
    doc.add_paragraph("Abstract")
    doc.add_paragraph(
        render_fact_template(
            "This report demonstrates an end-to-end anti-rot reproducibility pipeline over [[n_samples]] synthetic "
            "sensor calibration readings: mean equals [[mean_reading]], minimum equals [[min_reading]], "
            "maximum equals [[max_reading]], and range span equals [[span_reading]]. "
            "The workflow starts from a SHA-256 pinned reference source and a structured CSV file, computes "
            "deterministic summary metrics into a plain-text log, and extracts every scalar through strict "
            "regular-expression matching into metrics.json. A generic assembly layer then validates table "
            "column counts, width budgets, and required citation markers before emitting tables_assembled.json "
            "and substituting every inline token via a strict template engine that rejects missing keys or "
            "unresolved markers. Downstream commit-time gates verify raw source integrity, claim provenance, "
            "caption continuity, typography, leak hygiene, PDF front-matter numbering, and archive checksums, "
            "catching silent drift immediately before publication.",
            scalars,
            "en_abstract",
        ),
        style=ABS_STYLE,
    )
    doc.add_page_break()
    doc.add_paragraph(TOC_TITLE)
    for line in (
        f"{ABS_TITLE}......I",
        "Abstract......II",
        f"{TOC_TITLE}......III",
        f"{CH1_TITLE}......1",
        f"{REF_TITLE}......2",
        f"{APP_TITLE}......3",
    ):
        doc.add_paragraph(line)

    # Section 3: body (Arabic 1) + References (2) + Appendix A (3)
    sec_body = doc.add_section(WD_SECTION.NEW_PAGE)
    _set_section_pgnum(sec_body, fmt="decimal", start=1)
    doc.add_paragraph(CH1_TITLE)
    doc.add_paragraph(
        render_fact_template(
            "\u672c\u7ae0\u6f14\u793a\u6e90\u6587\u4ef6\u7ecf\u8ba1\u7b97\u3001\u62bd\u53d6\u3001\u62fc\u88c5\u8fdb\u5165\u6210\u7a3f\u7684\u5b8c\u6574\u95ed\u73af\uff1a"
            "\u5bf9[[n_samples]]\u4e2a\u5408\u6210\u6837\u672c\u6c42\u5f97\u5747\u503c[[mean_reading]]\u3001"
            "\u6700\u5c0f\u503c[[min_reading]]\u3001\u6700\u5927\u503c[[max_reading]]\u4e0e\u6781\u5dee[[span_reading]]"
            "\uff0c\u89c1\u56fe1-1\u3001\u88681-1\u4e0e\u5f0f\uff081-1\uff09\u3002"
            "\u6240\u6709\u6570\u503c\u5747\u7531\u6a21\u677f\u5f15\u64ce\u586b\u5145\uff0c\u4e0d\u5141\u8bb8\u624b\u5199\u6b7b\u6570\u3002",
            scalars,
            "ch1_intro",
        ),
        style=BODY_STYLE,
    )
    _add_display_eq(doc, "mean=(1/n)*sum(x_i)", "\uff081-1\uff09")

    assembled: dict[str, dict[str, Any]] = {}
    t1_entry = assemble_table(
        assembled,
        "table_1_1",
        "\u88681-1 \u5408\u6210\u6821\u51c6\u6837\u672c\u6c47\u603b\u6307\u6807",
        ["Metric", "Value", "Source Step"],
        [
            ["Sample count", scalars["n_samples"], "compute.py -> metrics.json"],
            ["Mean reading", scalars["mean_reading"], "compute.py -> metrics.json @src1"],
            ["Min / Max", f"{scalars['min_reading']}/{scalars['max_reading']}", "compute.py -> metrics.json"],
            ["Span", scalars["span_reading"], "compute.py -> metrics.json"],
        ],
        [52.0, 44.0, 56.0],
        ["l", "c", "l"],
        note="\u6ce8\uff1a\u5168\u90e8\u6570\u503c\u7531export_metrics.py\u62bd\u53d6\u5e76\u5199\u5165tables_assembled.json\u3002",
        required_ref_keys=("src1",),
    )
    _add_table(doc, t1_entry)
    write_json_deterministic(data_dir / "tables_assembled.json", assembled)

    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.add_run().add_picture(str(chart_png), width=Mm(130))
    doc.add_paragraph("\u56fe1-1 \u5408\u6210\u4f20\u611f\u5668\u6821\u51c6\u6837\u672c\u5206\u5e03\u4e0e\u5747\u503c\u7ebf", style=CAP_STYLE).alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph(
        "\u4e3a\u6ee1\u8db3\u975e\u5b64\u513f\u9875\u68c0\u67e5\uff0c\u672c\u8282\u540c\u6b65\u8bb0\u5f55\u4ece\u539f\u59cb\u6587\u4ef6\u5230\u6700\u7ec8\u53d1\u5e03\u5f52\u6863\u7684\u5b8c\u6574\u8840\u7f18\uff1a"
        "\u539f\u59cbCSV\u6821\u9a8c\u54c8\u5e0c\u540e\u8f93\u5165\u8ba1\u7b97\u811a\u672c\u751f\u6210\u65e5\u5fd7\uff0c"
        "\u62bd\u53d6\u5668\u6309\u5f3a\u6b63\u5219\u5199\u5165metrics.json\uff0c"
        "\u62fc\u88c5\u5c42\u901a\u8fc7\u6a21\u677f\u5f15\u64ce\u586b\u5145\u6b63\u6587\u4e0e\u6458\u8981\uff0c"
        "\u5e76\u8f93\u51fatables_assembled.json\u4f9b\u5ba1\u8ba1\u6bd4\u5bf9\u3002"
        "\u4e0b\u6e38\u95e8\u7981\u540c\u65f6\u6821\u9a8c\u6392\u7248\u3001\u9898\u6ce8\u8fde\u8d2f\u6027\u3001"
        "\u6eaf\u6e90\u94fe\u8def\u4e0eSHA256SUMS\u6e05\u5355\uff0c"
        "\u4efb\u4f55\u4e00\u73af\u8282\u88ab\u7ed5\u8fc7\u6216\u7be1\u6539\u90fd\u4f1a\u5728\u63d0\u4ea4\u6216CI\u9636\u6bb5\u76f4\u63a5\u62a5\u7ea2\u62e6\u622a\u3002",
        style=BODY_STYLE,
    )

    doc.add_page_break()
    doc.add_paragraph(REF_TITLE)
    for ref_line in (
        "[1] Synthetic Reference Group. Calibration Baseline Specification for Reproducibility Demos[EB/OL]. (2026-01-01)[2026-12-25]. https://example.org/synthetic-calibration-spec.",
        "[2] Example Standards Committee. Deterministic Data Lineage and Template Interpolation Practices for Technical Reports[R/OL]. (2026-03-15)[2026-12-25]. https://example.org/data-lineage-guide.",
        "[3] Open Reproducibility Working Group. Automated Commit-Time Verification Gates for Scientific Artifacts[EB/OL]. (2026-06-01)[2026-12-25]. https://example.org/verification-gates-overview.",
    ):
        doc.add_paragraph(ref_line, style=REF_STYLE)

    doc.add_page_break()
    doc.add_paragraph(APP_TITLE)
    doc.add_paragraph(
        "Reproduce end-to-end with: python3 examples/minimal_paper/scripts/run_pipeline.py. "
        "Verify conclusion-rot catching with: python3 examples/minimal_paper/demo_rot.py. "
        "Every number in the document traces deterministically from data/samples.csv through "
        "data/demo_metrics.txt, data/metrics.json, data/tables_assembled.json, FACTS.json, and SHA256SUMS. "
        "No real paper data, third-party copyrighted documents, or personal local paths are included in this demo.",
        style=BODY_STYLE,
    )

    out_docx = paper_dir / "minimal_demo_paper.docx"
    doc.save(out_docx)
    return out_docx


def main() -> int:
    paper_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    out = build_docx(paper_dir)
    print(f"BUILT DOCX: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
