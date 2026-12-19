"""Page setup (size, orientation, margins, header/footer, page numbers), footnotes at the foot of their page, and
paginated print/PDF output.

The setup lives on the QTextDocument as a JSON property, so it travels with the document through load/save without
a parallel model. Lengths are inches; on screen one inch is 96 px (the layout's logical resolution).

Footnotes: Qt's text layout has one page body height for every page, so it can't shorten a page to make room for that
page's notes. Print/PDF output works on a throw-away clone and does it properly: the footnote frame is taken out,
each page's notes are measured and, where they don't fit under the text, either the text is broken onto the next page
before the line that would overlap them, or — as Word does when the line with the reference can keep at least the
first line of its note — the note is split at a line and continues at the foot of the next page, under a full-width
continuation rule (NoteSlice). The editor's Print layout can't move the text without editing the document, so it
paints each page's footnotes in that page's bottom margin (page_footnotes / paint_footnotes).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QAbstractTextDocumentLayout, QColor, QFont, QPageLayout, QPageSize, QPainter, QPalette,
                           QPen, QTextCursor, QTextDocument, QTextDocumentFragment, QTextFormat, QTextOption)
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
    raw = doc.property(f"hain_{key}")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def set_meta(doc: QTextDocument, key: str, value):
    doc.setProperty(f"hain_{key}", json.dumps(value) if value is not None else "")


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
        if n.startswith("hain_"):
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


# ------------------------------------------------------------------ footnotes at the foot of the page
NOTE_GAP = 0.08         # in: space between the text and the separator rule, and between the rule and the notes
RULE_IN = 2.0           # in: Word's footnote separator is a 2 in rule


def _note_doc(doc: QTextDocument, block, device, width: float) -> QTextDocument:
    """One note paragraph laid out on its own at `width` (device px), for painting under a page's text."""
    c = QTextCursor(block)
    c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
    nd = QTextDocument()
    nd.documentLayout().setPaintDevice(device)
    nd.setDefaultFont(doc.defaultFont())
    nd.setDocumentMargin(0)
    QTextCursor(nd).insertFragment(QTextDocumentFragment(c))
    nd.setTextWidth(width)
    return nd


