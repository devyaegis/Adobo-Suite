"""Headings: the Navigation pane and the table of contents (References ▸ Table of contents)."""
from __future__ import annotations

from PySide6.QtCore import QSizeF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QTextCharFormat, QTextCursor, QTextFrameFormat, QTextOption
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from . import docio, layout


def headings(doc, max_level: int = 6) -> list[tuple[int, str, int]]:
    """(level, text, block number) of every heading outside the table of contents and the footnotes."""
    skip = []
    for kind in ("toc", "notes"):
        for f in docio.frames(doc, kind):
            skip.append((f.firstPosition(), f.lastPosition()))
    out = []
    b = doc.begin()
    while b.isValid():
        lv = b.blockFormat().headingLevel()
        if lv and lv <= max_level and b.text().strip() and not any(a <= b.position() <= z for a, z in skip):
            out.append((lv, b.text().strip().replace(" ", " "), b.blockNumber()))
        b = b.next()
    return out


class NavigationPane(QWidget):
    """Word's Navigation pane: the document's headings; click one to go there."""
    jump = Signal(int)     # block number

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 6, 10)
        lay.setSpacing(6)
        title = QLabel("Navigation", objectName="section")
        lay.addWidget(title)
        self.list = QListWidget(objectName="nav")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.empty = QLabel("Headings you add appear here. Use the Heading styles on the Home tab.",
                            objectName="muted")
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty)
        lay.addWidget(self.list, 1)
        self.list.itemClicked.connect(lambda it: self.jump.emit(it.data(Qt.UserRole)))
        self.list.itemActivated.connect(lambda it: self.jump.emit(it.data(Qt.UserRole)))
        self.setMinimumWidth(180)
        self._sig = None

    def refresh(self, doc, current_block: int = -1):
        hs = headings(doc)
        sig = tuple(hs)
        if sig != self._sig:
            self._sig = sig
            self.list.clear()
            for lv, text, bn in hs:
                it = QListWidgetItem(("    " * (lv - 1)) + text)
                it.setData(Qt.UserRole, bn)
                it.setToolTip(text)
                f = it.font()
                if lv == 1:
                    f.setBold(True)
                it.setFont(f)
                self.list.addItem(it)
        self.empty.setVisible(not hs)
        self.list.setVisible(bool(hs))
        self.select_current(current_block)

    def select_current(self, block: int):
        best = -1
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) <= block:
                best = i
        self.list.blockSignals(True)
        if best >= 0:
            self.list.setCurrentRow(best)
        else:
            self.list.clearSelection()
        self.list.blockSignals(False)


# ------------------------------------------------------------------ table of contents
TOC_TITLE = "Contents"


