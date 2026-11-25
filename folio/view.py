"""Continuous-scroll page view with selection, search highlights and editing tools."""
from __future__ import annotations

from collections import OrderedDict

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal, QUrl
from PySide6.QtGui import (QColor, QCursor, QDesktopServices, QGuiApplication, QImage, QKeySequence,
                           QPainter, QPainterPath, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractScrollArea, QFileDialog, QInputDialog, QMenu, QMessageBox,
                               QScrollArea, QWidget)

from . import ops
from .dialogs import EditTextDialog, FormFieldDialog, SignatureDialog, TextBoxDialog, load_signature

GAP = 14
BASE_DPI = 96
CACHE_PAGES = 40

# Tool ids
SELECT, HAND = "select", "hand"
MARKUP = ("highlight", "underline", "strike", "squiggly")
BAND_TOOLS = ("rect", "ellipse", "line", "arrow", "textbox", "image", "redact", "whiteout")
CLICK_TOOLS = ("note", "edittext", "signature")
INK = "ink"


def qrect(r) -> QRectF:
    return QRectF(r.x0, r.y0, r.width, r.height)


class PageCanvas(QWidget):
    def __init__(self, view: "DocView"):
        super().__init__()
        self.v = view
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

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

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.v.zoom_by(1.1 if e.angleDelta().y() > 0 else 1 / 1.1)
            e.accept()
        else:
            e.ignore()

    def contextMenuEvent(self, e):
        self.v.on_context_menu(e)


