"""Home-tab formatting commands: format painter, font size/case/colours, paragraph styles and spacing."""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QColor, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat

from . import dialogs, docio, icons
from .word_common import SPACINGS, _fragments, _step_size


class _PainterFilter(QObject):
    """Format painter: the next selection made with the mouse takes the copied formatting."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, e):
        if e.type() == QEvent.MouseButtonRelease and self.win._painter_fmt is not None:
            QTimer.singleShot(0, self.win._apply_painter)
        elif e.type() == QEvent.KeyPress and e.key() == Qt.Key_Escape and self.win._painter_fmt is not None:
            self.win._end_painter()
            return True
        return False


class WordFormatMixin:
    """Format painter, font and paragraph commands (mixed into WordMixin)."""

    # ================================================================ Home: clipboard, painter
    def start_painter(self, on=True):
        if not on:
            self._end_painter()
            return
        c = self.editor.textCursor()
        self._painter_fmt = QTextCharFormat(c.charFormat())
        for prop in (docio.COMMENT_PROP, docio.NOTE_PROP, docio.NOTE_NUM_PROP):
            self._painter_fmt.clearProperty(prop)
        self._painter_fmt.setAnchor(False)
        self._painter_fmt.clearProperty(QTextFormat.AnchorHref)
        self._painter_fmt.clearProperty(QTextFormat.AnchorName)
        self.editor.viewport().setCursor(Qt.CrossCursor)
        self.statusBar().showMessage("Format painter: select the text to format (Esc cancels).", 6000)

    def _apply_painter(self):
        c = self.editor.textCursor()
        if self._painter_fmt is None or not c.hasSelection():
            return
        c.beginEditBlock()
        c.setCharFormat(self._painter_fmt)
        c.endEditBlock()
        self._end_painter()

    def _end_painter(self):
        self._painter_fmt = None
        self.a_painter.setChecked(False)
        self.editor.viewport().setCursor(Qt.IBeamCursor)

    # ================================================================ Home: font
    def step_font(self, d: int):
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        if not c.hasSelection():
            f = self.editor.currentCharFormat()
            size = f.fontPointSize() or docio.BASE_SIZE
            self.editor.mergeCurrentCharFormat(self._cf(size=_step_size(size, d)))
            return
        c.beginEditBlock()
        for pos, n, f in _fragments(c):
            size = f.fontPointSize() or docio.BASE_SIZE
            cc = QTextCursor(self.editor.document())
            cc.setPosition(pos)
            cc.setPosition(pos + n, QTextCursor.KeepAnchor)
            cc.mergeCharFormat(self._cf(size=_step_size(size, d)))
        c.endEditBlock()
        self._sync_format(self.editor.currentCharFormat())

    def change_case(self, kind: str):
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        text = c.selectedText()
        if not text:
            return
        if kind == "cycle":
            # Word's Shift+F3: lowercase → UPPERCASE → Capitalize Each Word → lowercase
            kind = "upper" if text == text.lower() else "title" if text == text.upper() else "lower"
        if kind == "upper":
            new = text.upper()
        elif kind == "lower":
            new = text.lower()
        elif kind == "title":
            new = re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)?", lambda m: m.group()[:1].upper() + m.group()[1:].lower(),
                         text)
        elif kind == "toggle":
            new = text.swapcase()
        else:   # sentence
            low = text.lower()
            new = re.sub(r"(^\s*|[.!? ]\s+)([^\W\d_])", lambda m: m.group(1) + m.group(2).upper(), low)
        if new == text:
            return
        start, end = c.selectionStart(), c.selectionEnd()
        c.beginEditBlock()
        if len(new) == len(text):
            # rewrite fragment by fragment so formatting (and comments, links) stay put
            for pos, n, f in reversed(_fragments(c)):
                if f.isImageFormat():
                    continue
                cc = QTextCursor(self.editor.document())
                cc.setPosition(pos)
                cc.setPosition(pos + n, QTextCursor.KeepAnchor)
                part = new[pos - start:pos - start + n].replace(" ", "\n")
                cc.insertText(part, f)
        else:
            c.insertText(new.replace(" ", "\n"))
        c.endEditBlock()
        sel = QTextCursor(self.editor.document())
        sel.setPosition(start)
        sel.setPosition(min(end, self.editor.document().characterCount() - 1), QTextCursor.KeepAnchor)
        self.editor.setTextCursor(sel)

    def set_text_color(self, color):
        if color is None:
            f = QTextCharFormat()
            f.setForeground(QColor("black"))
            c = self.editor.textCursor()
            if not c.hasSelection():
                c.select(QTextCursor.WordUnderCursor)
            for pos, n, fr in _fragments(c):
                cc = QTextCursor(self.editor.document())
                cc.setPosition(pos)
                cc.setPosition(pos + n, QTextCursor.KeepAnchor)
                nf = QTextCharFormat(fr)
                nf.clearForeground()
                cc.setCharFormat(nf)
            return
        self._text_color = QColor(color)
        self.a_color.setIcon(icons.get("color", self._text_color))
        self.editor.merge_format(self._cf(color=self._text_color))

    def set_mark_color(self, color):
        c = self.editor.textCursor()
        if color is None:
            if not c.hasSelection():
                c.select(QTextCursor.WordUnderCursor)
            c.beginEditBlock()
            for pos, n, fr in _fragments(c):
                cc = QTextCursor(self.editor.document())
                cc.setPosition(pos)
                cc.setPosition(pos + n, QTextCursor.KeepAnchor)
                nf = QTextCharFormat(fr)
                nf.clearBackground()
                cc.setCharFormat(nf)
            c.endEditBlock()
            return
        self._mark_color = QColor(color)
        self.a_mark.setIcon(icons.get("highlight", self._mark_color))
        self.editor.merge_format(self._cf(bg=self._mark_color))

    # ================================================================ Home: paragraph
    def apply_style(self, name: str):
        if self.md_mode:
            if name == "Quote":
                c = self.editor.textCursor()
                c.movePosition(QTextCursor.StartOfBlock)
                line = c.block().text()
                c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                c.insertText(line[2:] if line.startswith("> ") else "> " + line)
            else:
                lv = {"Normal": 0, "Title": 1, "Subtitle": 2}.get(name)
                self.md_heading(lv if lv is not None else int(name[-1]))
        else:
            self.editor.apply_style(name)
        self._sync_block()
        self.editor.setFocus()

    def set_line_spacing(self, factor: float):
        self.editor.set_line_spacing(factor)
        self.editor.setFocus()

    def _sync_spacing_menu(self):
        bf = self.editor.textCursor().blockFormat()
        lt, lh = bf.lineHeightType(), bf.lineHeight()
        mult = lh / 100 if lt == QTextBlockFormat.LineHeightTypes.ProportionalHeight.value else (
            1.15 if lt == QTextBlockFormat.LineHeightTypes.SingleHeight.value else None)
        for a, v in zip(self.spacing_actions, SPACINGS):
            a.setChecked(mult is not None and abs(mult - v) < 0.01)
        self.a_space_before.setText("Remove space before paragraph" if bf.topMargin() > 0.5 else
                                    "Add space before paragraph")
        self.a_space_after.setText("Remove space after paragraph" if bf.bottomMargin() > 0.5 else
                                   "Add space after paragraph")

    def toggle_space(self, which: str):
        bf = self.editor.textCursor().blockFormat()
        if which == "before":
            self.editor.set_line_spacing(before=0 if bf.topMargin() > 0.5 else 16)
        else:
            self.editor.set_line_spacing(after=0 if bf.bottomMargin() > 0.5 else 8)

    def paragraph_dialog(self):
        c = self.editor.textCursor()
        dlg = dialogs.ParagraphDialog(c.blockFormat(), self)
        if dlg.exec():
            c.mergeBlockFormat(dlg.block_format())
            self.editor.setFocus()

    def toggle_formatting_marks(self, on: bool):
        self.editor.set_show_formatting(on)