def _line_refs(doc: QTextDocument, ph: float):
    """(page index, line top, line bottom, block, line number, [note ids]) of each line holding footnote marks."""
    from . import notes
    lay = doc.documentLayout()
    by_line: dict = {}
    for nid, s, _e in notes.refs(doc, "foot"):
        b = doc.findBlock(s)
        bl = b.layout()
        if bl is None or bl.lineCount() == 0:
            continue
        ln = bl.lineForTextPosition(s - b.position())
        if not ln.isValid():
            continue
        top = lay.blockBoundingRect(b).top() + ln.y()
        key = (b.position(), ln.lineNumber())
        if key not in by_line:
            by_line[key] = [int((top + ln.height() / 2) // ph) if ph > 0 else 0, top, top + ln.height(), b,
                            ln.lineNumber(), []]
        by_line[key][5].append(nid)
    return sorted(by_line.values(), key=lambda x: x[1])


def page_footnotes(doc: QTextDocument, ph: float, device, width: float) -> dict[int, list[QTextDocument]]:
    """{page index: [laid-out note]} for the current layout of `doc` (pages `ph` device px tall)."""
    from . import notes
    blocks = notes.note_blocks(doc, "foot")
    out: dict[int, list] = {}
    for page, _t, _b, _blk, _ln, ids in _line_refs(doc, ph):
        for nid in ids:
            if nid in blocks:
                out.setdefault(page, []).append(_note_doc(doc, blocks[nid], device, width))
    return out


class NoteSlice:
    """The lines y0…y1 (device px) of a laid-out note: all of it, or the part on one page of a note that runs on.
    `cont`: this part continues a note begun on an earlier page."""

    def __init__(self, doc: QTextDocument, y0: float = 0.0, y1: float | None = None, cont: bool = False):
        self.doc = doc
        self.y0 = y0
        self.y1 = doc.size().height() if y1 is None else y1
        self.cont = cont

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def toPlainText(self) -> str:
        return self.doc.toPlainText()

    def breaks(self) -> list[float]:
        """Where the slice can be cut: the bottoms of its lines (the last one being its end)."""
        lay = self.doc.documentLayout()
        ys = []
        b = self.doc.begin()
        while b.isValid():
            r = lay.blockBoundingRect(b)
            bl = b.layout()
            for i in range(bl.lineCount() if bl is not None else 0):
                ln = bl.lineAt(i)
                ys.append(r.top() + ln.y() + ln.height())
            b = b.next()
        ys = sorted(ys)[:-1]            # the last line ends the note (its bottom margin goes with it)
        return [y for y in ys if self.y0 + 0.5 < y < self.y1 - 0.5] + [self.y1]

    def text_between(self) -> str:
        """The text of the slice's lines (for tests and debugging)."""
        out = []
        lay = self.doc.documentLayout()
        b = self.doc.begin()
        while b.isValid():
            r = lay.blockBoundingRect(b)
            bl = b.layout()
            for i in range(bl.lineCount() if bl is not None else 0):
                ln = bl.lineAt(i)
                mid = r.top() + ln.y() + ln.height() / 2
                if self.y0 <= mid < self.y1:
                    out.append(b.text()[ln.textStart():ln.textStart() + ln.textLength()])
            b = b.next()
        return "".join(out)


def _slice(x) -> NoteSlice:
    return x if isinstance(x, NoteSlice) else NoteSlice(x)


def _notes_height(nds: list, ppi: float) -> float:
    return (sum(_slice(nd).height for nd in nds) + 2 * NOTE_GAP * ppi) if nds else 0.0


def _split_notes(items: list[NoteSlice], space: float) -> tuple[list[NoteSlice], list[NoteSlice]]:
    """Notes in order, cut at a line so that the first part fits in `space` (device px): (on this page, next)."""
    fit: list[NoteSlice] = []
    rest: list[NoteSlice] = []
    used = 0.0
    for it in items:
        if rest:
            rest.append(it)
            continue
        if used + it.height <= space + 0.01:
            fit.append(it)
            used += it.height
            continue
        cuts = [y for y in it.breaks() if used + y - it.y0 <= space + 0.01]
        if cuts:
            fit.append(NoteSlice(it.doc, it.y0, cuts[-1], it.cont))
            rest.append(NoteSlice(it.doc, cuts[-1], it.y1, True))
        else:
            rest.append(it)
    return fit, rest


def paint_footnotes(p: QPainter, nds: list, x: float, bottom: float, width: float, ppi: float,
                    top_limit: float | None = None, fill: QColor | None = None):
    """Paint a page's notes so that they end at `bottom` (device px), under a short separator rule — a full-width
    one when the page starts with the rest of a note from the page before. With `top_limit` they hang from there
    instead when they fit above `bottom`."""
    if not nds:
        return
    items = [_slice(nd) for nd in nds]
    h = _notes_height(items, ppi)
    top = bottom - h
    if top_limit is not None and top_limit + h <= bottom:
        top = top_limit
    p.save()
    if fill is not None:
        p.fillRect(QRectF(x, top, width, h), fill)
    y = top + NOTE_GAP * ppi
    pen = QPen(QColor("#555555"))
    pen.setWidthF(max(1.0, ppi / 120))
    p.setPen(pen)
    p.drawLine(QPointF(x, y), QPointF(x + (width if items[0].cont else min(width / 3, RULE_IN * ppi)), y))
    y += NOTE_GAP * ppi
    pal = QPalette()
    pal.setColor(QPalette.Text, QColor("black"))
    for it in items:
        p.save()
        p.translate(x, y - it.y0)
        if it.y0 <= 0.5 and it.y1 >= it.doc.size().height() - 0.5:
            ctx = QAbstractTextDocumentLayout.PaintContext()
            ctx.palette = pal
            it.doc.documentLayout().draw(p, ctx)
        else:
            # part of a note: only its own lines (Qt's clip culling would also draw the lines touching the cut)
            p.setPen(QColor("black"))
            lay = it.doc.documentLayout()
            b = it.doc.begin()
            while b.isValid():
                bl = b.layout()
                top = lay.blockBoundingRect(b).top()
                for i in range(bl.lineCount() if bl is not None else 0):
                    ln = bl.lineAt(i)
                    lt = top + ln.y()
                    if lt >= it.y0 - 0.5 and lt + ln.height() <= it.y1 + 0.5:
                        ln.draw(p, QPointF(bl.position().x(), top))
                b = b.next()
        p.restore()
        y += it.height
    p.restore()


def paint_note_rules(p: QPainter, doc: QTextDocument, ppi: float, dx: float = 0.0, dy: float = 0.0,
                     clip: QRectF | None = None):
    """The separator rule above each notes frame shown in the text (endnotes; footnotes in Continuous view): a
    short rule at the left margin, as Word draws it. `dx`, `dy`: where document coordinates are on the painter."""
    from . import notes
    from .docstyle import NOTE_RULE_PROP
    pen = QPen(QColor("#555555"))
    pen.setWidthF(max(1.0, ppi / 120))
    for kind in notes.KINDS:
        f = notes.notes_frame(doc, kind)
        if f is None:
            continue
        b = f.firstCursorPosition().block()
        bl = b.layout()
        if not b.isVisible() or not b.blockFormat().hasProperty(NOTE_RULE_PROP) or bl is None or \
                bl.lineCount() == 0:
            continue
        r = doc.documentLayout().blockBoundingRect(b)     # lines only, in document coordinates
        if clip is not None and not r.intersects(clip):
            continue
        y = r.top() + r.height() / 2 + dy
        x = r.left() + dx
        p.save()
        p.setPen(pen)
        p.drawLine(QPointF(x, y), QPointF(x + min(r.width() / 3, RULE_IN * ppi), y))
        p.restore()


_EDITOR_CACHE: dict = {}


def editor_footnotes(doc: QTextDocument, ph: float, ppi: float, device) -> dict[int, list]:
    """page_footnotes for the editor's Print layout (cached per document revision and zoom). Empty while the
    footnote frame is shown in the text (Continuous view), so notes never appear twice."""
    from . import notes
    f = notes.notes_frame(doc, "foot")
    if f is None or f.firstCursorPosition().block().isVisible():
        return {}
    s = get_setup(doc)
    key = (doc.revision(), round(ph, 2), round(ppi, 2), s.left, s.right)
    hit = _EDITOR_CACHE.get(id(doc))
    if hit is not None and hit[0] == key:
        return hit[1]
    width = s.page_px(ppi)[0] - (s.left + s.right) * ppi
    out = page_footnotes(doc, ph, device, width)
    _EDITOR_CACHE[id(doc)] = (key, out)
    return out


def paint_page_footnotes(p: QPainter, s: "PageSetup", nds: list, page: QRectF, ppi: float):
    """Editor Print layout: a page's footnotes hang from the bottom of its text area into the bottom margin (kept
    clear of the footer); when they don't fit there they rise over the last lines, on white."""
    if not nds:
        return
    bottom = page.bottom() - 0.3 * ppi
    if s.footer.strip() or s.numbers.startswith("footer"):
        bottom = page.bottom() - min(0.5 * ppi, s.bottom * ppi / 2) - 2 * 9.5 * ppi / 72 * 1.3
    paint_footnotes(p, nds, page.left() + s.left * ppi, bottom, page.width() - (s.left + s.right) * ppi, ppi,
                    top_limit=page.bottom() - s.bottom * ppi, fill=QColor("white"))


def _place_footnotes(clone: QTextDocument, s: "PageSetup", ph: float, res: float, device) -> dict[int, list]:
    """Take the footnote frame out of `clone` and break its text so every page's footnotes fit under that page's
    text; a note that can't fit whole continues at the foot of the next page. Returns {page index: [NoteSlice]}."""
    from . import notes
    f = notes.notes_frame(clone, "foot")
    if f is None:
        return {}
    pw = s.page_px(res)[0]
    width = pw - (s.left + s.right) * res
    blocks = notes.note_blocks(clone, "foot")
    nds = {nid: _note_doc(clone, b, device, width) for nid, b in blocks.items()}
    c = QTextCursor(clone)
    c.setPosition(f.firstPosition() - 1)
    c.setPosition(f.lastPosition() + 1, QTextCursor.KeepAnchor)
    c.removeSelectedText()
    lay = clone.documentLayout()
    body_top, body_bottom = s.top * res, ph - s.bottom * res
    gaps = 2 * NOTE_GAP * res
    out: dict[int, list] = {}
    carry: list[NoteSlice] = []        # the rest of notes begun on an earlier page
    page, guard = 0, 0
    while guard < 2000:
        guard += 1
        if page >= clone.pageCount():
            if not carry:
                break
            _add_page(clone)            # notes run on past the last page of text
            if page >= clone.pageCount():
                break
        limit = page * ph + body_bottom
        refs = {(e[3].position(), e[4]): e for e in _line_refs(clone, ph) if e[0] == page}
        lines = [(top, bottom, b, ln, True) for top, bottom, b, ln in _page_lines(clone, lay, page, ph)]
        seen = {(b.position(), ln) for _t, _b, b, ln, _c in lines}
        # marks in table cells count for the page, but the text is never broken inside a table
        lines += [(e[1], e[2], e[3], e[4], False) for k, e in refs.items() if k not in seen]
        lines.sort(key=lambda x: x[0])
        have, carry = carry, []
        cut = None
        text_bottom = page * ph + body_top
        for i, (top, bottom, b, ln, cuttable) in enumerate(lines):
            e = refs.get((b.position(), ln))
            mine = [NoteSlice(nds[n]) for n in (e[5] if e else []) if n in nds]
            every = have + mine
            if not every or bottom <= limit - _notes_height(every, res):
                have = every
                text_bottom = bottom
                continue
            # the notes don't fit under this line: split them, keeping the line's own note's first line here
            fit, rest = _split_notes(every, limit - bottom - gaps)
            last_new = next((x for x in reversed(every) if not x.cont), None)
            ok = bool(fit) and (last_new is None or any(x.doc is last_new.doc for x in fit))
            if not ok and i > 0 and cuttable:
                cut = (b, ln)           # the line moves to the next page with its notes
                break
            if not ok:                  # nothing to move: put what fits (at least a line) and run the rest on
                fit, rest = _split_notes(every, max(limit - bottom - gaps, _first_line(every)))
            have, carry = fit, rest
            text_bottom = bottom
            nxt = next((x for x in lines[i + 1:] if x[4]), None)
            if nxt is not None:
                cut = (nxt[2], nxt[3])  # the notes fill the page under this line: the text goes on overleaf
            break
        else:
            # no line overflowed, but notes carried over may still be taller than the room left
            if have and text_bottom > limit - _notes_height(have, res):
                have, carry = _split_notes(have, max(limit - text_bottom - gaps, _first_line(have)))
        if have:
            out[page] = have
        if cut is not None:
            _break_before(clone, *cut)
        page += 1
    return out


def _first_line(items: list[NoteSlice]) -> float:
    """The height of the first line of the first note: a page always takes at least that much."""
    if not items:
        return 0.0
    return items[0].breaks()[0] - items[0].y0


def _add_page(doc: QTextDocument):
    """An empty last page (for footnotes that run on past the text)."""
    from PySide6.QtGui import QTextBlockFormat
    c = QTextCursor(doc)
    c.movePosition(QTextCursor.End)
    bf = QTextBlockFormat()
    bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
    c.insertBlock(bf)


def _page_lines(doc: QTextDocument, lay, page: int, ph: float) -> list:
    """(top, bottom, block, line number) of the lines of top-level paragraphs on a page, top to bottom."""
    out = []
    root = doc.rootFrame()
    lo, hi = page * ph, (page + 1) * ph
    b = doc.begin()
    while b.isValid():
        r = lay.blockBoundingRect(b)
        if r.bottom() >= lo and r.top() < hi and b.isVisible():
            bl = b.layout()
            in_root = QTextCursor(b).currentFrame() == root
            for i in range(bl.lineCount() if bl is not None else 0):
                ln = bl.lineAt(i)
                top = r.top() + ln.y()
                if lo <= top < hi and in_root:
                    out.append((top, top + ln.height(), b, i))
        elif r.top() >= hi:
            break
        b = b.next()
    return out


def _break_before(doc: QTextDocument, block, line: int) -> bool:
    """Start a new page at `line` of `block` (splitting the paragraph if the line isn't its first). Only that line
    and those after it move: a list item split in two goes on without a second bullet."""
    c = QTextCursor(block)
    if line == 0:
        bf = block.blockFormat()
        if bf.pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore:
            return False
        bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
        c.setBlockFormat(bf)
        return True
    lst = block.textList()
    ln = block.layout().lineAt(line)
    c.setPosition(block.position() + ln.textStart())
    bf = block.blockFormat()
    bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
    bf.setTextIndent(0)
    bf.setTopMargin(0)
    c.insertBlock(bf)
    if lst is not None:
        # the rest of the item: out of the list, indented like the item's text
        dev = doc.documentLayout().paintDevice()
        scale = dev.logicalDpiY() / 96 if dev is not None else 1.0     # Qt scales list indents, not margins
        indent = lst.format().indent() * doc.indentWidth() * scale
        lst.remove(c.block())
        nf = c.block().blockFormat()
        nf.setIndent(0)
        nf.setLeftMargin(nf.leftMargin() + indent)
        c.setBlockFormat(nf)
    return True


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
    feet = _place_footnotes(clone, s, ph, res, printer)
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
        paint_note_rules(p, clone, res, clip=clip)
        p.restore()
        paint_decor(p, s, QRectF(0, 0, pw, ph), res, i + 1, total, QColor("#333333"))
        paint_footnotes(p, feet.get(i, []), s.left * res, ph - s.bottom * res, pw - (s.left + s.right) * res, res)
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
