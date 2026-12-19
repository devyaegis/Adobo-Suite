"""Reference PDF pane: shows the cited PDF at the right page, highlights the passage, and lets you quote from it.
Built on Dahon (the suite's PDF reader; see pdfview.py). Kulo, when installed, opens a PDF for annotating."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .pdfview import PdfView, dahon

HAVE_FOLIO = dahon is not None          # (name kept: other code checks it) can PDFs be shown?


class SourcePane(QWidget):
    """Shows one reference PDF at a time; keeps each open PDF's scroll position."""

    insert_quote = Signal(str, str, int)   # text, pdf path, page index
    ask_support = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.settings = QSettings("Verity", "VerityViewer")
        self.views: dict[str, "PdfView"] = {}
        self.current: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QWidget(objectName="sourceHead")
        h = QVBoxLayout(head)
        h.setContentsMargins(10, 8, 10, 8)
        h.setSpacing(4)
        self.title = QLabel("No source open", objectName="sourceTitle")
        self.title.setWordWrap(True)
        self.where = QLabel("Click a citation in your document to open the page it points to.", objectName="muted")
        self.where.setWordWrap(True)
        h.addWidget(self.title)
        h.addWidget(self.where)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.b_prev = QToolButton(text="◀")
        self.b_next = QToolButton(text="▶")
        self.page_lbl = QLabel("")
        self.b_quote = QPushButton("Insert as quote")
        self.b_quote.setToolTip("Select text in the PDF, then insert it into your document as a quotation "
                                "with the citation and correct page number.")
        self.b_ai = QPushButton("Check support")
        self.b_ai.setToolTip("Ask Gisa (local AI) whether this passage supports the sentence that cites it.")
        self.b_folio = QToolButton(text="Kulo ↗")
        self.b_prev.setToolTip("Previous page")
        self.b_next.setToolTip("Next page")
        # page navigation on one line, actions on the next, so nothing is clipped when the pane is narrow
        for w in (self.b_prev, self.b_next, self.page_lbl):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.b_folio)
        h.addLayout(row)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(self.b_quote)
        actions.addWidget(self.b_ai)
        actions.addStretch(1)
        h.addLayout(actions)
        lay.addWidget(head)
        self.head = head
        head.setVisible(False)          # until a source is open: one empty message below, no disabled buttons

        self.stack = QStackedWidget()
        self.empty = QLabel("<p style='font-size:12pt; font-weight:600'>No source open</p>"
                            "<p>Click a citation in your document to open the page it points to.</p>"
                            "<p>Add reference PDFs from the Sources tab, or put them in a “references” folder "
                            "next to your document.</p>" if HAVE_FOLIO else
                            "<p style='font-size:12pt; font-weight:600'>PDFs can't be shown</p>"
                            "<p>Dahon isn't installed.<br>pip install -e ../dahon</p>",
                            alignment=Qt.AlignCenter, objectName="emptyState")
        self.empty.setTextFormat(Qt.RichText)
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(28, 0, 28, 0)
        self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)

        self.b_prev.clicked.connect(lambda: self._step(-1))
        self.b_next.clicked.connect(lambda: self._step(1))
        self.b_quote.clicked.connect(self._quote)
        self.b_ai.clicked.connect(self.ask_support)
        self.b_folio.setToolTip("Open this PDF in Kulo to annotate or edit it")
        self.b_folio.clicked.connect(self._open_folio)
        self._set_enabled(False)

    def _set_enabled(self, on):
        for b in (self.b_prev, self.b_next, self.b_quote, self.b_ai, self.b_folio):
            b.setEnabled(on)

    def view(self) -> "PdfView | None":
        return self.views.get(self.current) if self.current else None

    def open(self, path: str) -> "PdfView | None":
        if not HAVE_FOLIO or not os.path.exists(path):
            return None
        v = self.views.get(path)
        if v is None:
            v = PdfView(path, self.settings)
            v.page_changed.connect(self._update_page)
            v.selection_changed.connect(lambda on: self.b_quote.setEnabled(on))
            self.views[path] = v
            self.stack.addWidget(v)
        self.stack.setCurrentWidget(v)
        self.current = path
        self.head.setVisible(True)
        self._set_enabled(True)
        self.b_quote.setEnabled(v.has_selection())
        return v

    def show_target(self, target, heading: str = ""):
        """Open the PDF at the target page and highlight the passage."""
        v = self.open(target.pdf)
        if v is None:
            return
        self.title.setText(heading or target.title or os.path.basename(target.pdf))
        if target.rects:
            v.hits = [(p, tuple(r)) for p, r in target.rects]
            v.hit_idx = 0
            v.go_to_page(target.rects[0][0], v.hits[0][1])
            conf = "" if target.score >= 0.5 else "  ·  closest match, please check"
            self.where.setText(f"{target.describe()}  ·  {os.path.basename(target.pdf)}{conf}")
        else:
            v.hits, v.hit_idx = [], -1
            v.go_to_page(target.page)
            self.where.setText(f"{target.describe()}  ·  {os.path.basename(target.pdf)}")
        v.canvas.update()
        self._update_page()

    def show_pdf(self, path: str, title: str = ""):
        v = self.open(path)
        if v:
            self.title.setText(title or os.path.basename(path))
            self.where.setText(os.path.basename(path))
            self._update_page()

    def page_label(self) -> tuple[int, str]:
        v = self.view()
        if not v:
            return 0, ""
        from ..refindex import get_refdoc
        i = v.sel_page if v.sel_page is not None else v.current_page
        return i, get_refdoc(self.current).label(i)

    def _update_page(self, *_):
        v = self.view()
        if v:
            from ..refindex import get_refdoc
            i = v.current_page
            label = get_refdoc(self.current).label(i)
            extra = f" (PDF {i + 1})" if label != str(i + 1) else ""
            shown = f"p. {label}{extra}" if label else f"PDF page {i + 1} (unnumbered)"
            self.page_lbl.setText(f"{shown} of {v.model.page_count}")

    def _step(self, d):
        v = self.view()
        if v:
            v.go_to_page(v.current_page + d)

    def _quote(self):
        v = self.view()
        if v and v.has_selection():
            text = " ".join(v.selected_text().split())
            self.insert_quote.emit(text, self.current, v.sel_page)

    def _open_folio(self):
        if not self.current:
            return
        exe = shutil.which("kulo") or shutil.which("pagbabasa") or shutil.which("adobo") or shutil.which("folio")   # older names
        cmd = [exe, self.current] if exe else [sys.executable, "-m", "kulo", self.current]
        subprocess.Popen(cmd, close_fds=True)
