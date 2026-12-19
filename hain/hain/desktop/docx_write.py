"""Write a QTextDocument as a .docx: paragraphs, runs, pictures, tables and the table of contents.

Tracked changes, notes and comments come from docx_track._SaverNotes; styles, page setup and properties from
docx_page._SaverPage.
"""
from __future__ import annotations

import io
import re

import docx
from docx.enum.text import WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.shared import Emu, Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import (QFont, QImage, QTextBlockFormat, QTextCharFormat, QTextDocument, QTextFormat,
                           QTextImageFormat, QTextLength, QTextOption, QTextTable)

from . import docx_xml as X
from . import layout
from . import trackchanges as tc
from .docstyle import (ALIGN_OUT, BASE_FONT, BASE_SIZE, COMMENT_PROP, LINE_HEIGHT, NOTE_KIND_PROP, NOTE_NUM_PROP,
                       NOTE_PROP, NUMBERED, PX, TOC_PROP, XML_ILLEGAL, _frame_blocks, _root_items, _spacing_default,
                       image_bytes, style_name)
from .docx_page import _SaverPage
from .docx_track import _SaverNotes


class _Saver(_SaverNotes, _SaverPage):
    def __init__(self, doc: QTextDocument):
        self.doc = doc
        self.d = docx.Document()
        self.setup = layout.get_setup(doc)
        self.comment_runs: dict[str, list] = {}
        self.bookmark_id = 0
        self.notes_root = {"foot": None, "end": None}
        self.note_ids = {"foot": 0, "end": 0}
        self.rev_id = 0
        from . import notes
        self.note_blocks = {**notes.note_blocks(doc, "foot"), **notes.note_blocks(doc, "end")}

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
        if layout.get_meta(self.doc, "track"):
            X.set_track_revisions(d.settings.element, True)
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
        # tracked changes to the paragraph mark and to the paragraph's formatting
        mark = tc.para_info(block)
        if mark is not None and tc._has_mark(block):
            self.rev_id += 1
            X.paragraph_mark_revision(p._p, X.revision("w:ins" if mark[0] == "ins" else "w:del", self.rev_id,
                                                       mark[1], mark[2]))
            under = tc.para_under(block)
            if under is not None:       # a deleted mark another author inserted: <w:ins/> then <w:del/>
                self.rev_id += 1
                X.paragraph_mark_revision(p._p, X.revision("w:ins", self.rev_id, *under))
        pf_chg = tc.fmt_info(bf)
        if pf_chg is not None:
            self.rev_id += 1
            ch = X.revision("w:pPrChange", self.rev_id, pf_chg.get("a", ""), pf_chg.get("d", ""))
            ch.append(X.old_props(pf_chg.get("x", ""), "w:pPr"))
            X.paragraph_props_change(p._p, ch)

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
                rev = tc.full_info(cf)
                for piece in re.split("(￼)", frag.text()):
                    if piece == "￼":
                        run = self._image(p, cf.toImageFormat())
                        if run is not None:
                            self._track(run._r, rev)
                    elif piece:
                        run = p.add_run(XML_ILLEGAL.sub("", piece))
                        self._format_run(run, plain, styled, False)
                continue
            if cf.hasProperty(NOTE_PROP) and not in_toc:
                self._note_ref(p, cf.property(NOTE_PROP), "end" if cf.property(NOTE_KIND_PROP) == "end" else "foot",
                               tc.full_info(cf))
                continue
            rev = tc.full_info(cf)
            if rev is not None:
                cf = tc.plain(cf)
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
                    self._track(br._r, rev)
                part = XML_ILLEGAL.sub("", part.replace("￼", ""))
                if strip_space and part.startswith(" "):
                    part = part[1:]
                strip_space = False
                if not part:
                    continue
                run = p.add_run(part)
                self._format_run(run, cf, styled, bool(href) and not in_toc)
                self._format_change(run._r, cf)
                if link_el is not None:
                    link_el.append(run._r)
                self._track(run._r, rev)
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
        return run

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
