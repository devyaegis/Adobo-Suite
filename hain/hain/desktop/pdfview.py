"""A light PDF viewer for Hain's reference pane, on Dahon (the suite's PDF reader; no PyMuPDF).

Shows the pages one under another, fitted to the pane's width (Ctrl + wheel zooms), draws them as they scroll into
view, lets you select text by dragging over words, and highlights passages (`hits`). Its interface is the part of
Kulo's viewer that the pane used: page_changed / selection_changed, hits, hit_idx, current_page, sel_page,
sel_words, words(page), go_to_page(), has_selection(), selected_text(), canvas.update(), model.page_count.
"""
from __future__ import annotations

from collections import OrderedDict

try:
    import dahon
except ImportError:  # pragma: no cover - the suite's installer sets Dahon up
    dahon = None
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QScrollArea, QWidget

GAP = 12               # px between pages
MARGIN = 10            # px around the pages
CACHE_PAGES = 12       # drawn pages kept
HIT = QColor(255, 214, 10, 110)
SELECT = QColor(51, 136, 255, 80)


class _Model:
    """The open document: page count, page sizes (as shown) and rotations, and words (read when needed)."""

    def __init__(self, path: str):
        self.path = path
        self.doc = dahon.open(path)
        self.page_count = self.doc.page_count
        self.sizes = [self.doc.page_size(i) for i in range(self.page_count)]
        self._words: dict[int, list] = {}
        self._rot: dict[int, int] = {}

    def words(self, i: int) -> list:
        if i not in self._words:
            self._words[i] = self.doc[i].get_text("words", sort=True)
        return self._words[i]

    def rotation(self, i: int) -> int:
        if i not in self._rot:
            self._rot[i] = self.doc[i].rotation
        return self._rot[i]

    def shown(self, i: int, x: float, y: float) -> tuple[float, float]:
        """A point in word / PDF-text coordinates (the unrotated page) -> where it is on the page as shown."""
        rot = self.rotation(i)
        if not rot:
            return x, y
        w, h = self.sizes[i]
        uw, uh = (h, w) if rot in (90, 270) else (w, h)          # the unrotated page's size
        if rot == 90:
            return uh - y, x
        if rot == 180:
            return uw - x, uh - y
        return y, uw - x                                          # 270

    def shown_rect(self, i: int, r) -> QRectF:
        (ax, ay), (bx, by) = self.shown(i, r[0], r[1]), self.shown(i, r[2], r[3])
        return QRectF(QPointF(min(ax, bx), min(ay, by)), QPointF(max(ax, bx), max(ay, by)))


class _Canvas(QWidget):
    def __init__(self, view: "PdfView"):
        super().__init__()
        self.v = view
        self.setMouseTracking(False)
        self.setCursor(Qt.IBeamCursor)

    def paintEvent(self, e):
        self.v._paint(self, e.rect())

    def mousePressEvent(self, e):
        self.v._press(e.position())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self.v._drag(e.position())

    def mouseReleaseEvent(self, e):
        self.v._release()


