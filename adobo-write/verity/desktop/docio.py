"""Open/save .docx, .md, .txt, .html (and import .pdf) into a QTextDocument; export PDF.

The .docx mapping covers paragraph styles (Normal, Title, Subtitle, Heading 1–6, Quote, lists), character formatting,
line and paragraph spacing, indents, page breaks, tables, inline pictures, hyperlinks, bookmarks, comments,
footnotes, a table of contents field, page setup, header/footer with page numbers and core properties.
"""
from __future__ import annotations

import datetime as _dt
import io
import os
import re
import uuid

import docx
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Emu, Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt, QUrl
from PySide6.QtGui import (QColor, QFont, QImage, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument,
                           QTextFormat, QTextFrameFormat, QTextImageFormat, QTextLength, QTextListFormat,
                           QTextOption, QTextTable, QTextTableFormat)

from . import docx_xml as X
from . import layout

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

# custom format properties
STYLE_PROP = QTextFormat.UserProperty + 1     # block: "Title" | "Subtitle" | "Quote" (headings use headingLevel)
COMMENT_PROP = QTextFormat.UserProperty + 2   # char: comment id
NOTE_PROP = QTextFormat.UserProperty + 3      # char: footnote reference id; block in the notes frame: note id
FRAME_PROP = QTextFormat.UserProperty + 4     # frame: "toc" | "notes"
NOTE_NUM_PROP = QTextFormat.UserProperty + 5  # char: the number printed at the start of a footnote's text
TOC_PROP = QTextFormat.UserProperty + 6       # block: a table-of-contents entry (level)

PARA_STYLES = ["Normal", "Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3", "Heading 4", "Quote"]
LINE_HEIGHT = 115.0   # % of single spacing; matches Word's 1.15 default (python-docx template)
PX = 96 / 72          # px per pt


def _spacing_default(name: str) -> tuple[float, float]:
    """(space before, space after) in px for a paragraph style."""
    if name.startswith("Heading"):
        return 12.0, 4.0
    return {"Title": (0.0, 6.0), "Subtitle": (0.0, 10.0), "Quote": (8.0, 8.0)}.get(name, (0.0, 8.0))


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


def style_char_format(name: str) -> QTextCharFormat:
    m = re.match(r"Heading (\d)", name)
    if m:
        return heading_char_format(int(m.group(1)))
    f = base_char_format()
    if name == "Title":
        f.setFontFamilies(["Calibri Light", BASE_FONT])
        f.setFontPointSize(26)
        f.setForeground(QColor("#1f2a44"))
    elif name == "Subtitle":
        f.setFontPointSize(14)
        f.setForeground(QColor("#5f6670"))
    elif name == "Quote":
        f.setFontItalic(True)
        f.setForeground(QColor("#404854"))
    return f


def style_name(bf: QTextBlockFormat) -> str:
    s = bf.property(STYLE_PROP)
    if s in ("Title", "Subtitle", "Quote"):
        return s
    lv = bf.headingLevel()
    return f"Heading {lv}" if lv else "Normal"


def apply_style_to_block_format(bf: QTextBlockFormat, name: str):
    """Set what a paragraph style owns on a block format: heading level, style tag, spacing, quote indent."""
    m = re.match(r"Heading (\d)", name)
    bf.setHeadingLevel(int(m.group(1)) if m else 0)
    if name in ("Title", "Subtitle", "Quote"):
        bf.setProperty(STYLE_PROP, name)
    else:
        bf.clearProperty(STYLE_PROP)
    before, after = _spacing_default(name)
    bf.setTopMargin(before)
    bf.setBottomMargin(after)
    if name == "Quote":
        bf.setLeftMargin(48)
        bf.setRightMargin(48)
    elif bf.leftMargin() == 48 and bf.rightMargin() == 48:
        bf.setLeftMargin(0)
        bf.setRightMargin(0)


def setup_document(doc: QTextDocument):
    """A blank document: default font, default page setup, no comments or properties."""
    doc.setDefaultFont(QFont(BASE_FONT, int(BASE_SIZE)))
    for key in ("page", "props", "comments"):
        layout.set_meta(doc, key, None)
    doc.setDocumentMargin(72)
    layout.apply_margins(doc, layout.PageSetup())


