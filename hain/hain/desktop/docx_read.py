"""Read a .docx into a QTextDocument: paragraphs, runs, lists, pictures, tables and the table of contents.

Comments and notes come from docx_track._LoaderNotes; style colours, page setup and properties from
docx_page._LoaderPage.
"""
from __future__ import annotations

import json
import os
import re
import uuid

import docx
from docx.enum.text import WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from PySide6.QtCore import QByteArray, QUrl
from PySide6.QtGui import (QColor, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat,
                           QTextFrameFormat, QTextImageFormat, QTextLength, QTextListFormat, QTextOption)

from . import docx_xml as X
from . import layout
from . import trackchanges as tc
from .docstyle import (ALIGN_IN, COMMENT_PROP, FRAME_PROP, LINE_HEIGHT, PX, TOC_PROP, XML_ILLEGAL, _spacing_default,
                       apply_style_to_block_format, base_char_format, block_format, style_char_format, table_format)
from .docx_page import _LoaderPage
from .docx_track import _LoaderNotes, _REV, _change_json, _iter_body, _run_format, _twips, _walk


class _Loader(_LoaderNotes, _LoaderPage):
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
        self._style_colors()
        try:
            layout.set_meta(doc, "track", True if d.settings.element.find(qn("w:trackRevisions")) is not None
                            else None)
        except Exception:  # noqa: BLE001 - no settings part
            pass
        self.notes = {"foot": self._load_note_texts("foot"), "end": self._load_note_texts("end")}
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
        ppr_el = el.pPr
        if ppr_el is not None:
            mark_rpr = ppr_el.find(qn("w:rPr"))
            marks = {}
            for m in (mark_rpr if mark_rpr is not None else []):
                if m.tag in _REV:
                    marks.setdefault(_REV[m.tag], [m.get(qn("w:author")) or "", m.get(qn("w:date")) or ""])
            if "del" in marks:      # deleted (also when it was another author's insertion: both kept)
                bf.setProperty(tc.REV_PARA_PROP, json.dumps(["del", *marks["del"]] + marks.get("ins", [])))
            elif "ins" in marks:
                bf.setProperty(tc.REV_PARA_PROP, json.dumps(["ins", *marks["ins"]]))
            chg = ppr_el.find(qn("w:pPrChange"))
            if chg is not None:
                bf.setProperty(tc.REV_PFMT_PROP, _change_json(chg, "w:pPr"))
        cf_block = style_char_format(name, self.doc)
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
        for kind, obj, link, rev in _walk(el):
            if kind == "cstart":
                self.active_comments.append(obj)
            elif kind == "cend":
                if obj in self.active_comments:
                    self.active_comments.remove(obj)
            elif kind == "bookmark":
                if obj and not obj.startswith("_GoBack"):
                    self._bookmarks = getattr(self, "_bookmarks", []) + [obj]
            else:
                self._run(obj, p, cf_block, styled, link, rev)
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
        cf = _run_format(run, base, styled)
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

    def _run(self, r_el, p, cf_block, styled, link, rev=None):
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
        rp = r_el.rPr
        chg = rp.find(qn("w:rPrChange")) if rp is not None else None
        if chg is not None:
            cf.setProperty(tc.REV_FMT_PROP, _change_json(chg, "w:rPr"))
        if rev is not None:
            cf = tc.mark(cf, *rev)
        buf = []

        def flush():
            if buf:
                self.cur.insertText(XML_ILLEGAL.sub("", "".join(buf)), cf)
                buf.clear()
        for ch in r_el.iterchildren():
            t = ch.tag
            if t in (qn("w:t"), qn("w:delText")):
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
            elif t in (qn("w:footnoteReference"), qn("w:endnoteReference")):
                flush()
                # a tracked reference keeps its change (a note's own text is never marked by it)
                self._note_ref(ch.get(qn("w:id")), cf, "foot" if t == qn("w:footnoteReference") else "end")
        flush()

    def _page_break_inline(self, cf):
        """<w:br w:type="page"/>: what follows starts a new page (in a new block unless nothing came before)."""
        b = self.cur.block()
        bf = b.blockFormat()
        bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
        if b.text():
            bf.clearProperty(QTextFormat.BlockTrailingHorizontalRulerWidth)
            own = b.blockFormat()
            if own.hasProperty(tc.REV_PARA_PROP):
                own.clearProperty(tc.REV_PARA_PROP)
                self.cur.setBlockFormat(own)
            self.cur.insertBlock(bf, tc.plain(cf))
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
        for prop in (COMMENT_PROP, tc.REV_PROP, tc.REV_AUTHOR_PROP, tc.REV_DATE_PROP, tc.REV_FMT_PROP,
                     tc.REV_UNDER_PROP):
            if cf.hasProperty(prop):
                f.setProperty(prop, cf.property(prop))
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
