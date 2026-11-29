"""Page setup (size, orientation, margins, header/footer, page numbers) and paginated print/PDF output.

The setup lives on the QTextDocument as a JSON property, so it travels with the document through load/save without
a parallel model. Lengths are inches; on screen one inch is 96 px (the layout's logical resolution).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QAbstractTextDocumentLayout, QColor, QFont, QPageLayout, QPageSize, QPainter, QPalette,
                           QTextDocument, QTextOption)
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QRadioButton, QVBoxLayout)

PPI = 96  # layout px per inch

SIZES = {"Letter": (8.5, 11.0), "A4": (8.27, 11.69), "Legal": (8.5, 14.0), "A5": (5.83, 8.27)}
QT_SIZES = {"Letter": QPageSize.Letter, "A4": QPageSize.A4, "Legal": QPageSize.Legal, "A5": QPageSize.A5}
SIZE_LABELS = {"Letter": "Letter  8.5 × 11 in", "A4": "A4  21 × 29.7 cm", "Legal": "Legal  8.5 × 14 in",
               "A5": "A5  14.8 × 21 cm"}
# (top, bottom, left, right) in inches, as Word names them
MARGINS = {"Normal": (1.0, 1.0, 1.0, 1.0), "Narrow": (0.5, 0.5, 0.5, 0.5), "Moderate": (1.0, 1.0, 0.75, 0.75),
           "Wide": (1.0, 1.0, 2.0, 2.0)}
NUMBER_POSITIONS = {"none": "None", "header-left": "Top left", "header-center": "Top centre",
                    "header-right": "Top right", "footer-left": "Bottom left", "footer-center": "Bottom centre",
                    "footer-right": "Bottom right"}
NUMBER_FORMATS = {"n": "1", "page": "Page 1", "page_of": "Page 1 of 3"}
ALIGNS = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}


@dataclass
class PageSetup:
    size: str = "Letter"          # a SIZES key or "Custom"
    width: float = 8.5            # portrait inches
    height: float = 11.0
    landscape: bool = False
    top: float = 1.0
    bottom: float = 1.0
    left: float = 1.0
    right: float = 1.0
    header: str = ""
    header_align: str = "center"
    footer: str = ""
    footer_align: str = "center"
    numbers: str = "none"         # NUMBER_POSITIONS key
    number_format: str = "n"      # NUMBER_FORMATS key

    @classmethod
    def from_dict(cls, d: dict) -> "PageSetup":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})

    def page_inches(self) -> tuple[float, float]:
        w, h = self.width, self.height
        return (h, w) if self.landscape else (w, h)

    def page_px(self, ppi: float = PPI) -> tuple[float, float]:
        w, h = self.page_inches()
        return w * ppi, h * ppi

    def margin_preset(self) -> str | None:
        for name, m in MARGINS.items():
            if all(abs(a - b) < 0.01 for a, b in zip(m, (self.top, self.bottom, self.left, self.right))):
                return name
        return None

    def set_size(self, name: str):
        self.size = name
        self.width, self.height = SIZES[name]

    def number_text(self, page: int, pages: int) -> str:
        return {"page": f"Page {page}", "page_of": f"Page {page} of {pages}"}.get(self.number_format, str(page))

    def has_decor(self) -> bool:
        return bool(self.header.strip() or self.footer.strip() or self.numbers != "none")

    def qpage_layout(self) -> QPageLayout:
        if self.size in QT_SIZES:
            ps = QPageSize(QT_SIZES[self.size])
        else:
            ps = QPageSize(QSizeF(self.width, self.height), QPageSize.Inch, "Custom", QPageSize.ExactMatch)
        return QPageLayout(ps, QPageLayout.Landscape if self.landscape else QPageLayout.Portrait,
                           QMarginsF(0, 0, 0, 0))


def match_size(w_in: float, h_in: float) -> str:
    """Name of the standard size closest to a portrait w × h, or "Custom"."""
    for name, (w, h) in SIZES.items():
        if abs(w - w_in) < 0.06 and abs(h - h_in) < 0.06:
            return name
    return "Custom"


# ------------------------------------------------------------------ metadata stored on the document
def get_meta(doc: QTextDocument, key: str, default=None):
    raw = doc.property(f"sulat_{key}")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def set_meta(doc: QTextDocument, key: str, value):
    doc.setProperty(f"sulat_{key}", json.dumps(value) if value is not None else "")


def get_setup(doc: QTextDocument) -> PageSetup:
    return PageSetup.from_dict(get_meta(doc, "page", {}))


def set_setup(doc: QTextDocument, s: PageSetup):
    set_meta(doc, "page", asdict(s))
    apply_margins(doc, s)


def apply_margins(doc: QTextDocument, s: PageSetup):
    ff = doc.rootFrame().frameFormat()
    vals = (s.top * PPI, s.bottom * PPI, s.left * PPI, s.right * PPI)
    if (ff.topMargin(), ff.bottomMargin(), ff.leftMargin(), ff.rightMargin()) != vals:
        ff.setTopMargin(vals[0])
        ff.setBottomMargin(vals[1])
        ff.setLeftMargin(vals[2])
        ff.setRightMargin(vals[3])
        doc.rootFrame().setFrameFormat(ff)


def copy_meta(src: QTextDocument, dst: QTextDocument):
    for name in src.dynamicPropertyNames():
        n = bytes(name).decode()
        if n.startswith("sulat_"):
            dst.setProperty(n, src.property(n))
    apply_margins(dst, get_setup(src))


# ------------------------------------------------------------------ header / footer painting
def paint_decor(p: QPainter, s: PageSetup, page: QRectF, ppi: float, n: int, total: int, color: QColor):
    """Header, footer and page number for page `n` inside `page` (device rect, `ppi` device px per inch)."""
    if not s.has_decor():
        return
    f = QFont("Calibri")
    f.setPixelSize(max(1, round(9.5 * ppi / 72)))
    p.save()
    p.setFont(f)
    p.setPen(color)
    left, right = page.left() + s.left * ppi, page.right() - s.right * ppi
    gap = ppi * 0.5
    head = QRectF(left, page.top() + min(gap, s.top * ppi / 2), right - left, s.top * ppi)
    foot_h = p.fontMetrics().height() * 2
    foot = QRectF(left, page.bottom() - min(gap, s.bottom * ppi / 2) - foot_h, right - left, foot_h)
    num = s.number_text(n, total) if s.numbers != "none" else ""
    where, _, side = s.numbers.partition("-")
    for rect, text, align, mine, vflag in ((head, s.header, s.header_align, "header", Qt.AlignTop),
                                          (foot, s.footer, s.footer_align, "footer", Qt.AlignBottom)):
        lines = [x for x in text.splitlines() if x.strip()]
        if num and where == mine:
            if lines and side == align:
                lines.append(num)       # same corner as the text: its own line rather than overprinting
            else:
                p.drawText(rect, ALIGNS[side] | vflag, num)
        if lines:
            p.drawText(rect, ALIGNS.get(align, Qt.AlignHCenter) | vflag | Qt.TextWordWrap, "\n".join(lines))
    p.restore()


# ------------------------------------------------------------------ print / PDF
def render(doc: QTextDocument, printer) -> int:
    """Lay `doc` out on `printer`'s pages (its page setup, header/footer); returns the page count."""
    s = get_setup(doc)
    printer.setFullPage(True)
    printer.setPageLayout(s.qpage_layout())
    if not doc.metaInformation(QTextDocument.DocumentTitle):
        title = (get_meta(doc, "props", {}) or {}).get("title", "")
        if title:
            printer.setDocName(title)
    clone = doc.clone()
    copy_meta(doc, clone)
    opt = clone.defaultTextOption()
    opt.setFlags(opt.flags() & ~(QTextOption.ShowTabsAndSpaces | QTextOption.ShowLineAndParagraphSeparators))
    clone.setDefaultTextOption(opt)
    lay = clone.documentLayout()
    lay.setPaintDevice(printer)
    res = printer.resolution()
    pw, ph = s.page_px(res)
    apply_margins(clone, s)
    clone.setPageSize(QSizeF(pw, ph))
    total = max(1, clone.pageCount())
    p = QPainter(printer)
    pal = QPalette()
    pal.setColor(QPalette.Text, QColor("black"))
    for i in range(total):
        if i:
            printer.newPage()
        p.save()
        p.translate(0, -i * ph)
        clip = QRectF(0, i * ph, pw, ph)
        p.setClipRect(clip)
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ctx.clip = clip
        ctx.palette = pal
        lay.draw(p, ctx)
        p.restore()
        paint_decor(p, s, QRectF(0, 0, pw, ph), res, i + 1, total, QColor("#333333"))
    p.end()
    return total


