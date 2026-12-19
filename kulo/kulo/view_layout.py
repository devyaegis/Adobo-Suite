"""DocView's page geometry: zoom and fit, single / facing / cover rows, scrolling and page <-> widget coordinates."""
from __future__ import annotations

from bisect import bisect_right

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QPointF, QRectF

from .view_common import GAP, BASE_DPI, LAYOUTS, SINGLE, FACING, COVER


class LayoutMixin:
    """Page layout, zoom and coordinate mapping for DocView."""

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
        self._rows = self._make_rows(len(sizes))
        self._row_of = [0] * len(sizes)
        for r, row in enumerate(self._rows):
            for i in row:
                self._row_of[i] = r
        self._apply_fit(sizes)
        s = self.scale
        self._pages = []
        if self.page_layout == SINGLE:
            maxw = max((w for w, *_ in sizes), default=600) * s
            width = int(maxw + 2 * GAP)
            y = GAP
            for w, h, rot, derot in sizes:
                pw, ph = w * s, h * s
                self._pages.append({"rect": QRectF((width - pw) / 2, y, pw, ph), "rot": rot, "derot": derot})
                y += ph + GAP
        else:
            # spreads: left pages end at the spine, right pages start there, each row top-aligned
            lw, rw = self._side_widths(sizes)
            spine = GAP + lw * s + GAP / 2
            width = int((lw + rw) * s + 3 * GAP)
            y = GAP
            self._pages = [None] * len(sizes)
            for row in self._rows:
                rowh = 0.0
                for i in row:
                    w, h, rot, derot = sizes[i]
                    pw, ph = w * s, h * s
                    x = spine - GAP / 2 - pw if self._is_left(i) else spine + GAP / 2
                    self._pages[i] = {"rect": QRectF(x, y, pw, ph), "rot": rot, "derot": derot}
                    rowh = max(rowh, ph)
                y += rowh + GAP
        self.canvas.resize(max(width, self.viewport().width()), int(y))
        if self.canvas.width() > width:
            dx = (self.canvas.width() - width) / 2
            for p in self._pages:
                p["rect"].translate(dx, 0)
        self._tops = [p["rect"].top() for p in self._pages]
        if anchor:
            self._restore_position(anchor)
        self.canvas.update()

    def _make_rows(self, n: int) -> list:
        if self.page_layout == FACING:
            return [list(range(i, min(i + 2, n))) for i in range(0, n, 2)]
        if self.page_layout == COVER:
            return ([[0]] if n else []) + [list(range(i, min(i + 2, n))) for i in range(1, n, 2)]
        return [[i] for i in range(n)]

    def _is_left(self, i: int) -> bool:
        """In a spread, is page i on the left of the spine? (A cover sits on the right, as in a book.)"""
        return i % 2 == (1 if self.page_layout == COVER else 0)

    def _side_widths(self, sizes) -> tuple:
        """The widest left page and the widest right page (pt): the spread's two halves."""
        lw = max((sz[0] for i, sz in enumerate(sizes) if self._is_left(i)), default=0)
        rw = max((sz[0] for i, sz in enumerate(sizes) if not self._is_left(i)), default=0)
        return (lw or rw or 600), (rw or lw or 600)

    def set_page_layout(self, layout: str):
        """Single page, two pages (facing), or two pages with the first one alone (cover). Remembered."""
        if layout not in LAYOUTS or layout == self.page_layout:
            return
        self.page_layout = layout
        if self.settings is not None:
            self.settings.setValue("page_layout", layout)
        keep = self._current
        self.relayout(keep_position=False)
        self.go_to_page(keep)
        self.layout_changed.emit(layout)

    def row_pages(self, i: int) -> list:
        """The pages shown next to page i (its spread), i included."""
        return list(self._rows[self._row_of[i]]) if 0 <= i < len(self._row_of) else [i]

    def _apply_fit(self, sizes):
        if not self.fit or not sizes:
            return
        vw = self.viewport().width() - 2 * GAP - 4
        vh = self.viewport().height() - 2 * GAP
        cur = min(self._current, len(sizes) - 1)
        h = sizes[cur][1]
        maxw = max(sz[0] for sz in sizes)
        if self.page_layout != SINGLE:
            lw, rw = self._side_widths(sizes)
            maxw = lw + rw
            vw -= GAP
            if self._rows:
                h = max(sizes[i][1] for i in self._rows[self._row_of[cur]])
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
        for row in self._rows:
            if max(self._pages[i]["rect"].bottom() for i in row) + GAP / 2 >= y:
                if self._current not in row:     # within a spread, the page last gone to stays current
                    self._current = row[0]
                    self.page_changed.emit(row[0])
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
        else:
            self._show_across(r)
        self.verticalScrollBar().setValue(int(y))
        self._current = i
        self.page_changed.emit(i)

    def _show_across(self, r: QRectF):
        """Scroll sideways, as little as needed, so page rect r is in view (zoomed in, a spread's right page can
        sit past the viewport's edge); a page wider than the view shows from its left edge."""
        bar, vw = self.horizontalScrollBar(), self.viewport().width()
        left, right, x = r.left() - GAP, r.right() + GAP, bar.value()
        if left >= x and right <= x + vw:
            return
        bar.setValue(int(left if right - left > vw or left < x else right - vw))

    def next_page(self):
        """The next page, or in two-page layouts the next spread (on the last spread: stay where you are)."""
        if self._rows and self.page_layout != SINGLE:
            r = self._row_of[min(self._current, len(self._row_of) - 1)]
            if r + 1 < len(self._rows):
                self.go_to_page(self._rows[r + 1][0])
        else:
            self.go_to_page(self._current + 1)

    def prev_page(self):
        if self._rows and self.page_layout != SINGLE:
            r = self._row_of[min(self._current, len(self._row_of) - 1)]
            self.go_to_page(self._rows[max(r - 1, 0)][0])
        else:
            self.go_to_page(self._current - 1)

    # ================= coordinates =================
    def page_at(self, pos: QPointF, nearest=False):
        for i, p in enumerate(self._pages):
            if p["rect"].contains(pos):
                return i
        if not nearest or not self._pages:
            return None
        for row in self._rows:      # nearest: the row reaching below pos, and in it the page closest across
            if pos.y() < max(self._pages[i]["rect"].bottom() for i in row) + GAP:
                return min(row, key=lambda i: max(0.0, self._pages[i]["rect"].left() - pos.x(),
                                                  pos.x() - self._pages[i]["rect"].right()))
        return len(self._pages) - 1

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

    def _visible_pages(self, rect: QRectF) -> list[int]:
        """Pages intersecting rect (page rects are sorted top to bottom, so binary search)."""
        a = max(0, bisect_right(self._tops, rect.top()) - 1)
        if a < len(self._row_of):
            a = self._rows[self._row_of[a]][0]      # a spread's pages share a top: start at its first
        out = []
        for i in range(a, len(self._pages)):
            r = self._pages[i]["rect"]
            if r.top() > rect.bottom():
                break
            if r.intersects(rect):
                out.append(i)
        return out
