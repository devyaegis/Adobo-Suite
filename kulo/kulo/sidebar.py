"""Sidebar panels: page thumbnails (reorder / page ops), outline, annotation list."""
from __future__ import annotations

import os
import time

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QListView, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QTabWidget, QTreeWidget, QTreeWidgetItem)

from . import ops
from .view import SLOW_MS

THUMB_W = 130


class ThumbList(QListWidget):
    """Page thumbnails. Only thumbnails in view are drawn, a few milliseconds' worth per tick, so the
    window never stalls. After an edit only the changed pages are redrawn. For heavy documents
    (see render.py) thumbnails come from the background renderer."""

    page_clicked = Signal(int)

    def __init__(self, model):
        super().__init__()
        self.model = model
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.TopToBottom)
        self.setWrapping(False)
        self.setMovement(QListView.Snap)
        self.setResizeMode(QListView.Adjust)
        self.setIconSize(QSize(THUMB_W, int(THUMB_W * 1.42)))
        self.setSpacing(6)
        self.setObjectName("thumbs")
        self.setUniformItemSizes(False)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemClicked.connect(lambda it: self.page_clicked.emit(it.data(Qt.UserRole)))
        self._pending: list[int] = []
        self._failed: set[int] = set()     # background renderer couldn't do these: draw them here
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._render_some)
        self.model.changed.connect(self._on_changed)
        self.model.renderer.result.connect(self._on_rendered)
        self.model.renderer.dropped.connect(self._on_dropped)
        self.verticalScrollBar().valueChanged.connect(lambda *_: self._pending and self._timer.start(30))
        self.rebuild()

    def rebuild(self):
        self.clear()
        for i in range(self.model.page_count):
            it = QListWidgetItem(str(i + 1))
            it.setData(Qt.UserRole, i)
            it.setTextAlignment(Qt.AlignHCenter)
            it.setSizeHint(QSize(THUMB_W + 16, int(THUMB_W * 1.42) + 26))
            self.addItem(it)
        self._pending = list(range(self.model.page_count))
        self._failed.clear()
        self._timer.start(0)

    def _on_changed(self, structural):
        if structural or self.count() != self.model.page_count:
            self.rebuild()
            return
        pages = self.model.last_pages
        changed = list(range(self.count())) if pages is None else sorted(p for p in pages if p < self.count())
        if changed:
            fresh = set(changed)
            self._pending = changed + [p for p in self._pending if p not in fresh]
            self._timer.start(0)

    def _visible_rows(self) -> list[int]:
        r = self.viewport().rect().adjusted(0, -200, 0, 200)   # a little ahead of the scroll
        return [i for i in range(self.count()) if self.visualItemRect(self.item(i)).intersects(r)]

    def _key(self, i):
        return self.model.page_version(i), round(self.devicePixelRatioF(), 3)

    def _zoom(self, i) -> float:
        return THUMB_W * self.devicePixelRatioF() / self.model.doc[i].rect.width

    def _render_some(self):
        start = time.perf_counter()
        visible = self._visible_rows()
        in_view = set(visible)
        renderer = self.model.renderer
        if renderer.active:
            renderer.retain("thumb", in_view)
        while self._pending:
            # pages in view first; for heavy documents, off-screen thumbnails wait until scrolled to
            i = next((p for p in self._pending if p in in_view), None)
            if i is None:
                if renderer.active:
                    self._timer.stop()
                    return
                i = self._pending[0]
            self._pending.remove(i)
            if i >= self.count():
                continue
            if renderer.is_held(i):
                continue        # edited: redrawn when the workers have the new version (they say "dropped")
            if renderer.is_clean(i) and i not in self._failed:
                renderer.request("thumb", i, self._zoom(i), self._key(i), 1_000_000 + i)
                continue
            self._render_thumb(i)
            if time.perf_counter() - start > 0.04:   # keep the UI responsive: continue next tick
                return
        self._timer.stop()

    def _render_thumb(self, i):
        t0 = time.perf_counter()
        pix = self.model.doc[i].get_pixmap(matrix=pymupdf.Matrix(self._zoom(i), self._zoom(i)), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        if (time.perf_counter() - t0) * 1000 > SLOW_MS and self.model.page_count > 1:
            self.model.renderer.activate()            # heavy document: render the rest in the background
        self._set_icon(i, img)

    def _on_rendered(self, tag, i, key, img):
        if tag != "thumb" or i >= self.count():
            return
        if img is None:
            self._failed.add(i)
            if i not in self._pending:
                self._pending.insert(0, i)
            self._timer.start(0)
            return
        if key == self._key(i):
            self._set_icon(i, img)

    def _on_dropped(self, tag, i):
        """A background request was abandoned: queue the page again (drawn when in view)."""
        if tag != "thumb" or i >= self.count():
            return
        if i not in self._pending:
            self._pending.append(i)
        self._timer.start(30)

    def _set_icon(self, i, img: QImage):
        dpr = self.devicePixelRatioF()
        qp = QPixmap.fromImage(img)
        qp.setDevicePixelRatio(dpr)
        it = self.item(i)
        icon = QIcon(qp)
        icon.addPixmap(qp, QIcon.Selected)     # the current page isn't tinted blue, just framed
        it.setIcon(icon)
        h = int(img.height() / dpr)
        if h > self.iconSize().height():
            self.setIconSize(QSize(THUMB_W, h))
        it.setSizeHint(QSize(THUMB_W + 16, h + 26))

    def dropEvent(self, e):
        super().dropEvent(e)
        order = [self.item(r).data(Qt.UserRole) for r in range(self.count())]
        if order != list(range(len(order))):
            self.model.edit(lambda d: d.select(order), structural=True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # keep the column of thumbnails centred, however wide the sidebar is
        bar = self.verticalScrollBar()
        free = self.width() - 2 * self.frameWidth() - (bar.width() if bar.isVisible() else 0)
        left = max(0, (free - (THUMB_W + 16)) // 2 - self.spacing())
        if self.viewportMargins().left() != left:
            self.setViewportMargins(left, 0, 0, 0)

    def set_current(self, i):
        if 0 <= i < self.count():
            self.blockSignals(True)
            self.setCurrentRow(i)
            self.scrollToItem(self.item(i))
            self.blockSignals(False)

    def selected_pages(self):
        rows = sorted(self.row(i) for i in self.selectedItems())
        return rows or ([self.currentRow()] if self.currentRow() >= 0 else [])

    # ---------- page operations ----------
    def _menu(self, pos):
        pages = self.selected_pages()
        if not pages:
            return
        n = len(pages)
        label = f"{n} pages" if n > 1 else f"page {pages[0] + 1}"
        m = QMenu(self)
        m.addAction(f"Rotate right ({label})", lambda: self.rotate(90))
        m.addAction("Rotate left", lambda: self.rotate(-90))
        m.addSeparator()
        m.addAction("Duplicate", self.duplicate)
        m.addAction("Insert blank page after", self.insert_blank)
        m.addAction("Insert pages from file…", self.insert_from_file)
        m.addSeparator()
        m.addAction("Extract to new PDF…", self.extract)
        m.addAction("Export as images…", self.export_images)
        m.addSeparator()
        m.addAction(f"Delete {label}", self.delete)
        m.exec(self.mapToGlobal(pos))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete:
            self.delete()
        else:
            super().keyPressEvent(e)

    def rotate(self, delta):
        pages = self.selected_pages()
        self.model.edit(lambda d: ops.rotate_pages(d, pages, delta), structural=True)

    def delete(self):
        pages = self.selected_pages()
        if not pages:
            return
        if len(pages) >= self.model.page_count:
            QMessageBox.information(self, "Delete pages", "A PDF needs at least one page.")
            return
        self.model.edit(lambda d: ops.delete_pages(d, pages), structural=True)

    def duplicate(self):
        pages = self.selected_pages()
        self.model.edit(lambda d: ops.duplicate_pages(d, pages), structural=True)

    def insert_blank(self):
        after = max(self.selected_pages() or [self.model.page_count - 1])
        self.model.edit(lambda d: ops.insert_blank(d, after), structural=True)

    def insert_from_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Insert pages from", "",
                                              "Documents (*.pdf *.xps *.epub *.png *.jpg *.jpeg *.tif *.tiff)")
        if path:
            after = max(self.selected_pages() or [self.model.page_count - 1])
            self.model.edit(lambda d: ops.insert_file(d, path, after), structural=True)

    def _stem(self):
        return os.path.splitext(self.model.title)[0]

    def extract(self):
        pages = self.selected_pages()
        path, _ = QFileDialog.getSaveFileName(self, "Extract pages", f"{self._stem()}_extract.pdf", "PDF (*.pdf)")
        if path:
            ops.extract_pages(self.model.doc, pages, path)

    def export_images(self):
        pages = self.selected_pages()
        folder = QFileDialog.getExistingDirectory(self, "Export images to")
        if folder:
            ops.export_images(self.model.doc, pages, folder, self._stem(), dpi=200)


class OutlineTree(QTreeWidget):
    page_clicked = Signal(int)

    def __init__(self, model):
        super().__init__()
        self.model = model
        self.setHeaderHidden(True)
        self.itemClicked.connect(lambda it, _: self.page_clicked.emit(it.data(0, Qt.UserRole)))
        model.changed.connect(lambda s: s and self.rebuild())
        self.rebuild()

    def rebuild(self):
        self.clear()
        stack = [(0, self.invisibleRootItem())]
        for lvl, title, page, *_ in self.model.doc.get_toc(simple=False):
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            parent = stack[-1][1] if stack else self.invisibleRootItem()
            it = QTreeWidgetItem(parent, [title])
            it.setData(0, Qt.UserRole, max(page - 1, 0))
            stack.append((lvl, it))
        self.expandToDepth(0)

    def is_empty(self):
        return self.topLevelItemCount() == 0


class AnnotList(QListWidget):
    """All comments/markups. Only pages that changed are re-read, and only while the list is shown."""

    page_clicked = Signal(int)

    def __init__(self, model):
        super().__init__()
        self.model = model
        self.setObjectName("annotList")
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # entries wrap to the sidebar width
        self.setResizeMode(QListView.Adjust)
        self.itemClicked.connect(lambda it: self.page_clicked.emit(it.data(Qt.UserRole)))
        self._entries: dict[int, list[str]] = {}
        self._stale: set[int] | None = None          # None = everything needs reading
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._refresh)
        model.changed.connect(self._on_changed)

    def _on_changed(self, structural):
        pages = self.model.last_pages
        if structural or pages is None:
            self._stale = None
        elif self._stale is not None:
            self._stale |= set(pages)
        if self.isVisible():
            self._timer.start()

    def showEvent(self, e):
        super().showEvent(e)
        if self._stale is None or self._stale:
            self._refresh()

    def rebuild(self):
        self._stale = None
        self._refresh()

    def _page_entries(self, i: int) -> list[str]:
        page = self.model.doc[i]
        out = []
        for a in page.annots():
            if a.type[0] in (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET, pymupdf.PDF_ANNOT_POPUP):
                continue
            content = a.info.get("content") or ""
            if not content and a.type[0] in (pymupdf.PDF_ANNOT_HIGHLIGHT, pymupdf.PDF_ANNOT_UNDERLINE,
                                             pymupdf.PDF_ANNOT_STRIKE_OUT, pymupdf.PDF_ANNOT_SQUIGGLY):
                content = page.get_textbox(a.rect).strip().replace("\n", " ")
            out.append(f"p.{i + 1} · {a.type[1]}" + (f"\n{content[:140]}" if content else ""))
        return out

    def _refresh(self):
        n = self.model.page_count
        if self._stale is None:
            self._entries = {}
            todo = range(n)
        else:
            todo = sorted(p for p in self._stale if p < n)
        for i in todo:
            items = self._page_entries(i)
            if items:
                self._entries[i] = items
            else:
                self._entries.pop(i, None)
        self._stale = set()
        self.clear()
        for i in sorted(self._entries):
            for text in self._entries[i]:
                it = QListWidgetItem(text)
                it.setData(Qt.UserRole, i)
                self.addItem(it)


class Sidebar(QTabWidget):
    page_clicked = Signal(int)

    def __init__(self, model):
        super().__init__()
        self.setDocumentMode(True)
        self.tabBar().setExpanding(True)            # Pages / Outline / Notes share the width evenly
        self.tabBar().setUsesScrollButtons(False)
        self.tabBar().setDrawBase(False)
        self.thumbs = ThumbList(model)
        self.outline = OutlineTree(model)
        self.annots = AnnotList(model)
        self.addTab(self.thumbs, "Pages")
        self.addTab(self.outline, "Outline")
        self.addTab(self.annots, "Notes")
        for w in (self.thumbs, self.outline, self.annots):
            w.page_clicked.connect(self.page_clicked)
        self.setMinimumWidth(170)