def export_pdf(path: str, doc: QTextDocument) -> int:
    from PySide6.QtPrintSupport import QPrinter
    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(path)
    return render(doc, printer)


def page_count(doc: QTextDocument) -> int:
    """Pages the document fills when printed (laid out at screen resolution like the print layout view)."""
    from PySide6.QtGui import QImage
    s = get_setup(doc)
    clone = doc.clone()
    img = QImage(4, 4, QImage.Format_RGB32)
    img.setDotsPerMeterX(round(PPI / 0.0254))
    img.setDotsPerMeterY(round(PPI / 0.0254))
    clone.documentLayout().setPaintDevice(img)
    apply_margins(clone, s)
    clone.setPageSize(QSizeF(*s.page_px()))
    return max(1, clone.pageCount())


# ------------------------------------------------------------------ dialogs
def _spin(v: float, lo=0.0, hi=5.0) -> QDoubleSpinBox:
    sb = QDoubleSpinBox()
    sb.setRange(lo, hi)
    sb.setDecimals(2)
    sb.setSingleStep(0.1)
    sb.setSuffix(" in")
    sb.setValue(v)
    sb.setMinimumWidth(90)
    return sb


class PageSetupDialog(QDialog):
    """Margins, paper size and orientation (Word's Page Setup)."""

    def __init__(self, s: PageSetup, parent=None, tab="margins"):
        super().__init__(parent)
        self.setWindowTitle("Page setup")
        self.s = PageSetup(**asdict(s))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(12)
        mg = QGroupBox("Margins")
        grid = QGridLayout(mg)
        grid.setContentsMargins(12, 10, 12, 10)
        grid.setHorizontalSpacing(10)
        self.top, self.bottom = _spin(s.top), _spin(s.bottom)
        self.left, self.right = _spin(s.left), _spin(s.right)
        for i, (lab, w) in enumerate((("Top", self.top), ("Bottom", self.bottom), ("Left", self.left),
                                       ("Right", self.right))):
            grid.addWidget(QLabel(lab), i // 2, (i % 2) * 2)
            grid.addWidget(w, i // 2, (i % 2) * 2 + 1)
        lay.addWidget(mg)
        og = QGroupBox("Orientation")
        ol = QHBoxLayout(og)
        ol.setContentsMargins(12, 8, 12, 8)
        self.portrait = QRadioButton("Portrait")
        self.landscape = QRadioButton("Landscape")
        (self.landscape if s.landscape else self.portrait).setChecked(True)
        ol.addWidget(self.portrait)
        ol.addWidget(self.landscape)
        ol.addStretch(1)
        lay.addWidget(og)
        pg = QGroupBox("Paper")
        pf = QFormLayout(pg)
        pf.setContentsMargins(12, 10, 12, 10)
        self.size = QComboBox()
        for k, v in SIZE_LABELS.items():
            self.size.addItem(v, k)
        self.size.addItem("Custom", "Custom")
        self.size.setCurrentIndex(max(0, self.size.findData(s.size)))
        self.pw, self.ph = _spin(s.width, 2, 30), _spin(s.height, 2, 30)
        row = QHBoxLayout()
        row.addWidget(self.pw)
        row.addWidget(QLabel("×"))
        row.addWidget(self.ph)
        row.addStretch(1)
        pf.addRow("Size", self.size)
        pf.addRow("Width × height", row)
        lay.addWidget(pg)
        self.size.currentIndexChanged.connect(self._size_changed)
        self._size_changed()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        (self.size if tab == "size" else self.top).setFocus()

    def _size_changed(self):
        k = self.size.currentData()
        custom = k == "Custom"
        self.pw.setEnabled(custom)
        self.ph.setEnabled(custom)
        if not custom:
            self.pw.setValue(SIZES[k][0])
            self.ph.setValue(SIZES[k][1])

    def result_setup(self) -> PageSetup:
        s = self.s
        s.top, s.bottom, s.left, s.right = (self.top.value(), self.bottom.value(), self.left.value(),
                                            self.right.value())
        s.landscape = self.landscape.isChecked()
        s.size = self.size.currentData()
        s.width, s.height = self.pw.value(), self.ph.value()
        # keep at least 1 in of text width/height
        w, h = s.page_inches()
        if w - s.left - s.right < 1:
            s.left = s.right = max(0.0, (w - 1) / 2)
        if h - s.top - s.bottom < 1:
            s.top = s.bottom = max(0.0, (h - 1) / 2)
        return s


class HeaderFooterDialog(QDialog):
    def __init__(self, s: PageSetup, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Header, footer and page numbers")
        self.s = PageSetup(**asdict(s))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(12)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)

        def align_box(v):
            b = QComboBox()
            for k, lab in (("left", "Left"), ("center", "Centre"), ("right", "Right")):
                b.addItem(lab, k)
            b.setCurrentIndex(max(0, b.findData(v)))
            return b
        self.header = QLineEdit(s.header, placeholderText="e.g. Running head or document title")
        self.h_align = align_box(s.header_align)
        self.footer = QLineEdit(s.footer, placeholderText="e.g. Draft — do not cite")
        self.f_align = align_box(s.footer_align)
        for lab, edit, al in (("Header", self.header, self.h_align), ("Footer", self.footer, self.f_align)):
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(al)
            form.addRow(lab, row)
        self.pos = QComboBox()
        for k, v in NUMBER_POSITIONS.items():
            self.pos.addItem(v, k)
        self.pos.setCurrentIndex(max(0, self.pos.findData(s.numbers)))
        self.fmt = QComboBox()
        for k, v in NUMBER_FORMATS.items():
            self.fmt.addItem(v, k)
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(s.number_format)))
        form.addRow("Page numbers", self.pos)
        form.addRow("Format", self.fmt)
        self.pos.currentIndexChanged.connect(lambda: self.fmt.setEnabled(self.pos.currentData() != "none"))
        self.fmt.setEnabled(s.numbers != "none")
        lay.addLayout(form)
        note = QLabel("Shown on every page in Print Layout, printed and saved to Word as a real header and footer "
                      "with a page-number field.", objectName="muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(520, 0)

    def result_setup(self) -> PageSetup:
        s = self.s
        s.header, s.header_align = self.header.text(), self.h_align.currentData()
        s.footer, s.footer_align = self.footer.text(), self.f_align.currentData()
        s.numbers, s.number_format = self.pos.currentData(), self.fmt.currentData()
        return s
