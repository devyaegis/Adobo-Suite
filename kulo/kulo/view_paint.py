"""DocView's painting: pages, selection handles, search hits and live drag previews; model-change refresh."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import ops
from .view_common import HANDLE, ACCENT


class PaintMixin:
    """Painting the canvas for DocView."""

    def paint(self, w: QWidget, clip):
        painter = QPainter(w)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        dark = self.palette().window().color().lightness() < 128
        canvas = QGuiApplication.instance().property("adobo_canvas")   # the theme's desk colour (app.apply_theme)
        painter.fillRect(clip, QColor(canvas) if canvas else QColor("#1e1f22") if dark else QColor("#d9dbe0"))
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
            self._paint_ghost(painter)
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
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.setCompositionMode(d.get("mode", QPainter.CompositionMode_SourceOver))
                painter.drawPixmap(r, d["img"], QRectF(d["img"].rect()))
                painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            self._draw_selection(painter, r, handles=True)

    def _paint_ghost(self, painter):
        """Sign tool: the exact box a click would fill; after the pointer rests, the signature in it."""
        g = self._ghost
        if not g or self.tool != "signature":
            return
        wr = self.to_widget_rect(g["page"], g["rect"])
        painter.setRenderHint(QPainter.Antialiasing)
        if g["show"]:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.setOpacity(0.85)
            painter.drawImage(wr, g["img"])
            painter.setOpacity(1.0)
        painter.setBrush(Qt.NoBrush if g["show"] else QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 18))
        painter.setPen(QPen(ACCENT, 1, Qt.DashLine))
        painter.drawRect(wr)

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
            self.clear_search()           # page numbers changed: the results no longer point anywhere
            self.sel = None
            self.annot_selected.emit(None)
            self.clear_selection()
            self.relayout()
        else:
            if self.sel:
                self._refresh_sel()
            self.canvas.update()