class DocView(QScrollArea):
    page_changed = Signal(int)
    zoom_changed = Signal(float)
    message = Signal(str)
    selection_changed = Signal(bool)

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
        self.fit = "width"          # "width" | "page" | None
        self.tool = SELECT
        self.night = False
        self.pen_color = (0.9, 0.1, 0.1)
        self.highlight_color = (1.0, 0.85, 0.1)
        self.pen_width = 1.5
        self._cache: OrderedDict = OrderedDict()
        self._words: dict = {}
        self._links: dict = {}
        self._pages = []            # list of dicts: rect(QRectF widget), rot, derot, w, h
        self._current = 0
        # selection & interaction state
        self.sel_page = None
        self.sel_words: list = []
        self.sel_annot = None       # (pno, xref)
        self.hits: list = []        # [(pno, Rect)]
        self.hit_idx = -1
        self._drag = None
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.model.changed.connect(self._on_model_changed)
        QShortcut(QKeySequence.Copy, self, self.copy_selection)
        QShortcut(QKeySequence.SelectAll, self, self.select_all_on_page)
        QShortcut(QKeySequence.Delete, self, self.delete_selected_annot)
        QShortcut(QKeySequence(Qt.Key_Escape), self, self.clear_selection)
        self.relayout()

    # ================= layout =================
    @property
    def scale(self) -> float:
        return self.zoom * BASE_DPI / 72

    def relayout(self, keep_position=True):
        anchor = self._position() if keep_position and self._pages else None
        doc = self.model.doc
        sizes = []
        for i in range(doc.page_count):
            p = doc[i]
            sizes.append((p.rect.width, p.rect.height, p.rotation_matrix, p.derotation_matrix))
        self._apply_fit(sizes)
        s = self.scale
        maxw = max((w for w, *_ in sizes), default=600) * s
        width = int(maxw + 2 * GAP)
        y = GAP
        self._pages = []
        for w, h, rot, derot in sizes:
            pw, ph = w * s, h * s
            x = (width - pw) / 2
            self._pages.append({"rect": QRectF(x, y, pw, ph), "rot": rot, "derot": derot})
            y += ph + GAP
        self.canvas.resize(max(width, self.viewport().width()), int(y))
        if self.canvas.width() > width:  # re-center pages if canvas is wider than content
            dx = (self.canvas.width() - width) / 2
            for p in self._pages:
                p["rect"].translate(dx, 0)
        if anchor:
            self._restore_position(anchor)
        self.canvas.update()

    def _apply_fit(self, sizes):
        if not self.fit or not sizes:
            return
        vw = self.viewport().width() - 2 * GAP - 4
        vh = self.viewport().height() - 2 * GAP
        w, h = sizes[min(self._current, len(sizes) - 1)][:2]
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
        self._cache.clear()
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

    # ================= coordinate transforms =================
    def page_at(self, pos: QPointF, nearest=False):
        for i, p in enumerate(self._pages):
            r = p["rect"]
            if r.contains(pos):
                return i
            if nearest and pos.y() < r.bottom() + GAP:
                return i
        return len(self._pages) - 1 if nearest and self._pages else None

    def to_pdf(self, i, pos: QPointF):
        """Widget point -> unrotated PDF point on page i."""
        p = self._pages[i]
        r = p["rect"]
        pt = pymupdf.Point((pos.x() - r.left()) / self.scale, (pos.y() - r.top()) / self.scale)
        return pt * p["derot"]

    def to_widget_rect(self, i, rect) -> QRectF:
        p = self._pages[i]
        r = (pymupdf.Rect(rect) * p["rot"])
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

    # ================= rendering =================
    def _pixmap(self, i):
        key = i
        dpr = self.devicePixelRatioF()
        stamp = (self.model.revision, round(self.zoom, 4), self.night, dpr)
        hit = self._cache.get(key)
        if hit and hit[0] == stamp:
            self._cache.move_to_end(key)
            return hit[1]
        page = self.model.doc[i]
        s = self.scale * dpr
        pix = page.get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False, annots=True)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        if self.night:
            img.invertPixels()
        qp = QPixmap.fromImage(img)
        qp.setDevicePixelRatio(dpr)
        self._cache[key] = (stamp, qp)
        while len(self._cache) > CACHE_PAGES:
            self._cache.popitem(last=False)
        return qp

    def paint(self, w: QWidget, clip):
        painter = QPainter(w)
        bg = QColor("#1e1f22") if self.palette().window().color().lightness() < 128 else QColor("#d9dbe0")
        painter.fillRect(clip, bg)
        rendered = 0
        deferred = False
        for i, p in enumerate(self._pages):
            r = p["rect"]
            if not r.intersects(QRectF(clip)):
                continue
            painter.fillRect(r.translated(2, 3), QColor(0, 0, 0, 50))
            stamp = (self.model.revision, round(self.zoom, 4), self.night, self.devicePixelRatioF())
            cached = self._cache.get(i)
            if cached and cached[0] == stamp:
                painter.drawPixmap(r.topLeft(), cached[1])
            elif rendered < 3:
                painter.drawPixmap(r.topLeft(), self._pixmap(i))
                rendered += 1
            else:
                painter.fillRect(r, QColor("#2a2a2a") if self.night else Qt.white)
                deferred = True
            self._paint_overlays(painter, i)
        self._paint_drag(painter)
        painter.end()
        if deferred:
            QTimer.singleShot(0, w.update)

    def _paint_overlays(self, painter, i):
        # search hits
        for idx, (pno, rect) in enumerate(self.hits):
            if pno == i:
                cur = idx == self.hit_idx
                painter.fillRect(self.to_widget_rect(i, rect),
                                 QColor(255, 120, 0, 130) if cur else QColor(255, 220, 0, 90))
        # text selection
        if self.sel_page == i and self.sel_words:
            for r in ops.merge_line_rects(self.sel_words):
                painter.fillRect(self.to_widget_rect(i, r), QColor(40, 120, 255, 70))
        # selected annotation
        if self.sel_annot and self.sel_annot[0] == i:
            ar = self._annot_rect(*self.sel_annot)
            if ar:
                pen = QPen(QColor(40, 120, 255), 1.5, Qt.DashLine)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(self.to_widget_rect(i, ar).adjusted(-3, -3, 3, 3))

    def _paint_drag(self, painter):
        d = self._drag
        if not d:
            return
        painter.setRenderHint(QPainter.Antialiasing)
        c = QColor.fromRgbF(*self.pen_color)
        if d["kind"] == "band":
            r = QRectF(d["start"], d["pos"]).normalized()
            if d["tool"] == "redact":
                painter.fillRect(r, QColor(0, 0, 0, 120))
            elif d["tool"] == "whiteout":
                painter.fillRect(r, QColor(255, 255, 255, 200))
            pen = QPen(c if d["tool"] not in ("textbox", "image", "redact", "whiteout") else QColor(40, 120, 255),
                       max(1.0, self.pen_width * self.scale), Qt.SolidLine if d["tool"] in ("rect", "ellipse", "line", "arrow") else Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            if d["tool"] == "ellipse":
                painter.drawEllipse(r)
            elif d["tool"] in ("line", "arrow"):
                painter.drawLine(d["start"], d["pos"])
            else:
                painter.drawRect(r)
        elif d["kind"] == "ink" and len(d["points"]) > 1:
            painter.setPen(QPen(c, max(1.0, self.pen_width * self.scale), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            path = QPainterPath(d["points"][0])
            for p in d["points"][1:]:
                path.lineTo(p)
            painter.drawPath(path)
        elif d["kind"] == "move":
            off = d["pos"] - d["start"]
            painter.setPen(QPen(QColor(40, 120, 255), 1.5, Qt.DashLine))
            painter.drawRect(d["wrect"].translated(off))

    def _on_model_changed(self, structural):
        self._words.clear()
        self._links.clear()
        if structural:
            self._cache.clear()
            self.hits = []
            self.sel_annot = None
            self.clear_selection()
            self.relayout()
        else:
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
        """Rect of annotation xref on page i (or None). Never return Annot objects: they die with their page."""
        try:
            page = self._page(i)
            for a in page.annots():
                if a.xref == xref:
                    return pymupdf.Rect(a.rect)
        except Exception:
            pass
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
            d = dx * dx + dy * dy * 4  # prefer same line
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
        self.sel_annot = None
        self.selection_changed.emit(False)
        self.canvas.update()

    def select_all_on_page(self):
        i = self._current
        self.sel_page, self.sel_words = i, list(self.words(i))
        self.selection_changed.emit(bool(self.sel_words))
        self.canvas.update()

    def apply_markup(self, kind):
        if not self.sel_words:
            return
        i, rects = self.sel_page, ops.merge_line_rects(self.sel_words)
        color = self.highlight_color if kind == "highlight" else self.pen_color
        self.model.edit(lambda d: ops.add_markup(d[i], kind, rects, color))
        self.clear_selection()

    def delete_selected_annot(self):
        if not self.sel_annot:
            return
        i, xref = self.sel_annot

        def fn(d):
            page = d[i]
            for a in page.annots():
                if a.xref == xref:
                    page.delete_annot(a)
                    return
        self.model.edit(fn)
        self.sel_annot = None

    def set_tool(self, tool):
        self.tool = tool
        self._drag = None
        cursors = {SELECT: Qt.IBeamCursor, HAND: Qt.OpenHandCursor, INK: Qt.CrossCursor,
                   "edittext": Qt.IBeamCursor, "note": Qt.PointingHandCursor,
                   "signature": Qt.PointingHandCursor}
        self.canvas.setCursor(cursors.get(tool, Qt.CrossCursor if tool not in MARKUP else Qt.IBeamCursor))
        hints = {
            "edittext": "Click a line of text to edit it",
            "note": "Click to place a sticky note",
            "signature": "Click where the signature should go",
            "textbox": "Drag a box for the text",
            "image": "Drag a box for the image",
            "redact": "Drag over content to permanently remove it",
            "whiteout": "Drag to cover content with white",
            INK: "Draw freehand",
        }
        if tool in MARKUP:
            self.message.emit(f"Select text to {tool}")
        elif tool in hints:
            self.message.emit(hints[tool])

    # ================= mouse =================
    def on_press(self, e):
        self.canvas.setFocus()
        pos = e.position()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self.tool == HAND):
            self._drag = {"kind": "pan", "start": e.globalPosition(),
                          "h": self.horizontalScrollBar().value(), "v": self.verticalScrollBar().value()}
            self.canvas.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton:
            return
        i = self.page_at(pos)
        if i is None:
            self.clear_selection()
            return
        pt = self.to_pdf(i, pos)
        t = self.tool
        if t == SELECT:
            # links first
            for ln in self.links(i):
                if pymupdf.Rect(ln["from"]).contains(pt):
                    self._follow_link(ln)
                    return
            page = self._page(i)
            for wdg in page.widgets():
                if pymupdf.Rect(wdg.rect).contains(pt):
                    self._fill_widget(i, wdg.xref)
                    return
            a = ops.annot_at(page, pt)
            if a is not None:
                if self.sel_annot == (i, a.xref):
                    self._drag = {"kind": "move", "page": i, "xref": a.xref, "start": pos, "pos": pos,
                                  "wrect": self.to_widget_rect(i, a.rect)}
                else:
                    self.sel_words, self.sel_page = [], None
                    self.sel_annot = (i, a.xref)
                    self.message.emit(f"{a.type[1]} annotation selected — Del to delete, drag to move, double-click to edit")
                self.canvas.update()
                return
            self.sel_annot = None
        if t == SELECT or t in MARKUP:
            idx = self._nearest_word(i, pt)
            self._drag = {"kind": "text", "page": i, "anchor": idx, "start": pos}
            self.sel_words, self.sel_page = [], i
            self.canvas.update()
        elif t == INK:
            self._drag = {"kind": "ink", "page": i, "points": [pos], "pdf": [pt]}
        elif t in BAND_TOOLS:
            self._drag = {"kind": "band", "tool": t, "page": i, "start": pos, "pos": pos}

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
            return
        if k == "text":
            i = d["page"]
            if d["anchor"] is None:
                return
            idx = self._nearest_word(i, self.to_pdf(i, pos))
            if idx is None:
                return
            if (pos - d["start"]).manhattanLength() < 4:
                return
            a, b = sorted((d["anchor"], idx))
            self.sel_words = self.words(i)[a:b + 1]
            self.canvas.update()
        elif k == "ink":
            i = d["page"]
            r = self._pages[i]["rect"]
            pos = QPointF(min(max(pos.x(), r.left()), r.right()), min(max(pos.y(), r.top()), r.bottom()))
            d["points"].append(pos)
            d["pdf"].append(self.to_pdf(i, pos))
            self.canvas.update()
        elif k in ("band", "move"):
            if k == "band":
                r = self._pages[d["page"]]["rect"]
                pos = QPointF(min(max(pos.x(), r.left()), r.right()), min(max(pos.y(), r.top()), r.bottom()))
            d["pos"] = pos
            self.canvas.update()

    def _hover(self, pos):
        if self.tool != SELECT:
            return
        i = self.page_at(pos)
        cursor = Qt.ArrowCursor
        if i is not None:
            pt = self.to_pdf(i, pos)
            if any(pymupdf.Rect(ln["from"]).contains(pt) for ln in self.links(i)):
                cursor = Qt.PointingHandCursor
            elif self.words(i) and any(pymupdf.Rect(w[:4]).contains(pt) for w in self.words(i)):
                cursor = Qt.IBeamCursor
        self.canvas.setCursor(cursor)

    def on_release(self, e):
        d, self._drag = self._drag, None
        if not d:
            if e.button() == Qt.LeftButton and self.tool in CLICK_TOOLS:
                self._click_tool(e.position())
            return
        k = d["kind"]
        if k == "pan":
            self.set_tool(self.tool)
            return
        if k == "text":
            moved = (e.position() - d["start"]).manhattanLength() >= 4
            if not moved:
                self.sel_words = []
                if self.tool in CLICK_TOOLS:
                    self._click_tool(e.position())
            self.selection_changed.emit(bool(self.sel_words))
            if self.sel_words and self.tool in MARKUP:
                self.apply_markup(self.tool)
            self.canvas.update()
        elif k == "ink":
            pts = [(p.x, p.y) for p in d["pdf"]]
            if len(pts) > 1:
                i, color, width = d["page"], self.pen_color, self.pen_width

                def fn(doc):
                    a = doc[i].add_ink_annot([pts])
                    ops.style(a, color, width)
                self.model.edit(fn)
            self.canvas.update()
        elif k == "move":
            off = d["pos"] - d["start"]
            if off.manhattanLength() > 2:
                i, xref = d["page"], d["xref"]
                p0, p1 = self.to_pdf(i, d["start"]), self.to_pdf(i, d["pos"])
                dx, dy = p1.x - p0.x, p1.y - p0.y

                def fn(doc):
                    for a in doc[i].annots():
                        if a.xref == xref:
                            r = a.rect
                            a.set_rect(pymupdf.Rect(r.x0 + dx, r.y0 + dy, r.x1 + dx, r.y1 + dy))
                            a.update()
                try:
                    self.model.edit(fn)
                except Exception as ex:
                    self.message.emit(f"This annotation type can't be moved ({ex})")
            self.canvas.update()
        elif k == "band":
            self._finish_band(d)
            self.canvas.update()

    def on_double_click(self, e):
        if self.tool != SELECT:
            return
        pos = e.position()
        i = self.page_at(pos)
        if i is None:
            return
        pt = self.to_pdf(i, pos)
        page = self._page(i)  # keep the page alive while using its annotations
        a = ops.annot_at(page, pt)
        if a is not None and a.type[0] in (pymupdf.PDF_ANNOT_TEXT, pymupdf.PDF_ANNOT_FREE_TEXT,
                                           pymupdf.PDF_ANNOT_HIGHLIGHT, pymupdf.PDF_ANNOT_SQUARE,
                                           pymupdf.PDF_ANNOT_CIRCLE, pymupdf.PDF_ANNOT_INK):
            xref = a.xref
            text, ok = QInputDialog.getMultiLineText(self, "Edit comment", "Text:", a.info.get("content", ""))
            if ok:
                def fn(doc):
                    for an in doc[i].annots():
                        if an.xref == xref:
                            an.set_info(content=text)
                            an.update()
                self.model.edit(fn)
            return
        # double-click on a word selects the line
        idx = self._nearest_word(i, pt)
        if idx is not None:
            w = self.words(i)[idx]
            self.sel_page = i
            self.sel_words = [x for x in self.words(i) if (x[5], x[6]) == (w[5], w[6])]
            self.selection_changed.emit(True)
            self.canvas.update()

    # ================= tool actions =================
    def _finish_band(self, d):
        i, t = d["page"], d["tool"]
        if (d["pos"] - d["start"]).manhattanLength() < 6:
            return
        rect = self.band_to_pdf_rect(i, d["start"], d["pos"])
        color, width = self.pen_color, self.pen_width
        if t == "rect":
            self.model.edit(lambda doc: ops.style(doc[i].add_rect_annot(rect), color, width))
        elif t == "ellipse":
            self.model.edit(lambda doc: ops.style(doc[i].add_circle_annot(rect), color, width))
        elif t in ("line", "arrow"):
            p0, p1 = self.to_pdf(i, d["start"]), self.to_pdf(i, d["pos"])

            def fn(doc):
                a = doc[i].add_line_annot(p0, p1)
                if t == "arrow":
                    a.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_OPEN_ARROW)
                ops.style(a, color, width)
            self.model.edit(fn)
        elif t == "textbox":
            dlg = TextBoxDialog(self, color=self.pen_color)
            if dlg.exec():
                text, size, tcolor = dlg.values()
                if text.strip():
                    rot = self._page(i).rotation
                    self.model.edit(lambda doc: doc[i].add_freetext_annot(
                        rect, text, fontsize=size, fontname="helv", text_color=tcolor, rotate=rot).update())
        elif t == "image":
            path, _ = QFileDialog.getOpenFileName(self, "Choose image", "",
                                                  "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)")
            if path:
                rot = self._page(i).rotation
                self.model.edit(lambda doc: doc[i].insert_image(rect, filename=path, keep_proportion=True,
                                                                rotate=rot))
        elif t == "redact":
            if QMessageBox.question(self, "Redact", "Permanently remove everything inside this area?\n"
                                    "Text, images and graphics under it are deleted, not just covered.") \
                    == QMessageBox.Yes:
                self.model.edit(lambda doc: ops.redact(doc[i], rect))
        elif t == "whiteout":
            self.model.edit(lambda doc: ops.whiteout(doc[i], rect))

    def _click_tool(self, pos):
        i = self.page_at(pos)
        if i is None:
            return
        pt = self.to_pdf(i, pos)
        t = self.tool
        if t == "note":
            text, ok = QInputDialog.getMultiLineText(self, "Sticky note", "Note:")
            if ok and text.strip():
                color = self.highlight_color

                def fn(doc):
                    a = doc[i].add_text_annot(pt, text, icon="Note")
                    a.set_colors(stroke=color)
                    a.update()
                self.model.edit(fn)
        elif t == "edittext":
            line = ops.line_at(self._page(i), pt)
            if not line:
                self.message.emit("No text there. Use the Text box tool to add new text.")
                return
            dlg = EditTextDialog(self, line)
            if dlg.exec():
                text, size, color = dlg.values()
                self.model.edit(lambda doc: ops.replace_line(doc[i], line, text, size, color))
                self.message.emit("Text replaced")
        elif t == "signature":
            png = load_signature()
            if png is None:
                dlg = SignatureDialog(self)
                if not dlg.exec():
                    return
                png = load_signature()
                if png is None:
                    return
            img = QImage.fromData(png)
            w = 160.0
            h = w * img.height() / max(img.width(), 1)
            q = pymupdf.Point(pt) * self._pages[i]["rot"]  # place in visual space, centered on click
            vr = pymupdf.Rect(q.x - w / 2, q.y - h / 2, q.x + w / 2, q.y + h / 2)
            rect = vr * self._pages[i]["derot"]
            rect.normalize()
            rot = self._page(i).rotation
            self.model.edit(lambda doc: doc[i].insert_image(rect, stream=png, keep_proportion=True,
                                                            rotate=rot))
            self.message.emit("Signature placed (Undo with Ctrl+Z)")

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

    def _fill_widget(self, i, xref):
        page = self._page(i)
        wdg = next((w for w in page.widgets() if w.xref == xref), None)
        if wdg is None:
            return
        if wdg.field_type == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
            on = wdg.on_state() or True
            new = False if wdg.field_value not in (False, "Off", "") else on

            def fn(doc):
                for w in doc[i].widgets():
                    if w.xref == xref:
                        w.field_value = new
                        w.update()
            self.model.edit(fn)
            return
        if wdg.field_type == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
            def fn(doc):
                for w in doc[i].widgets():
                    if w.xref == xref:
                        w.field_value = w.on_state() or True
                        w.update()
            self.model.edit(fn)
            return
        if wdg.field_type in (pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
                              pymupdf.PDF_WIDGET_TYPE_LISTBOX):
            dlg = FormFieldDialog(self, wdg)
            if dlg.exec():
                val = dlg.value()

                def fn(doc):
                    for w in doc[i].widgets():
                        if w.xref == xref:
                            w.field_value = val
                            w.update()
                self.model.edit(fn)
        elif wdg.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE:
            self.message.emit("Digital signature fields aren't supported yet. Use the Sign tool to place a signature image.")

    # ================= context menu =================
    def on_context_menu(self, e):
        m = QMenu(self)
        if self.sel_words:
            m.addAction("Copy", self.copy_selection)
            m.addAction("Highlight", lambda: self.apply_markup("highlight"))
            m.addAction("Underline", lambda: self.apply_markup("underline"))
            m.addAction("Strikethrough", lambda: self.apply_markup("strike"))
            m.addSeparator()
        if self.sel_annot:
            m.addAction("Delete annotation", self.delete_selected_annot)
            m.addSeparator()
        m.addAction("Select all on page", self.select_all_on_page)
        m.exec(e.globalPos())

    # ================= search =================
    def search(self, text: str, case=False):
        self.hits = []
        self.hit_idx = -1
        if text:
            for i in range(self.model.page_count):
                for r in self._page(i).search_for(text):
                    if case:
                        found = self._page(i).get_textbox(r + (-1, -1, 1, 1))
                        if text not in found:
                            continue
                    self.hits.append((i, r))
        self.canvas.update()
        if self.hits:
            # start at first hit at/after current page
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
