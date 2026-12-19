"""Sources panel (notes + PDFs + highlights) and the source details dialog."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import sourcenote as sn
from .. import styles
from . import adobo_theme
from .panels import dot


class ButtonRow(QWidget):
    """Buttons side by side while they fit at full width, otherwise two to a row, so no label is ever cut off."""

    def __init__(self, buttons, parent=None):
        super().__init__(parent)
        self.buttons = list(buttons)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(6)
        self.grid.setSizeConstraint(QGridLayout.SetNoConstraint)     # the width decides the rows, not the reverse
        self._cols = 0
        self._place(len(self.buttons))

    def _need(self) -> int:
        return sum(b.sizeHint().width() for b in self.buttons) + self.grid.spacing() * (len(self.buttons) - 1)

    def _place(self, cols: int):
        if cols == self._cols:
            return
        self._cols = cols
        for b in self.buttons:
            self.grid.removeWidget(b)
        for c in range(len(self.buttons)):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)
        for i, b in enumerate(self.buttons):
            last_alone = i == len(self.buttons) - 1 and i % cols == 0 and cols > 1
            self.grid.addWidget(b, i // cols, i % cols, 1, cols if last_alone else 1)

    def minimumSizeHint(self):
        sh = super().minimumSizeHint()
        sh.setWidth(max(b.sizeHint().width() for b in self.buttons))
        return sh

    def resizeEvent(self, e):
        w, widest = e.size().width(), max(b.sizeHint().width() for b in self.buttons)
        self._place(len(self.buttons) if w >= self._need() else 2 if w >= 2 * widest + self.grid.spacing() else 1)
        super().resizeEvent(e)


class SourcesPanel(QWidget):
    add_pdfs = Signal()
    choose_notes = Signal()
    edit_source = Signal(object)         # Source
    make_note = Signal(object)           # Source
    open_note = Signal(object)           # Source
    open_pdf = Signal(str, str)          # path, title
    link_entry = Signal(object)          # RefEntry
    insert_quote = Signal(object, object)   # Source, Highlight
    paraphrase = Signal(object, object)
    show_highlight = Signal(object, object)
    cite = Signal(object)                # Source

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sources = []
        self.style = "APA 7"
        self.notes_dirs: list[str] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        self.info = QLabel("", objectName="muted")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        self.b_add = QPushButton("Add PDFs…")
        self.b_notes = QPushButton("Notes folder…")
        self.b_notes.setToolTip("A folder of Markdown source notes, e.g. your Obsidian vault's Sources folder. "
                                "Kulo and Gisa write notes there.")
        self.b_more = QToolButton(text="⋯", toolTip="More source actions", popupMode=QToolButton.InstantPopup)
        self.b_more.setAccessibleName("More source actions")
        more = QMenu(self.b_more)
        self.a_import = more.addAction("Import BibTeX / CSL-JSON…", lambda: self.import_bibliography())
        self.b_more.setMenu(more)
        self.b_more.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0; }")
        self.b_more.setFixedWidth(30)
        row.addWidget(ButtonRow((self.b_add, self.b_notes)), 1)
        row.addWidget(self.b_more, 0, Qt.AlignTop)
        lay.addLayout(row)

        split = QSplitter(Qt.Vertical)
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Source", "Cited"])
        self.tree.setColumnWidth(0, 240)
        hdr = self.tree.header()           # the title column takes the width; no sideways scrolling
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.setWordWrap(True)
        tl.addWidget(self.tree, 1)
        self.b_cite = QPushButton("Cite")
        self.b_edit = QPushButton("Details…")
        self.b_note = QPushButton("Note")
        self.b_note.setToolTip("Open the source note (Obsidian if it's in a vault), or create one")
        self.b_link = QPushButton("Link PDF…")
        tl.addWidget(ButtonRow((self.b_cite, self.b_edit, self.b_note, self.b_link)))
        split.addWidget(top)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 6, 0, 0)
        self.hl_title = QLabel("Highlights", objectName="section")
        bl.addWidget(self.hl_title)
        self.hl = QListWidget(objectName="issues")
        self.hl.setWordWrap(True)
        self.hl.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        bl.addWidget(self.hl, 1)
        self.b_ins = QPushButton("Insert quote")
        self.b_para = QPushButton("Paraphrase")
        self.b_para.setToolTip("Paraphrase the highlight with Gisa (local AI) and insert it with its citation")
        self.b_show = QPushButton("Show in PDF")
        self.b_ins.setToolTip("Insert the highlight as a quotation with its citation (or double-click it)")
        self.b_show.setToolTip("Open the source PDF at the highlight")
        bl.addWidget(ButtonRow((self.b_ins, self.b_para, self.b_show)))
        split.addWidget(bottom)
        split.setSizes([420, 300])
        lay.addWidget(split, 1)

        self.b_add.clicked.connect(self.add_pdfs)
        self.b_notes.clicked.connect(self.choose_notes)
        self.b_edit.clicked.connect(lambda: self._with_source(self.edit_source))
        self.b_cite.clicked.connect(lambda: self._with_source(self.cite))
        self.b_note.clicked.connect(lambda: self._with_source(
            lambda s: (self.open_note if s.note else self.make_note).emit(s)))
        self.b_link.clicked.connect(self._link)
        self.tree.currentItemChanged.connect(lambda *_: self._fill_highlights())
        self.tree.itemDoubleClicked.connect(self._double)
        self.b_ins.clicked.connect(lambda: self._with_hl(self.insert_quote))
        self.b_para.clicked.connect(lambda: self._with_hl(self.paraphrase))
        self.b_show.clicked.connect(lambda: self._with_hl(self.show_highlight))
        self.hl.itemDoubleClicked.connect(lambda *_: self._with_hl(self.insert_quote))

    # ---------- helpers
    def current_source(self):
        it = self.tree.currentItem()
        while it is not None and it.data(0, Qt.UserRole) is None:
            it = it.parent()
        obj = it.data(0, Qt.UserRole) if it else None
        return obj if obj is not None and hasattr(obj, "meta") else None

    def _with_source(self, sig):
        s = self.current_source()
        if s is not None:
            (sig.emit if hasattr(sig, "emit") else sig)(s)

    def _with_hl(self, sig):
        s = self.current_source()
        it = self.hl.currentItem()
        h = it.data(Qt.UserRole) if it else None
        if s is not None and h is not None:
            sig.emit(s, h)

    def _link(self):
        it = self.tree.currentItem()
        obj = it.data(0, Qt.UserRole) if it else None
        if obj is not None and hasattr(obj, "surname") and not hasattr(obj, "meta"):
            self.link_entry.emit(obj)
        elif obj is not None and hasattr(obj, "meta"):
            QMessageBox.information(self, "Link PDF", "This source already has its details. To attach a PDF, use "
                                    "Details… or set the note's “pdf:” property.")

    def import_bibliography(self, path: str | None = None):
        """Turn a .bib / CSL-JSON file into notes in the (first) notes folder. Never overwrites a note."""
        from ..bibimport import import_file
        if not self.notes_dirs:
            QMessageBox.information(self, "Import", "Choose a notes folder first: imported sources become notes there.")
            self.choose_notes.emit()
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Import BibTeX / CSL-JSON", self.notes_dirs[0],
                                                  "Bibliographies (*.bib *.json);;All files (*)")
        if not path:
            return
        res = import_file(path, self.notes_dirs[0])
        self.last_import = res
        win = self.window()
        if res.created and hasattr(win, "reload_sources"):
            win.reload_sources()
        box = QMessageBox.warning if res.errors and not res.created else QMessageBox.information
        if not getattr(self, "quiet", False):
            box(self, "Import", f"{res.summary()}\n\nFolder: {self.notes_dirs[0]}")

    def _double(self, it, _col):
        d = it.data(0, Qt.UserRole + 1)
        if d:
            self.open_pdf.emit(d, it.text(0))

    def select_source(self, s):
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            for j in range(g.childCount()):
                if g.child(j).data(0, Qt.UserRole) is s:
                    self.tree.setCurrentItem(g.child(j))
                    return

    # ---------- data
    def apply_theme(self):
        """Recolour the tree's dots and notes for the new theme."""
        if getattr(self, "_res", None) is not None or self.sources:
            self.set_data(self.sources, getattr(self, "_res", None), self.notes_dirs)

    def set_data(self, sources, res, notes_dirs: list[str]):
        t = adobo_theme.current()
        self._res = res
        self.sources = sources
        self.notes_dirs = list(notes_dirs)
        cur = self.current_source()
        cur_key = cur.key if cur else None
        self.tree.clear()
        n_notes = sum(1 for s in sources if s.note)
        where = "; ".join(os.path.basename(d.rstrip("/\\")) or d for d in notes_dirs) or "none set"
        self.info.setText(f"{len(sources)} sources · {n_notes} with notes · notes folder: {where}")
        counts = {}
        if res is not None:
            for c in res.cites:
                s = c.source or (res.entry_source.get(c.entry.index) if c.entry is not None else None)
                if s is not None:
                    counts.setdefault(id(s), set()).add((c.start, c.end))
        g = QTreeWidgetItem(["My sources", ""])
        g.setFlags(Qt.ItemIsEnabled)
        self.tree.addTopLevelItem(g)
        select = None
        for s in sorted(sources, key=lambda s: styles.sort_key(s.meta)):
            n = len(counts.get(id(s), ()))
            color = t["success"] if n else t["faint"]
            if s.guessed:
                color = t["warning"]
            it = QTreeWidgetItem([s.label, str(n) if n else ""])
            it.setIcon(0, dot(color))
            it.setData(0, Qt.UserRole, s)
            it.setToolTip(0, styles.bibliography_entry(s.meta, self.style, 1).replace("*", ""))
            if s.pdf:
                ch = QTreeWidgetItem([os.path.basename(s.pdf), ""])
                ch.setData(0, Qt.UserRole + 1, s.pdf)
                ch.setForeground(0, QBrush(QColor(t["muted"])))
                it.addChild(ch)
            if s.note:
                ch = QTreeWidgetItem(["Note: " + os.path.basename(s.note), ""])
                ch.setForeground(0, QBrush(QColor(t["accent"])))
                it.addChild(ch)
            if s.guessed:
                ch = QTreeWidgetItem(["Details guessed from the PDF. Check them (Details…)", ""])
                ch.setForeground(0, QBrush(QColor(t["warn_ink"])))
                it.addChild(ch)
            g.addChild(it)
            if s.key == cur_key:
                select = it
        if not sources:
            g.addChild(QTreeWidgetItem(["Add PDFs, or choose your notes folder", ""]))
        g.setExpanded(True)
        if res is not None:
            orphans = [e for e in res.entries if e.index not in res.entry_source]
            if orphans:
                g2 = QTreeWidgetItem([f"In your reference list, no source ({len(orphans)})", ""])
                g2.setFlags(Qt.ItemIsEnabled)
                self.tree.addTopLevelItem(g2)
                for e in orphans:
                    pdf = res.pdf_for(e)
                    it = QTreeWidgetItem([e.label, str(len({(c.start, c.end) for c in e.cites}) or "")])
                    it.setIcon(0, dot(t["success"] if pdf else t["faint"]))
                    it.setData(0, Qt.UserRole, e)
                    it.setToolTip(0, e.text)
                    if pdf:
                        it.setData(0, Qt.UserRole + 1, pdf)
                    g2.addChild(it)
                g2.setExpanded(True)
        if select is not None:
            self.tree.setCurrentItem(select)
        self._fill_highlights()

    def _fill_highlights(self):
        self.hl.clear()
        s = self.current_source()
        if s is None:
            self.hl_title.setText("Highlights")
            for b in (self.b_ins, self.b_para, self.b_show):
                b.setEnabled(False)
            return
        hls = [h for h in s.highlights if h.text or h.comment]
        self.hl_title.setText(f"Highlights · {s.label} ({len(hls)})")
        for h in hls:
            if h.kind == "note":
                text = f"✎ {h.comment}"
            else:
                text = f"“{h.text}”" + (f"\n   ✎ {h.comment}" if h.comment else "")
            it = QListWidgetItem(text + (f"\n   p. {h.page}" if h.page else ""))
            it.setData(Qt.UserRole, h)
            self.hl.addItem(it)
        if not hls:
            self.hl.addItem(QListWidgetItem("No highlights yet. Highlight the PDF in Kulo (or here), or add "
                                            "“quote” (p. 5) lines to the source note."))
        for b in (self.b_ins, self.b_para, self.b_show):
            b.setEnabled(bool(hls))