def _pages(doc, block_numbers: list[int]) -> dict[int, int]:
    """Printed page of each block, from a paginated copy at print-layout resolution."""
    s = layout.get_setup(doc)
    clone = doc.clone()
    img = QImage(4, 4, QImage.Format_RGB32)
    img.setDotsPerMeterX(round(layout.PPI / 0.0254))
    img.setDotsPerMeterY(round(layout.PPI / 0.0254))
    clone.documentLayout().setPaintDevice(img)
    layout.apply_margins(clone, s)
    pw, ph = s.page_px()
    clone.setPageSize(QSizeF(pw, ph))
    lay = clone.documentLayout()
    out = {}
    for n in block_numbers:
        b = clone.findBlockByNumber(n)
        out[n] = int(lay.blockBoundingRect(b).top() // ph) + 1 if b.isValid() else 1
    return out


def _title_formats():
    bf = docio.block_format()
    bf.setTopMargin(6)
    bf.setBottomMargin(10)
    cf = docio.base_char_format()
    cf.setFontPointSize(16)
    cf.setFontWeight(700)
    cf.setForeground(QColor(docio.STYLE_COLORS["Heading 1"]))
    return bf, cf


def _fill(doc, frame, entries, pages, content_w):
    """entries: (level, text, name); pages: page numbers in the same order (or empty)."""
    c = QTextCursor(doc)
    c.setPosition(frame.firstPosition())
    c.setPosition(frame.lastPosition(), QTextCursor.KeepAnchor)
    c.removeSelectedText()
    bf, cf = _title_formats()
    c.setBlockFormat(bf)
    c.setBlockCharFormat(cf)
    c.insertText(TOC_TITLE, cf)
    for i, (lv, text, name) in enumerate(entries):
        ebf = docio.block_format()
        ebf.setBottomMargin(3 if lv > 1 else 5)
        ebf.setTopMargin(0)
        # Indent sub-entries with a leading tab stop, not a paragraph indent: Qt scales tab stops with the
        # zoom but not horizontal indents, so an indented entry's right tab overflowed and its page number
        # wrapped to a second line below 100%. Keep clear of the edge too (glyph rounding at small zooms).
        tabs = [QTextOption.Tab((lv - 1) * 22, QTextOption.LeftTab)] if lv > 1 else []
        ebf.setTabPositions(tabs + [QTextOption.Tab(content_w - 16, QTextOption.RightTab)])
        ebf.setProperty(docio.TOC_PROP, lv)
        ecf = docio.base_char_format()
        if lv == 1:
            ecf.setFontWeight(600)
        ecf.setAnchor(True)
        ecf.setAnchorHref(f"#{name}")
        c.insertBlock(ebf, ecf)
        lead = "\t" if lv > 1 else ""
        c.insertText(f"{lead}{text}\t{pages[i] if i < len(pages) else ''}", ecf)


def toc_frame(doc):
    fs = docio.frames(doc, "toc")
    return fs[0] if fs else None


def _bookmark_headings(doc, hs) -> list[tuple[int, str, str]]:
    """Give each heading a _Toc bookmark (as Word does) for the contents entries to link to."""
    entries = []
    for i, (lv, text, bn) in enumerate(hs):
        name = f"_Toc_{i + 1}"
        b = doc.findBlockByNumber(bn)
        it = b.begin()
        spans = []
        while not it.atEnd():
            fr = it.fragment()
            if fr.isValid():
                spans.append((fr.position(), fr.length(), list(fr.charFormat().anchorNames())))
            it += 1
        for pos, n, names in spans:
            keep = [x for x in names if not x.startswith("_Toc")]
            if names != keep + [name]:
                cc = QTextCursor(doc)
                cc.setPosition(pos)
                cc.setPosition(pos + n, QTextCursor.KeepAnchor)
                nf = QTextCharFormat()
                nf.setAnchorNames(keep + [name])
                cc.mergeCharFormat(nf)
        entries.append((lv, text, name))
    return entries


def _absorb_title(doc, frame):
    """A saved .docx keeps the contents title as a paragraph just above Word's TOC field, so after reopening
    it sits outside the frame and an update (which writes its own title) would show it twice. Remove it."""
    prev = doc.findBlock(frame.firstPosition()).previous()
    if not prev.isValid() or prev.text().strip().lower() not in ("contents", "table of contents"):
        return
    c = QTextCursor(doc)
    before = prev.previous()
    c.setPosition(before.position() + before.length() - 1 if before.isValid() else prev.position())
    c.setPosition(prev.position() + prev.length() - 1, QTextCursor.KeepAnchor)
    c.removeSelectedText()


def insert_or_update_toc(editor, max_level: int = 3) -> int:
    """Insert a table of contents at the cursor, or refresh the existing one. Returns the entry count."""
    doc = editor.document()
    s = layout.get_setup(doc)
    content_w = (s.page_inches()[0] - s.left - s.right) * layout.PPI
    c = QTextCursor(doc)
    c.beginEditBlock()
    entries = _bookmark_headings(doc, headings(doc, max_level))
    frame = toc_frame(doc)
    if frame is None:
        ec = editor.textCursor()
        ec.clearSelection()
        if ec.currentFrame() != doc.rootFrame():      # not inside a table or the footnotes
            ec.setPosition(0)
        ff = QTextFrameFormat()
        ff.setProperty(docio.FRAME_PROP, "toc")
        ff.setBottomMargin(12)
        ff.setBorder(0)
        frame = docio.insert_before_block(ec.block(), lambda cur: cur.insertFrame(ff))
    else:
        _absorb_title(doc, frame)
    _fill(doc, frame, entries, [], content_w)
    # page numbers depend on where everything (the contents included) falls, so fill them in afterwards
    after = headings(doc, max_level)
    pages = _pages(doc, [bn for _, _, bn in after])
    _fill(doc, frame, entries, [pages[bn] for _, _, bn in after], content_w)
    c.endEditBlock()
    return len(entries)


def remove_toc(editor) -> bool:
    doc = editor.document()
    f = toc_frame(doc)
    if f is None:
        return False
    c = QTextCursor(doc)
    c.setPosition(f.firstPosition() - 1)
    c.setPosition(f.lastPosition() + 1, QTextCursor.KeepAnchor)
    c.removeSelectedText()
    return True