def block_format() -> QTextBlockFormat:
    """A new paragraph format with the editor's line height."""
    bf = QTextBlockFormat()
    bf.setLineHeight(LINE_HEIGHT, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    return bf


def set_line_height(doc: QTextDocument):
    """Give paragraphs without their own line spacing the default 1.15 lines (display/PDF)."""
    c = QTextCursor(doc)
    c.beginEditBlock()
    b = doc.begin()
    while b.isValid():
        if b.blockFormat().lineHeightType() == QTextBlockFormat.LineHeightTypes.SingleHeight.value:
            c.setPosition(b.position())
            c.mergeBlockFormat(block_format())
        b = b.next()
    c.endEditBlock()


def insert_before_block(block, make):
    """Insert a frame or table (`make(cursor)`) at the start of `block` without moving the block's paragraph
    style onto the empty paragraph Qt splits off in front of it."""
    doc = block.document()
    bf, cf, text = block.blockFormat(), block.charFormat(), block.text()
    frame = make(QTextCursor(block))
    after = QTextCursor(doc)
    after.setPosition(frame.lastPosition() + 1)
    if after.block().text() == text:
        after.setBlockFormat(bf)
        after.setBlockCharFormat(cf)
    before = doc.findBlock(frame.firstPosition() - 1)
    if before.isValid() and not before.text() and before.position() < frame.firstPosition():
        nb = block_format()
        apply_style_to_block_format(nb, "Normal")
        bc = QTextCursor(before)
        bc.setBlockFormat(nb)
        bc.setBlockCharFormat(base_char_format())
    return frame


def frames(doc: QTextDocument, kind: str):
    """Top-level frames of a kind ("toc" / "notes")."""
    return [f for f in doc.rootFrame().childFrames() if f.frameFormat().property(FRAME_PROP) == kind]


# ------------------------------------------------------------------ open
def load(path: str, doc: QTextDocument) -> list[str]:
    """Load a file into `doc`. Returns warnings about content the editor can't keep."""
    ext = os.path.splitext(path)[1].lower()
    setup_document(doc)
    if ext == ".docx":
        return _Loader(path, doc).run()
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


def _iter_body(container):
    """w:p and w:tbl elements in document order (looking inside content controls, e.g. Word's TOC)."""
    for child in container.iterchildren():
        if child.tag in (qn("w:p"), qn("w:tbl")):
            yield child
        elif child.tag == qn("w:sdt"):
            content = child.find(qn("w:sdtContent"))
            if content is not None:
                yield from _iter_body(content)
        elif child.tag == qn("w:customXml"):
            yield from _iter_body(child)


_SKIP = {qn("w:del"), qn("w:moveFrom"), qn("w:pPr"), qn("w:proofErr"), qn("w:permStart"), qn("w:permEnd")}
_DIVE = {qn("w:ins"), qn("w:smartTag"), qn("w:fldSimple"), qn("w:customXml"), qn("w:moveTo"), qn("w:dir"),
         qn("w:bdo")}


def _walk(el, href=None):
    """Paragraph content in order: ("run", r, href) / ("cstart"|"cend", id) / ("bookmark", name)."""
    for ch in el.iterchildren():
        t = ch.tag
        if t == qn("w:r"):
            yield "run", ch, href
        elif t == qn("w:hyperlink"):
            yield from _walk(ch, ch)
        elif t == qn("w:sdt"):
            c = ch.find(qn("w:sdtContent"))
            if c is not None:
                yield from _walk(c, href)
        elif t in _DIVE:
            yield from _walk(ch, href)
        elif t == qn("w:commentRangeStart"):
            yield "cstart", ch.get(qn("w:id")), None
        elif t == qn("w:commentRangeEnd"):
            yield "cend", ch.get(qn("w:id")), None
        elif t == qn("w:bookmarkStart"):
            yield "bookmark", ch.get(qn("w:name")), None


def _twips(v):
    try:
        return int(v) / 20.0
    except (TypeError, ValueError):
        return None


class _Loader:
    def __init__(self, path: str, doc: QTextDocument):
        self.d = docx.Document(path)
        self.doc = doc
        self.warn: set[str] = set()
        self.cur = QTextCursor(doc)
        self.first = True
        self.cur_list = None
        self.cur_list_kind = None
        self.active_comments: list[str] = []
        self.comment_ids: dict[str, str] = {}
        self.used_comments: set[str] = set()
        self.note_refs: list[tuple[str, str]] = []   # (docx id, app id) in order
        self.img_n = 0
        self.pending_break = False
        self.toc_frame = None
        self.toc_depth = 0
        self.defaults = self._doc_defaults()

    # -------------------------------------------------- styles and spacing
    def _doc_defaults(self):
        out = {"before": None, "after": None, "line": None, "rule": None}
        try:
            sp = self.d.styles.element.find(qn("w:docDefaults")).find(qn("w:pPrDefault")).find(
                qn("w:pPr")).find(qn("w:spacing"))
        except AttributeError:
            sp = None
        if sp is not None:
            out["before"] = _twips(sp.get(qn("w:before")))
            out["after"] = _twips(sp.get(qn("w:after")))
            if sp.get(qn("w:line")):
                out["line"] = int(sp.get(qn("w:line")))
                out["rule"] = sp.get(qn("w:lineRule")) or "auto"
        return out

    @staticmethod
    def _chain(p, attr):
        v = getattr(p.paragraph_format, attr)
        st = p.style
        seen = 0
        while v is None and st is not None and seen < 20:
            v = getattr(st.paragraph_format, attr)
            st = st.base_style
            seen += 1
        return v

    def _spacing(self, p, bf: QTextBlockFormat, name: str, in_cell: bool):
        dflt_before, dflt_after = _spacing_default(name)
        own = p.paragraph_format
        if in_cell:
            before = own.space_before.pt if own.space_before is not None else 0
            after = own.space_after.pt if own.space_after is not None else 0
            bf.setTopMargin(before * PX)
            bf.setBottomMargin(after * PX)
        else:
            sb, sa = self._chain(p, "space_before"), self._chain(p, "space_after")
            before = sb.pt * PX if sb is not None else (self.defaults["before"] * PX if self.defaults["before"]
                                                          is not None else dflt_before)
            after = sa.pt * PX if sa is not None else (self.defaults["after"] * PX if self.defaults["after"]
                                                        is not None else dflt_after)
            bf.setTopMargin(round(before * 2) / 2)
            bf.setBottomMargin(round(after * 2) / 2)
        ls = own.line_spacing if in_cell else self._chain(p, "line_spacing")
        rule = own.line_spacing_rule if in_cell else self._chain(p, "line_spacing_rule")
        if ls is None and not in_cell and self.defaults["line"]:
            if self.defaults["rule"] == "auto":
                ls = self.defaults["line"] / 240
            else:
                ls, rule = Pt(self.defaults["line"] / 20), (WD_LINE_SPACING.EXACTLY if self.defaults["rule"] ==
                                                            "exact" else WD_LINE_SPACING.AT_LEAST)
        T = QTextBlockFormat.LineHeightTypes
        if ls is None:
            bf.setLineHeight(100.0 if in_cell else LINE_HEIGHT, T.ProportionalHeight.value)
        elif not hasattr(ls, "pt"):
            bf.setLineHeight(round(float(ls) * 100, 1), T.ProportionalHeight.value)
        elif rule == WD_LINE_SPACING.EXACTLY:
            bf.setLineHeight(ls.pt * PX, T.FixedHeight.value)
        else:
            bf.setLineHeight(ls.pt * PX, T.MinimumHeight.value)

    # -------------------------------------------------- blocks
    def _new_block(self, bf: QTextBlockFormat, cf: QTextCharFormat):
        if self.pending_break:
            bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
            self.pending_break = False
        if self.first:
            self.cur.setBlockFormat(bf)
            self.cur.setBlockCharFormat(cf)
            self.first = False
        else:
            self.cur.insertBlock(bf, cf)

    def run(self) -> list[str]:
        d, doc = self.d, self.doc
        doc.clear()
        self.cur = QTextCursor(doc)
        self._load_comments()
        self.notes = self._load_footnote_texts()
        for el in _iter_body(d.element.body):
            if el.tag == qn("w:tbl"):
                self._table(el)
            else:
                self._paragraph(Paragraph(el, d._body), in_cell=False)
        self._close_toc()
        self._page_setup()
        self._props()
        self._finish_notes()
        layout.set_meta(doc, "comments", {k: v for k, v in self.comments.items() if k in self.used_comments})
        doc.setModified(False)
        doc.clearUndoRedoStacks()
        return sorted(self.warn)

    def _paragraph(self, p: Paragraph, in_cell: bool):
        el = p._p
        instr = "".join(el.xpath(".//w:instrText/text()"))
        if not in_cell and self.toc_frame is None and re.match(r"\s*TOC\b", instr):
            self._open_toc()
        style = (p.style.name if p.style is not None else "Normal") or "Normal"
        name = "Normal"
        m = re.match(r"Heading (\d)", style)
        if m:
            name = f"Heading {min(int(m.group(1)), 6)}"
        elif style in ("Title", "Subtitle"):
            name = style
        elif style in ("Quote", "Intense Quote"):
            name = "Quote"
        bf = QTextBlockFormat()
        apply_style_to_block_format(bf, name)
        level = bf.headingLevel()
        if p.alignment in ALIGN_IN:
            bf.setAlignment(ALIGN_IN[p.alignment])
        pf = p.paragraph_format
        if pf.first_line_indent is not None and pf.first_line_indent.pt:
            bf.setTextIndent(pf.first_line_indent.pt * PX)
        if pf.left_indent is not None and pf.left_indent.pt and not level:
            bf.setLeftMargin(pf.left_indent.pt * PX)
        if pf.right_indent is not None and pf.right_indent.pt and not level:
            bf.setRightMargin(pf.right_indent.pt * PX)
        if pf.page_break_before:
            bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
        self._spacing(p, bf, name, in_cell)
        try:
            tabs = []
            for ts in pf.tab_stops:
                kind = {WD_TAB_ALIGNMENT.RIGHT: QTextOption.RightTab, WD_TAB_ALIGNMENT.CENTER:
                        QTextOption.CenterTab}.get(ts.alignment, QTextOption.LeftTab)
                tabs.append(QTextOption.Tab(max(0.0, ts.position.pt * PX - bf.leftMargin()), kind))
            if tabs:
                bf.setTabPositions(tabs)
        except Exception:  # noqa: BLE001 - odd tab stops are cosmetic
            pass
        if self.toc_frame is not None:
            bf.setProperty(TOC_PROP, int(re.sub(r"\D", "", style) or 1) if style.startswith("TOC") else 1)
        text_runs = el.xpath(".//w:t")
        if X.has_bottom_border(el) and not any((t.text or "").strip() for t in text_runs) \
                and not el.xpath(".//w:drawing"):
            bf.setProperty(QTextFormat.BlockTrailingHorizontalRulerWidth, QTextLength(QTextLength.PercentageLength,
                                                                                       100))
        cf_block = style_char_format(name)
        self._new_block(bf, cf_block)

        is_list = "List" in style and "Paragraph" not in style and "Continue" not in style or \
            el.pPr is not None and el.pPr.numPr is not None
        if is_list and not level and not in_cell and self.toc_frame is None:
            kind = "number" if "Number" in style else "bullet"
            if el.pPr is not None and el.pPr.numPr is not None and "List" not in style:
                kind = self._num_kind(el)
            depth = int(m2.group(1)) if (m2 := re.search(r"(\d)$", style)) else 1
            ilvl = el.xpath("./w:pPr/w:numPr/w:ilvl/@w:val")
            if ilvl:
                depth = int(ilvl[0]) + 1
            if self.cur_list is not None and self.cur_list_kind == (kind, depth):
                self.cur_list.add(self.cur.block())
            else:
                lf = QTextListFormat()
                lf.setStyle(QTextListFormat.ListDecimal if kind == "number" else
                            (QTextListFormat.ListDisc, QTextListFormat.ListCircle, QTextListFormat.ListSquare)
                            [(depth - 1) % 3])
                lf.setIndent(depth)
                self.cur_list = self.cur.createList(lf)
                self.cur_list_kind = (kind, depth)
        elif not in_cell:
            self.cur_list = None

        styled = name != "Normal"
        for kind, obj, link in _walk(el):
            if kind == "cstart":
                self.active_comments.append(obj)
            elif kind == "cend":
                if obj in self.active_comments:
                    self.active_comments.remove(obj)
            elif kind == "bookmark":
                if obj and not obj.startswith("_GoBack"):
                    self._bookmarks = getattr(self, "_bookmarks", []) + [obj]
            else:
                self._run(obj, p, cf_block, styled, link)
        if el.pPr is not None and el.pPr.find(qn("w:sectPr")) is not None:
            self.pending_break = True      # a section break starts the next section on a new page
        if self.toc_frame is not None:
            self.toc_depth += len(el.xpath(".//w:fldChar[@w:fldCharType='begin']"))
            self.toc_depth -= len(el.xpath(".//w:fldChar[@w:fldCharType='end']"))
            if self.toc_depth <= 0:
                self._close_toc()

    def _num_kind(self, p_el) -> str:
        try:
            num_id = p_el.pPr.numPr.numId.val
            ilvl = p_el.pPr.numPr.ilvl.val if p_el.pPr.numPr.ilvl is not None else 0
            numbering = self.d.part.numbering_part.element
            num = numbering.num_having_numId(num_id)
            abs_id = num.abstractNumId.val
            for a in numbering.findall(qn("w:abstractNum")):
                if a.get(qn("w:abstractNumId")) == str(abs_id):
                    for lvl in a.findall(qn("w:lvl")):
                        if lvl.get(qn("w:ilvl")) == str(ilvl):
                            fmt = lvl.find(qn("w:numFmt"))
                            if fmt is not None and fmt.get(qn("w:val")) not in ("bullet", "none"):
                                return "number"
        except Exception:  # noqa: BLE001 - numbering definitions vary a lot
            pass
        return "bullet"

    def _char_format(self, run: Run, base: QTextCharFormat, styled: bool) -> QTextCharFormat:
        cf = QTextCharFormat(base)
        if run.bold is not None:
            cf.setFontWeight(QFont.Bold if run.bold else QFont.Normal)
        if run.italic is not None:
            cf.setFontItalic(bool(run.italic))
        if run.underline:
            cf.setFontUnderline(True)
        if run.font.strike:
            cf.setFontStrikeOut(True)
        if run.font.size and not styled:
            cf.setFontPointSize(run.font.size.pt)
        if run.font.name:
            cf.setFontFamilies([run.font.name])
        if run.font.superscript:
            cf.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
        elif run.font.subscript:
            cf.setVerticalAlignment(QTextCharFormat.AlignSubScript)
        try:
            if run.font.color is not None and run.font.color.rgb is not None and not styled:
                cf.setForeground(QColor(f"#{run.font.color.rgb}"))
        except (ValueError, AttributeError):
            pass
        rp = run._r.rPr
        if rp is not None:
            hl = rp.find(qn("w:highlight"))
            shd = rp.find(qn("w:shd"))
            if hl is not None and hl.get(qn("w:val")) not in (None, "none"):
                cf.setBackground(QColor(HIGHLIGHT.get(hl.get(qn("w:val")), "#fff200")))
            elif shd is not None and shd.get(qn("w:fill")) not in (None, "auto", "FFFFFF"):
                cf.setBackground(QColor("#" + shd.get(qn("w:fill"))))
        if self.active_comments:
            cid = self.comment_ids.get(self.active_comments[-1])
            if cid:
                cf.setProperty(COMMENT_PROP, cid)
                self.used_comments.add(cid)
        names = getattr(self, "_bookmarks", [])
        if names:
            cf.setAnchorNames(names)
            self._bookmarks = []
        return cf

    def _run(self, r_el, p, cf_block, styled, link):
        run = Run(r_el, p)
        cf = self._char_format(run, cf_block, styled)
        if link is not None:
            rid = link.get(qn("r:id"))
            anchor = link.get(qn("w:anchor"))
            url = self.d.part.rels[rid].target_ref if rid and rid in self.d.part.rels else (
                f"#{anchor}" if anchor else "")
            if url:
                cf.setAnchor(True)
                cf.setAnchorHref(url)
                if self.toc_frame is None:
                    cf.setForeground(QColor("#0563c1"))
                    cf.setFontUnderline(True)
        buf = []

        def flush():
            if buf:
                self.cur.insertText(XML_ILLEGAL.sub("", "".join(buf)), cf)
                buf.clear()
        for ch in r_el.iterchildren():
            t = ch.tag
            if t == qn("w:t"):
                buf.append(ch.text or "")
            elif t == qn("w:tab"):
                buf.append("\t")
            elif t in (qn("w:br"), qn("w:cr")):
                kind = ch.get(qn("w:type"))
                if kind == "page":
                    flush()
                    self._page_break_inline(cf)
                elif kind != "column":
                    buf.append(" ")
            elif t == qn("w:noBreakHyphen"):
                buf.append("‑")
            elif t == qn("w:softHyphen"):
                buf.append("­")
            elif t == qn("w:sym"):
                try:
                    buf.append(chr(int(ch.get(qn("w:char")), 16)))
                except (TypeError, ValueError):
                    pass
            elif t == qn("w:drawing"):
                flush()
                self._image(ch, cf)
            elif t in (qn("w:pict"), qn("w:object")):
                self.warn.add("images in an old format")
            elif t == qn("w:footnoteReference"):
                flush()
                self._note_ref(ch.get(qn("w:id")), cf)
            elif t == qn("w:endnoteReference"):
                self.warn.add("endnotes")
        flush()

    def _page_break_inline(self, cf):
        """<w:br w:type="page"/>: what follows starts a new page (in a new block unless nothing came before)."""
        b = self.cur.block()
        bf = b.blockFormat()
        bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
        if b.text():
            bf.clearProperty(QTextFormat.BlockTrailingHorizontalRulerWidth)
            self.cur.insertBlock(bf, cf)
        else:
            self.cur.setBlockFormat(bf)

    def _image(self, drawing, cf):
        blip = drawing.xpath(".//a:blip/@r:embed")
        ext = drawing.xpath(".//wp:extent")
        if not blip or blip[0] not in self.d.part.related_parts:
            self.warn.add("linked images")
            return
        part = self.d.part.related_parts[blip[0]]
        data = part.blob
        self.img_n += 1
        name = f"docx-img-{self.img_n}-{uuid.uuid4().hex[:8]}{os.path.splitext(str(part.partname))[1]}"
        self.doc.addResource(QTextDocument.ImageResource, QUrl(name), QByteArray(data))
        f = QTextImageFormat()
        f.setName(name)
        if ext:
            f.setWidth(int(ext[0].get("cx")) / 9525)
            f.setHeight(int(ext[0].get("cy")) / 9525)
        if cf.hasProperty(COMMENT_PROP):
            f.setProperty(COMMENT_PROP, cf.property(COMMENT_PROP))
        self.cur.insertImage(f)

    # -------------------------------------------------- tables
    def _table(self, tbl_el):
        from docx.table import Table, _Cell
        t = Table(tbl_el, self.d._body)
        # the grid from the XML itself: gridSpan for merged columns, vMerge for merged rows
        cells = []      # [row, col, rowspan, colspan, tc]
        grid: dict[tuple[int, int], list] = {}
        cols = 0
        for r, tr in enumerate(tbl_el.tr_lst):
            c = 0
            gb = tr.trPr.find(qn("w:gridBefore")) if tr.trPr is not None else None
            if gb is not None:
                c = int(gb.get(qn("w:val"), 0))
            for tc in tr.tc_lst:
                span = max(1, tc.grid_span)
                above = grid.get((r - 1, c))
                if tc.vMerge == "continue" and above is not None:
                    above[2] = r - above[0] + 1
                    origin = above
                else:
                    origin = [r, c, 1, span, tc]
                    cells.append(origin)
                for k in range(span):
                    grid[(r, c + k)] = origin
                c += span
            cols = max(cols, c)
        rows = len(tbl_el.tr_lst)
        if not rows or not cols:
            return
        # inserted at the end of the current block, a table needs no new paragraph before it
        self.first = False
        self.pending_break = False
        self.cur_list = None
        fmt = table_format(cols)
        widths = [g.w for g in tbl_el.tblGrid.gridCol_lst] if tbl_el.tblGrid is not None else []
        if len(widths) == cols and all(w for w in widths):
            total = sum(widths)
            fmt.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, 100 * w / total)
                                           for w in widths])
        heads = 0
        for tr in tbl_el.tr_lst:
            if tr.trPr is not None and tr.trPr.find(qn("w:tblHeader")) is not None:
                heads += 1
            else:
                break
        if heads:
            fmt.setHeaderRowCount(heads)
        table = self.cur.insertTable(rows, cols, fmt)
        for r, c, rs, cs, tc in cells:
            cell = _Cell(tc, t)
            self.cur = table.cellAt(r, c).firstCursorPosition()
            self.first = True
            for item in _iter_body(tc):
                if item.tag == qn("w:p"):
                    self._paragraph(Paragraph(item, cell), in_cell=True)
                else:  # nested table: keep its text
                    self.warn.add("nested tables (kept as text)")
                    for row in item.iterchildren(qn("w:tr")):
                        self._new_block(block_format(), base_char_format())
                        self.cur.insertText("	".join("".join(x.text or "" for x in tc2.iter(qn("w:t")))
                                                      for tc2 in row.iterchildren(qn("w:tc"))))
        # merge after filling: the covered cells are empty, so nothing gets appended to the merged cell
        for r, c, rs, cs, tc in cells:
            if rs > 1 or cs > 1:
                table.mergeCells(r, c, rs, cs)
        self.cur_list = None
        self.cur = QTextCursor(self.doc)
        self.cur.setPosition(table.lastPosition() + 1)
        self.first = True     # the block after the table already exists: the next paragraph fills it

    # -------------------------------------------------- table of contents
    def _open_toc(self):
        self.first = False
        ff = QTextFrameFormat()
        ff.setProperty(FRAME_PROP, "toc")
        ff.setBottomMargin(8)
        self.toc_frame = self.cur.insertFrame(ff)
        self.first = True
        self.toc_depth = 0
        self.cur_list = None

    def _close_toc(self):
        if self.toc_frame is None:
            return
        f = self.toc_frame
        self.toc_frame = None
        self.cur = QTextCursor(self.doc)
        self.cur.setPosition(f.lastPosition() + 1)
        self.first = True

    # -------------------------------------------------- comments, notes, setup, properties
    def _load_comments(self):
        self.comments = {}
        try:
            items = list(self.d.comments)
        except Exception:  # noqa: BLE001 - no comments part
            items = []
        for i, c in enumerate(items):
            cid = f"c{i + 1}"
            self.comment_ids[str(c.comment_id)] = cid
            ts = c.timestamp
            self.comments[cid] = {"author": c.author or "", "initials": c.initials or "",
                                  "date": ts.isoformat(timespec="minutes") if ts else "", "text": c.text}

    def _load_footnote_texts(self) -> dict:
        root = X.footnotes_root(self.d)
        out = {}
        if root is None:
            return out
        for fn in root.findall(qn("w:footnote")):
            if fn.get(qn("w:type")) in ("separator", "continuationSeparator", "continuationNotice"):
                continue
            out[fn.get(qn("w:id"))] = fn
        return out

    def _note_ref(self, did: str, cf: QTextCharFormat):
        nid = f"n{len(self.note_refs) + 1}"
        self.note_refs.append((did, nid))
        f = QTextCharFormat(cf)
        f.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
        f.setProperty(NOTE_PROP, nid)
        self.cur.insertText(str(len(self.note_refs)), f)

    def _finish_notes(self):
        if not self.note_refs:
            return
        from . import notes
        texts = {}
        for did, nid in self.note_refs:
            fn = self.notes.get(did)
            if fn is None:
                texts[nid] = []
                continue
            parts = []
            for p_el in fn.findall(qn("w:p")):
                para = []
                for kind, obj, link in _walk(p_el):
                    if kind != "run":
                        continue
                    run = Run(obj, None)
                    if obj.find(qn("w:footnoteRef")) is not None:
                        continue
                    text = "".join((c.text or "") if c.tag == qn("w:t") else "\t" if c.tag == qn("w:tab") else ""
                                   for c in obj.iterchildren())
                    if text:
                        para.append((text, bool(run.bold), bool(run.italic)))
                parts.append(para)
            # drop the single space Word puts after the footnote mark
            if parts and parts[0] and parts[0][0][0].startswith(" "):
                t, b, i = parts[0][0]
                parts[0][0] = (t[1:], b, i)
            texts[nid] = parts
        notes.build(self.doc, [nid for _, nid in self.note_refs], texts)

    def _page_setup(self):
        s = layout.PageSetup()
        try:
            sec = self.d.sections[0]
        except IndexError:
            layout.set_setup(self.doc, s)
            return
        emu_in = 914400
        if sec.page_width and sec.page_height:
            w, h = sec.page_width / emu_in, sec.page_height / emu_in
            s.landscape = w > h
            pw, ph = (h, w) if s.landscape else (w, h)
            s.size = layout.match_size(pw, ph)
            s.width, s.height = (layout.SIZES[s.size] if s.size in layout.SIZES else (round(pw, 2), round(ph, 2)))
        for attr in ("top", "bottom", "left", "right"):
            v = getattr(sec, f"{attr}_margin")
            if v is not None:
                setattr(s, attr, round(v / emu_in, 2))
        self._header_footer(sec, s)
        if len(self.d.sections) > 1:
            self.warn.add("several page-setup sections (the first one is used)")
        layout.set_setup(self.doc, s)

    def _header_footer(self, sec, s: layout.PageSetup):
        for which in ("header", "footer"):
            hf = getattr(sec, which)
            try:
                if hf.is_linked_to_previous:
                    continue
                paras = hf.paragraphs
            except Exception:  # noqa: BLE001
                continue
            text, align = "", "center"
            for p in paras:
                slots = [[]]
                for kind, obj, _ in _walk(p._p):
                    if kind != "run":
                        continue
                    for ch in obj.iterchildren():
                        if ch.tag == qn("w:t"):
                            slots[-1].append(ch.text or "")
                        elif ch.tag == qn("w:tab"):
                            slots.append([])
                        elif ch.tag == qn("w:instrText") and (ch.text or "").strip():
                            slots[-1].append("{" + ch.text.strip().split()[0].upper() + "}")
                # fldSimple fields: their cached result is a run, mark them by the instruction
                for fs in p._p.iter(qn("w:fldSimple")):
                    instr = (fs.get(qn("w:instr")) or "").strip().split()
                    if instr:
                        shown = "".join(t.text or "" for t in fs.iter(qn("w:t")))
                        for sl in slots:
                            for i, piece in enumerate(sl):
                                if piece == shown and shown:
                                    sl[i] = "{" + instr[0].upper() + "}"
                                    break
                            else:
                                continue
                            break
                strs = ["".join(sl) for sl in slots]
                # strip the cached result runs of complex fields (between separate and end)
                strs = [re.sub(r"\{(PAGE|NUMPAGES)\}\d*", r"{\1}", x) for x in strs]
                if len(strs) == 1:
                    a = {WD_ALIGN_PARAGRAPH.CENTER: "center", WD_ALIGN_PARAGRAPH.RIGHT: "right"}.get(p.alignment,
                                                                                                  "left")
                    named = [(a, strs[0])]
                else:
                    named = list(zip(("left", "center", "right"), strs))
                for side, txt in named:
                    if "{PAGE}" in txt:
                        s.numbers = f"{which}-{side}"
                        s.number_format = "page_of" if "{NUMPAGES}" in txt else "page" if re.search(
                            r"page\s*\{PAGE\}", txt, re.I) else "n"
                        txt = re.sub(r"(?i)page\s*\{PAGE\}(\s*of\s*\{NUMPAGES\})?|\{PAGE\}(\s*of\s*\{NUMPAGES\})?",
                                     "", txt)
                    txt = re.sub(r"\{[A-Z]+\}", "", txt).strip()
                    if txt and not text:
                        text, align = txt, side
            setattr(s, which, text)
            setattr(s, f"{which}_align", align)

    def _props(self):
        cp = self.d.core_properties
        props = {"title": cp.title or "", "author": cp.author or "", "subject": cp.subject or "",
                 "keywords": cp.keywords or ""}
        if props["author"] == "python-docx":
            props["author"] = ""
        layout.set_meta(self.doc, "props", props)
        if props["title"]:
            self.doc.setMetaInformation(QTextDocument.DocumentTitle, props["title"])


