"""Open/save .docx, .md, .txt, .html (and import .pdf) into a QTextDocument; export PDF."""
from __future__ import annotations

import os
import re

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.run import Run
from PySide6.QtCore import Qt
from PySide6.QtGui import (QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument,
                           QTextListFormat)

EXPORT_FILTER = "Word document (*.docx);;PDF (*.pdf);;Web page (*.html)"
OPEN_FILTER = ("Documents (*.docx *.md *.markdown *.txt *.html *.htm *.pdf);;Word (*.docx);;Markdown (*.md);;"
               "Text (*.txt);;PDF (import text) (*.pdf);;All files (*)")
SAVE_FILTER = "Word document (*.docx);;Markdown (*.md);;Plain text (*.txt);;Web page (*.html)"

BASE_FONT = "Calibri"
BASE_SIZE = 11.0
HEADING_SIZES = {1: 20.0, 2: 16.0, 3: 13.0, 4: 12.0, 5: 11.0, 6: 11.0}
ALIGN_IN = {WD_ALIGN_PARAGRAPH.CENTER: Qt.AlignHCenter, WD_ALIGN_PARAGRAPH.RIGHT: Qt.AlignRight,
            WD_ALIGN_PARAGRAPH.JUSTIFY: Qt.AlignJustify}
ALIGN_OUT = {Qt.AlignHCenter: WD_ALIGN_PARAGRAPH.CENTER, Qt.AlignRight: WD_ALIGN_PARAGRAPH.RIGHT,
             Qt.AlignJustify: WD_ALIGN_PARAGRAPH.JUSTIFY}


def base_char_format() -> QTextCharFormat:
    f = QTextCharFormat()
    f.setFontFamilies([BASE_FONT])
    f.setFontPointSize(BASE_SIZE)
    return f


def heading_char_format(level: int) -> QTextCharFormat:
    f = base_char_format()
    f.setFontPointSize(HEADING_SIZES.get(level, BASE_SIZE))
    f.setFontWeight(QFont.Bold)
    f.setForeground(QColor("#1f3864") if level <= 2 else QColor("#2f5496"))
    return f


def setup_document(doc: QTextDocument):
    doc.setDefaultFont(QFont(BASE_FONT, int(BASE_SIZE)))
    doc.setDocumentMargin(72)


LINE_HEIGHT = 115.0   # % of single spacing; close to Word's default 1.08 + paragraph spacing, easier to read


