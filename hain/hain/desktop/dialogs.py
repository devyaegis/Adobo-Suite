"""Small Word-style dialogs: Paragraph, Symbol, Date & time, Word count, Properties, Hyperlink, Picture size."""
from __future__ import annotations

import datetime as dt
import unicodedata

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextBlockFormat, QTextFormat
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

PX_PER_IN, PX_PER_PT = 96.0, 96.0 / 72.0
LH = QTextBlockFormat.LineHeightTypes


def _buttons(dlg, ok_text=None):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    if ok_text:
        bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


def _dspin(v, lo, hi, suffix, step=0.1, dec=2):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setSuffix(suffix)
    s.setValue(v)
    s.setMinimumWidth(96)
    return s


def _frame(dlg, title):
    dlg.setWindowTitle(title)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(18, 16, 18, 14)
    lay.setSpacing(12)
    return lay


# ------------------------------------------------------------------ paragraph
class ParagraphDialog(QDialog):
    """Indents, spacing, alignment and line spacing of the selected paragraphs."""
    LINE_KINDS = ["Single", "1.15 lines", "1.5 lines", "Double", "Multiple", "Exactly", "At least"]

    def __init__(self, bf: QTextBlockFormat, parent=None):
        super().__init__(parent)
        lay = _frame(self, "Paragraph")
        g1 = QGroupBox("General")
        f1 = QFormLayout(g1)
        f1.setContentsMargins(12, 10, 12, 10)
        self.align = QComboBox()
        self.align.addItems(["Left", "Centred", "Right", "Justified"])
        a = bf.alignment() & Qt.AlignHorizontal_Mask
        self.align.setCurrentIndex({Qt.AlignHCenter: 1, Qt.AlignRight: 2, Qt.AlignJustify: 3}.get(a, 0))
        f1.addRow("Alignment", self.align)
        lay.addWidget(g1)

        g2 = QGroupBox("Indentation")
        f2 = QGridLayout(g2)
        f2.setContentsMargins(12, 10, 12, 10)
        f2.setHorizontalSpacing(10)
        self.left = _dspin(bf.leftMargin() / PX_PER_IN, 0, 10, " in")
        self.right = _dspin(bf.rightMargin() / PX_PER_IN, 0, 10, " in")
        self.special = QComboBox()
        self.special.addItems(["(none)", "First line", "Hanging"])
        ti = bf.textIndent() / PX_PER_IN
        self.special.setCurrentIndex(0 if abs(ti) < 0.005 else 1 if ti > 0 else 2)
        self.by = _dspin(abs(ti) or 0.5, 0, 5, " in")
        f2.addWidget(QLabel("Left"), 0, 0)
        f2.addWidget(self.left, 0, 1)
        f2.addWidget(QLabel("Special"), 0, 2)
        f2.addWidget(self.special, 0, 3)
        f2.addWidget(QLabel("Right"), 1, 0)
        f2.addWidget(self.right, 1, 1)
        f2.addWidget(QLabel("By"), 1, 2)
        f2.addWidget(self.by, 1, 3)
        lay.addWidget(g2)

        g3 = QGroupBox("Spacing")
        f3 = QGridLayout(g3)
        f3.setContentsMargins(12, 10, 12, 10)
        f3.setHorizontalSpacing(10)
        self.before = _dspin(bf.topMargin() / PX_PER_PT, 0, 200, " pt", 1, 1)
        self.after = _dspin(bf.bottomMargin() / PX_PER_PT, 0, 200, " pt", 1, 1)
        self.line = QComboBox()
        self.line.addItems(self.LINE_KINDS)
        self.at = _dspin(1.0, 0.5, 10, "", 0.05, 2)
        lt, lh = bf.lineHeightType(), bf.lineHeight()
        if lt == LH.FixedHeight.value:
            self.line.setCurrentIndex(5)
            self.at.setSuffix(" pt")
            self.at.setRange(1, 300)
            self.at.setValue(lh / PX_PER_PT)
        elif lt == LH.MinimumHeight.value:
            self.line.setCurrentIndex(6)
            self.at.setSuffix(" pt")
            self.at.setRange(1, 300)
            self.at.setValue(lh / PX_PER_PT)
        else:
            mult = lh / 100 if lt == LH.ProportionalHeight.value and lh else 1.15
            idx = {1.0: 0, 1.15: 1, 1.5: 2, 2.0: 3}.get(round(mult, 2), 4)
            self.line.setCurrentIndex(idx)
            self.at.setValue(mult)
        f3.addWidget(QLabel("Before"), 0, 0)
        f3.addWidget(self.before, 0, 1)
        f3.addWidget(QLabel("Line spacing"), 0, 2)
        f3.addWidget(self.line, 0, 3)
        f3.addWidget(QLabel("After"), 1, 0)
        f3.addWidget(self.after, 1, 1)
        f3.addWidget(QLabel("At"), 1, 2)
        f3.addWidget(self.at, 1, 3)
        self.page_break = QCheckBox("Page break before")
        self.page_break.setChecked(bool(bf.pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore))
        f3.addWidget(self.page_break, 2, 0, 1, 4)
        lay.addWidget(g3)
        self.line.currentIndexChanged.connect(self._line_kind)
        self.special.currentIndexChanged.connect(lambda i: self.by.setEnabled(i > 0))
        self.by.setEnabled(self.special.currentIndex() > 0)
        self._line_kind(self.line.currentIndex(), init=True)
        lay.addWidget(_buttons(self))

    def _line_kind(self, i, init=False):
        if i >= 5:
            if self.at.suffix() != " pt":
                self.at.setSuffix(" pt")
                self.at.setRange(1, 300)
                self.at.setDecimals(1)
                self.at.setSingleStep(1)
                self.at.setValue(12)
        else:
            if self.at.suffix() == " pt":
                self.at.setSuffix("")
                self.at.setRange(0.5, 10)
                self.at.setDecimals(2)
                self.at.setSingleStep(0.05)
            if not init:
                self.at.setValue({0: 1.0, 1: 1.15, 2: 1.5, 3: 2.0}.get(i, self.at.value()))
        self.at.setEnabled(i >= 4)

    def block_format(self) -> QTextBlockFormat:
        bf = QTextBlockFormat()
        bf.setAlignment([Qt.AlignLeft, Qt.AlignHCenter, Qt.AlignRight, Qt.AlignJustify][self.align.currentIndex()])
        bf.setLeftMargin(self.left.value() * PX_PER_IN)
        bf.setRightMargin(self.right.value() * PX_PER_IN)
        sp = self.special.currentIndex()
        bf.setTextIndent(0 if sp == 0 else self.by.value() * PX_PER_IN * (1 if sp == 1 else -1))
        bf.setTopMargin(self.before.value() * PX_PER_PT)
        bf.setBottomMargin(self.after.value() * PX_PER_PT)
        i = self.line.currentIndex()
        if i == 5:
            bf.setLineHeight(self.at.value() * PX_PER_PT, LH.FixedHeight.value)
        elif i == 6:
            bf.setLineHeight(self.at.value() * PX_PER_PT, LH.MinimumHeight.value)
        else:
            mult = {0: 1.0, 1: 1.15, 2: 1.5, 3: 2.0}.get(i, self.at.value())
            bf.setLineHeight(mult * 100, LH.ProportionalHeight.value)
        bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore if self.page_break.isChecked()
                              else QTextFormat.PageBreak_Auto)
        return bf


