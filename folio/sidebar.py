"""Sidebar panels: page thumbnails (reorder / page ops), outline, annotation list."""
from __future__ import annotations

import os

import pymupdf
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QListView, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QTabWidget, QTreeWidget, QTreeWidgetItem)

from . import ops

THUMB_W = 130


class ThumbList(QListWidget):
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
        self.setUniformItemSizes(False)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemClicked.connect(lambda it: self.page_clicked.emit(it.data(Qt.UserRole)))
        self._pending: list[int] = []
        self._sigs: dict[int, tuple] = {}
        self._slow = False          # pages are expensive to render (e.g. scanned books)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._render_some)
        self.model.changed.connect(self._on_changed)
        # thumbnails are drawn as they scroll into view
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
        self._sigs = {}
        self._timer.start(0)

    def _sig(self, i):
        """Cheap fingerprint of what a thumbnail shows: rotation, annotations, page content streams."""
        try:
            page = self.model.doc[i]
            annots = tuple((a.xref, tuple(round(c, 1) for c in a.rect)) for a in page.annots())
            content = tuple((x, len(self.model.doc.xref_stream_raw(x) or b"")) for x in page.get_contents())
            return page.rotation, annots, content
        except Exception:  # noqa: BLE001 - when unsure, re-render
            return None

    def _on_changed(self, structural):
        if structural or self.count() != self.model.page_count:
            self.rebuild()
        else:
            # content edit: re-render only the pages that actually changed
            changed = [i for i in range(self.model.page_count) if self._sigs.get(i) != self._sig(i)]
            self._pending = changed + [i for i in self._pending if i not in changed]
            if self._pending:
                self._timer.start(0)

    def _visible_rows(self) -> list[int]:
        r = self.viewport().rect().adjusted(0, -200, 0, 200)   # a little ahead of the scroll
        return [i for i in range(self.count()) if self.visualItemRect(self.item(i)).intersects(r)]

    def _render_some(self):
        import time
        start = time.perf_counter()
        visible = set(self._visible_rows())
        while self._pending:
            # pages in view first; when pages are slow to render, don't render off-screen ones at all
            i = next((p for p in self._pending if p in visible), None)
            if i is None:
                if self._slow:
                    self._timer.stop()
                    return
                i = self._pending[0]
            self._pending.remove(i)
            if i >= self.count():
                continue
            t0 = time.perf_counter()
            self._render_thumb(i)
            if time.perf_counter() - t0 > 0.15:
                self._slow = True
            if time.perf_counter() - start > 0.04:   # keep the UI responsive: continue next tick
                return
        self._timer.stop()

    def _render_thumb(self, i):
        self._sigs[i] = self._sig(i)
        page = self.model.doc[i]
        z = THUMB_W * self.devicePixelRatioF() / page.rect.width
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        qp = QPixmap.fromImage(img)
        qp.setDevicePixelRatio(self.devicePixelRatioF())
        it = self.item(i)
        it.setIcon(QIcon(qp))
        h = int(pix.height / self.devicePixelRatioF())
        if h > self.iconSize().height():
            self.setIconSize(QSize(THUMB_W, h))
        it.setSizeHint(QSize(THUMB_W + 16, h + 26))

    def dropEvent(self, e):
        super().dropEvent(e)
        order = [self.item(r).data(Qt.UserRole) for r in range(self.count())]
        if order != list(range(len(order))):
            self.model.edit(lambda d: d.select(order), structural=True)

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
    page_clicked = Signal(int)

    def __init__(self, model):
        super().__init__()
        self.model = model
        self.setWordWrap(True)
        self.itemClicked.connect(lambda it: self.page_clicked.emit(it.data(Qt.UserRole)))
        model.changed.connect(lambda _: self.rebuild())
        self.rebuild()

    def rebuild(self):
        self.clear()
        for i, page in enumerate(self.model.doc):
            for a in page.annots():
                if a.type[0] in (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET, pymupdf.PDF_ANNOT_POPUP):
                    continue
                content = a.info.get("content") or ""
                if not content and a.type[0] in (pymupdf.PDF_ANNOT_HIGHLIGHT, pymupdf.PDF_ANNOT_UNDERLINE,
                                                 pymupdf.PDF_ANNOT_STRIKE_OUT, pymupdf.PDF_ANNOT_SQUIGGLY):
                    content = page.get_textbox(a.rect).strip().replace("\n", " ")
                it = QListWidgetItem(f"p.{i + 1} · {a.type[1]}\n{content[:140]}")
                it.setData(Qt.UserRole, i)
                self.addItem(it)


class Sidebar(QTabWidget):
    page_clicked = Signal(int)

    def __init__(self, model):
        super().__init__()
        self.setDocumentMode(True)
        self.thumbs = ThumbList(model)
        self.outline = OutlineTree(model)
        self.annots = AnnotList(model)
        self.addTab(self.thumbs, "Pages")
        self.addTab(self.outline, "Outline")
        self.addTab(self.annots, "Notes")
        for w in (self.thumbs, self.outline, self.annots):
            w.page_clicked.connect(self.page_clicked)
        self.setMinimumWidth(170)