class SourceDialog(QDialog):
    """Edit a source's bibliographic details; optionally look them up on Crossref."""

    def __init__(self, meta: sn.SourceMeta, style: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Source details")
        self.meta = meta
        self.style = style
        form = QFormLayout(self)
        form.setContentsMargins(16, 16, 16, 12)
        form.setVerticalSpacing(6)
        self.type = QComboBox()
        self.type.addItems(sn.ITEM_TYPES)
        self.type.setCurrentText(meta.item_type or "article")
        self.f = {}
        form.addRow("Type", self.type)
        for key, label in (("title", "Title"), ("authors", "Authors"), ("year", "Year"),
                           ("container", "Journal / book / site"), ("volume", "Volume"), ("issue", "Issue"),
                           ("pages", "Pages"), ("publisher", "Publisher"), ("doi", "DOI"), ("url", "URL"),
                           ("citekey", "Citekey")):
            if key == "authors":
                w = QPlainTextEdit("\n".join(meta.authors))
                w.setPlaceholderText("One per line: Family, Given")
                w.setFixedHeight(80)
            else:
                w = QLineEdit(getattr(meta, key))
                w.setCursorPosition(0)      # show the start of long titles, not the end
            self.f[key] = w
            form.addRow(label, w)
        self.preview = QLabel("", objectName="muted")
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(Qt.RichText)
        form.addRow("Preview", self.preview)
        self.b_lookup = QPushButton("Look up online (Crossref)")
        self.b_lookup.setToolTip("Sends only the DOI or title to api.crossref.org")
        self.msg = QLabel("", objectName="muted")
        row = QHBoxLayout()
        row.addWidget(self.b_lookup)
        row.addWidget(self.msg, 1)
        form.addRow(row)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        form.addRow(bb)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.b_lookup.clicked.connect(self._lookup)
        for w in self.f.values():
            (w.textChanged if isinstance(w, QLineEdit) else w.textChanged).connect(self._update)
        self.type.currentTextChanged.connect(self._update)
        self.resize(560, 0)
        self._update()

    def result_meta(self) -> sn.SourceMeta:
        m = sn.SourceMeta(**{**self.meta.__dict__})
        m.item_type = self.type.currentText()
        for k, w in self.f.items():
            if k == "authors":
                m.authors = [a.strip() for a in w.toPlainText().splitlines() if a.strip()]
            else:
                setattr(m, k, w.text().strip())
        if not m.citekey:
            m.citekey = sn.make_citekey(m)
        return m

    def _update(self, *_):
        import html
        import re
        e = html.escape(styles.bibliography_entry(self.result_meta(), self.style, 1))
        self.preview.setText(re.sub(r"\*([^*]+)\*", r"<i>\1</i>", e))

    def _lookup(self):
        from PySide6.QtWidgets import QApplication
        m = self.result_meta()
        self.msg.setText("Looking up…")
        QApplication.processEvents()
        got = sn.crossref(doi=m.doi) if m.doi else sn.crossref(title=m.title)
        if not got:
            self.msg.setText("Nothing found. Check the DOI or title.")
            return
        for k, w in self.f.items():
            v = getattr(got, k)
            if k == "citekey" and self.f["citekey"].text():
                continue
            if v:
                if k == "authors":
                    w.setPlainText("\n".join(v))
                else:
                    w.setText(v)
        self.type.setCurrentText(got.item_type)
        self.msg.setText("Filled in from Crossref.")