# ------------------------------------------------------------------ symbols
SYMBOLS = [
    ("Punctuation", "— – … “ ” ‘ ’ « » • · § ¶ † ‡ ¿ ¡"),
    ("Legal & marks", "© ® ™ ° ′ ″ № ✓ ✗ ★"),
    ("Maths", "± × ÷ ≤ ≥ ≠ ≈ ∞ √ ∑ ∏ ∫ ∂ ∆ ∈ ∉ ∩ ∪ ⊂ ¬ ½ ¼ ¾ ‰ ²  ³"),
    ("Currency", "€ £ ¥ ¢ ₱ ₹ ₩ ₽ ₿"),
    ("Arrows", "← → ↑ ↓ ↔ ↕ ⇐ ⇒ ⇔ ↵"),
    ("Greek", "α β γ δ ε ζ η θ ι κ λ μ ν ξ π ρ σ τ υ φ χ ψ ω Γ Δ Θ Λ Ξ Π Σ Φ Ψ Ω"),
]


class SymbolPicker(QWidget):
    """A grid of common special characters (Insert ▸ Symbol)."""
    chosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(4)
        for title, chars in SYMBOLS:
            lab = QLabel(title, objectName="section")
            lay.addWidget(lab)
            grid = QGridLayout()
            grid.setSpacing(2)
            for i, ch in enumerate(c for c in chars.split(" ") if c):
                b = QToolButton(text=ch, objectName="symbol")
                b.setFixedSize(30, 28)
                b.setAutoRaise(True)
                try:
                    name = unicodedata.name(ch).title()
                except ValueError:
                    name = ch
                b.setToolTip(f"{name}  (U+{ord(ch):04X})")
                b.clicked.connect(lambda _=False, c=ch: self.chosen.emit(c))
                grid.addWidget(b, i // 12, i % 12)
            lay.addLayout(grid)


# ------------------------------------------------------------------ date & time
def date_formats(now: dt.datetime | None = None) -> list[str]:
    n = now or dt.datetime.now()
    h12 = n.strftime("%I:%M %p").lstrip("0")
    return [f"{n:%B} {n.day}, {n.year}", f"{n.day} {n:%B} {n.year}", f"{n:%Y-%m-%d}", f"{n.month}/{n.day}/{n.year}",
            f"{n.day}/{n.month}/{n.year}", f"{n:%A}, {n:%B} {n.day}, {n.year}", f"{n:%B} {n.year}",
            f"{n:%B} {n.day}, {n.year} {h12}", h12, f"{n:%H:%M}"]


class DateTimeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = _frame(self, "Date and time")
        lay.addWidget(QLabel("Available formats"))
        self.list = QListWidget()
        self.list.addItems(date_formats())
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        lay.addWidget(self.list)
        lay.addWidget(_buttons(self, "Insert"))
        self.resize(340, 360)

    def text(self) -> str:
        it = self.list.currentItem()
        return it.text() if it else ""


# ------------------------------------------------------------------ word count
class WordCountDialog(QDialog):
    def __init__(self, stats: dict, selection: bool, parent=None):
        super().__init__(parent)
        lay = _frame(self, "Word count")
        head = QLabel("Selection" if selection else "Document", objectName="section")
        lay.addWidget(head)
        form = QFormLayout()
        form.setHorizontalSpacing(28)
        form.setVerticalSpacing(6)
        for key, label in (("pages", "Pages"), ("words", "Words"), ("chars", "Characters (no spaces)"),
                           ("chars_spaces", "Characters (with spaces)"), ("paragraphs", "Paragraphs"),
                           ("lines", "Lines")):
            v = QLabel(f"{stats.get(key, 0):,}")
            v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            v.setObjectName("count")
            form.addRow(label, v)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.resize(300, 0)


# ------------------------------------------------------------------ properties
class PropertiesDialog(QDialog):
    FIELDS = (("title", "Title"), ("subject", "Subject"), ("author", "Author"), ("keywords", "Keywords"))

    def __init__(self, props: dict, info: str = "", parent=None):
        super().__init__(parent)
        lay = _frame(self, "Document properties")
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        self.edits = {}
        for key, label in self.FIELDS:
            e = QLineEdit(props.get(key, ""))
            self.edits[key] = e
            form.addRow(label, e)
        lay.addLayout(form)
        if info:
            note = QLabel(info, objectName="muted")
            note.setWordWrap(True)
            lay.addWidget(note)
        lay.addWidget(_buttons(self))
        self.resize(440, 0)

    def props(self) -> dict:
        return {k: e.text().strip() for k, e in self.edits.items()}


# ------------------------------------------------------------------ hyperlink
class HyperlinkDialog(QDialog):
    def __init__(self, text: str, url: str, editing: bool, parent=None):
        super().__init__(parent)
        lay = _frame(self, "Edit hyperlink" if editing else "Insert hyperlink")
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        self.text = QLineEdit(text)
        self.url = QLineEdit(url, placeholderText="https://… or name@example.com")
        form.addRow("Text to display", self.text)
        form.addRow("Address", self.url)
        lay.addLayout(form)
        bb = _buttons(self, "OK")
        self.removed = False
        if editing:
            rm = QPushButton("Remove link")
            bb.addButton(rm, QDialogButtonBox.DestructiveRole)
            rm.clicked.connect(self._remove)
        lay.addWidget(bb)
        self.url.setFocus()
        self.resize(460, 0)

    def _remove(self):
        self.removed = True
        self.accept()

    def address(self) -> str:
        u = self.url.text().strip()
        if u and "@" in u and "://" not in u and not u.startswith(("mailto:", "#")):
            return "mailto:" + u
        if u and "://" not in u and not u.startswith(("mailto:", "#", "file:")) and "." in u:
            return "https://" + u
        return u


# ------------------------------------------------------------------ picture size
class PictureSizeDialog(QDialog):
    def __init__(self, w_px: float, h_px: float, natural: tuple[int, int], max_w_px: float, parent=None):
        super().__init__(parent)
        lay = _frame(self, "Picture size")
        self.ratio = (h_px / w_px) if w_px else 1.0
        self.natural = natural
        self.max_w = max_w_px
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        self.w = _dspin(w_px / PX_PER_IN, 0.1, 40, " in", 0.1, 2)
        self.h = _dspin(h_px / PX_PER_IN, 0.1, 40, " in", 0.1, 2)
        self.lock = QCheckBox("Lock aspect ratio")
        self.lock.setChecked(True)
        form.addRow("Width", self.w)
        form.addRow("Height", self.h)
        form.addRow(self.lock)
        lay.addLayout(form)
        row = QHBoxLayout()
        for text, fn in (("Original size", self._orig), ("Fit page width", self._fit)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(_buttons(self))
        self._busy = False
        self.w.valueChanged.connect(lambda v: self._sync(self.w, self.h, self.ratio))
        self.h.valueChanged.connect(lambda v: self._sync(self.h, self.w, 1 / self.ratio if self.ratio else 1))

    def _sync(self, src, dst, k):
        if self._busy or not self.lock.isChecked():
            return
        self._busy = True
        dst.setValue(src.value() * k)
        self._busy = False

    def _orig(self):
        self._busy = True
        self.w.setValue(self.natural[0] / PX_PER_IN)
        self.h.setValue(self.natural[1] / PX_PER_IN)
        self._busy = False

    def _fit(self):
        self._busy = True
        self.w.setValue(self.max_w / PX_PER_IN)
        self.h.setValue(self.max_w * self.ratio / PX_PER_IN)
        self._busy = False

    def size_px(self) -> tuple[float, float]:
        return self.w.value() * PX_PER_IN, self.h.value() * PX_PER_IN