class PdfView(QScrollArea):
    page_changed = Signal(int)
    selection_changed = Signal(bool)

    def __init__(self, path: str, settings=None):
        super().__init__()
        self.model = _Model(path)
        self.settings = settings
        self.canvas = _Canvas(self)
        self.setWidget(self.canvas)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignHCenter)
        self.setBackgroundRole(self.backgroundRole())
        self.zoom = None                                   # None: fit the pane's width
        self.hits: list = []                               # [(page, rect), ...] in word coordinates
        self.hit_idx = -1
        self.current_page = 0
        self.sel_page = None
        self.sel_words: list = []                          # the selected words (on page sel_page), in order
        self._anchor = None                                # (page, word index) where the drag started
        self._cache: OrderedDict = OrderedDict()           # (page, scale) -> QPixmap
        self._pending = None                               # (page, rect) to show once the view is laid out
        self._layout()
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    # ---------- layout
    def _scale(self) -> float:
        if self.zoom:
            return self.zoom
        widest = max((w for w, _ in self.model.sizes), default=1)
        return max(0.2, (self.viewport().width() - 2 * MARGIN) / max(widest, 1))

    def _layout(self):
        s = self._scale()
        y, rects = MARGIN, []
        width = 0
        for w, h in self.model.sizes:
            rects.append(QRectF(MARGIN, y, w * s, h * s))
            y += h * s + GAP
            width = max(width, w * s)
        self._rects = rects
        for r in rects:                                    # centre narrower pages
            r.moveLeft(MARGIN + (width - r.width()) / 2)
        self.canvas.resize(int(width + 2 * MARGIN), int(y - GAP + MARGIN))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        pending = getattr(self, "_pending", None)
        if self.zoom is None:                     # fitted to the width: re-fit, and stay on the same spot
            keep = pending or (self.current_page, None)
            self._layout()
            self._scroll_to(*keep)
        elif pending:
            QTimer.singleShot(0, self._apply_pending)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            keep = self.current_page
            self.zoom = min(6.0, max(0.2, self._scale() * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)))
            self._layout()
            self._scroll_to(keep, None)
            e.accept()
            return
        super().wheelEvent(e)

    # ---------- drawing
    def _pixmap(self, i: int) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (i, round(self._scale() * dpr, 4))
        pm = self._cache.get(key)
        if pm is None:
            s = self._scale() * dpr
            pix = self.model.doc[i].get_pixmap(matrix=dahon.Matrix(s, s))
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
            self._cache[key] = pm
            while len(self._cache) > CACHE_PAGES:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key)
        return pm

    def _paint(self, widget, area: QRectF):
        p = QPainter(widget)
        s = self._scale()
        for i, r in enumerate(self._rects):
            if not r.intersects(QRectF(area)):
                continue
            p.fillRect(r, Qt.white)
            p.drawPixmap(r.topLeft(), self._pixmap(i))
            for k, (pg, hr) in enumerate(self.hits):
                if pg == i:
                    q = self.model.shown_rect(i, hr)
                    p.fillRect(QRectF(r.left() + q.left() * s, r.top() + q.top() * s, q.width() * s, q.height() * s),
                               HIT if k != self.hit_idx else HIT.darker(115))
            if self.sel_words and self.sel_page == i:
                for w in self.sel_words:
                    q = self.model.shown_rect(i, w)
                    p.fillRect(QRectF(r.left() + q.left() * s, r.top() + q.top() * s, q.width() * s,
                                      q.height() * s), SELECT)
        p.end()

    # ---------- navigation
    def _page_at(self, y: float) -> int:
        for i, r in enumerate(self._rects):
            if y < r.bottom() + GAP / 2:
                return i
        return max(0, len(self._rects) - 1)

    def _scrolled(self, *_):
        if getattr(self, "_jumping", False):
            return
        i = self._page_at(self.verticalScrollBar().value() + self.viewport().height() / 2)
        if i != self.current_page:
            self.current_page = i
            self.page_changed.emit(i)

    def _scroll_to(self, i: int, rect):
        r = self._rects[i]
        if rect is not None:
            q = self.model.shown_rect(i, rect)
            y = r.top() + q.center().y() * self._scale() - self.viewport().height() / 2
        else:
            y = r.top() - MARGIN
        want = int(max(0, y))
        bar = self.verticalScrollBar()
        # a view that was just opened isn't laid out yet (no scroll range): keep the spot and go there when it is
        self._pending = (i, rect) if want > bar.maximum() else None
        self._jumping = True                      # the page is set below, not guessed from a half-done scroll
        try:                                      # (signals stay on: the scroll area moves the pages with them)
            bar.setValue(want)
        finally:
            self._jumping = False
        self.current_page = i
        self.page_changed.emit(i)
        self.canvas.update()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self._apply_pending)

    def _apply_pending(self):
        if getattr(self, "_pending", None) is not None and self.verticalScrollBar().maximum() > 0:
            i, rect = self._pending
            self._pending = None
            self._scroll_to(i, rect)

    def go_to_page(self, i: int, rect=None):
        if not self.model.page_count:
            return
        self._scroll_to(max(0, min(int(i), self.model.page_count - 1)), rect)

    # ---------- selection (by words)
    def _word_at(self, pos: QPointF):
        i = self._page_at(pos.y())
        r = self._rects[i]
        s = self._scale()
        x, y = (pos.x() - r.left()) / s, (pos.y() - r.top()) / s
        best, dist = None, None
        for k, w in enumerate(self.model.words(i)):
            q = self.model.shown_rect(i, w)
            dx = max(q.left() - x, 0, x - q.right())
            dy = max(q.top() - y, 0, y - q.bottom())
            d = dx * dx + 4 * dy * dy                  # prefer the same line
            if dist is None or d < dist:
                best, dist = k, d
        return (i, best) if best is not None else None

    def words(self, i: int) -> list:
        """Page i's words, as get_text("words", sort=True) gives them."""
        return self.model.words(i)

    def _press(self, pos):
        self._anchor = self._word_at(pos)
        had = bool(self.sel_words)
        self.sel_words = []
        self.sel_page = None
        if had:
            self.selection_changed.emit(False)
        self.canvas.update()

    def _drag(self, pos):
        if self._anchor is None:
            return
        here = self._word_at(pos)
        if here is None or here[0] != self._anchor[0]:     # selections stay on one page
            return
        a, b = sorted((self._anchor[1], here[1]))
        was = bool(self.sel_words)
        self.sel_words = self.model.words(here[0])[a:b + 1]
        self.sel_page = here[0]
        if not was:
            self.selection_changed.emit(True)
        self.canvas.update()

    def _release(self):
        self._anchor = None

    def has_selection(self) -> bool:
        return bool(self.sel_words)

    def selected_text(self) -> str:
        return " ".join(w[4] for w in self.sel_words)

    def copy_selection(self):
        if self.sel_words:
            QGuiApplication.clipboard().setText(self.selected_text())

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_C and e.modifiers() & Qt.ControlModifier:      # Ctrl+C copies the selection
            self.copy_selection()
            return
        super().keyPressEvent(e)
