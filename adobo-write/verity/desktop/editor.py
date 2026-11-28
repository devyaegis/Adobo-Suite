"""Word-style page editor with review highlights anchored to the text."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPalette, QTextCharFormat, QTextCursor, QTextFormat
from PySide6.QtWidgets import QTextEdit, QToolTip

from ..review import ERROR, INFO, WARNING

PAGE_W = 816  # 8.5 in at 96 dpi
SEV_COLOR = {ERROR: QColor("#d13438"), WARNING: QColor("#e07b00"), INFO: QColor("#2b7cd3")}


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

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(True)
        self.setObjectName("page")
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QPalette.Window, QColor("#e9ebef"))
        self.setPalette(pal)
        vp = self.viewport()
        vpal = vp.palette()
        vpal.setColor(QPalette.Base, QColor("white"))
        vpal.setColor(QPalette.Text, QColor("#111"))
        vp.setPalette(vpal)
        vp.setAutoFillBackground(True)
        self.setFrameShape(QTextEdit.NoFrame)
        # The page always wraps to its width, so it never needs a horizontal scrollbar; a permanent vertical
        # one keeps the page centred without jumping when the document grows past one screen.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.anchors: list[Anchor] = []
        self.active: Anchor | None = None
        self.show_marks = True
        self._last_entered = None
        self._margin = None
        self.cursorPositionChanged.connect(self._cursor_moved)
        # Qt mis-draws underlines of extra selections that wrap across lines, so marks are split per
        # visual line; rebuild them whenever the layout changes.
        self._marks_timer = QTimer(self, singleShot=True, interval=0, timeout=self.refresh_marks)
        self.document().contentsChanged.connect(self._marks_timer.start)

    # ---------- page look ----------
    def resizeEvent(self, e):
        self._center()               # before the text relayouts, so it wraps to the new page width
        super().resizeEvent(e)
        self._marks_timer.start()

    def _center(self):
        sb = self.verticalScrollBar().sizeHint().width()
        m = max(12, (self.width() - sb - PAGE_W) // 2)
        if m != self._margin:
            self._margin = m
            self.setViewportMargins(m, 18, m, 0)

    # ---------- anchors ----------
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

    def refresh_marks(self):
        sels = []
        if self.show_marks:
            for a in self.anchors:
                if not a.alive:
                    continue
                f = QTextCharFormat()
                if a.kind == "match":
                    m = a.obj
                    f.setBackground(QColor(255, 196, 0, 70) if m.cited else QColor(232, 17, 35, 45))
                elif a.kind == "cite":
                    f.setUnderlineStyle(QTextCharFormat.SingleUnderline)
                    f.setUnderlineColor(QColor("#107c10") if a.obj.get("target") else QColor("#8a8886"))
                    f.setForeground(QColor("#0b5a0b") if a.obj.get("target") else QColor("#444"))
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
            f.setBackground(QColor(255, 235, 59, 150))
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
        # scroll so the range sits in the upper third
        r = self.cursorRect(c)
        sb = self.verticalScrollBar()
        sb.setValue(sb.value() + r.top() - self.viewport().height() // 3)
        self.refresh_marks()

    # ---------- interaction ----------
    def _cursor_moved(self):
        pos = self.textCursor().position()
        hits = [a for a in self.anchors_at(pos) if a.kind == "cite"]
        a = hits[0] if hits else None
        if a is not self._last_entered:
            self._last_entered = a
            if a is not None:
                self.anchor_entered.emit(a)

    def viewportEvent(self, e):
        if e.type() == QEvent.ToolTip:
            pos = self.cursorForPosition(e.pos()).position()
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
            if tips:
                QToolTip.showText(e.globalPos(), "<br>".join(dict.fromkeys(tips)), self)
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(e)

    def insertFromMimeData(self, source):
        # Keep pasted structure but drop web/Word background colours that hide our highlights.
        # Markdown source mode (acceptRichText off) takes plain text only.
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

    # ---------- formatting helpers ----------
    def merge_format(self, f: QTextCharFormat):
        c = self.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        c.mergeCharFormat(f)
        self.mergeCurrentCharFormat(f)

    def set_heading(self, level: int):
        from .docio import base_char_format, heading_char_format
        c = self.textCursor()
        c.beginEditBlock()
        start, end = c.selectionStart(), c.selectionEnd()
        c.setPosition(start)
        c.movePosition(QTextCursor.StartOfBlock)
        while True:
            bf = c.blockFormat()
            bf.setHeadingLevel(level)
            bf.setTopMargin(12 if level else 0)
            bf.setBottomMargin(4 if level else 8)
            c.setBlockFormat(bf)
            bc = QTextCursor(c)
            bc.movePosition(QTextCursor.StartOfBlock)
            bc.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
            cf = heading_char_format(level) if level else base_char_format()
            cf.setProperty(QTextFormat.FontWeight, cf.fontWeight())
            bc.setCharFormat(cf)
            c.setBlockCharFormat(cf)
            if c.block().position() + c.block().length() > end or not c.movePosition(QTextCursor.NextBlock):
                break
        c.endEditBlock()