HIGHLIGHT = {"yellow": "#ffff00", "green": "#00ff00", "cyan": "#00ffff", "magenta": "#ff00ff", "blue": "#0000ff",
             "red": "#ff0000", "darkBlue": "#000080", "darkCyan": "#008080", "darkGreen": "#008000",
             "darkMagenta": "#800080", "darkRed": "#800000", "darkYellow": "#808000", "darkGray": "#808080",
             "lightGray": "#c0c0c0", "black": "#000000", "white": "#ffffff"}


def table_format(cols: int) -> QTextTableFormat:
    fmt = QTextTableFormat()
    fmt.setBorder(1)
    fmt.setBorderBrush(QColor("#8d949e"))
    fmt.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
    fmt.setBorderCollapse(True)
    fmt.setCellPadding(5)
    fmt.setCellSpacing(0)
    fmt.setWidth(QTextLength(QTextLength.PercentageLength, 100))
    fmt.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, 100 / cols)] * cols)
    fmt.setTopMargin(4)
    fmt.setBottomMargin(8)
    return fmt


# ------------------------------------------------------------------ save
def save(path: str, doc: QTextDocument, source_mode: bool = False):
    """source_mode: the document holds Markdown source text, written back exactly."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        _Saver(doc).save(path)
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
XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
NUMBERED = (QTextListFormat.ListDecimal, QTextListFormat.ListLowerAlpha, QTextListFormat.ListUpperAlpha,
            QTextListFormat.ListLowerRoman, QTextListFormat.ListUpperRoman)


def image_bytes(doc: QTextDocument, name: str) -> bytes | None:
    """The stored bytes of an image resource (PNG-encoded if it only exists as a decoded image)."""
    res = doc.resource(QTextDocument.ImageResource, QUrl(name))
    if isinstance(res, (QByteArray, bytes, bytearray)):
        data = bytes(res)
        if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:4] in (b"GIF8",) \
                or data[:2] == b"BM":
            return data
        img = QImage.fromData(QByteArray(data))
    elif isinstance(res, QImage):
        img = res
    elif res is not None and hasattr(res, "toImage"):
        img = res.toImage()
    else:
        return None
    if img.isNull():
        return None
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


class _Saver:
    def __init__(self, doc: QTextDocument):
        self.doc = doc
        self.d = docx.Document()
        self.setup = layout.get_setup(doc)
        self.comment_runs: dict[str, list] = {}
        self.bookmark_id = 0
        self.notes_root = None
        self.note_ids: dict[str, int] = {}
        from . import notes
        self.note_blocks = notes.note_blocks(doc)

    def _styles(self):
        st = self.d.styles
        normal = st["Normal"]
        normal.font.name = BASE_FONT
        normal.font.size = Pt(BASE_SIZE)
        npf = normal.paragraph_format
        npf.space_before, npf.space_after, npf.line_spacing = Pt(0), Pt(_spacing_default("Normal")[1] / PX), 1.15
        for name in ("Title", "Subtitle", "Quote") + tuple(f"Heading {i}" for i in range(1, 7)):
            try:
                s = st[name]
            except KeyError:
                continue
            before, after = _spacing_default(name)
            s.paragraph_format.space_before, s.paragraph_format.space_after = Pt(before / PX), Pt(after / PX)
            s.paragraph_format.line_spacing = 1.15
            cf = style_char_format(name)
            s.font.size = Pt(cf.fontPointSize())
            s.font.name = cf.fontFamilies()[0] if cf.fontFamilies() else BASE_FONT
            c = cf.foreground().color() if cf.foreground().style() != Qt.NoBrush else QColor("black")
            s.font.color.rgb = RGBColor(c.red(), c.green(), c.blue())
            s.font.bold = cf.fontWeight() >= QFont.DemiBold
            s.font.italic = cf.fontItalic()
            if name == "Quote":
                s.paragraph_format.left_indent = s.paragraph_format.right_indent = Pt(36)
            ppr_el = s.element.pPr
            if ppr_el is not None:      # the template's Title has a bottom rule the editor doesn't show
                for b in ppr_el.findall(qn("w:pBdr")):
                    ppr_el.remove(b)

    def save(self, path: str):
        d = self.d
        self._styles()
        body_items = list(_root_items(self.doc))
        for i, (kind, obj) in enumerate(body_items):
            if kind == "block":
                # Qt always keeps a paragraph before a leading table: don't write it as an empty line
                if i == 0 and len(body_items) > 1 and body_items[1][0] in ("table", "toc") and not obj.text():
                    continue
                self._block(d.add_paragraph(), obj)
            elif kind == "table":
                self._table(obj)
            elif kind == "toc":
                self._toc(obj)
            elif kind == "frame":
                for b in _frame_blocks(obj):
                    self._block(d.add_paragraph(), b)
        self._comments()
        self._page_setup()
        self._props()
        d.save(path)

    # -------------------------------------------------- paragraphs
    def _block(self, p: Paragraph, block, in_toc=False):
        bf = block.blockFormat()
        name = style_name(bf)
        level = bf.headingLevel()
        lst = block.textList()
        style = name if name != "Normal" else None
        if lst is not None and not level and name == "Normal":
            depth = max(1, min(3, lst.format().indent()))
            style = ("List Number" if lst.format().style() in NUMBERED else "List Bullet") + \
                (f" {depth}" if depth > 1 else "")
        if style:
            try:
                p.style = self.d.styles[style]
            except KeyError:
                pass
        pf = p.paragraph_format
        a = bf.alignment() & Qt.AlignHorizontal_Mask
        for k, v in ALIGN_OUT.items():
            if a == k:
                p.alignment = v
        if bf.textIndent():
            pf.first_line_indent = Pt(bf.textIndent() / PX)
        quote = name == "Quote"
        if bf.leftMargin() and not lst and not (quote and bf.leftMargin() == 48):
            pf.left_indent = Pt(bf.leftMargin() / PX)
        if bf.rightMargin() and not (quote and bf.rightMargin() == 48):
            pf.right_indent = Pt(bf.rightMargin() / PX)
        before, after = _spacing_default(name)
        if abs(bf.topMargin() - before) > 0.3:
            pf.space_before = Pt(round(bf.topMargin() / PX, 1))
        if abs(bf.bottomMargin() - after) > 0.3:
            pf.space_after = Pt(round(bf.bottomMargin() / PX, 1))
        T = QTextBlockFormat.LineHeightTypes
        lt, lh = bf.lineHeightType(), bf.lineHeight()
        if lt == T.ProportionalHeight.value and abs(lh - LINE_HEIGHT) > 0.5:
            pf.line_spacing = round(lh / 100, 3)
        elif lt == T.FixedHeight.value:
            pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            pf.line_spacing = Pt(lh / PX)
        elif lt == T.MinimumHeight.value:
            pf.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
            pf.line_spacing = Pt(lh / PX)
        if bf.pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore:
            pf.page_break_before = True
        for t in bf.tabPositions():
            kind = {QTextOption.RightTab: WD_TAB_ALIGNMENT.RIGHT, QTextOption.CenterTab: WD_TAB_ALIGNMENT.CENTER
                    }.get(t.type, WD_TAB_ALIGNMENT.LEFT)
            # Word measures tab stops from the page margin, Qt from the paragraph indent
            pf.tab_stops.add_tab_stop(Pt((t.position + bf.leftMargin()) / PX), kind)
        if bf.hasProperty(QTextFormat.BlockTrailingHorizontalRulerWidth):
            X.bottom_border(p)
        self._runs(p, block, styled=name != "Normal", in_toc=in_toc)

    def _runs(self, p: Paragraph, block, styled: bool, in_toc=False):
        link_el, link_href = None, None
        names = []
        strip_space = False
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            it += 1
            if not frag.isValid():
                continue
            cf = frag.charFormat()
            for n in cf.anchorNames():
                if n not in names:
                    names.append(n)
            if cf.hasProperty(NOTE_NUM_PROP):
                strip_space = True      # the footnote mark is written by Word itself, with its space
                continue
            if cf.isImageFormat():
                # one object character per picture; anything typed with the picture's format is plain text
                plain = QTextCharFormat(cf)
                for prop in (QTextFormat.ObjectType, QTextFormat.ImageName, QTextFormat.ImageWidth,
                             QTextFormat.ImageHeight):
                    plain.clearProperty(prop)
                for piece in re.split("(￼)", frag.text()):
                    if piece == "￼":
                        self._image(p, cf.toImageFormat())
                    elif piece:
                        run = p.add_run(XML_ILLEGAL.sub("", piece))
                        self._format_run(run, plain, styled, False)
                continue
            if cf.hasProperty(NOTE_PROP) and not in_toc:
                self._note_ref(p, cf.property(NOTE_PROP))
                continue
            href = cf.anchorHref() if cf.isAnchor() else ""
            if href != link_href:
                link_el = X.hyperlink(p, href) if href else None
                link_href = href
            parts = re.sub("[\x0b\x0c]", " ", frag.text()).split(" ")
            for i, part in enumerate(parts):
                if i:
                    br = p.add_run()
                    br.add_break()
                    if link_el is not None:
                        link_el.append(br._r)
                part = XML_ILLEGAL.sub("", part.replace("￼", ""))
                if strip_space and part.startswith(" "):
                    part = part[1:]
                strip_space = False
                if not part:
                    continue
                run = p.add_run(part)
                self._format_run(run, cf, styled, bool(href) and not in_toc)
                if link_el is not None:
                    link_el.append(run._r)
                cid = cf.property(COMMENT_PROP)
                if cid:
                    self.comment_runs.setdefault(cid, []).append(run)
        for n in names:
            self.bookmark_id += 1
            X.bookmark(p, self.bookmark_id, n)

    def _format_run(self, run, cf: QTextCharFormat, styled: bool, link: bool):
        if not styled:
            if cf.fontWeight() >= QFont.DemiBold:
                run.bold = True
            size = cf.fontPointSize()
            if size and abs(size - BASE_SIZE) > 0.1:
                run.font.size = Pt(size)
            fams = cf.fontFamilies()
            if fams and fams[0] != BASE_FONT:
                run.font.name = fams[0]
            if cf.foreground().style() != Qt.NoBrush and not link:
                c = cf.foreground().color()
                if (c.red(), c.green(), c.blue()) != (0, 0, 0):
                    run.font.color.rgb = RGBColor(c.red(), c.green(), c.blue())
        if link:
            run.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)
            run.underline = True
        if cf.fontItalic():
            run.italic = True
        if cf.fontUnderline() and not link:
            run.underline = True
        if cf.fontStrikeOut():
            run.font.strike = True
        va = cf.verticalAlignment()
        if va == QTextCharFormat.AlignSuperScript:
            run.font.superscript = True
        elif va == QTextCharFormat.AlignSubScript:
            run.font.subscript = True
        bg = cf.background()
        if bg.style() != Qt.NoBrush and bg.color().alpha() > 0:
            c = bg.color()
            X.shading(run, f"{c.red():02X}{c.green():02X}{c.blue():02X}")

    def _image(self, p: Paragraph, f: QTextImageFormat):
        data = image_bytes(self.doc, f.name())
        if not data:
            return
        img = QImage.fromData(QByteArray(data))
        w = f.width() or img.width()
        h = f.height() or (img.height() * w / img.width() if img.width() else img.height())
        run = p.add_run()
        try:
            run.add_picture(io.BytesIO(data), width=Emu(int(w * 9525)), height=Emu(int(h * 9525)))
        except Exception:  # noqa: BLE001 - unsupported image type: re-encode as PNG
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            run.add_picture(io.BytesIO(bytes(ba)), width=Emu(int(w * 9525)), height=Emu(int(h * 9525)))
        cid = f.property(COMMENT_PROP)
        if cid:
            self.comment_runs.setdefault(cid, []).append(run)

    # -------------------------------------------------- footnotes
    def _note_ref(self, p: Paragraph, nid: str):
        block = self.note_blocks.get(nid)
        if self.notes_root is None:
            self.notes_root = X.add_footnotes_part(self.d)
        fid = len(self.note_ids) + 1
        self.note_ids[nid] = fid
        X.footnote_reference_run(p, fid)
        np_el = X.new_footnote(self.notes_root, fid)
        if block is not None:
            self._runs(Paragraph(np_el, self.d._body), block, styled=False)

    # -------------------------------------------------- tables
    def _table(self, table: QTextTable):
        rows, cols = table.rows(), table.columns()
        t = self.d.add_table(rows=rows, cols=cols)
        try:
            t.style = self.d.styles["Table Grid"]
        except KeyError:
            pass
        s = self.setup
        content_w = s.page_inches()[0] - s.left - s.right
        cons = table.format().columnWidthConstraints()
        if len(cons) == cols and all(c.type() == QTextLength.PercentageLength for c in cons):
            fr = [c.rawValue() / 100 for c in cons]
        else:
            fr = [1 / cols] * cols
        widths = [Inches(content_w * f) for f in fr]
        t.autofit = False
        for c in range(cols):
            for r in range(rows):
                t.cell(r, c).width = widths[c]
        for i in range(min(rows, table.format().headerRowCount())):
            t.rows[i]._tr.get_or_add_trPr().append(X.el("w:tblHeader"))
        # merges first (python-docx merges cell contents)
        for r in range(rows):
            for c in range(cols):
                cell = table.cellAt(r, c)
                if cell.row() == r and cell.column() == c and (cell.rowSpan() > 1 or cell.columnSpan() > 1):
                    t.cell(r, c).merge(t.cell(r + cell.rowSpan() - 1, c + cell.columnSpan() - 1))
        for r in range(rows):
            for c in range(cols):
                cell = table.cellAt(r, c)
                if cell.row() != r or cell.column() != c:
                    continue
                dc = t.cell(r, c)
                b = cell.firstCursorPosition().block()
                end = cell.lastCursorPosition().block()
                first = True
                while b.isValid():
                    p = dc.paragraphs[0] if first else dc.add_paragraph()
                    first = False
                    self._block(p, b)
                    if b == end:
                        break
                    b = b.next()

    # -------------------------------------------------- table of contents
    def _toc(self, frame):
        blocks = list(_frame_blocks(frame))
        entries = [b for b in blocks if b.blockFormat().hasProperty(TOC_PROP)]
        title = [b for b in blocks if not b.blockFormat().hasProperty(TOC_PROP)]
        for b in title:
            self._block(self.d.add_paragraph(), b)
        if not entries:
            return
        for i, b in enumerate(entries):
            p = self.d.add_paragraph()
            if i == 0:
                X.complex_field_run(p, "begin")
                X.complex_field_run(p, None, 'TOC \\o "1-3" \\h \\z \\u')
                X.complex_field_run(p, "separate")
            self._block(p, b, in_toc=True)
            lv = b.blockFormat().property(TOC_PROP) or 1
            try:
                p.style = self.d.styles[f"TOC {lv}"]
            except KeyError:
                pass
            if i == len(entries) - 1:
                X.complex_field_run(p, "end")

    # -------------------------------------------------- comments, setup, properties
    def _comments(self):
        meta = layout.get_meta(self.doc, "comments", {}) or {}
        for cid, runs in self.comment_runs.items():
            c = meta.get(cid)
            if not c or not runs:
                continue
            com = self.d.add_comment(runs, text=c.get("text", ""), author=c.get("author", "") or "Author",
                                     initials=c.get("initials", "") or None)
            date = c.get("date")
            if date:
                try:
                    com._comment_elm.set(qn("w:date"), _dt.datetime.fromisoformat(date).strftime(
                        "%Y-%m-%dT%H:%M:00Z"))
                except (ValueError, AttributeError):
                    pass

    def _page_setup(self):
        s = self.setup
        sec = self.d.sections[0]
        w, h = s.page_inches()
        sec.orientation = WD_ORIENT.LANDSCAPE if s.landscape else WD_ORIENT.PORTRAIT
        sec.page_width, sec.page_height = Inches(w), Inches(h)
        sec.top_margin, sec.bottom_margin = Inches(s.top), Inches(s.bottom)
        sec.left_margin, sec.right_margin = Inches(s.left), Inches(s.right)
        sec.header_distance = Inches(min(0.5, s.top / 2))
        sec.footer_distance = Inches(min(0.5, s.bottom / 2))
        content_w = w - s.left - s.right
        where, _, side = s.numbers.partition("-")
        for which, text, align in (("header", s.header, s.header_align), ("footer", s.footer, s.footer_align)):
            num = where == which
            if not text.strip() and not num:
                continue
            hf = getattr(sec, which)
            hf.is_linked_to_previous = False
            p = hf.paragraphs[0]
            p.paragraph_format.tab_stops.add_tab_stop(Inches(content_w / 2), WD_TAB_ALIGNMENT.CENTER)
            p.paragraph_format.tab_stops.add_tab_stop(Inches(content_w), WD_TAB_ALIGNMENT.RIGHT)
            slots = {"left": [], "center": [], "right": []}
            if text.strip():
                slots[align if align in slots else "center"].append(("text", text.strip()))
            if num:
                if slots[side]:
                    slots[side].append(("text", " "))
                if s.number_format in ("page", "page_of"):
                    slots[side].append(("text", "Page "))
                slots[side].append(("field", "PAGE"))
                if s.number_format == "page_of":
                    slots[side] += [("text", " of "), ("field", "NUMPAGES")]
            used = [k for k in ("left", "center", "right") if slots[k]]
            last = {"left": 0, "center": 1, "right": 2}[used[-1]]
            for i, k in enumerate(("left", "center", "right")[:last + 1]):
                if i:
                    p.add_run("\t")
                for kind, val in slots[k]:
                    if kind == "text":
                        p.add_run(val)
                    else:
                        X.simple_field(p, val, "1")

    def _props(self):
        props = layout.get_meta(self.doc, "props", {}) or {}
        cp = self.d.core_properties
        cp.title = props.get("title", "") or self.doc.metaInformation(QTextDocument.DocumentTitle) or ""
        cp.author = props.get("author", "")
        cp.subject = props.get("subject", "")
        cp.keywords = props.get("keywords", "")
        cp.last_modified_by = props.get("author", "")
        cp.comments = ""
        now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0, tzinfo=None)
        cp.modified = now
        cp.created = now
        cp.revision = 1


def _root_items(doc: QTextDocument):
    """("block", QTextBlock) / ("table", QTextTable) / ("toc"|"frame", QTextFrame) in order; skips footnotes."""
    root = doc.rootFrame()
    it = root.begin()
    after_notes = False
    while not it.atEnd():
        f = it.currentFrame()
        if f is not None:
            kind = f.frameFormat().property(FRAME_PROP)
            if isinstance(f, QTextTable):
                yield "table", f
            elif kind == "toc":
                yield "toc", f
            elif kind != "notes":
                yield "frame", f
            after_notes = kind == "notes"
        else:
            b = it.currentBlock()
            # the empty paragraph Qt keeps after the notes frame is not part of the text
            if b.isValid() and not (after_notes and not b.text()):
                yield "block", b
            after_notes = False
        it += 1


def _frame_blocks(frame):
    b = frame.firstCursorPosition().block()
    end = frame.lastCursorPosition().block()
    while b.isValid():
        yield b
        if b == end:
            break
        b = b.next()


def export_pdf(path: str, doc: QTextDocument):
    return layout.export_pdf(path, doc)
