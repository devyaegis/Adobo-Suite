"""Comments: anchored to text by a character property, listed in the Comments side panel, saved as Word comments."""
from __future__ import annotations

import datetime as dt
import getpass
import uuid

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from . import layout
from .docio import COMMENT_PROP


def all_comments(doc) -> dict:
    return layout.get_meta(doc, "comments", {}) or {}


def _save(doc, data: dict):
    layout.set_meta(doc, "comments", data)


def add(doc, cursor: QTextCursor, text: str, author: str) -> str:
    cid = "c" + uuid.uuid4().hex[:10]
    data = all_comments(doc)
    data[cid] = {"author": author, "initials": "".join(w[0] for w in author.split()[:3]).upper(),
                 "date": dt.datetime.now().isoformat(timespec="minutes"), "text": text}
    _save(doc, data)
    f = QTextCharFormat()
    f.setProperty(COMMENT_PROP, cid)
    cursor.mergeCharFormat(f)
    doc.setModified(True)
    return cid


def set_text(doc, cid: str, text: str):
    data = all_comments(doc)
    if cid in data:
        data[cid]["text"] = text
        _save(doc, data)
        doc.setModified(True)


def remove(doc, cid: str):
    """Delete a comment: its text keeps its formatting, only the comment mark goes."""
    c = QTextCursor(doc)
    c.beginEditBlock()
    b = doc.begin()
    spans = []
    while b.isValid():
        it = b.begin()
        while not it.atEnd():
            fr = it.fragment()
            if fr.isValid() and fr.charFormat().property(COMMENT_PROP) == cid:
                f = QTextCharFormat(fr.charFormat())
                f.clearProperty(COMMENT_PROP)
                spans.append((fr.position(), fr.length(), f))
            it += 1
        b = b.next()
    for pos, n, f in spans:
        c.setPosition(pos)
        c.setPosition(pos + n, QTextCursor.KeepAnchor)
        c.setCharFormat(f)
    c.endEditBlock()
    data = all_comments(doc)
    data.pop(cid, None)
    _save(doc, data)
    doc.setModified(True)


def user_name(settings) -> str:
    name = settings.value("user_name", "") or ""
    if not name:
        try:
            name = getpass.getuser()
        except Exception:  # noqa: BLE001
            name = "Author"
    return name


class CommentDialog(QDialog):
    def __init__(self, quoted: str, text: str = "", parent=None, title="New comment"):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        if quoted:
            q = quoted if len(quoted) < 120 else quoted[:117] + "…"
            lab = QLabel(f"“{q}”", objectName="muted")
            lab.setWordWrap(True)
            lay.addWidget(lab)
        self.edit = QPlainTextEdit(text)
        self.edit.setPlaceholderText("Write a comment")
        self.edit.setMinimumHeight(110)
        lay.addWidget(self.edit)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Post" if not text else "Save")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(420, 0)
        self.edit.setFocus()

    def text(self) -> str:
        return self.edit.toPlainText().strip()


class CommentsPanel(QWidget):
    """The document's comments in text order; click one to select its text."""
    activated = Signal(str)
    new_requested = Signal()
    edit_requested = Signal(str)
    delete_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        row = QHBoxLayout()
        self.b_new = QPushButton("New comment")
        self.b_new.setToolTip("Comment on the selected text (Ctrl+Alt+M)")
        self.b_edit = QPushButton("Edit")
        self.b_del = QPushButton("Delete")
        for b in (self.b_new, self.b_edit, self.b_del):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.info = QLabel("", objectName="muted")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.list = QListWidget(objectName="issues")
        self.list.setWordWrap(True)
        self.list.setSpacing(2)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideNone)
        lay.addWidget(self.list, 1)
        self.b_new.clicked.connect(self.new_requested)
        self.b_edit.clicked.connect(lambda: self.current() and self.edit_requested.emit(self.current()))
        self.b_del.clicked.connect(lambda: self.current() and self.delete_requested.emit(self.current()))
        self.list.itemClicked.connect(lambda it: self.activated.emit(it.data(Qt.UserRole)))
        self.list.itemDoubleClicked.connect(lambda it: self.edit_requested.emit(it.data(Qt.UserRole)))
        self.list.currentItemChanged.connect(lambda *_: self._buttons())
        self._sig = None
        self._buttons()

    def current(self) -> str | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it is not None else None

    def _buttons(self):
        on = self.current() is not None
        self.b_edit.setEnabled(on)
        self.b_del.setEnabled(on)

    def refresh(self, doc, ranges, select: str | None = None):
        data = all_comments(doc)
        first = {}
        for cid, s, e in ranges:
            if cid in data and cid not in first:
                first[cid] = (s, e)
        order = sorted(first, key=lambda k: first[k][0])
        rows = []
        for cid in order:
            s, e = first[cid]
            c = QTextCursor(doc)
            c.setPosition(s)
            c.setPosition(e, QTextCursor.KeepAnchor)
            quoted = c.selectedText().replace(" ", " ").replace("￼", "").strip()
            rows.append((cid, data[cid], quoted))
        sig = tuple((cid, d.get("text"), d.get("author"), q) for cid, d, q in rows)
        cur = select or self.current()
        if sig != self._sig:
            self._sig = sig
            self.list.clear()
            for cid, d, quoted in rows:
                date = (d.get("date") or "")[:16].replace("T", " ")
                q = quoted if len(quoted) <= 70 else quoted[:67] + "…"
                it = QListWidgetItem(f"{d.get('author') or 'Author'}  ·  {date}\n{d.get('text', '')}\n“{q}”")
                it.setData(Qt.UserRole, cid)
                it.setToolTip(d.get("text", ""))
                self.list.addItem(it)
        self.info.setText("No comments. Select some text and choose New comment." if not rows else
                          f"{len(rows)} comment{'s' if len(rows) != 1 else ''}")
        if cur:
            for i in range(self.list.count()):
                if self.list.item(i).data(Qt.UserRole) == cur:
                    self.list.blockSignals(True)
                    self.list.setCurrentRow(i)
                    self.list.blockSignals(False)
                    break
        self._buttons()
