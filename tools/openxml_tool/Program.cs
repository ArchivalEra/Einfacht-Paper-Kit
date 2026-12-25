// SPDX-FileCopyrightText: 2026 Shenli Yao
// SPDX-License-Identifier: AGPL-3.0-or-later
using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Validation;
using DocumentFormat.OpenXml.Wordprocessing;

if (args.Length < 2)
{
    Console.Error.WriteLine("Usage: openxml_tool <validate|summary|fix> <file.docx>");
    return 1;
}

string cmd = args[0];
string path = args[1];

static int OrderIndex(string localName, string[] order)
{
    int idx = Array.IndexOf(order, localName);
    return idx >= 0 ? idx : order.Length + 100;
}

static void ReorderChildren(OpenXmlElement parent, string[] order)
{
    var children = parent.ChildElements.ToList();
    var sorted = children
        .Select((el, i) => (el, rank: OrderIndex(el.LocalName, order), i))
        .OrderBy(x => x.rank)
        .ThenBy(x => x.i)
        .Select(x => x.el)
        .ToList();
    bool changed = false;
    for (int i = 0; i < children.Count; i++)
    {
        if (!ReferenceEquals(children[i], sorted[i])) { changed = true; break; }
    }
    if (!changed) return;
    parent.RemoveAllChildren();
    foreach (var el in sorted)
        parent.AppendChild(el);
}

static void FixDocument(WordprocessingDocument doc)
{
    string[] sectPrOrder = [
        "headerReference", "footerReference", "footnotePr", "endnotePr",
        "type", "pgSz", "pgMar", "paperSrc", "pgBorders", "lnNumType",
        "pgNumType", "cols", "formProt", "vAlign", "noEndnote", "titlePg",
        "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings",
        "sectPrChange"
    ];
    string[] tblPrOrder = [
        "tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize",
        "tblStyleColBandSize", "tblW", "jc", "tblCellSpacing", "tblInd",
        "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption",
        "tblDescription", "tblPrChange"
    ];
    string[] tblBordersOrder = ["top", "left", "bottom", "right", "insideH", "insideV"];
    string[] tcPrOrder = [
        "cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd",
        "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark",
        "headers", "cellIns", "cellDel", "cellMerge", "tcPrChange"
    ];
    string[] tcMarOrder = ["top", "left", "bottom", "right"];
    string[] tcBordersOrder = ["top", "left", "bottom", "right", "insideH", "insideV", "tl2br", "tr2bl"];
    string[] pPrOrder = [
        "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr",
        "widowControl", "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs",
        "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct",
        "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
        "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents",
        "suppressOverlap", "jc", "textDirection", "textAlignment",
        "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr",
        "pPrChange"
    ];
    string[] rPrOrder = [
        "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps",
        "strike", "dstrike", "outline", "shadow", "emboss", "imprint",
        "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing",
        "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect",
        "bdr", "shd", "fitText", "vertAlign", "rtl", "cs", "em", "lang",
        "eastAsianLayout", "specVanish", "oMath", "rPrChange"
    ];

    var parts = new List<OpenXmlPart>();
    if (doc.MainDocumentPart != null)
    {
        parts.Add(doc.MainDocumentPart);
        parts.AddRange(doc.MainDocumentPart.HeaderParts);
        parts.AddRange(doc.MainDocumentPart.FooterParts);
        if (doc.MainDocumentPart.StyleDefinitionsPart != null)
            parts.Add(doc.MainDocumentPart.StyleDefinitionsPart);
    }

    foreach (var part in parts)
    {
        var root = part.RootElement;
        if (root == null) continue;
        foreach (var el in root.Descendants().ToList())
        {
            switch (el.LocalName)
            {
                case "sectPr": ReorderChildren(el, sectPrOrder); break;
                case "tblPr": ReorderChildren(el, tblPrOrder); break;
                case "tblBorders": ReorderChildren(el, tblBordersOrder); break;
                case "tcPr": ReorderChildren(el, tcPrOrder); break;
                case "tcMar": ReorderChildren(el, tcMarOrder); break;
                case "tcBorders": ReorderChildren(el, tcBordersOrder); break;
                case "pPr": ReorderChildren(el, pPrOrder); break;
                case "rPr": ReorderChildren(el, rPrOrder); break;
            }
        }
        root.Save();
    }
}

if (cmd == "fix")
{
    using (var doc = WordprocessingDocument.Open(path, true))
    {
        FixDocument(doc);
    }
}

using (var doc = WordprocessingDocument.Open(path, false))
{
    var validator = new OpenXmlValidator(FileFormatVersions.Office2021);
    var errors = validator.Validate(doc).ToList();
    Console.WriteLine($"FILE: {path}");
    Console.WriteLine($"OpenXML Validation (Office2021) Errors: {errors.Count}");
    if (cmd == "summary" || errors.Count > 0)
    {
        var groups = errors
            .GroupBy(e => (e.ErrorType.ToString(), e.Part?.Uri?.ToString() ?? "", e.Description))
            .OrderByDescending(g => g.Count())
            .Take(20);
        foreach (var g in groups)
        {
            Console.WriteLine($"  [{g.Count(),3}x] {g.Key.Item1} | {g.Key.Item2} | {g.Key.Description}");
        }
    }
    return errors.Count == 0 ? 0 : 2;
}