def block_format() -> QTextBlockFormat:
    """A new paragraph format with the editor's line height."""
    bf = QTextBlockFormat()
    bf.setLineHeight(LINE_HEIGHT, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    return bf


def set_line_height(doc: QTextDocument):
    """Give every paragraph the editor's line height (display/PDF only; not written to .docx or .md)."""
    c = QTextCursor(doc)
    c.select(QTextCursor.Document)
    c.mergeBlockFormat(block_format())


# ------------------------------------------------------------------ open
def load(path: str, doc: QTextDocument) -> list[str]:
    """Load a file into `doc`. Returns warnings about content the editor can't keep."""
    ext = os.path.splitext(path)[1].lower()
    setup_document(doc)
    if ext == ".docx":
        return _load_docx(path, doc)
    if ext == ".pdf":
        from ..text import extract_text
        with open(path, "rb") as f:
            doc.setPlainText(extract_text(f.read(), path))
        return ["Imported text from a PDF. Save it as a Word document to keep your edits."]
    with open(path, "rb") as f:
        raw = f.read()
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if ext in (".md", ".markdown"):
        # Source mode: the exact Markdown text (Obsidian-safe round trip)
        crlf = chr(13) + chr(10) in text
        doc.setProperty("verity_crlf", crlf)
        doc.setPlainText(text.replace(chr(13) + chr(10), chr(10)))
    elif ext in (".html", ".htm"):
        doc.setHtml(text)
    else:
        doc.setPlainText(text)
    return []


def _iter_body(d):
    """Paragraphs and tables in document order."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    for child in d.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, d)
        elif child.tag == qn("w:tbl"):
            yield Table(child, d)


RUN_XPATH = ("./w:r | ./w:hyperlink/w:r | ./w:ins/w:r | ./w:smartTag/w:r | ./w:fldSimple/w:r | "
             "./w:sdt/w:sdtContent/w:r | ./w:hyperlink/w:ins/w:r")


def _load_docx(path: str, doc: QTextDocument) -> list[str]:
    d = docx.Document(path)
    warn: set[str] = set()
    doc.clear()
    cur = QTextCursor(doc)
    first = True
    cur_list = None
    cur_list_kind = None

    def new_block(bf: QTextBlockFormat, cf: QTextCharFormat):
        nonlocal first
        if first:
            cur.setBlockFormat(bf)
            cur.setBlockCharFormat(cf)
            first = False
        else:
            cur.insertBlock(bf, cf)

    for item in _iter_body(d):
        if item.__class__.__name__ == "Table":
            warn.add("tables (kept as text, one row per line)")
            for row in item.rows:
                cells = []
                for c in row.cells:
                    if c.text not in cells:
                        cells.append(c.text)
                new_block(block_format(), base_char_format())
                cur.insertText("\t".join(cells), base_char_format())
            cur_list = None
            continue
        p = item
        style = (p.style.name if p.style is not None else "Normal") or "Normal"
        bf = block_format()
        level = 0
        m = re.match(r"Heading (\d)", style)
        if m:
            level = int(m.group(1))
        elif style == "Title":
            level = 1
        if level:
            bf.setHeadingLevel(level)
            bf.setTopMargin(12)
            bf.setBottomMargin(4)
        else:
            bf.setBottomMargin(8)
        if p.alignment in ALIGN_IN:
            bf.setAlignment(ALIGN_IN[p.alignment])
        pf = p.paragraph_format
        if pf.first_line_indent is not None and pf.first_line_indent.pt:
            bf.setTextIndent(pf.first_line_indent.pt * 96 / 72)
        if pf.left_indent is not None and pf.left_indent.pt and not level:
            bf.setLeftMargin(pf.left_indent.pt * 96 / 72)
        if pf.first_line_indent is not None and pf.first_line_indent.pt < 0:  # hanging indent (reference lists)
            bf.setTextIndent(pf.first_line_indent.pt * 96 / 72)
        cf_block = heading_char_format(level) if level else base_char_format()
        new_block(bf, cf_block)

        is_list = "List" in style or p._p.pPr is not None and p._p.pPr.numPr is not None
        if is_list and not level:
            kind = "number" if "Number" in style else "bullet"
            if cur_list is not None and cur_list_kind == kind:
                cur_list.add(cur.block())
            else:
                lf = QTextListFormat()
                lf.setStyle(QTextListFormat.ListDecimal if kind == "number" else QTextListFormat.ListDisc)
                cur_list = cur.createList(lf)
                cur_list_kind = kind
        else:
            cur_list = None

        for r_el in p._p.xpath(RUN_XPATH):
            run = Run(r_el, p)
            if r_el.xpath(".//w:drawing | .//w:pict"):
                warn.add("images")
            if r_el.xpath(".//w:footnoteReference | .//w:endnoteReference"):
                warn.add("footnotes")
            text = run.text
            if not text:
                continue
            cf = QTextCharFormat(cf_block)
            if run.bold is not None:
                cf.setFontWeight(QFont.Bold if run.bold else QFont.Normal)
            if run.italic:
                cf.setFontItalic(True)
            if run.underline:
                cf.setFontUnderline(True)
            if run.font.strike:
                cf.setFontStrikeOut(True)
            if run.font.size and not level:
                cf.setFontPointSize(run.font.size.pt)
            if run.font.name:
                cf.setFontFamilies([run.font.name])
            if run.font.superscript:
                cf.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
            elif run.font.subscript:
                cf.setVerticalAlignment(QTextCharFormat.AlignSubScript)
            try:
                if run.font.color is not None and run.font.color.rgb is not None and not level:
                    cf.setForeground(QColor(f"#{run.font.color.rgb}"))
            except (ValueError, AttributeError):
                pass
            if r_el.getparent().tag == qn("w:hyperlink"):
                rid = r_el.getparent().get(qn("r:id"))
                url = d.part.rels[rid].target_ref if rid and rid in d.part.rels else ""
                if url:
                    cf.setAnchor(True)
                    cf.setAnchorHref(url)
                    cf.setForeground(QColor("#0563c1"))
                    cf.setFontUnderline(True)
            # line breaks inside a paragraph -> Qt line separator
            cur.insertText(text.replace("\n", " "), cf)
    if d.sections and (d.sections[0].header.paragraphs and any(x.text.strip() for x in d.sections[0].header.paragraphs)):
        warn.add("headers/footers")
    if d.part.package and any("comments" in str(p.partname) for p in d.part.package.parts):
        warn.add("comments")
    doc.setModified(False)
    doc.clearUndoRedoStacks()
    return sorted(warn)


# ------------------------------------------------------------------ save
def save(path: str, doc: QTextDocument, source_mode: bool = False):
    """source_mode: the document holds Markdown source text, written back exactly."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        _save_docx(path, doc)
        return
    if source_mode and ext in (".md", ".markdown", ".txt"):
        data = doc.toPlainText()
        if doc.property("verity_crlf"):
            data = data.replace(chr(10), chr(13) + chr(10))
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(data)
        return
    if ext in (".md", ".markdown"):
        data = doc.toMarkdown()
    elif ext in (".html", ".htm"):
        data = doc.toHtml()
    else:
        data = doc.toPlainText()
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(data)


# Control characters (form feeds from PDF text, vertical tabs from Word pastes) are not allowed in .docx XML.
XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _save_docx(path: str, doc: QTextDocument):
    d = docx.Document()
    normal = d.styles["Normal"]
    normal.font.name = BASE_FONT
    normal.font.size = Pt(BASE_SIZE)
    block = doc.begin()
    while block.isValid():
        bf = block.blockFormat()
        level = bf.headingLevel()
        lst = block.textList()
        style = None
        if level:
            style = f"Heading {min(level, 9)}"
        elif lst is not None:
            numbered = lst.format().style() in (QTextListFormat.ListDecimal, QTextListFormat.ListLowerAlpha,
                                                QTextListFormat.ListUpperAlpha, QTextListFormat.ListLowerRoman,
                                                QTextListFormat.ListUpperRoman)
            style = "List Number" if numbered else "List Bullet"
        p = d.add_paragraph(style=style)
        a = bf.alignment() & Qt.AlignHorizontal_Mask
        for k, v in ALIGN_OUT.items():
            if a == k:
                p.alignment = v
        if bf.textIndent():
            p.paragraph_format.first_line_indent = Pt(bf.textIndent() * 72 / 96)
        if bf.leftMargin() and not lst:
            p.paragraph_format.left_indent = Pt(bf.leftMargin() * 72 / 96)
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid():
                cf = frag.charFormat()
                # vertical tabs / form feeds (Word and PDF line and page breaks) become line breaks too
                parts = re.sub("[\x0b\x0c]", "\u2028", frag.text()).split("\u2028")
                for i, part in enumerate(parts):
                    if i:
                        p.add_run().add_break()
                    if not part:
                        continue
                    part = XML_ILLEGAL.sub("", part.replace("￼", ""))
                    if not part:
                        continue
                    run = p.add_run(part)
                    if not level:
                        if cf.fontWeight() >= QFont.DemiBold:
                            run.bold = True
                        size = cf.fontPointSize()
                        if size and abs(size - BASE_SIZE) > 0.1:
                            run.font.size = Pt(size)
                        fams = cf.fontFamilies()
                        if fams and fams[0] != BASE_FONT:
                            run.font.name = fams[0]
                        if cf.foreground().style() != Qt.NoBrush and not cf.isAnchor():
                            c = cf.foreground().color()
                            if (c.red(), c.green(), c.blue()) != (0, 0, 0):
                                run.font.color.rgb = RGBColor(c.red(), c.green(), c.blue())
                    if cf.fontItalic():
                        run.italic = True
                    if cf.fontUnderline() and not cf.isAnchor():
                        run.underline = True
                    if cf.fontStrikeOut():
                        run.font.strike = True
                    va = cf.verticalAlignment()
                    if va == QTextCharFormat.AlignSuperScript:
                        run.font.superscript = True
                    elif va == QTextCharFormat.AlignSubScript:
                        run.font.subscript = True
            it += 1
        block = block.next()
    d.save(path)


def export_pdf(path: str, doc: QTextDocument):
    from PySide6.QtGui import QPageLayout, QPageSize
    from PySide6.QtCore import QMarginsF
    from PySide6.QtPrintSupport import QPrinter
    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(path)
    printer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(0, 0, 0, 0)))
    clone = doc.clone()
    clone.setDocumentMargin(72)
    clone.print_(printer)
