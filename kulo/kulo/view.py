"""Continuous-scroll page view with Preview-style direct editing.

Everything you add (shapes, text, notes, images, signatures, drawings) stays a live object:
click to select, drag to move, pull the handles to resize, double-click to type, and restyle it
from the style bar. Text is typed straight onto the page, with no pop-up dialogs.
"""
from __future__ import annotations

import os
import time
from bisect import bisect_right
from collections import OrderedDict

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QGuiApplication, QImage, QKeySequence,
                           QPainter, QPainterPath, QPen, QPixmap, QTextCursor, QTextOption)
from PySide6.QtWidgets import (QAbstractScrollArea, QFileDialog, QFrame, QMenu, QMessageBox,
                               QPlainTextEdit, QScrollArea, QWidget)

from . import annots, fonts, ops
from .dialogs import FormFieldDialog, SignatureDialog, load_signature

GAP = 14
BASE_DPI = 96
CACHE_BYTES = 320 * 1024 * 1024   # rendered pages kept in memory
# a page slower than this (ms) switches the document to background rendering (env override for tests)
SLOW_MS = float(os.environ.get("KULO_SLOW_MS", "120"))
HANDLE = 8
ACCENT = QColor(10, 132, 255)

SELECT, HAND = "select", "hand"
MARKUP = ("highlight", "underline", "strike", "squiggly")
BAND_TOOLS = ("rect", "ellipse", "line", "arrow", "redact", "whiteout")
CLICK_TOOLS = ("note", "edittext", "signature", "textbox", "image")
INK = "ink"
STICKY = ("ink",) + MARKUP  # tools that stay active after use (everything else returns to Select)

# handle index -> which edges it moves (left, top, right, bottom)
HANDLE_EDGES = [(1, 1, 0, 0), (0, 1, 0, 0), (0, 1, 1, 0), (0, 0, 1, 0),
                (0, 0, 1, 1), (0, 0, 0, 1), (1, 0, 0, 1), (1, 0, 0, 0)]
HANDLE_CURSORS = [Qt.SizeFDiagCursor, Qt.SizeVerCursor, Qt.SizeBDiagCursor, Qt.SizeHorCursor,
                  Qt.SizeFDiagCursor, Qt.SizeVerCursor, Qt.SizeBDiagCursor, Qt.SizeHorCursor]


def qfont_spec(spec: dict, scale: float) -> QFont:
    """Qt font that looks like a text spec (font, bold, italic, size) at the current zoom."""
    name = spec.get("font")
    if name in (None, fonts.ORIGINAL):
        f = qfont_for(spec.get("base14") or "helv", spec.get("size", 12) * scale)
    else:
        f = QFont(fonts.qt_family(name))
        f.setStyleHint({"Courier": QFont.Monospace, "Times": QFont.Serif, "Charis": QFont.Serif}.get(name, QFont.SansSerif))
        f.setPixelSize(max(4, round(spec.get("size", 12) * scale)))
    f.setBold(bool(spec.get("bold")))
    f.setItalic(bool(spec.get("italic")))
    return f


def qfont_for(base14: str, px: float) -> QFont:
    fam = {"he": "Helvetica", "ti": "Times New Roman", "co": "Courier New"}[base14[:2]]
    f = QFont(fam)
    f.setStyleHint({"he": QFont.SansSerif, "ti": QFont.Serif, "co": QFont.Monospace}[base14[:2]])
    f.setBold(base14 in ("hebo", "hebi", "tibo", "tibi", "cobo", "cobi"))
    f.setItalic(base14 in ("heit", "hebi", "tiit", "tibi", "coit", "cobi"))
    f.setPixelSize(max(4, round(px)))
    return f


class InlineEditor(QPlainTextEdit):
    """A borderless text field placed right on the page. Click away or Ctrl+Enter to finish, Esc to cancel."""

    keep_alive = None  # callable(widget) -> True if focus moving there should not close the editor

    def __init__(self, canvas, rect: QRectF, text, font, color, bg, multiline, on_done, min_w=60,
                 spec=None, scale=1.0):
        super().__init__(canvas)
        self._on_done = on_done
        self._done = False
        self.multiline = multiline
        self.min_w = min_w
        self.spec = dict(spec) if spec else None
        self.scale = scale
        self._bg = bg
        self.setFont(font)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.NoWrap)
        self.document().setDocumentMargin(1)
        self._colorize(color)
        self.setPlainText(text)
        self.move(int(rect.left()) - 2, int(rect.top()) - 2)
        self._base = rect
        self.textChanged.connect(self._fit)
        self._fit()
        self.show()
        self.setFocus()
        if text and not multiline:
            self.selectAll()
        else:
            self.moveCursor(QTextCursor.End)

    def _colorize(self, color):
        c = QColor.fromRgbF(*color)
        bgc = "transparent" if self._bg is None else QColor.fromRgbF(*self._bg).name()
        self.setStyleSheet(f"QPlainTextEdit {{ background:{bgc}; color:{c.name()}; "
                           f"border:1.5px solid {ACCENT.name()}; border-radius:2px; padding:0; }}")

    def set_spec(self, **kw):
        """Live change of font/bold/italic/size/colour from the style bar."""
        if self.spec is None:
            return
        self.spec.update(kw)
        if "fill" in kw:
            self._bg = kw["fill"] or self._bg
        self.setFont(qfont_spec(self.spec, self.scale))
        self._colorize(self.spec.get("color") or (0, 0, 0))
        self._fit()

    def _fit(self):
        fm = self.fontMetrics()
        lines = self.toPlainText().split("\n") or [""]
        w = max(fm.horizontalAdvance(ln) for ln in lines) + fm.averageCharWidth() * 2 + 8
        h = fm.lineSpacing() * len(lines) + 8
        self.resize(int(max(w, self.min_w, self._base.width() + 4)), int(max(h, self._base.height() + 4)))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.finish(cancel=True)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and (
                not self.multiline or e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier)):
            self.finish()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if e.reason() not in (Qt.PopupFocusReason, Qt.ActiveWindowFocusReason):
            QTimer.singleShot(0, self._maybe_finish)

    def _maybe_finish(self):
        from PySide6.QtWidgets import QApplication
        fw = QApplication.focusWidget()
        if fw is self or (fw is not None and InlineEditor.keep_alive and InlineEditor.keep_alive(fw)):
            return  # e.g. user is picking a font in the style bar
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return
        self.finish()

    def finish(self, cancel=False):
        if self._done:
            return
        self._done = True
        text = self.toPlainText()
        self.snapshot = None if cancel else (self.grab(), QRectF(self.geometry()))
        self.hide()
        self.deleteLater()
        self._on_done(None if cancel else text, self.spec)


class PageCanvas(QWidget):
    def __init__(self, view: "DocView"):
        super().__init__()
        self.v = view
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def paintEvent(self, e):
        self.v.paint(self, e.rect())

    def mousePressEvent(self, e):
        self.v.on_press(e)

    def mouseMoveEvent(self, e):
        self.v.on_move(e)

    def mouseReleaseEvent(self, e):
        self.v.on_release(e)

    def mouseDoubleClickEvent(self, e):
        self.v.on_double_click(e)

    def keyPressEvent(self, e):
        if not self.v.on_key(e):
            super().keyPressEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.v.zoom_by(1.1 if e.angleDelta().y() > 0 else 1 / 1.1)
            e.accept()
        else:
            e.ignore()

    def contextMenuEvent(self, e):
        self.v.on_context_menu(e)


def _pm_bytes(pm: QPixmap) -> int:
    return pm.width() * pm.height() * 4


_ICC_ON = None


