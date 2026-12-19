"""Character and paragraph formatting from the ribbon (bold … colours, lists, indents), format sync, find."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor, QTextListFormat
from PySide6.QtWidgets import QColorDialog

from . import docio
from .finddialog import FindDialog


class WindowFormatMixin:
    """Formatting commands and ribbon state (mixed into MainWindow)."""

    # ================================================================ formatting
    @staticmethod
    def _cf(weight=None, italic=None, underline=None, strike=None, va=None, family=None, size=None, color=None,
            bg=None) -> QTextCharFormat:
        f = QTextCharFormat()
        if weight is not None:
            f.setFontWeight(weight)
        if italic is not None:
            f.setFontItalic(italic)
        if underline is not None:
            f.setFontUnderline(underline)
        if strike is not None:
            f.setFontStrikeOut(strike)
        if va is not None:
            f.setVerticalAlignment(va)
        if family:
            f.setFontFamilies([family])
        if size:
            f.setFontPointSize(size)
        if color is not None:
            f.setForeground(color)
        if bg is not None:
            f.setBackground(bg)
        return f

    def _set_size(self, t):
        try:
            s = float(t)
        except ValueError:
            return
        if 1 <= s <= 400:
            self.editor.merge_format(self._cf(size=s))
            self.editor.setFocus()

    def _pick_color(self):
        c = QColorDialog.getColor(self.editor.textColor(), self, "Text colour")
        if c.isValid():
            self.editor.merge_format(self._cf(color=c))

    def _pick_highlight(self):
        c = QColorDialog.getColor(QColor("#fff200"), self, "Highlight colour")
        if c.isValid():
            self.editor.merge_format(self._cf(bg=c))

    def _clear_format(self):
        c = self.editor.textCursor()
        if c.hasSelection():
            c.setCharFormat(docio.base_char_format())

    def _list(self, style):
        c = self.editor.textCursor()
        lst = c.currentList()
        if lst and lst.format().style() == style:
            for i in reversed(range(lst.count())):
                b = lst.item(i)
                if c.selectionStart() <= b.position() + b.length() and b.position() <= c.selectionEnd() \
                        or b == c.block():
                    lst.remove(b)
                    bf = b.blockFormat()
                    bf.setIndent(0)
                    QTextCursor(b).setBlockFormat(bf)
            return
        f = QTextListFormat()
        f.setStyle(style)
        c.createList(f)

    def _indent(self, d):
        c = self.editor.textCursor()
        lst = c.currentList()
        if lst:
            f = lst.format()
            f.setIndent(max(1, f.indent() + d))
            lst.setFormat(f)
            return
        bf = c.blockFormat()
        bf.setIndent(max(0, bf.indent() + d))
        c.setBlockFormat(bf)

    def _sync_format(self, f: QTextCharFormat):
        for a, v in ((self.a_bold, f.fontWeight() >= QFont.DemiBold), (self.a_italic, f.fontItalic()),
                     (self.a_under, f.fontUnderline()), (self.a_strike, f.fontStrikeOut()),
                     (self.a_sup, f.verticalAlignment() == QTextCharFormat.AlignSuperScript),
                     (self.a_sub, f.verticalAlignment() == QTextCharFormat.AlignSubScript)):
            a.blockSignals(True)
            a.setChecked(v)
            a.blockSignals(False)
        fam = f.fontFamilies()
        if fam:
            self.font_box.blockSignals(True)
            self.font_box.setCurrentFont(QFont(fam[0]))
            if self.font_box.currentText() != fam[0]:      # e.g. "Calibri Light" is a style of Calibri to Qt
                self.font_box.setEditText(fam[0])
            self.font_box.blockSignals(False)
        if f.fontPointSize():
            self.size_box.setCurrentText(f"{f.fontPointSize():g}")

    def _sync_block(self):
        c = self.editor.textCursor()
        name = docio.style_name(c.blockFormat()) if not self.md_mode else "Normal"
        self.style_box.setCurrentIndex(docio.PARA_STYLES.index(name) if name in docio.PARA_STYLES else 0)
        al = self.editor.alignment()
        for a, v in ((self.a_center, Qt.AlignHCenter), (self.a_right, Qt.AlignRight),
                     (self.a_just, Qt.AlignJustify)):
            if al & v:
                a.setChecked(True)
                break
        else:
            self.a_left.setChecked(True)

    def find_dialog(self, replace=False):
        # one dialog, reused: Ctrl+F again brings it back with the current selection
        dlg = getattr(self, "_find_dlg", None)
        if dlg is None:
            dlg = self._find_dlg = FindDialog(self.editor, self)
        sel = self.editor.textCursor().selectedText()
        if sel and " " not in sel:
            dlg.find.setText(sel)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        (dlg.repl if replace and dlg.find.text() else dlg.find).setFocus()
        dlg.find.selectAll()
