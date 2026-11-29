"""Export a PDF's highlights and notes to Markdown.

Works on its own (any PDF → a readable Markdown summary of your annotations), and writes the shared
"source note" format used by Verity Write, the research bot and Obsidian (see SOURCE_NOTES.md).
Only the <!-- pagbabasa:highlights --> block of an existing note is replaced (older notes: adobo:highlights, folio:highlights);
everything else is kept.
"""
from __future__ import annotations

import os
import urllib.parse

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton)

from . import sourcenote as sn

BLOCK = sn.HIGHLIGHTS_BLOCK


def highlights_markdown(doc) -> tuple[list[sn.Highlight], str]:
    hls = sn.pdf_annotations(doc)
    return hls, sn.format_highlights(hls)


def copy_highlights(parent, model):
    hls, md = highlights_markdown(model.doc)
    QGuiApplication.clipboard().setText(md)
    return len(hls)


def _vault_of(path: str) -> str | None:
    d = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isdir(os.path.join(d, ".obsidian")):
            return d
        p = os.path.dirname(d)
        if p == d:
            return None
        d = p


def open_note(path: str):
    if _vault_of(path):
        QDesktopServices.openUrl(QUrl("obsidian://open?path=" + urllib.parse.quote(os.path.abspath(path))))
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


class ExportDialog(QDialog):
    """Where to write the note, and the source's details (pre-filled from an existing note or the PDF)."""

    def __init__(self, model, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export highlights & notes to Markdown")
        self.model = model
        self.settings = settings
        pdf = model.path
        self.hls, _ = highlights_markdown(model.doc)
        # opened from an Isip skill: the note goes to that skill's notes folder
        folder = os.environ.get("PAGBABASA_NOTES_DIR") or settings.value("notes_dir", "") or os.path.dirname(pdf)
        existing = sn.find_note_for_pdf(folder, pdf) if os.path.isdir(folder) else None
        if existing:
            self.meta, _, _ = sn.read_note(existing)
            self.meta.pdf = self.meta.pdf or pdf
        else:
            self.meta = sn.guess_from_pdf(pdf)
        form = QFormLayout(self)
        n_hl = sum(1 for h in self.hls if h.kind != "note")
        n_note = len(self.hls) - n_hl
        info = QLabel(f"{n_hl} highlight(s) and {n_note} note(s) with page numbers."
                      + (f"\nUpdating {os.path.basename(existing)}: only its Highlights section is replaced."
                         if existing else ""))
        info.setWordWrap(True)
        form.addRow(info)
        row = QHBoxLayout()
        self.folder = QLineEdit(folder)
        b = QPushButton("Choose…")
        b.clicked.connect(self._choose)
        row.addWidget(self.folder, 1)
        row.addWidget(b)
        form.addRow("Notes folder", row)
        self.name = QLineEdit(os.path.basename(existing) if existing else sn.note_filename(self.meta))
        form.addRow("File name", self.name)
        self.type = QComboBox()
        self.type.addItems(sn.ITEM_TYPES)
        self.type.setCurrentText(self.meta.item_type or "article")
        form.addRow("Type", self.type)
        self.f = {}
        for key, label in (("title", "Title"), ("authors", "Authors"), ("year", "Year"),
                           ("container", "Journal / book"), ("volume", "Volume"), ("issue", "Issue"),
                           ("pages", "Pages"), ("publisher", "Publisher"), ("doi", "DOI"), ("url", "URL")):
            if key == "authors":
                w = QPlainTextEdit("\n".join(self.meta.authors))
                w.setPlaceholderText("One per line: Family, Given")
                w.setFixedHeight(64)
            else:
                w = QLineEdit(getattr(self.meta, key))
            self.f[key] = w
            form.addRow(label, w)
        look = QHBoxLayout()
        self.b_lookup = QPushButton("Look up online (Crossref)")
        self.b_lookup.setToolTip("Sends only the DOI or title to api.crossref.org")
        self.b_lookup.clicked.connect(self._lookup)
        self.msg = QLabel("")
        look.addWidget(self.b_lookup)
        look.addWidget(self.msg, 1)
        form.addRow(look)
        self.open_after = QCheckBox("Open the note afterwards (in Obsidian if it's in a vault)")
        self.open_after.setChecked(settings.value("open_note_after", "true") == "true")
        form.addRow(self.open_after)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.existing = existing
        # the file name follows title/authors/year until you type your own
        self._auto_name = not existing
        self.name.textEdited.connect(lambda *_: setattr(self, "_auto_name", False))
        for k in ("title", "authors", "year"):
            self.f[k].textChanged.connect(self._rename)
        self.resize(560, 0)

    def _rename(self, *_):
        if self._auto_name:
            self.name.setText(sn.note_filename(self.result_meta()))

    def _choose(self):
        d = QFileDialog.getExistingDirectory(self, "Notes folder (e.g. your Obsidian vault's Sources folder)",
                                             self.folder.text() or os.path.expanduser("~"))
        if d:
            self.folder.setText(d)

    def _lookup(self):
        m = self.result_meta()
        self.msg.setText("Looking up…")
        QGuiApplication.processEvents()
        got = sn.crossref(doi=m.doi) if m.doi else sn.crossref(title=m.title)
        if not got:
            self.msg.setText("Nothing found.")
            return
        for k, w in self.f.items():
            v = getattr(got, k)
            if v:
                w.setPlainText("\n".join(v)) if k == "authors" else w.setText(v)
        self.type.setCurrentText(got.item_type)
        if not self.existing:
            self.name.setText(sn.note_filename(got))
        self.msg.setText("Filled in from Crossref.")

    def result_meta(self) -> sn.SourceMeta:
        m = sn.SourceMeta(**{**self.meta.__dict__})
        m.item_type = self.type.currentText()
        for k, w in self.f.items():
            if k == "authors":
                m.authors = [a.strip() for a in w.toPlainText().splitlines() if a.strip()]
            else:
                setattr(m, k, w.text().strip())
        m.pdf = os.path.abspath(self.model.path)
        if not m.citekey or not self.existing:
            m.citekey = sn.make_citekey(m)
        return m

    def note_path(self) -> str:
        name = self.name.text().strip() or sn.note_filename(self.result_meta())
        if not name.lower().endswith(".md"):
            name += ".md"
        return os.path.join(self.folder.text().strip(), name)


def export_note(parent, model, settings):
    if not model.path or getattr(model, "converted", False):   # the note links to the PDF file
        QMessageBox.information(parent, "Pagbabasa", "Save the PDF first.")
        return None
    dlg = ExportDialog(model, settings, parent)
    if not dlg.exec():
        return None
    path = dlg.note_path()
    if not os.environ.get("PAGBABASA_NOTES_DIR"):        # don't let one skill's folder become your default
        settings.setValue("notes_dir", os.path.dirname(path))
    settings.setValue("open_note_after", "true" if dlg.open_after.isChecked() else "false")
    meta = dlg.result_meta()
    sn.write_note(path, meta, {BLOCK: ("Highlights", sn.format_highlights(dlg.hls))})
    if model.dirty:
        parent.statusBar().showMessage("Note written. Save the PDF too, so the highlights stay in the file.", 8000)
    if dlg.open_after.isChecked():
        open_note(path)
    return path
