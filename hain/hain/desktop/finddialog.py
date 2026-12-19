"""Find and replace."""
from __future__ import annotations

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton

from . import trackchanges as tc
from .editor import PageEditor


class FindDialog(QDialog):
    def __init__(self, editor: PageEditor, parent):
        super().__init__(parent)
        self.setWindowTitle("Find and replace")
        self.editor = editor
        self.find = QLineEdit(editor.textCursor().selectedText())
        self.repl = QLineEdit()
        form = QFormLayout(self)
        form.setContentsMargins(16, 16, 16, 12)
        form.setSpacing(8)
        form.addRow("Find", self.find)
        form.addRow("Replace with", self.repl)
        row = QHBoxLayout()
        for text, fn in (("Find next", self.next), ("Replace", self.replace), ("Replace all", self.replace_all),
                         ("Close", self.close)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            row.addWidget(b)
            if text == "Close":
                row.insertStretch(row.count() - 1, 1)
        form.addRow(row)
        self.msg = QLabel("", objectName="muted")
        form.addRow(self.msg)
        self.find.returnPressed.connect(self.next)
        self.resize(420, 0)

    def next(self):
        if not self.find.text():
            return
        if not self.editor.find(self.find.text()):
            self.editor.moveCursor(QTextCursor.Start)
            if not self.editor.find(self.find.text()):
                self.msg.setText("Not found.")
                return
        self.msg.setText("")

    def _deleted(self, c: QTextCursor) -> bool:
        """The match is (partly) tracked-deleted text: nothing to replace there."""
        doc = self.editor.document()
        return self.editor.tracking() and any(tc.is_deleted_at(doc, i)
                                              for i in range(c.selectionStart(), c.selectionEnd()))

    def replace(self):
        c = self.editor.textCursor()
        if c.hasSelection() and c.selectedText().lower() == self.find.text().lower() and not self._deleted(c):
            self.editor.replace_text(c, self.repl.text())       # tracked while Track changes is on
        self.next()

    def replace_all(self):
        doc = self.editor.document()
        c = QTextCursor(doc)
        c.beginEditBlock()
        n = 0
        cur = doc.find(self.find.text(), 0)
        while not cur.isNull():
            if self._deleted(cur):
                cur = doc.find(self.find.text(), cur.selectionEnd())
                continue
            cur = self.editor.replace_text(cur, self.repl.text())
            n += 1
            cur = doc.find(self.find.text(), cur.position())
        c.endEditBlock()
        self.msg.setText(f"Replaced {n}.")