def _icc_on() -> bool:
    """Is MuPDF's ICC colour management on? (PyMuPDF can set it but not read it, so test once.)

    With ICC on, an annotation drawn on its own (with transparency) gets a colour conversion that the
    whole-page render doesn't; drawing such overlays with ICC off matches the page render (<= 5/255).
    """
    global _ICC_ON
    if _ICC_ON is None:
        try:
            d = pymupdf.open()
            page = d.new_page(width=20, height=20)
            a = page.add_rect_annot(pymupdf.Rect(2, 2, 18, 18))
            a.set_colors(stroke=(1, 0, 0), fill=(1, 0, 0))
            a.update()
            pix = page.load_annot(a.xref).get_pixmap(alpha=True)
            _ICC_ON = tuple(pix.pixel(pix.width // 2, pix.height // 2)[:3]) != (255, 0, 0)
            d.close()
        except Exception:  # noqa: BLE001
            _ICC_ON = False
    return _ICC_ON


class DocView(QScrollArea):
    page_changed = Signal(int)
    zoom_changed = Signal(float)
    message = Signal(str)
    selection_changed = Signal(bool)
    annot_selected = Signal(object)   # info dict or None
    tool_done = Signal()              # a one-shot tool finished -> app switches back to Select
    editor_opened = Signal(object)    # text spec of the on-page editor (style bar shows its font)
    sign_field = Signal(str)          # an empty certificate-signature field was clicked: the app signs it

    def __init__(self, model, settings):
        super().__init__()
        self.model = model
        self.settings = settings
        self.canvas = PageCanvas(self)
        self.setWidget(self.canvas)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignHCenter)
        self.setSizeAdjustPolicy(QAbstractScrollArea.AdjustIgnored)
        self.zoom = 1.0
        self.fit = "width"
        self.tool = SELECT
        self.night = False
        # default look for new objects (the app's style bar edits these)
        self.style = {"stroke": (0.9, 0.1, 0.1), "fill": None, "width": 2.0, "opacity": 1.0,
                      "fontsize": 14.0, "text_color": (0, 0, 0), "highlight": (1.0, 0.85, 0.1),
                      "font": "Helvetica", "bold": False, "italic": False}
        self._cache: OrderedDict = OrderedDict()   # page -> (key, QPixmap)
        self._cache_bytes = 0
        self._requested: dict = {}  # page -> key asked of the background renderer
        self._failed: set = set()   # pages the background renderer couldn't do (render here)
        self._last_render_ms = 0.0
        self._sizes = None          # cached page geometry (reset on structural changes)
        self._tops: list = []
        self._bg: dict = {}         # page -> pixmap override (page rendered without the object being edited)
        # Heavy documents: an edit shows at once as a preview (what the drag/editor showed), until the
        # exact render arrives. A preview is only valid for the page version it was made for.
        self._preview: dict = {}    # page -> {"pv", "pm", "look", "early"}, see _edit_page
        self._bases: dict = {}      # page -> (key, QPixmap): page content without annotations (workers)
        self._ovcache: dict = {}    # (page, xref) -> (object source, look, overlay): objects drawn alone
        self._content_edit_v: dict = {}   # page -> renderer version made stale by a content edit
        self._bg_wait: dict = {}    # page -> xref whose drag/edit background is still being rendered
        self._editor_shot = None    # (QPixmap, QRectF) of the inline editor that just closed
        self._words: dict = {}
        self._links: dict = {}
        self._pages = []
        self._current = 0
        self.sel_page = None
        self.sel_words: list = []
        self.sel = None             # {"page": i, "xref": x}
        self.hits: list = []
        self.hit_idx = -1
        self._drag = None
        self.editor: InlineEditor | None = None
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.model.changed.connect(self._on_model_changed)
        self.model.renderer.result.connect(self._on_rendered)
        self.model.renderer.dropped.connect(self._on_dropped)
        self.relayout()

    # backwards-compatible names used by the app/tests
    @property
    def pen_color(self):
        return self.style["stroke"]

    @pen_color.setter
    def pen_color(self, v):
        self.style["stroke"] = v

    @property
    def highlight_color(self):
        return self.style["highlight"]

    @highlight_color.setter
    def highlight_color(self, v):
        self.style["highlight"] = v

    @property
    def pen_width(self):
        return self.style["width"]

    @pen_width.setter
    def pen_width(self, v):
        self.style["width"] = v

    @property
    def sel_annot(self):
        return (self.sel["page"], self.sel["xref"]) if self.sel else None

    # ================= layout =================
    @property
    def scale(self) -> float:
        return self.zoom * BASE_DPI / 72

    def relayout(self, keep_position=True):
        if self.editor:
            self.editor.finish()
        anchor = self._position() if keep_position and self._pages else None
        if self._sizes is None or len(self._sizes) != self.model.page_count:
            doc = self.model.doc
            self._sizes = []
            for i in range(doc.page_count):
                p = doc[i]
                self._sizes.append((p.rect.width, p.rect.height, p.rotation_matrix, p.derotation_matrix))
        sizes = self._sizes
        self._apply_fit(sizes)
        s = self.scale
        maxw = max((w for w, *_ in sizes), default=600) * s
        width = int(maxw + 2 * GAP)
        y = GAP
        self._pages = []
        for w, h, rot, derot in sizes:
            pw, ph = w * s, h * s
            self._pages.append({"rect": QRectF((width - pw) / 2, y, pw, ph), "rot": rot, "derot": derot})
            y += ph + GAP
        self.canvas.resize(max(width, self.viewport().width()), int(y))
        if self.canvas.width() > width:
            dx = (self.canvas.width() - width) / 2
            for p in self._pages:
                p["rect"].translate(dx, 0)
        self._tops = [p["rect"].top() for p in self._pages]
        if anchor:
            self._restore_position(anchor)
        self.canvas.update()

    def _apply_fit(self, sizes):
        if not self.fit or not sizes:
            return
        vw = self.viewport().width() - 2 * GAP - 4
        vh = self.viewport().height() - 2 * GAP
        h = sizes[min(self._current, len(sizes) - 1)][1]
        maxw = max(sz[0] for sz in sizes)
        z = vw / (maxw * BASE_DPI / 72)
        if self.fit == "page":
            z = min(z, vh / (h * BASE_DPI / 72))
        z = max(0.1, min(z, 8))
        if abs(z - self.zoom) > 1e-3:
            self.zoom = z
            self.zoom_changed.emit(z)

    def _position(self):
        y = self.verticalScrollBar().value()
        for i, p in enumerate(self._pages):
            r = p["rect"]
            if r.bottom() + GAP > y:
                return i, (y - r.top()) / max(r.height(), 1)
        return 0, 0.0

    def _restore_position(self, anchor):
        i, frac = anchor
        if i < len(self._pages):
            r = self._pages[i]["rect"]
            self.verticalScrollBar().setValue(int(r.top() + frac * r.height()))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def set_zoom(self, z: float, fit=None):
        self.fit = fit
        if fit is None:
            self.zoom = max(0.1, min(z, 8.0))
            self.zoom_changed.emit(self.zoom)
        self._failed.clear()
        self.relayout()

    def zoom_by(self, f):
        self.set_zoom(self.zoom * f)

    # ================= navigation =================
    def _on_scroll(self, *_):
        y = self.verticalScrollBar().value() + self.viewport().height() / 3
        for i, p in enumerate(self._pages):
            if p["rect"].bottom() + GAP / 2 >= y:
                if i != self._current:
                    self._current = i
                    self.page_changed.emit(i)
                break

    @property
    def current_page(self) -> int:
        return self._current

    def go_to_page(self, i: int, rect=None):
        if not self._pages:
            return
        i = max(0, min(i, len(self._pages) - 1))
        r = self._pages[i]["rect"]
        y = r.top() - GAP
        if rect is not None:
            wr = self.to_widget_rect(i, rect)
            y = wr.top() - self.viewport().height() / 3
            self.ensureVisible(int(wr.center().x()), int(wr.center().y()), 50, 50)
        self.verticalScrollBar().setValue(int(y))
        self._current = i
        self.page_changed.emit(i)

    def next_page(self):
        self.go_to_page(self._current + 1)

    def prev_page(self):
        self.go_to_page(self._current - 1)

    # ================= coordinates =================
    def page_at(self, pos: QPointF, nearest=False):
        for i, p in enumerate(self._pages):
            r = p["rect"]
            if r.contains(pos):
                return i
            if nearest and pos.y() < r.bottom() + GAP:
                return i
        return len(self._pages) - 1 if nearest and self._pages else None

    def to_pdf(self, i, pos: QPointF):
        p = self._pages[i]
        r = p["rect"]
        return pymupdf.Point((pos.x() - r.left()) / self.scale, (pos.y() - r.top()) / self.scale) * p["derot"]

    def to_widget_rect(self, i, rect) -> QRectF:
        p = self._pages[i]
        r = pymupdf.Rect(rect) * p["rot"]
        r.normalize()
        s = self.scale
        return QRectF(p["rect"].left() + r.x0 * s, p["rect"].top() + r.y0 * s, r.width * s, r.height * s)

    def to_widget_point(self, i, pt) -> QPointF:
        p = self._pages[i]
        q = pymupdf.Point(pt) * p["rot"]
        return QPointF(p["rect"].left() + q.x * self.scale, p["rect"].top() + q.y * self.scale)

    def band_to_pdf_rect(self, i, a: QPointF, b: QPointF):
        r = pymupdf.Rect(self.to_pdf(i, a), self.to_pdf(i, b))
        r.normalize()
        return r

    def _clamp(self, i, pos):
        r = self._pages[i]["rect"]
        return QPointF(min(max(pos.x(), r.left()), r.right()), min(max(pos.y(), r.top()), r.bottom()))

    # ================= rendering =================
    # Pages are cached per page with a key (page content version, zoom, night mode, screen scale), so an
    # edit only redraws the pages it touched. Fast pages render right here; when a page turns out slow
    # (> SLOW_MS, e.g. scanned books), the document switches to background rendering (render.py) and
    # pages arrive asynchronously, while the previous image (scaled if the zoom changed) stays on screen.
    def _key(self, i):
        return (self.model.page_version(i), round(self.zoom, 4), self.night, self.devicePixelRatioF())

    def _render(self, page, annots=True):
        dpr = self.devicePixelRatioF()
        s = self.scale * dpr
        t0 = time.perf_counter()
        pix = page.get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False, annots=annots)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        self._last_render_ms = (time.perf_counter() - t0) * 1000
        return self._to_pixmap(img, dpr)

    def _to_pixmap(self, img: QImage, dpr: float) -> QPixmap:
        if self.night:
            img.invertPixels()
        qp = QPixmap.fromImage(img)
        qp.setDevicePixelRatio(dpr)
        return qp

    def _store(self, i, key, qp):
        old = self._cache.pop(i, None)
        if old is not None:
            self._cache_bytes -= _pm_bytes(old[1])
        self._cache[i] = (key, qp)
        self._cache_bytes += _pm_bytes(qp)
        while self._cache_bytes > CACHE_BYTES and len(self._cache) > 1:
            _, (_, gone) = self._cache.popitem(last=False)
            self._cache_bytes -= _pm_bytes(gone)

    def _clear_cache(self):
        self._cache.clear()
        self._cache_bytes = 0

    def _maybe_go_async(self):
        """A page took long to render: render the rest of this document in the background."""
        if self._last_render_ms > SLOW_MS and self.model.page_count > 1 and not self.model.renderer.active:
            self.model.renderer.activate()

    def _pixmap(self, i):
        """Page i, rendered now if needed (used for painting and drag previews)."""
        key = self._key(i)
        hit = self._cache.get(i)
        if hit and hit[0] == key:
            self._cache.move_to_end(i)
            return hit[1]
        qp = self._render(self.model.doc[i])
        self._store(i, key, qp)
        self._maybe_go_async()
        return qp

    def _on_rendered(self, tag, i, key, img):
        if tag == "base":
            if img is None or i >= len(self._pages) or key != self._base_key(i) or not self._base_ok(i):
                return
            self._bases[i] = (key, self._to_pixmap(img, key[1][2]))
            while len(self._bases) > 3:
                self._bases.pop(next(iter(self._bases)))
            xref = self._bg_wait.get(i)
            if xref is not None and i in self._bg:            # a drag/edit is using a stand-in
                bg = self._without(i, xref)
                if bg is not None:
                    self._bg[i] = bg
                    del self._bg_wait[i]
                    self.canvas.update(self._pages[i]["rect"].toAlignedRect())
            c = self._preview.get(i)
            if c and not c.get("early") and not c.get("exact") and c["pv"] == self.model.page_version(i) \
                    and c["look"] == self._look(i) and not self._has_widgets(i):
                pm = self._with_objects(i, self._base(i))       # e.g. a drop made on a stand-in
                if pm is not None:
                    self._preview[i] = dict(c, pm=pm, exact=True)
                    self.canvas.update(self._pages[i]["rect"].toAlignedRect())
            return
        if tag != "view":
            return
        self._requested.pop(i, None)
        if img is None:                       # the worker couldn't do it: render here next time
            self._failed.add(i)
            if 0 <= i < len(self._pages):
                self.canvas.update(self._pages[i]["rect"].toAlignedRect())
            return
        if i >= len(self._pages) or key != self._key(i):
            return                             # outdated (zoom or page changed meanwhile)
        self._store(i, key, self._to_pixmap(img, key[3]))
        self.canvas.update(self._pages[i]["rect"].toAlignedRect())

    def _on_dropped(self, tag, i):
        """The background renderer abandoned a request (document changed / no longer wanted)."""
        if tag == "base":
            # still needed (an object is selected or being dragged/edited)? ask again; _want_base only
            # asks when the renderer can do it, so this can't loop
            if 0 <= i < len(self._pages) and (i in self._bg_wait or (self.sel and self.sel["page"] == i)):
                self._want_base(i)
            return
        if tag != "view":
            return
        self._requested.pop(i, None)
        if 0 <= i < len(self._pages):
            self.canvas.update(self._pages[i]["rect"].toAlignedRect())   # asks again if still in view
            if self.sel and self.sel["page"] == i and self.model.renderer.active:
                self._prefetch_without(i, self.sel["xref"])                # e.g. the page was held by an edit

    def _request(self, i, priority):
        key = self._key(i)
        if self._requested.get(i) == key:
            return
        self._requested[i] = key
        self.model.renderer.request("view", i, self.scale * self.devicePixelRatioF(), key, priority)

    def _render_without(self, i, xref):
        """Page i without one annotation (background while dragging / editing it), rendered here.

        The object is hidden in a throwaway copy of the document, so the document is never touched.
        (Hiding it in the document itself made MuPDF regenerate its appearance, losing custom
        appearances such as stamps from other apps, and that change could be saved.)
        """
        if xref not in [a.xref for a in self.model.doc[i].annots()]:
            return self._pixmap(i)
        # A throwaway copy made from the document's bytes (kept for undo anyway), so object numbers
        # match. (Copying the page with insert_pdf would strip /P from the original's annotations.)
        tmp = pymupdf.open("pdf", self.model.current_bytes())
        try:
            if tmp.needs_pass:
                tmp.authenticate(self.model.password or "")
            page = tmp[i]
            a = page.load_annot(xref)
            if a is None:
                return self._pixmap(i)
            a.set_flags(a.flags | pymupdf.PDF_ANNOT_IS_HIDDEN)   # changes the copy, never the document
            return self._render(page)
        finally:
            tmp.close()

    def _crop(self, i, wrect: QRectF) -> QPixmap | None:
        pm = self._display_pixmap(i) if self.model.renderer.active else self._pixmap(i)
        if pm is None:
            return None
        pr = self._pages[i]["rect"]
        sx, sy = pm.width() / max(pr.width(), 1), pm.height() / max(pr.height(), 1)   # pixels per widget px
        r = QRect(int((wrect.left() - pr.left()) * sx), int((wrect.top() - pr.top()) * sy),
                  int(wrect.width() * sx), int(wrect.height() * sy))
        out = pm.copy(r)
        out.setDevicePixelRatio(sx)
        return out

    # ---------- previews (heavy documents) ----------
    # After an edit of page i, a preview is shown until the exact page arrives (pixel-identical in
    # tests, so swapping is invisible). It never decodes the page here and never modifies the document:
    #  - objects only added: the current exact image + the new objects drawn on top (they're topmost);
    #  - objects changed/removed: the page content without annotations (a worker renders it with
    #    annotations off) + every object drawn alone by MuPDF, in page order (overlaps stay right);
    #  - content edits (Edit Text, whiteout, redact): the editor/drag picture ("early") only.
    # A preview is valid for one page version and look. "early" ones are shown while an edit is being
    # recorded (they belong to the version before it).
    def _look(self, i):
        return self._key(i)[1:]                       # zoom, night, screen scale

    def _display_pixmap(self, i):
        """What is on screen for page i: the exact render, a valid preview, or the last render."""
        hit = self._cache.get(i)
        if hit and hit[0] == self._key(i):
            return hit[1]
        c = self._preview.get(i)
        if c and c["pv"] == self.model.page_version(i):
            return c["pm"]
        return hit[1] if hit else None

    def _valid_preview(self, i, fresh: bool):
        c = self._preview.get(i)
        if c is None:
            return None
        if c["pv"] != self.model.page_version(i) or (fresh and not c.get("early")) or c["look"][1] != self.night:
            del self._preview[i]          # the page changed again, the exact page is here, or night mode toggled
            return None
        return c["pm"]

    def _exact_now(self, i):
        """The current page as an exact image at the current look (exact render or exact preview)."""
        hit = self._cache.get(i)
        if hit and hit[0] == self._key(i):
            return hit[1]
        c = self._preview.get(i)
        if c and not c.get("early") and c.get("exact") and c["pv"] == self.model.page_version(i) \
                and c["look"] == self._look(i):
            return c["pm"]
        return None

    def _has_widgets(self, i) -> bool:
        return self.model.doc[i].first_widget is not None

    def _compose_w(self, i, base, overlays=()):
        """Page-sized pixmap: base, with (pixmap, widget rect[, mode]) overlays drawn on top."""
        r = self._pages[i]["rect"]
        local = [(o[0], o[1].translated(-r.left(), -r.top())) + tuple(o[2:]) for o in overlays]
        return self._compose_local(i, base, local)

    def _compose_local(self, i, base, overlays=()):
        """Page-sized pixmap: base, with (pixmap, page-local rect[, mode]) overlays drawn on top."""
        if base is None:
            return None
        # Same pixel grid as the base (a page render): never resample it. Overlay rects are in page
        # units at the current zoom; k maps them onto the base if it was rendered at another zoom.
        r = self._pages[i]["rect"]
        out = QPixmap(base.size())
        out.setDevicePixelRatio(base.devicePixelRatio())
        out.fill(Qt.white)
        k = (base.width() / base.devicePixelRatio()) / max(r.width(), 1)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(QPointF(0, 0), base)
        for item in overlays:
            pm, wr = item[0], item[1]
            if pm is None:
                continue
            painter.setCompositionMode(item[2] if len(item) > 2 else QPainter.CompositionMode_SourceOver)
            target = QRectF(wr.left() * k, wr.top() * k, wr.width() * k, wr.height() * k)
            painter.drawPixmap(target, pm, QRectF(pm.rect()))
        painter.end()
        return out

    def _annot_objs(self, i) -> dict:
        """xref -> object source, in page (drawing) order."""
        doc = self.model.doc
        return {a.xref: doc.xref_object(a.xref) for a in doc[i].annots()}

    def _annot_overlay(self, i, xref):
        """One object drawn alone by MuPDF (no page decoding), or None if it isn't visible."""
        page = self.model.doc[i]
        a = page.load_annot(xref)
        if a is None or a.type[0] in (pymupdf.PDF_ANNOT_POPUP, pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET) \
                or a.flags & (pymupdf.PDF_ANNOT_IS_HIDDEN | pymupdf.PDF_ANNOT_IS_NO_VIEW):
            return None
        dpr = self.devicePixelRatioF()
        s = self.scale * dpr
        icc = _icc_on()
        if icc:
            pymupdf.TOOLS.set_icc(False)
        try:
            pix = a.get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=True)
        finally:
            if icc:
                pymupdf.TOOLS.set_icc(True)
        # MuPDF's transparent pixmaps are premultiplied
        if pix.n == 4:                                  # Dahon's alpha is straight (pix.premultiplied is False)
            fmt = QImage.Format_RGBA8888_Premultiplied if getattr(pix, "premultiplied", True)                 else QImage.Format_RGBA8888
        else:
            fmt = QImage.Format_RGB888
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()
        highlight = a.type[0] == pymupdf.PDF_ANNOT_HIGHLIGHT
        mode = QPainter.CompositionMode_Multiply if highlight else QPainter.CompositionMode_SourceOver
        if self.night:                     # inverted page: multiply becomes screen
            img.invertPixels(QImage.InvertRgb)
            if highlight:
                mode = QPainter.CompositionMode_Screen
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        return pm, (pix.x, pix.y), mode          # device-pixel position on the page render

    def _overlay(self, i, xref, src):
        """_annot_overlay, cached while the object and the look stay the same."""
        look = self._look(i)
        hit = self._ovcache.get((i, xref))
        if hit and hit[0] == src and hit[1] == look:
            return hit[2]
        ov = self._annot_overlay(i, xref)
        if len(self._ovcache) > 500:
            self._ovcache = {k: v for k, v in self._ovcache.items() if k[0] == i}
        self._ovcache[(i, xref)] = (src, look, ov)
        return ov

    def _overlay_items(self, i, xrefs_srcs):
        dpr = self.devicePixelRatioF()
        items = []
        for xref, src in xrefs_srcs:
            ov = self._overlay(i, xref, src)
            if ov is not None:
                pm, (x, y), mode = ov
                items.append((pm, QRectF(x / dpr, y / dpr, pm.width() / dpr, pm.height() / dpr), mode))
        return items

    def _with_objects(self, i, base, exclude=frozenset()):
        """base (page content without annotations) + every visible object except `exclude`."""
        if base is None or self.model.doc[i].rotation:
            return None
        objs = self._annot_objs(i)
        return self._compose_local(i, base, self._overlay_items(i, [(x, src) for x, src in objs.items()
                                                                     if x not in exclude]))

    # ---- the page content without annotations, from a worker
    def _base_key(self, i):
        return (self.model.renderer.version, self._look(i))

    def _base_ok(self, i) -> bool:
        """Is the workers' version's content of page i the current content? (Content edits since then
        make it stale until the workers get the new version.)"""
        r = self.model.renderer
        return r.active and i not in r.dirty and r.version > self._content_edit_v.get(i, -1)

    def _base(self, i):
        hit = self._bases.get(i)
        return hit[1] if hit and hit[0] == self._base_key(i) and self._base_ok(i) else None

    def _want_base(self, i):
        """Have a worker render page i without annotations (for drags/edits/deletes of its objects)."""
        if not self._base_ok(i) or self._base(i) is not None or self.model.doc[i].rotation \
                or self._has_widgets(i):
            return
        self.model.renderer.request("base", i, self.scale * self.devicePixelRatioF(), self._base_key(i), -1,
                                    annots=False)

    def _without(self, i, xref):
        """Heavy documents: page i as it is now, minus object xref, if it can be built right now."""
        return self._with_objects(i, self._base(i), exclude={xref})

    def _prefetch_without(self, i, xref):
        if self.model.renderer.active and xref is not None:
            self._want_base(i)

    def _cached_without(self, i, xref):
        return self._without(i, xref) if self.model.renderer.active else None

    def _background_without(self, i, xref):
        """Page i without object xref, for drags and editing. Never decodes a heavy page here: until the
        worker's base arrives, the current image is used (the object then also shows at its place)."""
        if not self.model.renderer.active:
            return self._render_without(i, xref)
        bg = self._without(i, xref)
        if bg is None:
            self._want_base(i)
            self._bg_wait[i] = xref
            bg = self._display_pixmap(i)
        return bg

    # ---- edits
    def _after_edit_image(self, i, shown, before, allow_inexact=False):
        """Exact image of page i after an object edit, built without decoding the page; or None.
        allow_inexact: only draw new topmost objects over `shown` (no base needed)."""
        if self.model.doc[i].rotation or self._has_widgets(i):
            return None
        after = self._annot_objs(i)
        order = list(after)
        removed = set(before) - set(after)
        modified = {x for x in after if x in before and before[x] != after[x]}
        added = [x for x in order if x not in before]
        if not removed and not modified and shown is not None and \
                all(order.index(x) >= len(order) - len(added) for x in added):
            # only new objects, all on top: draw them over the current image
            return self._compose_local(i, shown, self._overlay_items(i, [(x, after[x]) for x in added]))
        if allow_inexact:
            return None
        base = self._base(i)
        if base is None:
            self._want_base(i)
            return None
        return self._compose_local(i, base, self._overlay_items(i, list(after.items())))

    def _edit_page(self, i, fn, early=None, content=False, coalesce=None):
        """model.edit(fn, pages=[i]). On heavy documents the result shows at once: `early` (a picture
        shown while the edit is recorded), then for object edits an exact image of the result."""
        r = self.model.renderer
        if not r.active:
            return self.model.edit(fn, pages=[i], coalesce=coalesce)
        shown = None if content else self._exact_now(i)
        before = None if content else self._annot_objs(i)
        prev = self._preview.get(i)                          # e.g. the picture of an Edit Text
        prev = prev["pm"] if prev and prev["pv"] == self.model.page_version(i) and \
            prev["look"] == self._look(i) and not prev.get("early") else None
        if early is not None:
            self._preview[i] = {"pv": self.model.page_version(i), "pm": early, "look": self._look(i),
                                "early": True}
            self.canvas.repaint()
        try:
            result = self.model.edit(fn, pages=[i], coalesce=coalesce)
        except Exception:
            self._preview.pop(i, None)
            raise
        pm, exact = None, False
        if content:
            self._content_edit_v[i] = r.version
        else:
            try:
                pm = self._after_edit_image(i, shown, before)
                exact = pm is not None
            except Exception:  # noqa: BLE001 - a preview is optional; the exact page still comes
                pm = None
        if pm is None and early is None and prev is not None and not content:
            # no exact image yet (e.g. the base is stale after Edit Text): keep the previous picture,
            # with any new topmost objects drawn on it, rather than showing the page before both edits
            try:
                pm = self._after_edit_image(i, prev, before, allow_inexact=True)
            except Exception:  # noqa: BLE001
                pm = None
            pm = pm if pm is not None else prev
        if pm is None:
            pm = early
        if pm is not None:
            self._preview[i] = {"pv": self.model.page_version(i), "pm": pm, "look": self._look(i),
                                "early": False, "exact": exact}
        else:
            self._preview.pop(i, None)
        if 0 <= i < len(self._pages):
            self.canvas.update(self._pages[i]["rect"].toAlignedRect())
        return result

    def _visible_pages(self, rect: QRectF) -> list[int]:
        """Pages intersecting rect (page rects are sorted top to bottom, so binary search)."""
        a = max(0, bisect_right(self._tops, rect.top()) - 1)
        out = []
        for i in range(a, len(self._pages)):
            r = self._pages[i]["rect"]
            if r.top() > rect.bottom():
                break
            if r.intersects(rect):
                out.append(i)
        return out

    def paint(self, w: QWidget, clip):
        painter = QPainter(w)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        dark = self.palette().window().color().lightness() < 128
        painter.fillRect(clip, QColor("#1e1f22") if dark else QColor("#d9dbe0"))
        renderer = self.model.renderer
        rendered, deferred = 0, False
        blank = QColor("#2a2a2a") if self.night else QColor(Qt.white)
        view_rect = QRectF(self.horizontalScrollBar().value(), self.verticalScrollBar().value(),
                           self.viewport().width(), self.viewport().height())
        centre = view_rect.center().y()
        for i in self._visible_pages(QRectF(clip)):
            r = self._pages[i]["rect"]
            painter.fillRect(r.translated(2, 3), QColor(0, 0, 0, 50))
            cached = self._cache.get(i)
            fresh = bool(cached and cached[0] == self._key(i))
            preview = self._valid_preview(i, fresh)
            can_wait = renderer.is_held(i) or (renderer.is_clean(i) and i not in self._failed)
            early = preview is not None and self._preview[i].get("early")
            if i in self._bg:
                bg = self._bg[i]
                painter.drawPixmap(r, bg, QRectF(bg.rect()))
            elif preview is not None and (can_wait or early):
                # the edit is shown right away; the exact page replaces it when it arrives
                painter.drawPixmap(r, preview, QRectF(preview.rect()))
                if not fresh and renderer.is_clean(i) and i not in self._failed:
                    self._request(i, abs(r.center().y() - centre))
            elif fresh:
                painter.drawPixmap(r.topLeft(), cached[1])
            elif renderer.is_held(i):
                # edited; workers get the new version once the user pauses. Never decode it here.
                if cached:
                    painter.drawPixmap(r, cached[1], QRectF(cached[1].rect()))
                else:
                    painter.fillRect(r, blank)
            elif renderer.is_clean(i) and i not in self._failed:
                # rendered in the background; meanwhile show what we have (scaled if the zoom changed)
                if cached:
                    painter.drawPixmap(r, cached[1], QRectF(cached[1].rect()))
                else:
                    painter.fillRect(r, blank)
                self._request(i, abs(r.center().y() - centre))
            elif rendered < 3:
                painter.drawPixmap(r.topLeft(), self._pixmap(i))
                rendered += 1
                self._failed.discard(i)
                self._preview.pop(i, None)          # rendered exactly here: a preview isn't needed
            else:
                if cached:
                    painter.drawPixmap(r, cached[1], QRectF(cached[1].rect()))
                else:
                    painter.fillRect(r, blank)
                deferred = True
            self._paint_overlays(painter, i)
        self._paint_drag(painter)
        painter.end()
        if renderer.active:
            self._prefetch(view_rect)
        if deferred:
            QTimer.singleShot(0, w.update)

    def _prefetch(self, view_rect: QRectF):
        """Queue the pages just below/above the view; forget requests that scrolled far away."""
        visible = self._visible_pages(view_rect)
        if not visible:
            return
        renderer = self.model.renderer
        a, b = visible[0], visible[-1]
        wanted = set(visible)
        for n, i in enumerate((b + 1, b + 2, a - 1, b + 3)):
            if 0 <= i < len(self._pages):
                wanted.add(i)
                hit = self._cache.get(i)
                if not (hit and hit[0] == self._key(i)) and renderer.is_clean(i) and i not in self._failed:
                    self._request(i, 100_000 + n)
        renderer.retain("view", wanted)
        for i in [i for i in self._requested if i not in wanted]:
            del self._requested[i]

    def _sel_wrect(self):
        if not self.sel:
            return None
        r = self._annot_rect(self.sel["page"], self.sel["xref"])
        return self.to_widget_rect(self.sel["page"], r) if r else None

    @staticmethod
    def _handles(wr: QRectF):
        x0, y0, x1, y1 = wr.left(), wr.top(), wr.right(), wr.bottom()
        xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
        pts = [(x0, y0), (xm, y0), (x1, y0), (x1, ym), (x1, y1), (xm, y1), (x0, y1), (x0, ym)]
        return [QRectF(x - HANDLE / 2, y - HANDLE / 2, HANDLE, HANDLE) for x, y in pts]

    def _draw_selection(self, painter, wr: QRectF, handles=True):
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(ACCENT, 1.2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(wr)
        if handles:
            painter.setBrush(Qt.white)
            painter.setPen(QPen(ACCENT, 1.4))
            for h in self._handles(wr):
                painter.drawEllipse(h)

    def _paint_overlays(self, painter, i):
        for idx, (pno, rect) in enumerate(self.hits):
            if pno == i:
                painter.fillRect(self.to_widget_rect(i, rect),
                                 QColor(255, 120, 0, 130) if idx == self.hit_idx else QColor(255, 220, 0, 90))
        if self.sel_page == i and self.sel_words:
            for r in ops.merge_line_rects(self.sel_words):
                painter.fillRect(self.to_widget_rect(i, r), QColor(40, 120, 255, 70))
        if self.sel and self.sel["page"] == i and not (self._drag and self._drag["kind"] == "xform") \
                and not self.editor:
            wr = self._sel_wrect()
            if wr:
                info = self.sel.get("info") or {}
                self._draw_selection(painter, wr, handles=info.get("movable", False))

    def _paint_drag(self, painter):
        d = self._drag
        if not d:
            return
        painter.setRenderHint(QPainter.Antialiasing)
        c = QColor.fromRgbF(*self.style["stroke"])
        k = d["kind"]
        if k == "band":
            r = QRectF(d["start"], d["pos"]).normalized()
            t = d["tool"]
            if t == "redact":
                painter.fillRect(r, QColor(0, 0, 0, 120))
            elif t == "whiteout":
                painter.fillRect(r, QColor(255, 255, 255, 220))
            w = max(1.0, self.style["width"] * self.scale)
            if t in ("rect", "ellipse") and self.style["fill"]:
                painter.setBrush(QColor.fromRgbF(*self.style["fill"]))
            else:
                painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(c, w) if t in ("rect", "ellipse", "line", "arrow") else QPen(ACCENT, 1, Qt.DashLine))
            if t == "ellipse":
                painter.drawEllipse(r)
            elif t in ("line", "arrow"):
                painter.drawLine(d["start"], d["pos"])
            else:
                painter.drawRect(r)
        elif k == "ink" and len(d["points"]) > 1:
            painter.setPen(QPen(c, max(1.0, self.style["width"] * self.scale), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            path = QPainterPath(d["points"][0])
            for p in d["points"][1:]:
                path.lineTo(p)
            painter.drawPath(path)
        elif k == "xform":
            r = d["cur"]
            if d.get("img") is not None:
                painter.drawPixmap(r, d["img"], QRectF(d["img"].rect()))
            self._draw_selection(painter, r, handles=True)

    def _on_model_changed(self, structural):
        pages = self.model.last_pages          # pages this change touched (None = all / unknown)
        self._bg.clear()
        self._bg_wait.clear()
        if structural or pages is None:
            self._preview.clear()
            self._bases.clear()
            self._ovcache.clear()
            self._content_edit_v.clear()
        if self.editor is not None and not structural:
            self.relayout()                    # closes the on-page editor, as before (cheap: geometry is cached)
        if structural or pages is None:
            self._words.clear()
            self._links.clear()
            self._failed.clear()
        else:
            for p in pages:
                self._words.pop(p, None)
                self._links.pop(p, None)
        if structural:
            self._clear_cache()
            self._sizes = None
            self._requested.clear()
            self.hits = []
            self.sel = None
            self.annot_selected.emit(None)
            self.clear_selection()
            self.relayout()
        else:
            if self.sel:
                self._refresh_sel()
            self.canvas.update()

    # ================= helpers =================
    def _page(self, i):
        return self.model.doc[i]

    def words(self, i):
        if i not in self._words:
            self._words[i] = ops.page_words(self._page(i))
        return self._words[i]

    def links(self, i):
        if i not in self._links:
            self._links[i] = self._page(i).get_links()
        return self._links[i]

    def _annot_rect(self, i, xref):
        try:
            a_info = annots.info(self._page(i), xref)
            return a_info["rect"] if a_info else None
        except Exception:
            return None

    def _nearest_word(self, i, pt):
        ws = self.words(i)
        if not ws:
            return None
        best, bd = None, 1e18
        for idx, w in enumerate(ws):
            r = pymupdf.Rect(w[:4])
            if r.contains(pt):
                return idx
            dx = max(r.x0 - pt.x, 0, pt.x - r.x1)
            dy = max(r.y0 - pt.y, 0, pt.y - r.y1)
            d = dx * dx + dy * dy * 4
            if d < bd:
                best, bd = idx, d
        return best

    def has_selection(self):
        return bool(self.sel_words)

    def selected_text(self):
        return ops.selection_text(self.sel_words)

    def copy_selection(self):
        if self.sel_words:
            QGuiApplication.clipboard().setText(self.selected_text())
            self.message.emit("Copied text")

    def clear_selection(self):
        self.sel_words, self.sel_page = [], None
        self.selection_changed.emit(False)
        if self.sel:
            self.select_annot(None)
        self.canvas.update()

    def select_all_on_page(self):
        i = self._current
        self.sel_page, self.sel_words = i, list(self.words(i))
        self.selection_changed.emit(bool(self.sel_words))
        self.canvas.update()

    # ---------- object selection ----------
    def select_annot(self, i, xref=None):
        if i is None or xref is None:
            self.sel = None
            self.annot_selected.emit(None)
        else:
            self.sel = {"page": i, "xref": xref}
            self.sel_words, self.sel_page = [], None
            self._refresh_sel()
            if self.model.renderer.active:
                self._prefetch_without(i, xref)
        self.canvas.update()

    def _refresh_sel(self):
        inf = annots.info(self._page(self.sel["page"]), self.sel["xref"])
        if inf is None:
            self.sel = None
            self.annot_selected.emit(None)
            return
        self.sel["info"] = inf
        self.annot_selected.emit(inf)

    def delete_selected_annot(self):
        if not self.sel:
            return
        i, xref = self.sel["page"], self.sel["xref"]

        def fn(d):
            page = d[i]
            a = annots.get(page, xref)
            if a is not None:
                page.delete_annot(a)
        self.sel = None
        self._edit_page(i, fn, early=self._cached_without(i, xref) if self.model.renderer.active else None)
        self.annot_selected.emit(None)

    def duplicate_selected(self):
        if not self.sel:
            return
        i, xref = self.sel["page"], self.sel["xref"]
        new = self._edit_page(i, lambda d: annots.duplicate(d[i], xref))
        if new:
            self.select_annot(i, new)
        else:
            self.message.emit("This kind of object can't be duplicated")

    def restyle_selected(self, **kw):
        """Apply style changes to the selected object (keys: stroke, fill, width, opacity, fontsize, text_color)."""
        if not self.sel:
            return
        i, xref = self.sel["page"], self.sel["xref"]

        def fn(d):
            nx = annots.restyle(d[i], xref, **kw)
            return nx or xref
        new = self._edit_page(i, fn)
        if new != xref:
            self.select_annot(i, new)

    def restyle_text_selected(self, **kw):
        """Font changes for the selected text box: font, bold, italic, size, color."""
        if not self.sel or not (self.sel.get("info") or {}).get("is_text"):
            return
        i, xref = self.sel["page"], self.sel["xref"]
        new = self._edit_page(i, lambda d: annots.restyle_text(d[i], xref, **kw))
        if new != xref:
            self.select_annot(i, new)

    def editor_set(self, **kw):
        if self.editor:
            self.editor.set_spec(**kw)

    def nudge(self, dx, dy):
        if not self.sel or not self.sel.get("info", {}).get("movable"):
            return
        i, xref = self.sel["page"], self.sel["xref"]
        new = self._edit_page(i, lambda d: annots.move(d[i], xref, dx, dy), coalesce=("nudge", i))
        self.select_annot(i, new)

    def set_tool(self, tool):
        if self.editor:
            self.editor.finish()
        self.tool = tool
        self._drag = None
        cursors = {SELECT: Qt.ArrowCursor, HAND: Qt.OpenHandCursor, INK: Qt.CrossCursor,
                   "edittext": Qt.IBeamCursor, "textbox": Qt.IBeamCursor, "note": Qt.PointingHandCursor,
                   "signature": Qt.PointingHandCursor, "image": Qt.PointingHandCursor}
        self.canvas.setCursor(cursors.get(tool, Qt.IBeamCursor if tool in MARKUP else Qt.CrossCursor))
        hints = {
            "edittext": "Click any text in the PDF to change it",
            "textbox": "Click where you want to type",
            "note": "Click to place a note",
            "signature": "Click where the signature should go",
            "image": "Click where the image should go",
            "redact": "Drag over content to permanently remove it",
            "whiteout": "Drag to cover content with white",
            "rect": "Drag to draw (hold Shift for a square)",
            "ellipse": "Drag to draw (hold Shift for a circle)",
            "line": "Drag to draw (hold Shift to snap to 45°)",
            "arrow": "Drag to draw (hold Shift to snap to 45°)",
            INK: "Draw freehand",
        }
        if tool in MARKUP:
            self.message.emit(f"Select text to {tool}")
        elif tool in hints:
            self.message.emit(hints[tool])

    def _finish_tool(self):
        if self.tool not in STICKY and self.tool != SELECT:
            self.tool_done.emit()

    # ================= keyboard =================
    def on_key(self, e) -> bool:
        if self.editor:
            return False
        k, mod = e.key(), e.modifiers()
        if e.matches(QKeySequence.Copy):
            self.copy_selection()
            return True
        if e.matches(QKeySequence.SelectAll):
            self.select_all_on_page()
            return True
        if k == Qt.Key_Escape:
            if self.tool != SELECT:
                self.tool_done.emit()
            self.clear_selection()
            return True
        if not self.sel:
            return False
        if k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected_annot()
            return True
        if k == Qt.Key_D and mod & Qt.ControlModifier:
            self.duplicate_selected()
            return True
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self.edit_selected_text()
            return True
        step = 10 if mod & Qt.ShiftModifier else 1
        moves = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}
        if k in moves:
            # arrows are in screen directions; convert to unrotated page space
            i = self.sel["page"]
            dx, dy = moves[k]
            v = pymupdf.Point(dx, dy) * self._pages[i]["derot"] - pymupdf.Point(0, 0) * self._pages[i]["derot"]
            self.nudge(v.x, v.y)
            return True
        return False

    # ================= mouse =================
    def _handle_at(self, pos):
        wr = self._sel_wrect()
        if not wr or not self.sel.get("info", {}).get("movable"):
            return None
        for idx, h in enumerate(self._handles(wr)):
            if h.adjusted(-4, -4, 4, 4).contains(pos):
                return idx
        return None

    def on_press(self, e):
        pos = e.position()
        if self.editor:
            self.editor.finish()
            return
        self.canvas.setFocus()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self.tool == HAND):
            self._drag = {"kind": "pan", "start": e.globalPosition(),
                          "h": self.horizontalScrollBar().value(), "v": self.verticalScrollBar().value()}
            self.canvas.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton:
            return
        # resize handle of the current selection (works whatever tool is active)
        h = self._handle_at(pos) if self.sel else None
        if h is not None:
            self._start_xform(self.sel["page"], self.sel["xref"], pos, h)
            return
        i = self.page_at(pos)
        if i is None:
            self.clear_selection()
            return
        pt = self.to_pdf(i, pos)
        t = self.tool
        if t == SELECT:
            page = self._page(i)
            xref = annots.at(page, pt)
            if xref is not None:
                if not self.sel or self.sel["xref"] != xref:
                    self.select_annot(i, xref)
                if self.sel and self.sel.get("info", {}).get("movable"):
                    self._start_xform(i, xref, pos, None)
                return
            for wdg in page.widgets():
                if pymupdf.Rect(wdg.rect).contains(pt):
                    self._fill_widget(i, wdg.xref)
                    return
            for ln in self.links(i):
                if pymupdf.Rect(ln["from"]).contains(pt):
                    self._follow_link(ln)
                    return
            if self.sel:
                self.select_annot(None)
        if t == SELECT or t in MARKUP:
            self._drag = {"kind": "text", "page": i, "anchor": self._nearest_word(i, pt), "start": pos}
            self.sel_words, self.sel_page = [], i
            self.canvas.update()
        elif t == INK:
            self._drag = {"kind": "ink", "page": i, "points": [pos], "pdf": [pt]}
        elif t in BAND_TOOLS:
            self._drag = {"kind": "band", "tool": t, "page": i, "start": pos, "pos": pos}
        elif t in CLICK_TOOLS:
            self._drag = {"kind": "click", "page": i, "start": pos}

    def _start_xform(self, i, xref, pos, handle):
        if self.model.renderer.active:
            self._prefetch_without(i, xref)       # no-op if already prepared
        wr = self.to_widget_rect(i, self._annot_rect(i, xref))
        self._drag = {"kind": "xform", "page": i, "xref": xref, "start": pos, "handle": handle,
                      "orig": QRectF(wr), "cur": QRectF(wr), "moved": False, "img": None}

    def _begin_live_preview(self, d):
        """First real movement of a drag: snapshot the object's look and the page without it."""
        d["img"] = self._crop(d["page"], d["orig"])
        bg = self._background_without(d["page"], d["xref"])
        if bg is not None:
            self._bg[d["page"]] = bg

    def on_move(self, e):
        pos = e.position()
        d = self._drag
        if not d:
            self._hover(pos)
            return
        k = d["kind"]
        if k == "pan":
            delta = e.globalPosition() - d["start"]
            self.horizontalScrollBar().setValue(int(d["h"] - delta.x()))
            self.verticalScrollBar().setValue(int(d["v"] - delta.y()))
        elif k == "text":
            i = d["page"]
            if d["anchor"] is None or (pos - d["start"]).manhattanLength() < 4:
                return
            idx = self._nearest_word(i, self.to_pdf(i, pos))
            if idx is not None:
                a, b = sorted((d["anchor"], idx))
                self.sel_words = self.words(i)[a:b + 1]
                self.canvas.update()
        elif k == "ink":
            pos = self._clamp(d["page"], pos)
            d["points"].append(pos)
            d["pdf"].append(self.to_pdf(d["page"], pos))
            self.canvas.update()
        elif k == "band":
            pos = self._clamp(d["page"], pos)
            if e.modifiers() & Qt.ShiftModifier:
                pos = self._constrain(d["tool"], d["start"], pos)
            d["pos"] = pos
            self.canvas.update()
        elif k == "xform":
            if not d["moved"]:
                if (pos - d["start"]).manhattanLength() < 3:
                    return
                d["moved"] = True
                self._begin_live_preview(d)
            d["cur"] = self._xform_rect(d, pos, bool(e.modifiers() & Qt.ShiftModifier))
            self.canvas.update()

    @staticmethod
    def _constrain(tool, start, pos):
        dx, dy = pos.x() - start.x(), pos.y() - start.y()
        if tool in ("rect", "ellipse"):
            s = max(abs(dx), abs(dy))
            return QPointF(start.x() + (s if dx >= 0 else -s), start.y() + (s if dy >= 0 else -s))
        if tool in ("line", "arrow"):
            if abs(dx) > 2 * abs(dy):
                return QPointF(pos.x(), start.y())
            if abs(dy) > 2 * abs(dx):
                return QPointF(start.x(), pos.y())
            s = max(abs(dx), abs(dy))
            return QPointF(start.x() + (s if dx >= 0 else -s), start.y() + (s if dy >= 0 else -s))
        return pos

    @staticmethod
    def _xform_rect(d, pos, keep_aspect):
        o = d["orig"]
        delta = pos - d["start"]
        if d["handle"] is None:
            return o.translated(delta)
        l, t, r, b = HANDLE_EDGES[d["handle"]]
        x0, y0, x1, y1 = o.left(), o.top(), o.right(), o.bottom()
        x0 += delta.x() * l
        y0 += delta.y() * t
        x1 += delta.x() * r
        y1 += delta.y() * b
        if keep_aspect and o.height() > 0 and (l or r) and (t or b):
            ratio = o.width() / o.height()
            w = abs(x1 - x0)
            h = w / ratio
            if t:
                y0 = y1 - h
            else:
                y1 = y0 + h
        rect = QRectF(QPointF(min(x0, x1), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1)))
        if rect.width() < 6:
            rect.setWidth(6)
        if rect.height() < 6:
            rect.setHeight(6)
        return rect

    def _hover(self, pos):
        h = self._handle_at(pos) if self.sel else None
        if h is not None:
            self.canvas.setCursor(HANDLE_CURSORS[h])
            return
        if self.tool != SELECT:
            self.set_cursor_for_tool()
            return
        i = self.page_at(pos)
        cursor = Qt.ArrowCursor
        if i is not None:
            pt = self.to_pdf(i, pos)
            page = self._page(i)
            xref = annots.at(page, pt)
            if xref is not None:
                inf = annots.info(page, xref)
                cursor = Qt.SizeAllCursor if inf and inf["movable"] else Qt.PointingHandCursor
            elif any(pymupdf.Rect(ln["from"]).contains(pt) for ln in self.links(i)):
                cursor = Qt.PointingHandCursor
            elif any(pymupdf.Rect(w[:4]).contains(pt) for w in self.words(i)):
                cursor = Qt.IBeamCursor
        self.canvas.setCursor(cursor)

    def set_cursor_for_tool(self):
        cursors = {HAND: Qt.OpenHandCursor, INK: Qt.CrossCursor, "edittext": Qt.IBeamCursor,
                   "textbox": Qt.IBeamCursor, "note": Qt.PointingHandCursor,
                   "signature": Qt.PointingHandCursor, "image": Qt.PointingHandCursor}
        self.canvas.setCursor(cursors.get(self.tool, Qt.IBeamCursor if self.tool in MARKUP else Qt.CrossCursor))

    def on_release(self, e):
        d, self._drag = self._drag, None
        if not d:
            return
        k = d["kind"]
        if k == "pan":
            self.set_cursor_for_tool()
        elif k == "text":
            if (e.position() - d["start"]).manhattanLength() < 4:
                self.sel_words = []
            self.selection_changed.emit(bool(self.sel_words))
            if self.sel_words and self.tool in MARKUP:
                self.apply_markup(self.tool)
            self.canvas.update()
        elif k == "ink":
            pts = [(p.x, p.y) for p in d["pdf"]]
            if len(pts) > 1:
                i, st = d["page"], dict(self.style)

                def fn(doc):
                    a = doc[i].add_ink_annot([pts])
                    annots_style(a, st, fill=False)
                self._edit_page(i, fn)
            self.canvas.update()
        elif k == "xform":
            i = d["page"]
            bg = self._bg.pop(i, None)
            self._bg_wait.pop(i, None)
            if d["moved"]:
                xref = d["xref"]
                c = d["cur"]
                rect = self.band_to_pdf_rect(i, c.topLeft(), c.bottomRight())
                # shown where it was dropped right away (the drag picture, then the exact object)
                early = self._compose_w(i, bg, [(d.get("img"), c)]) if self.model.renderer.active else None
                try:
                    new = self._edit_page(i, lambda doc: annots.transform(doc[i], xref, rect), early=early)
                    self.select_annot(i, new)
                except Exception as ex:  # noqa: BLE001
                    self.message.emit(f"Couldn't move that object ({ex})")
            self.canvas.update()
        elif k == "band":
            self._finish_band(d)
            self.canvas.update()
        elif k == "click":
            self._click_tool(d["page"], d["start"])

    def on_double_click(self, e):
        pos = e.position()
        i = self.page_at(pos)
        if i is None or self.tool not in (SELECT, "edittext"):
            return
        pt = self.to_pdf(i, pos)
        page = self._page(i)
        xref = annots.at(page, pt)
        if xref is not None:
            self.select_annot(i, xref)
            self.edit_selected_text()
            return
        idx = self._nearest_word(i, pt)
        if self.tool == SELECT and idx is not None:
            w = self.words(i)[idx]
            self.sel_page = i
            self.sel_words = [x for x in self.words(i) if (x[5], x[6]) == (w[5], w[6])]
            self.selection_changed.emit(True)
            self.canvas.update()

    # ================= inline text editing =================
    def _open_editor(self, wrect, text, font, color, bg, multiline, on_done, min_w=80, spec=None):
        if self.editor:
            self.editor.finish()

        def done(result, final_spec):
            self._editor_shot = getattr(holder.get("editor"), "snapshot", None)
            self.editor = None
            self.canvas.setFocus()
            on_done(result, final_spec)
            self._editor_shot = None
            self.canvas.update()
            self.annot_selected.emit(self.sel.get("info") if self.sel else None)
        holder = {}
        self.editor = InlineEditor(self.canvas, wrect, text, font, color, bg, multiline, done, min_w,
                                   spec=spec, scale=self.scale)
        holder["editor"] = self.editor
        if spec is not None:
            self.editor_opened.emit(dict(spec))
        self.canvas.update()

    def _edit_with_editor_preview(self, i, base, shot, fn, content=False):
        """An edit made in the inline editor: the typed text stays on screen (the editor's picture)
        while the edit is recorded, then the exact object (or page) follows."""
        early = None
        if self.model.renderer.active and shot is not None:
            early = self._compose_w(i, base, [shot])
        return self._edit_page(i, fn, early=early, content=content)

    def edit_selected_text(self):
        """Type into the selected text box or note."""
        if not self.sel:
            return
        i, xref = self.sel["page"], self.sel["xref"]
        inf = self.sel.get("info") or annots.info(self._page(i), xref)
        if inf is None:
            return
        wr = self.to_widget_rect(i, inf["rect"])
        if inf["is_text"]:
            bg = self._background_without(i, xref)
            if bg is not None:
                self._bg[i] = bg
            spec = dict(inf["spec"])
            original = dict(spec)

            def done(text, final):
                shot = self._editor_shot
                bg = self._bg.pop(i, None)
                self._bg_wait.pop(i, None)
                if text is None:
                    self.canvas.update()
                    return
                if not text.strip():
                    self.delete_selected_annot()
                    return
                changes = {k: final[k] for k in ("font", "bold", "italic", "size", "color")
                           if final.get(k) != original.get(k)}
                if text == original["text"] and not changes:
                    return
                new = self._edit_with_editor_preview(
                    i, bg, shot, lambda d: annots.restyle_text(d[i], xref, text=text, **changes))
                self.select_annot(i, new)
            self._open_editor(wr, spec["text"], qfont_spec(spec, self.scale), spec["color"], spec.get("fill"),
                              True, done, spec=spec)
        else:
            # notes and other objects: edit their comment in a little yellow card next to them
            font = QFont()
            font.setPixelSize(13)
            card = QRectF(wr.right() + 6, wr.top(), 220, 60)

            def done(text, _spec):
                if text is not None:
                    self._edit_page(i, lambda d: annots.set_text(d[i], xref, text))
            self._open_editor(card, inf["content"], font, (0.1, 0.1, 0.1), (1.0, 0.96, 0.7), True, done, 220)
            self.message.emit("Type your comment — click away or Ctrl+Enter to finish")

    def _edit_pdf_line(self, i, line):
        """Edit a line of the PDF's own text right where it is."""
        wr = self.to_widget_rect(i, line["bbox"])
        b14 = ops.base14_for(line["font"], line["flags"])
        bold, italic = ops.line_style(line)
        color = ops.int_to_rgb(line["color"])
        spec = {"font": fonts.ORIGINAL, "base14": b14, "bold": bold, "italic": italic,
                "size": line["size"], "color": color}
        original = dict(spec, text=line["text"])
        bg = (0.16, 0.16, 0.16) if self.night else (1, 1, 1)
        shown = tuple(1 - c for c in color) if self.night else color

        def done(text, final):
            if text is None:
                return
            same_style = all(final.get(k) == original.get(k) for k in ("font", "bold", "italic", "size", "color"))
            if text == original["text"] and same_style:
                return
            self._edit_with_editor_preview(i, self._display_pixmap(i), self._editor_shot, lambda d: ops.replace_line(
                d[i], line, text.replace("\n", " "), final["size"], final["color"],
                font=final["font"], bold=final["bold"], italic=final["italic"]), content=True)
            self.message.emit("Text updated (Ctrl+Z to undo)")
        self._open_editor(wr, line["text"], qfont_spec(spec, self.scale), shown, bg, False, done,
                          min_w=int(wr.width()) + 4, spec=spec)
        self.message.emit("Editing text — Enter to apply, Esc to cancel")

    # ================= tool actions =================
    def _finish_band(self, d):
        i, t = d["page"], d["tool"]
        if (d["pos"] - d["start"]).manhattanLength() < 6:
            return
        rect = self.band_to_pdf_rect(i, d["start"], d["pos"])
        st = dict(self.style)
        new = None
        if t == "rect":
            new = self._edit_page(i, lambda doc: annots_style(doc[i].add_rect_annot(rect), st).xref)
        elif t == "ellipse":
            new = self._edit_page(i, lambda doc: annots_style(doc[i].add_circle_annot(rect), st).xref)
        elif t in ("line", "arrow"):
            p0, p1 = self.to_pdf(i, d["start"]), self.to_pdf(i, d["pos"])

            def fn(doc):
                a = doc[i].add_line_annot(p0, p1)
                if t == "arrow":
                    a.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_CLOSED_ARROW)
                    a.set_colors(stroke=st["stroke"], fill=st["stroke"])
                    a.set_border(width=st["width"])
                    if st["opacity"] < 1:
                        a.set_opacity(st["opacity"])
                    a.update()
                    return a.xref
                return annots_style(a, st, fill=False).xref
            new = self._edit_page(i, fn)
        elif t == "redact":
            if QMessageBox.question(self, "Redact", "Permanently remove everything inside this area?\n"
                                    "Text, images and graphics under it are deleted, not just covered.") \
                    == QMessageBox.Yes:
                self._edit_page(i, lambda doc: ops.redact(doc[i], rect), content=True)
        elif t == "whiteout":
            self._edit_page(i, lambda doc: ops.whiteout(doc[i], rect), content=True)
        if new:
            self.select_annot(i, new)
        self._finish_tool()

    def _click_tool(self, i, pos):
        pt = self.to_pdf(i, pos)
        t = self.tool
        if t == "textbox":
            self._new_text_box(i, pos)
        elif t == "note":
            self._new_note(i, pt)
        elif t == "edittext":
            line = ops.line_at(self._page(i), pt)
            if not line or not line["text"].strip():
                self.message.emit("No text there. Use Add Text to type somewhere new.")
                return
            self._edit_pdf_line(i, line)
        elif t == "signature":
            png = load_signature()
            if png is None:
                if not SignatureDialog(self).exec():
                    return
                png = load_signature()
                if png is None:
                    return
            self._place_image(i, pt, png, 160)
        elif t == "image":
            path, _ = QFileDialog.getOpenFileName(self, "Choose image", "",
                                                  "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)")
            if path:
                img = QImage(path)
                if img.isNull():
                    self.message.emit("Couldn't read that image")
                    return
                from PySide6.QtCore import QBuffer, QIODevice
                buf = QBuffer()
                buf.open(QIODevice.WriteOnly)
                img.save(buf, "PNG")
                self._place_image(i, pt, bytes(buf.data()), 220)

    def _place_image(self, i, pt, png, width):
        img = QImage.fromData(png)
        w = float(width)
        h = w * img.height() / max(img.width(), 1)
        page_rect = self._page(i).rect
        if w > page_rect.width * 0.9:
            w, h = page_rect.width * 0.9, page_rect.width * 0.9 * h / w
        q = pymupdf.Point(pt) * self._pages[i]["rot"]
        rect = pymupdf.Rect(q.x - w / 2, q.y - h / 2, q.x + w / 2, q.y + h / 2) * self._pages[i]["derot"]
        rect.normalize()
        new = self._edit_page(i, lambda doc: annots.add_image_stamp(doc[i], rect, png))
        self.select_annot(i, new)
        self.message.emit("Drag to move, pull a corner to resize (Shift keeps proportions)")
        self._finish_tool()

    def _new_text_box(self, i, pos):
        st = dict(self.style)
        spec = {"font": fonts.nearest_builtin(st["font"]), "bold": st["bold"], "italic": st["italic"],
                "size": st["fontsize"], "color": st["text_color"], "fill": st["fill"]}
        size = spec["size"]
        wr = QRectF(pos.x(), pos.y() - size * self.scale * 0.6, 40, size * self.scale * 1.3)

        def done(text, final):
            if not text or not text.strip():
                return
            tl = self.to_pdf(i, QPointF(wr.left(), wr.top()))
            final = dict(final, font=fonts.nearest_builtin(final.get("font")))
            new = self._edit_with_editor_preview(
                i, self._display_pixmap(i), self._editor_shot,
                lambda doc: annots.add_text_box(doc[i], tl, text, final, opacity=st["opacity"]))
            self.select_annot(i, new)
        self._finish_tool()
        self._open_editor(wr, "", qfont_spec(spec, self.scale), spec["color"], spec["fill"], True, done,
                          min_w=60, spec=spec)
        self.message.emit("Type your text — click away or Ctrl+Enter to finish")

    def _new_note(self, i, pt):
        wr = self.to_widget_rect(i, pymupdf.Rect(pt.x, pt.y, pt.x + 20, pt.y + 20))
        color = self.style["highlight"]
        font = QFont()
        font.setPixelSize(13)
        card = QRectF(wr.right() + 6, wr.top(), 220, 60)

        def done(text, _spec):
            if not text or not text.strip():
                return

            def fn(doc):
                a = doc[i].add_text_annot(pt, text, icon="Note")
                a.set_colors(stroke=color)
                a.update()
                return a.xref
            self.select_annot(i, self._edit_page(i, fn))
        self._finish_tool()
        self._open_editor(card, "", font, (0.1, 0.1, 0.1), (1.0, 0.96, 0.7), True, done, 220)
        self.message.emit("Type your note — click away or Ctrl+Enter to finish")

    def apply_markup(self, kind):
        if not self.sel_words:
            return
        i, rects = self.sel_page, ops.merge_line_rects(self.sel_words)
        color = self.style["highlight"] if kind == "highlight" else self.style["stroke"]
        self._edit_page(i, lambda d: ops.add_markup(d[i], kind, rects, color))
        self.model.marks_made += 1
        self.sel_words, self.sel_page = [], None
        self.selection_changed.emit(False)
        self.canvas.update()

    def _follow_link(self, ln):
        kind = ln.get("kind")
        if kind == pymupdf.LINK_GOTO:
            to = ln.get("to")
            self.go_to_page(ln["page"], pymupdf.Rect(to.x, to.y, to.x + 1, to.y + 1) if to else None)
        elif kind == pymupdf.LINK_URI and ln.get("uri"):
            if QMessageBox.question(self, "Open link", f"Open this link?\n\n{ln['uri']}") == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl(ln["uri"]))
        elif kind == pymupdf.LINK_NAMED and ln.get("page", -1) >= 0:
            self.go_to_page(ln["page"])

    def _is_signed(self, name) -> bool:
        try:
            return any(s["field"] == name for s in self._signatures())
        except Exception:  # noqa: BLE001 - no signing support installed: treat as not signed
            return False

    def _signatures(self):
        from dahon import sign
        if not sign.available():
            return []
        return sign.signatures(*self.model.signature_bytes())

    def _show_signature(self, name):
        try:
            info = next((s for s in self._signatures() if s["field"] == name), None)
        except Exception as e:  # noqa: BLE001
            info = {"summary": f"This signature can't be checked: {e}"}
        if info is None:
            self.message.emit("This signature field is signed, but the signature can't be read.")
            return
        extra = []
        if info.get("reason"):
            extra.append(f"Reason: {info['reason']}")
        if info.get("location"):
            extra.append(f"Place: {info['location']}")
        QMessageBox.information(self, "Signature", info["summary"] + ("\n\n" + "\n".join(extra) if extra else ""))

    def _fill_widget(self, i, xref):
        page = self._page(i)
        wdg = next((w for w in page.widgets() if w.xref == xref), None)
        if wdg is None:
            return

        def setter(val_fn):
            def fn(doc):
                for w in doc[i].widgets():
                    if w.xref == xref:
                        w.field_value = val_fn(w)
                        w.update()
            return fn
        ft = wdg.field_type
        if ft == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
            off = wdg.field_value in (False, "Off", "")
            self.model.edit(setter(lambda w: (w.on_state() or True) if off else False))
        elif ft == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
            self.model.edit(setter(lambda w: w.on_state() or True))
        elif ft == pymupdf.PDF_WIDGET_TYPE_TEXT:
            # type straight into the field
            wr = self.to_widget_rect(i, wdg.rect)
            size = wdg.text_fontsize or 11
            font = qfont_for("helv", (size if size > 0 else 11) * self.scale)
            multiline = bool(wdg.field_flags & 4096)

            def done(text, _spec):
                if text is not None and text != (wdg_value or ""):
                    self.model.edit(setter(lambda w: text))
            wdg_value = str(wdg.field_value or "")
            self._open_editor(wr, wdg_value, font, (0, 0, 0), (0.92, 0.95, 1.0), multiline, done,
                              min_w=int(wr.width()))
        elif ft in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX):
            dlg = FormFieldDialog(self, wdg)
            if dlg.exec():
                val = dlg.value()
                self.model.edit(setter(lambda w: val))
        elif ft == pymupdf.PDF_WIDGET_TYPE_SIGNATURE:
            if wdg.field_value or self._is_signed(wdg.field_name):
                self._show_signature(wdg.field_name)
            else:
                self.sign_field.emit(wdg.field_name)

    # ================= context menu =================
    def on_context_menu(self, e):
        pos = QPointF(e.pos())
        i = self.page_at(pos)
        if i is not None and not self.sel_words:
            xref = annots.at(self._page(i), self.to_pdf(i, pos))
            if xref is not None:
                self.select_annot(i, xref)
        m = QMenu(self)
        if self.sel_words:
            m.addAction("Copy", self.copy_selection)
            m.addAction("Highlight", lambda: self.apply_markup("highlight"))
            m.addAction("Underline", lambda: self.apply_markup("underline"))
            m.addAction("Strikethrough", lambda: self.apply_markup("strike"))
            m.addSeparator()
        if self.sel:
            inf = self.sel.get("info") or {}
            m.addAction("Edit Text" if inf.get("is_text") else "Edit Comment…", self.edit_selected_text)
            m.addAction("Duplicate\tCtrl+D", self.duplicate_selected)
            m.addAction("Delete\tDel", self.delete_selected_annot)
            m.addSeparator()
        if i is not None:
            line = ops.line_at(self._page(i), self.to_pdf(i, pos))
            if line and line["text"].strip():
                m.addAction("Edit This Text", lambda: self._edit_pdf_line(i, line))
        m.addAction("Select All on Page", self.select_all_on_page)
        m.exec(e.globalPos())

    # ================= search =================
    def search(self, text: str, case=False):
        self.hits = []
        self.hit_idx = -1
        if text:
            for i in range(self.model.page_count):
                page = self._page(i)
                for r in page.search_for(text):
                    if case and text not in page.get_textbox(r + (-1, -1, 1, 1)):
                        continue
                    self.hits.append((i, r))
        self.canvas.update()
        if self.hits:
            start = next((k for k, (p, _) in enumerate(self.hits) if p >= self._current), 0)
            self.hit_idx = start - 1
            self.next_hit()
        return len(self.hits)

    def next_hit(self, step=1):
        if not self.hits:
            return
        self.hit_idx = (self.hit_idx + step) % len(self.hits)
        pno, rect = self.hits[self.hit_idx]
        self.go_to_page(pno, rect)
        self.canvas.update()
        self.message.emit(f"Match {self.hit_idx + 1} of {len(self.hits)}")

    def clear_search(self):
        self.hits, self.hit_idx = [], -1
        self.canvas.update()

    def set_night(self, on: bool):
        self.night = on
        self.canvas.update()


def annots_style(a, st, fill=True):
    a.set_colors(stroke=st["stroke"], fill=st["fill"] if fill else None)
    a.set_border(width=st["width"])
    if st["opacity"] < 1:
        a.set_opacity(st["opacity"])
    a.update()
    return a
