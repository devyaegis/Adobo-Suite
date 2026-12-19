"""Side panels: Review (issues), References (entries <-> PDFs), Gisa (local AI)."""
from __future__ import annotations

import os

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QProgressBar, QPushButton, QStyledItemDelegate, QStyleOptionViewItem, QTextBrowser,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..review import ERROR, INFO, WARNING
from . import adobo_theme

# Severity -> (theme token, label). The dots match the underlines in the text (editor.SEV_COLOR).
SEV = {ERROR: ("error", "Error"), WARNING: ("warning", "Warning"), INFO: ("cite", "Note")}
CATS = [("All", None), ("Citations", {"citation"}), ("Quotations", {"quote"}), ("Copied text", {"plagiarism"}),
        ("Reference list", {"reference"}), ("Source pages", {"source"})]


def sev_color(sev) -> str:
    return adobo_theme.current()[SEV[sev][0]]


class WrapRows(QStyledItemDelegate):
    """Row heights measured from the text at the list's real width, so wrapped issues sit at even gaps (Qt's own
    estimate ignores the stylesheet padding and leaves blank lines under some rows)."""
    PAD_X, PAD_Y = 8 + 12 + 8, 14 + 1          # ::item padding + icon + gap; padding top/bottom + the hairline

    def sizeHint(self, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        width = max(60, self.parent().viewport().width() - self.PAD_X - 6)
        r = opt.fontMetrics.boundingRect(QRect(0, 0, width, 100000), Qt.TextWordWrap, opt.text)
        return QSize(width, r.height() + self.PAD_Y)


def dot(color: str, size=12) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(pm)


class ReviewPanel(QWidget):
    check_requested = Signal()
    issue_activated = Signal(object)  # Anchor

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        self.summary = QLabel("Write or open a document, then check it (F7).", objectName="summary")
        self.summary.setWordWrap(True)
        self.score = QLabel("", objectName="score")
        self.score.setWordWrap(True)
        self.b_check = QPushButton("Check document  (F7)", objectName="primary")
        self.c_web = QCheckBox("Search the web too")
        self.c_web.setToolTip("Sends a few short excerpts to DuckDuckGo/Bing to find online sources. Slower.")
        self.c_lib = QCheckBox("Compare with my saved papers")
        self.c_lib.setToolTip("Past papers and readings saved by Hain (~/.hain)")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        self.status = QLabel("", objectName="muted")
        self.filter = QComboBox()
        for name, _ in CATS:
            self.filter.addItem(name)
        self.list = QListWidget(objectName="issues")
        self.list.setWordWrap(True)
        self.list.setIconSize(QSize(12, 12))
        self.list.setSpacing(2)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setTextElideMode(Qt.ElideNone)
        self.list.setItemDelegate(WrapRows(self.list))
        for w in (self.summary, self.score, self.b_check, self.c_web, self.c_lib, self.progress, self.status):
            lay.addWidget(w)
        row = QHBoxLayout()
        row.addWidget(QLabel("Show"))
        row.addWidget(self.filter, 1)
        lay.addLayout(row)
        lay.addWidget(self.list, 1)
        self.anchors = []
        self._last = None
        self.b_check.clicked.connect(self.check_requested)
        self.filter.currentIndexChanged.connect(self._fill)
        self.list.itemClicked.connect(lambda it: self.issue_activated.emit(it.data(Qt.UserRole)))
        self.list.itemActivated.connect(lambda it: self.issue_activated.emit(it.data(Qt.UserRole)))

    def set_busy(self, msg: str | None, frac: float = 0):
        self.progress.setVisible(msg is not None)
        self.b_check.setEnabled(msg is None)
        self.status.setText(msg or "")
        self.progress.setValue(int(frac * 100))

    def apply_theme(self):
        """Redraw the summary and the issue dots in the new theme's colours."""
        if self._last is not None:
            self.set_result(*self._last)

    def set_result(self, res, anchors, text_of):
        self._last = (res, anchors, text_of)
        t = adobo_theme.current()
        self.anchors = anchors
        self.text_of = text_of
        n = res.counts()
        cites = len({(c.start, c.end) for c in res.cites})
        if getattr(res, "empty", False):
            self.summary.setText("Write or open a document, then check it (F7).")
        elif not any(n.values()):
            self.summary.setText(f"<b>No problems found.</b> {cites} citations, {len(res.entries)} references.")
        else:
            parts = [f"<span style='color:{t[SEV[k][0]]}'>● {n[k]} {SEV[k][1].lower()}"
                     f"{'s' if n[k] != 1 else ''}</span>" for k in (ERROR, WARNING, INFO) if n[k]]
            self.summary.setText("  ".join(parts) + f"<br><span style='color:{t['muted']}'>{cites} citations · "
                                 f"{len(res.entries)} references · {len(res.refdocs)} PDFs</span>")
        if res.plagiarism_ran:
            col = t["success"] if res.score < 10 else t["warning"] if res.score < 25 else t["error"]
            self.score.setText(f"Text matching sources: <b style='color:{col}'>{res.score:.0f}%</b>"
                               f" <span style='color:{t['muted']}'>(quotes and reference list not counted)</span>")
        else:
            self.score.setText("")
        for w in res.warnings:
            self.status.setText(w)
        self._fill()

    def _fill(self):
        cats = CATS[self.filter.currentIndex()][1]
        self.list.clear()
        for a in self.anchors:
            if not a.alive or (cats and a.obj.category not in cats):
                continue
            i = a.obj
            snippet = self.text_of(a)
            snippet = (snippet[:90] + "…") if len(snippet) > 90 else snippet
            if snippet[:1] not in "“\"":
                snippet = f"“{snippet}”"
            it = QListWidgetItem(dot(sev_color(i.severity)), f"{i.message}\n{snippet}")
            it.setData(Qt.UserRole, a)
            it.setToolTip(i.message + (f"\n\nSource: {i.target.title}, {i.target.describe()}" if i.target else ""))
            self.list.addItem(it)
        if self.list.count() == 0 and self.anchors:
            self.list.addItem(QListWidgetItem("Nothing in this category."))


class ReferencesPanel(QWidget):
    add_pdfs = Signal()
    link_requested = Signal(object)     # RefEntry
    unlink_requested = Signal(object)
    open_pdf = Signal(str, str)         # path, title
    remove_pdf = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        self.info = QLabel("Your reference list is read from the “References” section of the document. "
                           "Link each entry to its PDF to check quotes and jump to pages.", objectName="muted")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        self.b_add = QPushButton("Add PDFs…")
        self.b_link = QPushButton("Link PDF…")
        self.b_unlink = QPushButton("Unlink")
        for b in (self.b_add, self.b_link, self.b_unlink):
            row.addWidget(b)
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Reference", "Cited"])
        self.tree.setRootIsDecorated(True)
        self.tree.setWordWrap(True)
        self.tree.setColumnWidth(0, 250)
        lay.addWidget(self.tree, 1)
        self.b_add.clicked.connect(self.add_pdfs)
        self.b_link.clicked.connect(lambda: self._with_entry(self.link_requested))
        self.b_unlink.clicked.connect(lambda: self._with_entry(self.unlink_requested))
        self.tree.itemDoubleClicked.connect(self._open)

    def _with_entry(self, sig):
        it = self.tree.currentItem()
        e = it.data(0, Qt.UserRole) if it else None
        if e is not None and not isinstance(e, str):
            sig.emit(e)

    def _open(self, it, _col):
        d = it.data(0, Qt.UserRole + 1)
        if d:
            self.open_pdf.emit(d, it.text(0))

    def set_data(self, res, pdfs: list[str]):
        self.tree.clear()
        t = adobo_theme.current()
        top = QTreeWidgetItem(["Reference list", ""])
        top.setFlags(Qt.ItemIsEnabled)
        self.tree.addTopLevelItem(top)
        linked = set()
        for e in (res.entries if res else []):
            pdf = res.pdf_for(e)
            n = len({(c.start, c.end) for c in e.cites})
            color = t["success"] if pdf and n else t["warning"] if not n else t["faint"]
            it = QTreeWidgetItem([e.label, str(n)])
            it.setIcon(0, dot(color))
            it.setData(0, Qt.UserRole, e)
            it.setToolTip(0, e.text)
            if pdf:
                linked.add(pdf)
                it.setData(0, Qt.UserRole + 1, pdf)
                ch = QTreeWidgetItem([os.path.basename(pdf), ""])
                ch.setData(0, Qt.UserRole + 1, pdf)
                ch.setForeground(0, QBrush(QColor(t["ink_2"])))
                it.addChild(ch)
            else:
                ch = QTreeWidgetItem(["No PDF linked", ""])
                ch.setForeground(0, QBrush(QColor(t["muted"])))
                it.addChild(ch)
            top.addChild(it)
        if not res or not res.entries:
            top.addChild(QTreeWidgetItem(["No “References” section found yet", ""]))
        top.setExpanded(True)
        other = [p for p in pdfs if p not in linked]
        if other:
            g = QTreeWidgetItem([f"PDFs not matched to an entry ({len(other)})", ""])
            g.setFlags(Qt.ItemIsEnabled)
            self.tree.addTopLevelItem(g)
            for p in other:
                it = QTreeWidgetItem([os.path.basename(p), ""])
                it.setIcon(0, dot(t["faint"]))
                it.setData(0, Qt.UserRole, p)
                it.setData(0, Qt.UserRole + 1, p)
                g.addChild(it)
            g.setExpanded(True)


class AssistantPanel(QWidget):
    critique = Signal()
    support = Signal()
    ask = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        row = QHBoxLayout()
        row.addWidget(QLabel("Model"))
        self.model = QComboBox()
        self.model.setEditable(True)
        row.addWidget(self.model, 1)
        self.b_refresh = QPushButton("↻", objectName="iconBtn")
        self.b_refresh.setFixedWidth(32)
        self.b_refresh.setToolTip("Look for Ollama and its models again")
        row.addWidget(self.b_refresh)
        lay.addLayout(row)
        self.state = QLabel("Looking for Ollama…", objectName="muted")
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        row2 = QHBoxLayout()
        self.b_crit = QPushButton("Critique selection")
        self.b_sup = QPushButton("Check citation support")
        row2.addWidget(self.b_crit)
        row2.addWidget(self.b_sup)
        lay.addLayout(row2)
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Ask about"))
        self.scope = QComboBox()
        self.scope.addItems(["Selected text / paragraph", "The open source PDF"])
        row3.addWidget(self.scope, 1)
        lay.addLayout(row3)
        self.q = QLineEdit(placeholderText="Ask a question…  (Enter)")
        lay.addWidget(self.q)
        self.out = QTextBrowser()
        self.out.setOpenExternalLinks(True)
        lay.addWidget(self.out, 1)
        self.b_crit.clicked.connect(self.critique)
        self.b_sup.clicked.connect(self.support)
        self.q.returnPressed.connect(lambda: self.q.text().strip() and self.ask.emit(self.q.text().strip()))

    def set_models(self, names: list[str], default: str):
        cur = self.model.currentText() or default
        self.model.clear()
        self.model.addItems(names or [default])
        self.model.setCurrentText(cur if cur in names or not names else names[0])
        if names:
            self.state.setText("Gisa is ready (local AI via Ollama). Nothing leaves your computer.")
        else:
            self.state.setText("Gisa needs Ollama, which isn't running. Start it with  <code>ollama serve</code>  and "
                               "<code>ollama pull llama3.2</code>. Everything else works without it.")
        for b in (self.b_crit, self.b_sup, self.q, self.scope):
            b.setEnabled(bool(names))

    def show_busy(self, what: str):
        self.out.setMarkdown(f"*{what}…*")

    def show_text(self, md: str):
        self.out.setMarkdown(md)
