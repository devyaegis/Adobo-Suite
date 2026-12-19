"""Word-style page editor: print layout (real pages), zoom, review highlights anchored to the text.

Zoom works by laying the document out for a paint device whose resolution is 96 dpi × zoom: Qt's text layout
scales fonts, margins, indents and pictures for the device, so hit-testing, selection and scrolling stay exact.
Print layout gives the document a finite page height; QTextDocumentLayout then paginates (blocks and table rows move
to the next page) and the editor paints the gaps, page edges, headers and footers over the margins.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRectF, QSizeF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QImage, QInputMethodEvent, QKeySequence, QPainter,
                           QPalette, QPen, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat, QTextOption)
from PySide6.QtWidgets import QTextEdit, QToolTip

from ..review import ERROR, INFO, WARNING
from . import layout
from . import trackchanges as tc

# Marks in the text, in the suite's colours (adobo_theme): one quiet marker each. Citations: a dotted muted-indigo
# underline. Issues: a wavy underline, red for errors, amber for warnings. Source-match fills are light tints, shown
# only for the selected or hovered match or while the Review panel is open (review_open).
SEV_COLOR = {ERROR: QColor("#c62f45"), WARNING: QColor("#d08a00"), INFO: QColor("#7f83cf")}
CITE_COLOR = QColor("#7f83cf")        # resolved citation
CITE_LOOSE = QColor("#b4b6d6")        # citation with no matching source yet
MATCH_TINT = {True: QColor(208, 138, 0, 34), False: QColor(198, 47, 69, 30)}    # cited / uncited copied text
ACTIVE_TINT = QColor(43, 45, 184, 34)
DESK = QColor("#e9ebef")          # the grey "desk" around the pages
PAGE_EDGE = QColor("#cfd4db")
DECOR = QColor("#9aa0a8")         # header/footer as Word shows them: dimmed
COMMENT_BG = QColor(255, 214, 102, 95)
COMMENT_ACTIVE = QColor(255, 196, 0, 150)
ZOOM_MIN, ZOOM_MAX = 0.25, 5.0


@dataclass
class Anchor:
    """A range of the document that follows edits (QTextCursor positions update automatically)."""
    cursor: QTextCursor
    kind: str            # "cite" | "issue" | "match"
    obj: object

    @property
    def start(self):
        return self.cursor.selectionStart()

    @property
    def end(self):
        return self.cursor.selectionEnd()

    @property
    def alive(self):
        return self.end > self.start


class PageEditor(QTextEdit):
    anchor_entered = Signal(object)   # Anchor of a citation/issue under the text cursor
    zoom_changed = Signal(float)
    page_changed = Signal(int, int)   # page with the cursor, page count
    link_activated = Signal(str)      # Ctrl+click on a hyperlink (internal "#name" links included)
    comment_clicked = Signal(str)     # comment id under a click

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(True)
        self.setObjectName("page")
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QPalette.Window, DESK)
        self.setPalette(pal)
        vp = self.viewport()
        vpal = vp.palette()
        vpal.setColor(QPalette.Base, QColor("white"))
        vpal.setColor(QPalette.Text, QColor("#111"))
        vp.setPalette(vpal)
        vp.setAutoFillBackground(True)
        self.setFrameShape(QTextEdit.NoFrame)
        # The page wraps to its own width; a permanent vertical scrollbar keeps it centred without jumping.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.setLineWrapMode(QTextEdit.FixedPixelWidth)
        self.anchors: list[Anchor] = []
        self.active: Anchor | None = None
        self.active_comment: str | None = None
        self.show_marks = True
        self.review_open = False           # the Review panel is showing: source-match tints are shown for all
        self._hover = None                 # match/issue anchor under the mouse
        self.paged = True
        self.zoom = 1.0
        # "auto": shrink the page to fit a narrow window (never above 100%) until the user picks a zoom;
        # "width": always fit the page width; None: the zoom the user chose
        self.fit = "auto"
        self.context_hooks: list = []      # callables(menu, cursor) adding entries to the right-click menu
        self.image_inserter = None         # callable(bytes) used for pasted pictures
        self.track_author = ""             # who new tracked changes are by (the window sets it from the settings)
        self._changes_cache = (None, [])
        self._dev = None
        self._last_entered = None
        self._margin = None
        self._drag_from = None             # where a press on the selection was (a drag may start there)
        self._comment_cache = (None, [])
        self.cursorPositionChanged.connect(self._cursor_moved)
        # Qt mis-draws underlines of extra selections that wrap across lines, so marks are split per
        # visual line; rebuild them whenever the layout changes.
        self._marks_timer = QTimer(self, singleShot=True, interval=0, timeout=self.refresh_marks)
        self.document().contentsChanged.connect(self._marks_timer.start)
        self._page_timer = QTimer(self, singleShot=True, interval=60, timeout=self._emit_page)
        self.cursorPositionChanged.connect(self._page_timer.start)
        self.document().documentLayout().documentSizeChanged.connect(lambda *_: self._page_timer.start())
        self.verticalScrollBar().rangeChanged.connect(self._extend_range)
        self.apply_layout()

    # ================================================================ page geometry
    @property
    def setup(self) -> layout.PageSetup:
        return layout.get_setup(self.document())

    def page_size(self) -> tuple[float, float]:
        """Page size in viewport px at the current zoom."""
        return self.setup.page_px(layout.PPI * self.zoom)

    def apply_layout(self):
        """(Re)apply page size, margins, zoom and view mode to the document layout."""
        doc = self.document()
        s = self.setup
        z = self.zoom
        img = QImage(4, 4, QImage.Format_RGB32)
        dpm = round(layout.PPI * z / 0.0254)
        img.setDotsPerMeterX(dpm)
        img.setDotsPerMeterY(dpm)
        self._dev = img
        sb = self.verticalScrollBar()
        frac = sb.value() / sb.maximum() if sb.maximum() > 0 else 0.0
        doc.documentLayout().setPaintDevice(img)
        mod = doc.isModified()
        layout.apply_margins(doc, s)
        doc.setModified(mod)
        pw, ph = s.page_px(layout.PPI * z)
        self.setLineWrapColumnOrWidth(round(pw))       # relayouts with an unbounded page height …
        doc.setPageSize(QSizeF(round(pw), ph if self.paged else -1))   # … so set the real one after
        self._margin = None
        self._center()
        self._extend_range()
        if sb.maximum() > 0:
            sb.setValue(round(frac * sb.maximum()))
        self.viewport().update()
        self._marks_timer.start()
        self._page_timer.start()

    def set_zoom(self, z: float, fit: str | None = None):
        self.fit = fit
        self._zoom(z)

    def _zoom(self, z: float):
        z = max(ZOOM_MIN, min(ZOOM_MAX, round(z, 2)))
        if abs(z - self.zoom) < 1e-3:
            return
        self.zoom = z
        self.apply_layout()
        self.zoom_changed.emit(z)

    def _fit_zoom(self) -> float | None:
        pw = self.setup.page_px()[0]
        avail = self.width() - self.verticalScrollBar().sizeHint().width() - 28
        fit = math.floor(avail / pw * 100) / 100       # round down: never a few pixels too wide
        if self.fit == "width":
            return fit
        if self.fit == "auto":
            return max(0.5, min(1.0, fit))
        return None

    def zoom_to_width(self):
        self.fit = "width"
        self._zoom(self._fit_zoom())

    def zoom_one_page(self):
        pw, ph = self.setup.page_px()
        aw = self.width() - self.verticalScrollBar().sizeHint().width() - 40
        ah = self.height() - 40
        self.set_zoom(min(aw / pw, ah / ph))

    def set_paged(self, on: bool):
        self.paged = on
        self.apply_layout()

    def set_show_formatting(self, on: bool):
        doc = self.document()
        opt = doc.defaultTextOption()
        flags = QTextOption.ShowTabsAndSpaces | QTextOption.ShowLineAndParagraphSeparators
        opt.setFlags(opt.flags() | flags if on else opt.flags() & ~flags)
        mod = doc.isModified()
        doc.setDefaultTextOption(opt)
        doc.setModified(mod)

    def page_count(self) -> int:
        if self.paged:
            return max(1, self.document().pageCount())
        return 0

    def page_of(self, y_doc: float) -> int:
        ph = self.page_size()[1]
        return int(max(0.0, y_doc) // ph) + 1 if ph > 0 else 1

    def current_page(self) -> int:
        r = self.cursorRect()
        return self.page_of(r.top() + self.verticalScrollBar().value())

    def _emit_page(self):
        if self.paged:
            self.page_changed.emit(self.current_page(), self.page_count())
        else:
            self.page_changed.emit(0, 0)

    def _extend_range(self, *_):
        """In print layout let the view scroll to the bottom of the last page, not just the last line."""
        if not self.paged:
            return
        sb = self.verticalScrollBar()
        need = round(self.page_count() * self.page_size()[1] + 24 - self.viewport().height())
        if need > sb.maximum():
            sb.blockSignals(True)
            sb.setMaximum(need)
            sb.blockSignals(False)

    # ================================================================ page look
    def resizeEvent(self, e):
        z = self._fit_zoom()
        if z is not None and abs(max(ZOOM_MIN, min(ZOOM_MAX, round(z, 2))) - self.zoom) >= 0.01:
            QTimer.singleShot(0, lambda: self.fit and self._zoom(self._fit_zoom()))
        self._center()
        super().resizeEvent(e)
        self._extend_range()
        self._marks_timer.start()

    def _center(self):
        sb = self.verticalScrollBar().sizeHint().width()
        pw = round(self.page_size()[0])
        m = max(12, (self.width() - sb - pw) // 2)
        if m != self._margin:
            self._margin = m
            self.setViewportMargins(m, 18, m, 0)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self.viewport())
        dy = -self.verticalScrollBar().value()
        dx = -self.horizontalScrollBar().value()
        vw, vh = self.viewport().width(), self.viewport().height()
        pw, ph = self.page_size()
        if self.paged and ph > 0:
            s = self.setup
            n = self.page_count()
            ppi = layout.PPI * self.zoom
            gap = max(4, min(16, round(min(s.top, s.bottom) * ppi * 0.6)))
            first = max(0, int(-dy // ph))
            last = min(n - 1, int((vh - dy) // ph))
            feet = layout.editor_footnotes(self.document(), ph, ppi, self._dev)   # footnotes at their page's foot
            for i in range(first, last + 1):
                top = i * ph + dy
                layout.paint_decor(p, s, QRectF(dx, top, pw, ph), ppi, i + 1, n, DECOR)
                layout.paint_page_footnotes(p, s, feet.get(i), QRectF(dx, top, pw, ph), ppi)
            p.setPen(Qt.NoPen)
            p.fillRect(QRectF(0, 0, 1, vh), PAGE_EDGE)
            p.fillRect(QRectF(vw - 1, 0, 1, vh), PAGE_EDGE)
            for i in range(max(1, first), last + 2):
                y = i * ph + dy
                if i >= n:   # below the last page
                    p.fillRect(QRectF(0, y, vw, vh - y + 1), DESK)
                    p.fillRect(QRectF(0, y, vw, 1), PAGE_EDGE)
                    break
                p.fillRect(QRectF(0, y - gap / 2, vw, gap), DESK)
                p.fillRect(QRectF(0, y - gap / 2 - 1, vw, 1), PAGE_EDGE)
                p.fillRect(QRectF(0, y + gap / 2, vw, 1), PAGE_EDGE)
        else:
            self._paint_page_breaks(p, dx, dy, vw, vh)
        layout.paint_note_rules(p, self.document(), layout.PPI * self.zoom, dx, dy,
                                QRectF(-dx, -dy, vw, vh))
        self._paint_changes(p, dx, dy, vh)
        p.end()

    def _changes(self) -> list:
        doc = self.document()
        if self._changes_cache[0] != doc.revision():
            self._changes_cache = (doc.revision(), tc.changes(doc) if self.acceptRichText() else [])
        return self._changes_cache[1]

    def _paint_changes(self, p: QPainter, dx, dy, vh):
        """Word's markup around tracked changes: a change bar in the left margin beside every changed line, a
        pilcrow in the author's colour for an inserted/deleted paragraph mark, a frame round a changed picture."""
        chs = self._changes()
        if not chs:
            return
        doc = self.document()
        lay = doc.documentLayout()
        ppi = layout.PPI * self.zoom
        bar_x = dx + max(3.0, self.setup.left * ppi - 0.2 * ppi)
        bars: dict = {}
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(doc.defaultFont())
        f.setPixelSize(max(8, round(11 * self.zoom * 96 / 72)))
        p.setFont(f)
        for ch in chs[:5000]:
            b = doc.findBlock(ch.start)
            while b.isValid() and b.position() < ch.end:
                bl = b.layout()
                if not b.isVisible() or bl is None:
                    b = b.next()
                    continue
                r = lay.blockBoundingRect(b)
                if r.top() + dy > vh:
                    break
                if r.bottom() + dy >= 0:
                    for i in range(bl.lineCount()):
                        ln = bl.lineAt(i)
                        ls = b.position() + ln.textStart()
                        le = ls + max(1, ln.textLength() + (1 if i == bl.lineCount() - 1 else 0))
                        if ls < ch.end and le > ch.start:
                            bars[(r.top() + ln.y(), ln.height())] = True
                    sep = b.position() + b.length() - 1
                    if ch.kind in ("ins", "del") and ch.start <= sep < ch.end and tc.para_info(b):
                        ln = bl.lineAt(bl.lineCount() - 1)
                        p.setPen(tc.author_color(ch.author))
                        x = r.left() + ln.x() + ln.naturalTextWidth() + dx + 2
                        p.drawText(QPointF(x, r.top() + ln.y() + ln.ascent() + dy), "¶")
                        if ch.kind == "del":
                            p.drawLine(QPointF(x, r.top() + ln.y() + ln.height() / 2 + dy),
                                       QPointF(x + p.fontMetrics().horizontalAdvance("¶"),
                                               r.top() + ln.y() + ln.height() / 2 + dy))
                    if ch.kind in ("ins", "del"):
                        self._frame_pictures(p, b, r, ch, dx, dy)
                b = b.next()
        pen = QPen(QColor("#5f6670"))
        pen.setWidthF(max(1.2, 1.5 * self.zoom))
        p.setPen(pen)
        for (y, h) in bars:
            p.drawLine(QPointF(bar_x, y + dy + 1), QPointF(bar_x, y + h + dy - 1))
        p.restore()

    def _frame_pictures(self, p: QPainter, b, r, ch, dx, dy):
        it = b.begin()
        while not it.atEnd():
            fr = it.fragment()
            it += 1
            if not (fr.isValid() and fr.charFormat().isImageFormat()) or not ch.start <= fr.position() < ch.end:
                continue
            bl = b.layout()
            ln = bl.lineForTextPosition(fr.position() - b.position())
            if not ln.isValid():
                continue
            x = ln.cursorToX(fr.position() - b.position())
            x = x[0] if isinstance(x, tuple) else x
            img = fr.charFormat().toImageFormat()
            w = (img.width() or 40) * self.zoom
            h = (img.height() or ln.height()) * self.zoom
            top = r.top() + ln.y() + ln.ascent() - h
            rect = QRectF(r.left() + x + dx, top + dy, w, h).adjusted(-2, -2, 2, 2)
            pen = QPen(tc.author_color(ch.author))
            pen.setWidthF(2)
            if ch.kind == "del":
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(rect)
            if ch.kind == "del":
                p.drawLine(rect.topLeft(), rect.bottomRight())
                p.drawLine(rect.topRight(), rect.bottomLeft())

    def _paint_page_breaks(self, p: QPainter, dx, dy, vw, vh):
        """Continuous view: a labelled dotted rule where a page break is."""
        lay = self.document().documentLayout()
        pen = QPen(QColor("#9aa0a8"), 1, Qt.DotLine)
        f = self.font()
        f.setPointSizeF(8)
        b = self.cursorForPosition(QPointF(0, 0).toPoint()).block()
        while b.isValid():
            r = lay.blockBoundingRect(b)
            y = r.top() + dy
            if y > vh:
                break
            if b.blockFormat().pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore and b.blockNumber() > 0:
                yy = y - 2
                p.setPen(pen)
                p.drawLine(QPointF(8, yy), QPointF(vw - 8, yy))
                p.setFont(f)
                p.setPen(QColor("#8a8f98"))
                label = " Page break "
                tw = p.fontMetrics().horizontalAdvance(label)
                p.fillRect(QRectF(vw / 2 - tw / 2, yy - 7, tw, 13), QColor("white"))
                p.drawText(QRectF(vw / 2 - tw / 2, yy - 7, tw, 13), Qt.AlignCenter, label)
            b = b.next()

    # ================================================================ anchors
    def make_anchor(self, start: int, end: int, kind: str, obj) -> Anchor:
        c = QTextCursor(self.document())
        n = self.document().characterCount() - 1
        c.setPosition(max(0, min(start, n)))
        c.setPosition(max(0, min(end, n)), QTextCursor.KeepAnchor)
        return Anchor(c, kind, obj)

    def set_anchors(self, anchors: list[Anchor]):
        self.anchors = anchors
        self.active = None
        self.refresh_marks()

    def anchors_at(self, pos: int) -> list[Anchor]:
        return [a for a in self.anchors if a.alive and a.start <= pos <= a.end]

    def comment_ranges(self) -> list[tuple[str, int, int]]:
        """(comment id, start, end) for every commented run of text, merged per comment."""
        from .docio import COMMENT_PROP
        doc = self.document()
        rev = doc.revision()
        if self._comment_cache[0] == rev:
            return self._comment_cache[1]
        out: list[list] = []
        b = doc.begin()
        while b.isValid():
            it = b.begin()
            while not it.atEnd():
                fr = it.fragment()
                if fr.isValid():
                    cid = fr.charFormat().property(COMMENT_PROP)
                    if cid:
                        s, e = fr.position(), fr.position() + fr.length()
                        if out and out[-1][0] == cid and out[-1][2] >= s - 1:
                            out[-1][2] = e
                        else:
                            out.append([cid, s, e])
                it += 1
            b = b.next()
        res = [tuple(x) for x in out]
        self._comment_cache = (rev, res)
        return res

    def comment_at(self, pos: int) -> str | None:
        for cid, s, e in self.comment_ranges():
            if s <= pos < e:
                return cid
        return None

    def refresh_marks(self):
        sels = []
        for cid, s, e in self.comment_ranges():
            f = QTextCharFormat()
            f.setBackground(COMMENT_ACTIVE if cid == self.active_comment else COMMENT_BG)
            c = QTextCursor(self.document())
            c.setPosition(s)
            c.setPosition(min(e, self.document().characterCount() - 1), QTextCursor.KeepAnchor)
            sel = QTextEdit.ExtraSelection()
            sel.cursor = c
            sel.format = f
            sels.append(sel)
        if self.show_marks:
            for a in self.anchors:
                if not a.alive:
                    continue
                f = QTextCharFormat()
                if a.kind == "match":
                    if not (self.review_open or a is self.active or a is self._hover):
                        continue
                    f.setBackground(MATCH_TINT[bool(a.obj.cited)])
                elif a.kind == "cite":
                    f.setUnderlineStyle(QTextCharFormat.DotLine)
                    f.setUnderlineColor(CITE_COLOR if a.obj.get("target") else CITE_LOOSE)
                elif a.kind == "issue":
                    f.setUnderlineStyle(QTextCharFormat.WaveUnderline)
                    f.setUnderlineColor(SEV_COLOR[a.obj.severity])
                for seg in self._segments(a.cursor):
                    sel = QTextEdit.ExtraSelection()
                    sel.cursor = seg
                    sel.format = f
                    sels.append(sel)
        if self.active is not None and self.active.alive:
            f = QTextCharFormat()
            sev = getattr(self.active.obj, "severity", None) if self.active.kind == "issue" else None
            tint = QColor(SEV_COLOR[sev]) if sev in (ERROR, WARNING) else QColor(ACTIVE_TINT)
            tint.setAlpha(46 if sev in (ERROR, WARNING) else ACTIVE_TINT.alpha())
            f.setBackground(tint)
            sel = QTextEdit.ExtraSelection()
            sel.cursor = self.active.cursor
            sel.format = f
            sels.append(sel)
        self.setExtraSelections(sels)

    def _segments(self, cur: QTextCursor) -> list[QTextCursor]:
        doc = self.document()
        s, e = cur.selectionStart(), cur.selectionEnd()
        out = []
        b = doc.findBlock(s)
        while b.isValid() and b.position() < e:
            lay = b.layout()
            if lay is None or lay.lineCount() == 0:
                return [cur]
            for i in range(lay.lineCount()):
                ln = lay.lineAt(i)
                ls = b.position() + ln.textStart()
                a, z = max(s, ls), min(e, ls + ln.textLength())
                if a < z:
                    c = QTextCursor(doc)
                    c.setPosition(a)
                    c.setPosition(z, QTextCursor.KeepAnchor)
                    out.append(c)
            b = b.next()
        return out or [cur]

    def focus_anchor(self, a: Anchor):
        self.active = a
        c = QTextCursor(self.document())
        c.setPosition(a.start)
        self.setTextCursor(c)
        self.ensureCursorVisible()
        self.scroll_to_cursor()
        self.refresh_marks()

    def scroll_to_cursor(self, c: QTextCursor | None = None):
        """Scroll so the cursor sits in the upper third."""
        r = self.cursorRect(c or self.textCursor())
        sb = self.verticalScrollBar()
        sb.setValue(sb.value() + r.top() - self.viewport().height() // 3)

    # ================================================================ interaction
    def _cursor_moved(self):
        pos = self.textCursor().position()
        hits = [a for a in self.anchors_at(pos) if a.kind == "cite"]
        a = hits[0] if hits else None
        if a is not self._last_entered:
            self._last_entered = a
            if a is not None:
                self.anchor_entered.emit(a)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            d = e.angleDelta().y()
            if d:
                self.set_zoom(self.zoom * (1.1 if d > 0 else 1 / 1.1))
            e.accept()
            return
        super().wheelEvent(e)

    # ================================================================ tracked changes (recording)
    def tracking(self) -> bool:
        """Track changes is on: edits are recorded as insertions/deletions by track_author."""
        return self.acceptRichText() and not self.isReadOnly() and bool(layout.get_meta(self.document(), "track"))

    def set_tracking(self, on: bool):
        layout.set_meta(self.document(), "track", True if on else None)
        if not on:
            self.setCurrentCharFormat(tc.typed_format(self.currentCharFormat()))

    def author(self) -> str:
        if self.track_author:
            return self.track_author
        try:
            import getpass
            return getpass.getuser() or "Author"
        except Exception:  # noqa: BLE001
            return "Author"

    def tracked_edit(self, action) -> None:
        """Run `action` (an edit that inserts at the text cursor) as one tracked change and one undo step: the
        selection is first marked deleted, then whatever `action` adds is marked inserted."""
        doc = self.document()
        who = self.author()
        c = self.textCursor()
        base = self.currentCharFormat()
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        try:
            if c.hasSelection():
                _s, end = tc.delete_range(doc, c.selectionStart(), c.selectionEnd(), who)
                nc = QTextCursor(doc)
                nc.setPosition(end)
                self.setTextCursor(nc)
            start = self.textCursor().position()
            self.setCurrentCharFormat(tc.insert_format(base, who, tc.adjacent_date(doc, start, "ins", who) or tc.now()))
            n0 = doc.characterCount()
            action()
            added = doc.characterCount() - n0
            if added > 0:
                tc.mark_inserted(doc, start, start + added, who)
        finally:
            edit.endEditBlock()

    def _tracked_delete(self, back: bool, move) -> None:
        doc = self.document()
        c = self.textCursor()
        if c.hasSelection():
            s, e = c.selectionStart(), c.selectionEnd()
        else:
            pos = c.position()
            last = doc.characterCount() - 1
            if back:                    # step over text that is already deleted, as Word does
                while pos > 0 and tc.is_deleted_at(doc, pos - 1):
                    pos -= 1
            else:
                while pos < last and tc.is_deleted_at(doc, pos):
                    pos += 1
            k = QTextCursor(doc)
            k.setPosition(pos)
            k.movePosition(move, QTextCursor.KeepAnchor)
            s, e = (k.selectionStart(), k.selectionEnd()) if k.hasSelection() else (pos, pos)
        if s < e:
            s, e = tc.delete_range(doc, s, e, self.author())
        nc = QTextCursor(doc)
        nc.setPosition(s if back else e)
        self.setTextCursor(nc)

    def _tracked_key(self, e) -> bool:
        """Handle a key press while tracking; False lets the normal handling run."""
        m = e.modifiers() & ~Qt.KeypadModifier
        c = self.textCursor()
        if e.matches(QKeySequence.Cut):
            self.cut()
            return True
        delete = None
        if e.matches(QKeySequence.DeleteStartOfWord):
            delete = (True, QTextCursor.PreviousWord)
        elif e.matches(QKeySequence.DeleteEndOfWord):
            delete = (False, QTextCursor.NextWord)
        elif e.matches(QKeySequence.DeleteEndOfLine):
            delete = (False, QTextCursor.EndOfLine)
        elif e.matches(QKeySequence.Delete):
            delete = (False, QTextCursor.NextCharacter)
        elif e.key() == Qt.Key_Backspace and m in (Qt.NoModifier, Qt.ShiftModifier):
            if not c.hasSelection() and c.atBlockStart() and (c.block().textList() is not None or
                                                              c.blockFormat().indent()):
                return False            # Backspace at a list item's start takes the bullet off (formatting)
            delete = (True, QTextCursor.PreviousCharacter)
        if delete is not None:
            self._tracked_delete(*delete)
            return True
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not m & Qt.ControlModifier:
            self.tracked_edit(lambda: self._key(e))
            return True
        text = e.text()
        typed = text and (text.isprintable() or text == "\t") and \
            (not m & Qt.ControlModifier or m & Qt.AltModifier)        # AltGr arrives as Ctrl+Alt
        if not typed:
            return False
        if c.hasSelection():
            self.tracked_edit(lambda: self._key(e))
        else:
            doc, who = self.document(), self.author()
            date = tc.adjacent_date(doc, c.position(), "ins", who) or tc.now()
            # Qt types with the current format: typing stays one undo step per word as usual
            self.setCurrentCharFormat(tc.insert_format(self.currentCharFormat(), who, date))
            self._key(e)
        return True

    def cut(self):
        if self.tracking() and self.textCursor().hasSelection():
            self.copy()
            self._tracked_delete(False, QTextCursor.NextCharacter)
            return
        super().cut()

    def delete_selection(self):
        """Delete the selected text (the context menu's Delete): a tracked deletion while tracking."""
        c = self.textCursor()
        if not c.hasSelection() or self.isReadOnly():
            return
        if self.tracking():
            self._tracked_delete(False, QTextCursor.NextCharacter)
        else:
            c.removeSelectedText()

    def replace_text(self, c: QTextCursor, text: str, cf: QTextCharFormat | None = None) -> QTextCursor:
        """Put `text` in place of `c`'s selection (or at it), with `cf` if given: a tracked deletion + insertion
        while tracking. Returns a cursor right after the new text."""
        if not self.tracking():
            c.insertText(text, cf) if cf is not None else c.insertText(text)
            return QTextCursor(c)
        self.setTextCursor(c)
        own = tc.plain(cf) if cf is not None else None

        def put():
            k = self.textCursor()
            k.insertText(text, own) if own is not None else k.insertText(text)
            self.setTextCursor(k)
        self.tracked_edit(put)
        return self.textCursor()

    def inputMethodEvent(self, e):
        if self.tracking() and (e.commitString() or e.replacementLength()):
            c = self.textCursor()
            if e.replacementLength() and not c.hasSelection():
                # the input method replaces text before the cursor (e.g. a correction): a tracked deletion
                last = self.document().characterCount() - 1
                s = max(0, min(last, c.position() + e.replacementStart()))
                c.setPosition(s)
                c.setPosition(max(0, min(last, s + e.replacementLength())), QTextCursor.KeepAnchor)
                self.setTextCursor(c)
            ne = QInputMethodEvent(e.preeditString(), e.attributes())
            ne.setCommitString(e.commitString())
            self.tracked_edit(lambda: super(PageEditor, self).inputMethodEvent(ne))
            return
        super().inputMethodEvent(e)

    def dropEvent(self, e):
        if self.tracking() and e.source() is self:
            e.setDropAction(Qt.CopyAction)      # a moved selection would vanish untracked: copy it instead
        super().dropEvent(e)

    def _tracked_drag(self):
        """Drag the selection while tracking: dropped elsewhere as a move, it is marked deleted here (Qt would
        remove it untracked); dropped in this document it is copied (dropEvent)."""
        from PySide6.QtGui import QDrag
        c = self.textCursor()
        s, e = c.selectionStart(), c.selectionEnd()
        drag = QDrag(self)
        drag.setMimeData(self.createMimeDataFromSelection())
        action = drag.exec(Qt.CopyAction | Qt.MoveAction, Qt.MoveAction)
        if action == Qt.MoveAction and drag.target() not in (self, self.viewport()) and self.tracking():
            k = QTextCursor(self.document())
            k.setPosition(s)
            k.setPosition(e, QTextCursor.KeepAnchor)
            self.setTextCursor(k)
            self._tracked_delete(False, QTextCursor.NextCharacter)

    def keyPressEvent(self, e):
        if self.tracking() and self._tracked_key(e):
            return
        self._key(e)

    def _key(self, e):
        enter = e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & (Qt.ControlModifier |
                                                                                  Qt.ShiftModifier)
        if not enter or not self.acceptRichText():
            super().keyPressEvent(e)
            return
        at_end = self.textCursor().atBlockEnd()
        super().keyPressEvent(e)
        from .docio import apply_style_to_block_format, style_char_format, style_name
        c = self.textCursor()
        b, prev = c.block(), c.block().previous()
        bf = b.blockFormat()
        changes = False
        if bf.pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore and prev.isValid() and \
                prev.blockFormat().pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore:
            bf.setPageBreakPolicy(QTextFormat.PageBreak_Auto)
            changes = True
        if bf.hasProperty(QTextFormat.BlockTrailingHorizontalRulerWidth):
            bf.clearProperty(QTextFormat.BlockTrailingHorizontalRulerWidth)
            changes = True
        normal = False
        if at_end and not b.text() and prev.isValid() and style_name(prev.blockFormat()) != "Normal" \
                and b.textList() is None:
            # like Word: the paragraph after a heading, title or quote is Normal text
            apply_style_to_block_format(bf, "Normal")
            changes = normal = True
        if changes:
            c.joinPreviousEditBlock()
            c.setBlockFormat(bf)
            if normal:
                cf = style_char_format("Normal", self.document())
                c.setBlockCharFormat(cf)
                self.setCurrentCharFormat(cf)
            c.endEditBlock()

    def mousePressEvent(self, e):
        self._drag_from = None
        if e.button() == Qt.LeftButton and self.tracking() and not e.modifiers():
            c = self.textCursor()
            at = self.cursorForPosition(e.position().toPoint()).position()
            if c.hasSelection() and c.selectionStart() <= at < c.selectionEnd():
                self._drag_from = e.position().toPoint()      # a drag of the selection may start
        if e.button() == Qt.LeftButton and e.modifiers() & Qt.ControlModifier:
            href = self.anchorAt(e.position().toPoint())
            if href:
                self.link_activated.emit(href)
                e.accept()
                return
        super().mousePressEvent(e)
        if e.button() == Qt.LeftButton:
            cid = self.comment_at(self.cursorForPosition(e.position().toPoint()).position())
            if cid:
                self.comment_clicked.emit(cid)

    def mouseReleaseEvent(self, e):
        self._drag_from = None
        super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e):
        start = self._drag_from
        if start is not None and e.buttons() & Qt.LeftButton:
            from PySide6.QtWidgets import QApplication
            if (e.position().toPoint() - start).manhattanLength() >= QApplication.startDragDistance():
                self._drag_from = None
                self._tracked_drag()
                return
        super().mouseMoveEvent(e)
        if self.anchors and self.show_marks and not e.buttons():
            pos = self.cursorForPosition(e.position().toPoint()).position()
            hov = next((a for a in self.anchors_at(pos) if a.kind == "match"), None)
            if hov is not self._hover:
                self._hover = hov
                self.refresh_marks()
        if e.modifiers() & Qt.ControlModifier and self.anchorAt(e.position().toPoint()):
            self.viewport().setCursor(Qt.PointingHandCursor)
        else:
            self.viewport().setCursor(Qt.IBeamCursor)

    def follow_link(self, href: str) -> bool:
        """Open a URL, or jump to the bookmark / heading anchor of an internal "#name" link."""
        if href.startswith("#"):
            name = href[1:]
            b = self.document().begin()
            while b.isValid():
                it = b.begin()
                while not it.atEnd():
                    fr = it.fragment()
                    if fr.isValid() and name in fr.charFormat().anchorNames():
                        c = QTextCursor(b)
                        self.setTextCursor(c)
                        self.scroll_to_cursor(c)
                        return True
                    it += 1
                b = b.next()
            return False
        QDesktopServices.openUrl(QUrl(href))
        return True

    def contextMenuEvent(self, e):
        menu = self.build_context_menu(e.pos())
        menu.exec(e.globalPos())
        menu.deleteLater()

    def build_context_menu(self, at):
        """The standard edit menu with the window's entries (spelling, table, link, picture, comment) on top."""
        pos = self.cursorForPosition(at)
        c = self.textCursor()
        if not (c.hasSelection() and c.selectionStart() <= pos.position() <= c.selectionEnd()):
            self.setTextCursor(pos)
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        for hook in self.context_hooks:
            try:
                hook(menu, self.textCursor(), pos)
            except Exception:  # noqa: BLE001 - a broken hook must not kill the menu
                import traceback
                traceback.print_exc()
        if menu.actions():
            menu.addSeparator()
        std = self.createStandardContextMenu(at)
        if self.tracking():
            # Qt's own Cut and Delete would remove the text untracked: record them as deletions instead
            from PySide6.QtGui import QAction
            for a in std.actions():
                fn = {"edit-cut": self.cut, "edit-delete": self.delete_selection}.get(a.objectName())
                if fn is None:
                    continue
                own = QAction(a.icon(), a.text(), std)
                own.setObjectName(a.objectName())
                own.setShortcut(a.shortcut())
                own.setEnabled(a.isEnabled())
                own.triggered.connect(fn)
                std.insertAction(a, own)
                std.removeAction(a)
        menu.addActions(std.actions())
        menu.destroyed.connect(std.deleteLater)
        menu._std = std     # the standard actions belong to it
        return menu

    def viewportEvent(self, e):
        if e.type() == QEvent.ToolTip:
            from .docio import NOTE_PROP
            cur = self.cursorForPosition(e.pos())
            pos = cur.position()
            tips = []
            for a in self.anchors_at(pos):
                if a.kind == "issue":
                    tips.append(f"<b style='color:{SEV_COLOR[a.obj.severity].name()}'>●</b> {a.obj.message}")
                elif a.kind == "cite":
                    t = a.obj.get("target")
                    if t:
                        tips.append(f"Source: {t.title}, {t.describe()}. Click to open the page.")
                    elif a.obj["cite"].entry is None:
                        pass
                    else:
                        tips.append(f"{a.obj['cite'].entry.label}. No PDF linked.")
            href = self.anchorAt(e.pos())
            if href:
                tips.append(f"{_esc(href)}<br><span style='color:#5f6670'>Ctrl+click to follow the link</span>")
            cid = self.comment_at(pos)
            if cid and getattr(self, "comment_text", None):
                tips.append(self.comment_text(cid))
            nc = QTextCursor(cur)
            nc.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
            nid = nc.charFormat().property(NOTE_PROP) or cur.charFormat().property(NOTE_PROP)
            if nid:
                from . import notes
                tips.append("Footnote: " + _esc(notes.text_of(self.document(), nid) or "(empty)"))
            if tips:
                QToolTip.showText(e.globalPos(), "<br>".join(dict.fromkeys(tips)), self)
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(e)

    def canInsertFromMimeData(self, source):
        return (source.hasImage() and self.acceptRichText()) or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        if self.tracking():
            self.tracked_edit(lambda: self._insert_mime(source))
            return
        self._insert_mime(source)

    def _insert_mime(self, source):
        # Keep pasted structure but drop web/Word background colours that hide our highlights.
        # Markdown source mode (acceptRichText off) takes plain text only.
        if source.hasImage() and not source.hasHtml() and self.acceptRichText() and self.image_inserter:
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            img = source.imageData()
            if isinstance(img, QImage) and not img.isNull():
                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.WriteOnly)
                img.save(buf, "PNG")
                self.image_inserter(bytes(ba))      # a pasted screenshot becomes an embedded picture
                return
        if source.hasHtml() and self.acceptRichText():
            from PySide6.QtGui import QTextDocument, QTextDocumentFragment
            tmp = QTextDocument()
            tmp.setHtml(source.html())
            c = QTextCursor(tmp)
            c.select(QTextCursor.Document)
            f = QTextCharFormat()
            f.setBackground(Qt.NoBrush)
            c.mergeCharFormat(f)
            self.textCursor().insertFragment(QTextDocumentFragment(tmp))
            return
        super().insertFromMimeData(source)

    def paste_plain(self):
        from PySide6.QtWidgets import QApplication
        text = QApplication.clipboard().text()
        if text:
            if self.tracking():
                self.tracked_edit(lambda: self.textCursor().insertText(text.replace("\r\n", "\n")))
                return
            self.textCursor().insertText(text.replace("\r\n", "\n"))

    # ================================================================ formatting helpers
    def merge_format(self, f: QTextCharFormat):
        c = self.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        c.mergeCharFormat(f)
        self.mergeCurrentCharFormat(f)

    def apply_style(self, name: str):
        """Apply a paragraph style (Normal, Title, Subtitle, Heading 1–6, Quote) to the selected paragraphs."""
        from .docio import apply_style_to_block_format, style_char_format
        c = self.textCursor()
        c.beginEditBlock()
        start, end = c.selectionStart(), c.selectionEnd()
        c.setPosition(start)
        c.movePosition(QTextCursor.StartOfBlock)
        while True:
            bf = c.blockFormat()
            apply_style_to_block_format(bf, name)
            c.setBlockFormat(bf)
            bc = QTextCursor(c)
            bc.movePosition(QTextCursor.StartOfBlock)
            bc.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
            cf = style_char_format(name, self.document())
            cf.setProperty(QTextFormat.FontWeight, cf.fontWeight())
            cf.setProperty(QTextFormat.FontItalic, cf.fontItalic())
            # keep comments, links and footnote marks while restyling
            _merge_keep(bc, cf)
            c.setBlockCharFormat(cf)
            if c.block().position() + c.block().length() > end or not c.movePosition(QTextCursor.NextBlock):
                break
        c.endEditBlock()
        self.setCurrentCharFormat(self.textCursor().charFormat())

    def set_heading(self, level: int):
        self.apply_style(f"Heading {level}" if level else "Normal")

    def set_line_spacing(self, factor: float | None = None, before: float | None = None,
                         after: float | None = None):
        c = self.textCursor()
        bf = QTextBlockFormat()
        if factor is not None:
            bf.setLineHeight(factor * 100, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        if before is not None:
            bf.setTopMargin(before)
        if after is not None:
            bf.setBottomMargin(after)
        c.mergeBlockFormat(bf)

    def insert_page_break(self):
        c = self.textCursor()
        c.beginEditBlock()
        if c.hasSelection():
            c.removeSelectedText()
        bf = c.blockFormat()
        bf.clearProperty(QTextFormat.BlockTrailingHorizontalRulerWidth)
        c.insertBlock(bf, c.charFormat())
        bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
        c.setBlockFormat(bf)
        c.endEditBlock()
        self.setTextCursor(c)


def _merge_keep(bc: QTextCursor, cf: QTextCharFormat):
    """Set `cf` on a block's text but keep each fragment's comment / link / footnote properties."""
    from .docio import COMMENT_PROP, NOTE_NUM_PROP, NOTE_PROP
    doc = bc.document()
    s, e = bc.selectionStart(), bc.selectionEnd()
    b = doc.findBlock(s)
    spans = []
    it = b.begin()
    while not it.atEnd():
        fr = it.fragment()
        if fr.isValid():
            f = fr.charFormat()
            keep = QTextCharFormat(cf)
            for prop in (COMMENT_PROP, NOTE_PROP, NOTE_NUM_PROP):
                if f.hasProperty(prop):
                    keep.setProperty(prop, f.property(prop))
            if f.isAnchor():
                keep.setAnchor(True)
                keep.setAnchorHref(f.anchorHref())
                keep.setForeground(f.foreground())
                keep.setFontUnderline(True)
            if f.anchorNames():
                keep.setAnchorNames(f.anchorNames())
            if f.hasProperty(NOTE_PROP) or f.hasProperty(NOTE_NUM_PROP):
                keep.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
            if f.isImageFormat():
                keep = f
            spans.append((max(s, fr.position()), min(e, fr.position() + fr.length()), keep))
        it += 1
    c = QTextCursor(doc)
    for a, z, f in spans:
        if a < z:
            c.setPosition(a)
            c.setPosition(z, QTextCursor.KeepAnchor)
            c.setCharFormat(f)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
