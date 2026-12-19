"""Sidebar panels: page thumbnails (reorder / page ops), outline, annotation list, search results."""
from __future__ import annotations

import html
import os
import re
import time

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAbstractTextDocumentLayout, QFont, QFontMetrics, QIcon, QImage, QPainter, QPalette,
                           QPixmap, QTextDocument)
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QHBoxLayout, QListView, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QStyle, QStyledItemDelegate, QTabWidget,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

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


DEST = Qt.UserRole + 1          # an outline item's PyMuPDF-style dest dict (its target spot, open/closed)
NO_PAGE = -1


class OutlineTree(QTreeWidget):
    """The document's outline (bookmarks), editable: add, rename (F2 / double-click), delete, drag to reorder and
    nest, indent / outdent, and point an entry at the current page. Every change is written into the PDF through
    set_toc as one undoable edit; the tree is rebuilt only when the document's outline changes under it (undo,
    redo, page edits)."""

    page_clicked = Signal(int)
    selection_moved = Signal()

    def __init__(self, model):
        super().__init__()
        self.model = model
        self.setObjectName("outline")
        self.setHeaderHidden(True)
        self.setAccessibleName("Bookmarks")
        self.setEditTriggers(QAbstractItemView.EditKeyPressed | QAbstractItemView.DoubleClicked)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemClicked.connect(self._clicked)
        self.itemChanged.connect(self._renamed)
        self.currentItemChanged.connect(lambda *_: self.selection_moved.emit())
        # where the reader is: () -> (page index, selected text); the tab connects it to its view
        self.reader_state = lambda: (0, "")
        self._shown: list = []      # [level, title, page] rows the tree shows (= the document's, after a commit)
        self._building = False
        model.changed.connect(self._on_changed)
        self.rebuild()

    # ---------- reading ----------
    def rebuild(self):
        open_paths = self._expanded_paths() if self.topLevelItemCount() else None
        at = self._flat_index(self.currentItem())
        self._building = True
        self.clear()
        stack = [(0, self.invisibleRootItem())]
        try:
            toc = self.model.doc.get_toc(simple=False)
        except Exception:  # noqa: BLE001 - a document PDFium can't give an outline for: show none
            toc = []
        for lvl, title, page, *rest in toc:
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            parent = stack[-1][1] if stack else self.invisibleRootItem()
            it = self._new_item(parent, title, page - 1 if page > 0 else NO_PAGE, rest[0] if rest else None)
            stack.append((lvl, it))
        self._shown = [r[:3] for r in toc]
        if open_paths is None:
            self.expandToDepth(0)
        else:
            self._expand_paths(open_paths)
        self._building = False
        items = self._flat_items()
        if at is not None and items:
            self.setCurrentItem(items[min(at, len(items) - 1)])

    def _new_item(self, parent, title, page, dest=None, index=None):
        it = QTreeWidgetItem([title])
        it.setFlags(it.flags() | Qt.ItemIsEditable | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled)
        it.setData(0, Qt.UserRole, page)
        it.setData(0, DEST, dest)
        it.setToolTip(0, title + (f"\nPage {page + 1}" if page >= 0 else "\nNo page"))
        if index is None:
            parent.addChild(it)
        else:
            parent.insertChild(index, it)
        return it

    def is_empty(self):
        return self.topLevelItemCount() == 0

    def _flat_items(self) -> list:
        out = []

        def walk(node):
            for k in range(node.childCount()):
                out.append(node.child(k))
                walk(node.child(k))
        walk(self.invisibleRootItem())
        return out

    def _flat_index(self, item):
        if item is None:
            return None
        items = self._flat_items()
        return items.index(item) if item in items else None

    @staticmethod
    def _path(item) -> tuple:
        out = []
        while item is not None:
            out.append(item.text(0))
            item = item.parent()
        return tuple(reversed(out))

    def _expanded_paths(self) -> set:
        return {self._path(it) for it in self._flat_items() if it.isExpanded()}

    def _expand_paths(self, paths: set):
        for it in self._flat_items():
            it.setExpanded(self._path(it) in paths)

    def rows(self) -> list:
        """The tree as set_toc rows: [level, title, page number from 1 (or -1), dest]."""
        out = []

        def walk(node, lvl):
            for k in range(node.childCount()):
                it = node.child(k)
                page = it.data(0, Qt.UserRole)
                page = NO_PAGE if page is None else int(page)
                dest = it.data(0, DEST)
                dest = dest if isinstance(dest, dict) else {}
                was = dest.get("page", NO_PAGE) if dest.get("kind") == pymupdf.LINK_GOTO else NO_PAGE
                if was != page or "kind" not in dest:
                    # a new or re-pointed entry: the top of its page (an entry without one keeps no target), still
                    # open or closed and styled as it was. An untouched one keeps its dest, and with it its "source"
                    # (the file's own action or destination), so set_toc writes it back exactly as it was
                    dest = {k: dest[k] for k in ("collapse", "color", "bold", "italic") if k in dest}
                out.append([lvl, it.text(0), page + 1 if page >= 0 else -1, dest])
                walk(it, lvl + 1)
        walk(self.invisibleRootItem(), 1)
        return out

    def _on_changed(self, structural):
        # bookmark edits (and their undo) touch no page; page edits that move or remove pages are structural
        pages = self.model.last_pages
        if not (structural or pages is None or not pages):
            return
        try:
            now = [r[:3] for r in self.model.doc.get_toc()]
        except Exception:  # noqa: BLE001
            now = []
        if now != self._shown:
            self.rebuild()

    # ---------- writing ----------
    def commit(self):
        """Write the tree into the PDF's outline (one undo step), unless nothing changed."""
        if self._building:
            return
        rows = self.rows()
        if [r[:3] for r in rows] == self._shown:
            return
        self._shown = [r[:3] for r in rows]
        self.model.edit(lambda d: d.set_toc(rows, collapse=0), pages=())
        self.selection_moved.emit()

    def _clicked(self, it, _col=0):
        page = it.data(0, Qt.UserRole)
        if page is not None and int(page) >= 0:
            self.page_clicked.emit(int(page))

    def _renamed(self, it, _col):
        if self._building:
            return
        title = " ".join(it.text(0).split())
        if not title:                          # an emptied name: put the old one back
            self._building = True
            it.setText(0, next((r[1] for r, x in zip(self._shown, self._flat_items()) if x is it), "Untitled"))
            self._building = False
            return
        page = int(it.data(0, Qt.UserRole))
        self._building = True                  # (each change to the item says itemChanged again)
        it.setText(0, title)
        it.setToolTip(0, title + (f"\nPage {page + 1}" if page >= 0 else "\nNo page"))
        self._building = False
        self.commit()

    def default_title(self, page: int, text: str = "") -> str:
        """The selected text (first line, trimmed) or the page's label: what a new bookmark is called."""
        text = " ".join((text or "").split())
        if text:
            return text if len(text) <= 80 else text[:79].rstrip() + "…"
        try:
            label = self.model.doc[page].get_label()
        except Exception:  # noqa: BLE001
            label = ""
        return f"Page {label or page + 1}"

    def add_bookmark(self, page: int | None = None, text: str | None = None, edit: bool = True):
        """A bookmark to `page` (default: the reader's current page), named after the selected text or the page,
        placed after the selected bookmark, or among the top-level ones in page order. Opens it for renaming."""
        cur_page, cur_text = self.reader_state()
        page = cur_page if page is None else page
        title = self.default_title(page, cur_text if text is None else text)
        sel = self.currentItem()
        self._building = True
        if sel is not None:
            parent = sel.parent() or self.invisibleRootItem()
            it = self._new_item(parent, title, page, index=parent.indexOfChild(sel) + 1)
        else:
            root = self.invisibleRootItem()
            at = next((k for k in range(root.childCount())
                       if int(root.child(k).data(0, Qt.UserRole)) > page), root.childCount())
            it = self._new_item(root, title, page, index=at)
        self._building = False
        self.setCurrentItem(it)
        self.scrollToItem(it)
        self.commit()
        if edit:
            self.setFocus()
            self.editItem(it, 0)
        return it

    def rename_selected(self):
        it = self.currentItem()
        if it is not None:
            self.setFocus()
            self.editItem(it, 0)

    def delete_selected(self):
        it = self.currentItem()
        if it is None:
            return
        parent = it.parent() or self.invisibleRootItem()
        k = parent.indexOfChild(it)
        parent.takeChild(k)
        nxt = parent.child(min(k, parent.childCount() - 1)) if parent.childCount() else (
            parent if parent is not self.invisibleRootItem() else None)
        self.setCurrentItem(nxt)
        self.commit()

    def can_indent(self) -> bool:
        it = self.currentItem()
        return it is not None and (it.parent() or self.invisibleRootItem()).indexOfChild(it) > 0

    def can_outdent(self) -> bool:
        it = self.currentItem()
        return it is not None and it.parent() is not None

    def indent(self):
        """Make the selected bookmark a child of the one above it (its last child)."""
        if not self.can_indent():
            return
        it = self.currentItem()
        parent = it.parent() or self.invisibleRootItem()
        above = parent.child(parent.indexOfChild(it) - 1)
        self._move(it, above, above.childCount())
        above.setExpanded(True)

    def outdent(self):
        """Move the selected bookmark out of its parent, to just after it."""
        if not self.can_outdent():
            return
        it = self.currentItem()
        parent = it.parent()
        grand = parent.parent() or self.invisibleRootItem()
        self._move(it, grand, grand.indexOfChild(parent) + 1)

    def move_selected(self, step: int):
        """Up or down among its siblings."""
        it = self.currentItem()
        if it is None:
            return
        parent = it.parent() or self.invisibleRootItem()
        k = parent.indexOfChild(it) + step
        if 0 <= k < parent.childCount():
            self._move(it, parent, k)

    def _move(self, it, new_parent, index):
        opened = [(x, x.isExpanded()) for x in self._flat_items()]
        old = it.parent() or self.invisibleRootItem()
        self._building = True
        old.takeChild(old.indexOfChild(it))
        new_parent.insertChild(min(index, new_parent.childCount()), it)
        for x, was in opened:                      # taking an item out closes it: open again what was open
            x.setExpanded(was)
        self._building = False
        self.setCurrentItem(it)
        self.commit()

    def target_current_page(self):
        """Point the selected bookmark at the page being read."""
        it = self.currentItem()
        if it is None:
            return
        page, _ = self.reader_state()
        if it.data(0, Qt.UserRole) == page:
            return
        self._building = True
        it.setData(0, Qt.UserRole, page)
        it.setToolTip(0, f"{it.text(0)}\nPage {page + 1}")
        self._building = False
        self.commit()

    # ---------- interaction ----------
    def move_to(self, it, target, where: str) -> bool:
        """Move bookmark `it` "before" / "after" `target` (as its sibling) or "into" it (as its last child);
        target None puts it last at the top level. Refused into itself or its own children."""
        node = target
        while node is not None:
            if node is it:
                return False
            node = node.parent()
        if target is None:
            parent, index = self.invisibleRootItem(), self.topLevelItemCount()
        elif where == "into":
            parent, index = target, target.childCount()
        else:
            parent = target.parent() or self.invisibleRootItem()
            index = parent.indexOfChild(target) + (1 if where == "after" else 0)
            if (it.parent() or self.invisibleRootItem()) is parent and parent.indexOfChild(it) < index:
                index -= 1                               # it leaves a hole before the spot
        self._move(it, parent, index)
        if where == "into" and target is not None:
            target.setExpanded(True)
        return True

    def dropEvent(self, e):
        """Drag to reorder (between bookmarks) or nest (onto one). The move is done here, not by Qt's item model,
        so it's one outline edit that keeps each bookmark's target."""
        it = self.currentItem()
        if e.source() is not self or it is None:
            e.ignore()
            return
        target = self.itemAt(e.position().toPoint())
        where = {QAbstractItemView.OnItem: "into", QAbstractItemView.AboveItem: "before",
                 QAbstractItemView.BelowItem: "after"}.get(self.dropIndicatorPosition(), "after")
        self.move_to(it, target, where)
        e.setDropAction(Qt.CopyAction)                   # the drag mustn't remove the (already moved) item
        e.accept()
        self.stopAutoScroll()
        self.setState(QAbstractItemView.NoState)
        self.viewport().update()

    def keyPressEvent(self, e):
        k, mod = e.key(), e.modifiers()
        if self.state() == QAbstractItemView.EditingState:
            super().keyPressEvent(e)
        elif k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
        elif mod & Qt.AltModifier and k == Qt.Key_Right:
            self.indent()
        elif mod & Qt.AltModifier and k == Qt.Key_Left:
            self.outdent()
        elif mod & Qt.AltModifier and k in (Qt.Key_Up, Qt.Key_Down):
            self.move_selected(-1 if k == Qt.Key_Up else 1)
        elif k in (Qt.Key_Return, Qt.Key_Enter) and self.currentItem() is not None:
            self._clicked(self.currentItem())
        else:
            super().keyPressEvent(e)

    def _menu(self, pos):
        it = self.itemAt(pos)
        if it is not None:
            self.setCurrentItem(it)
        m = QMenu(self)
        m.addAction("Add Bookmark for This Page", lambda: self.add_bookmark())
        if it is not None:
            m.addAction("Rename\tF2", self.rename_selected)
            m.addAction("Set to Current Page", self.target_current_page)
            m.addSeparator()
            m.addAction("Indent\tAlt+Right", self.indent).setEnabled(self.can_indent())
            m.addAction("Outdent\tAlt+Left", self.outdent).setEnabled(self.can_outdent())
            m.addSeparator()
            m.addAction("Delete\tDel", self.delete_selected)
        m.exec(self.viewport().mapToGlobal(pos))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.topLevelItemCount():
            return
        p = QPainter(self.viewport())
        p.setPen(self.palette().color(QPalette.PlaceholderText))
        r = self.viewport().rect().adjusted(18, 22, -18, -18)
        p.drawText(r, Qt.AlignTop | Qt.AlignHCenter | Qt.TextWordWrap,
                   "No bookmarks yet.\nCtrl+B adds one for the page you're on.")
        p.end()


class OutlinePanel(QWidget):
    """The Outline tab: a slim bar of bookmark actions above the tree."""

    def __init__(self, tree: OutlineTree):
        super().__init__()
        self.tree = tree
        self.setObjectName("outlinePanel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("outlineBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 4, 6, 4)
        bl.setSpacing(2)
        self.buttons: dict = {}
        specs = [("add", "bookmark-add", "Add bookmark for this page  (Ctrl+B)\nNamed after the selected text, "
                  "or the page", tree.add_bookmark),
                 (None,) * 4,
                 ("outdent", "outdent", "Outdent  (Alt+Left)", tree.outdent),
                 ("indent", "indent", "Indent under the bookmark above  (Alt+Right)", tree.indent),
                 ("target", "bookmark-target", "Set to current page", tree.target_current_page),
                 ("stretch",) * 4,
                 ("delete", "delete", "Delete bookmark  (Del)", tree.delete_selected)]
        for key, icon, tip, slot in specs:
            if key is None:
                sep = QFrame()
                sep.setObjectName("outlineSep")
                sep.setFixedSize(1, 16)
                bl.addWidget(sep)
                continue
            if key == "stretch":
                bl.addStretch(1)
                continue
            b = QToolButton()
            b.setObjectName("outlineButton")
            b.setAutoRaise(True)
            b.setIconSize(QSize(18, 18))
            b.setToolTip(tip)
            b.setAccessibleName(tip.split("  (")[0].split("\n")[0])
            b.setProperty("icon_name", icon)
            b.clicked.connect(lambda _=False, f=slot: f())
            bl.addWidget(b)
            self.buttons[key] = b
        lay.addWidget(bar)
        lay.addWidget(tree, 1)
        tree.selection_moved.connect(self.update_buttons)
        tree.model.changed.connect(lambda _: self.update_buttons())
        self.update_buttons()

    def set_icons(self, make_icon):
        """make_icon(name) -> QIcon or None (the app's themed icons)."""
        for b in self.buttons.values():
            ic = make_icon(b.property("icon_name"))
            if ic is not None:
                b.setIcon(ic)

    def update_buttons(self):
        t = self.tree
        has = t.currentItem() is not None
        self.buttons["delete"].setEnabled(has)
        self.buttons["target"].setEnabled(has)
        self.buttons["indent"].setEnabled(t.can_indent())
        self.buttons["outdent"].setEnabled(t.can_outdent())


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


class SearchDelegate(QStyledItemDelegate):
    """A search hit: the page in small muted type, then the line with the match in bold. The item's text stays
    "p.N\nsnippet" (what tests and copy see); this only draws it."""

    PAD_X, PAD_Y, GAP = 14, 9, 3

    def __init__(self, view: "SearchList"):
        super().__init__(view)
        self.view = view

    def _doc(self, text: str, width: float, pal: QPalette, selected: bool) -> QTextDocument:
        page, _, snippet = text.partition("\n")
        ink = pal.color(QPalette.Text).name()
        muted = pal.color(QPalette.PlaceholderText).name()
        q = self.view.query.strip()
        body = html.escape(snippet)
        if q:
            body = re.sub("(" + re.escape(html.escape(q)) + ")", r"<b>\1</b>", body, flags=re.I)
        label = page.replace("p.", "Page ", 1) if page.startswith("p.") else page
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(self.view.font())
        small = max(7.5, self.view.font().pointSizeF() - 1)
        doc.setHtml(f"<div style='color:{muted}; font-size:{small}pt; font-weight:600'>{html.escape(label)}</div>"
                    + (f"<div style='color:{ink}; margin-top:{self.GAP}px'>{body}</div>" if snippet else ""))
        doc.setTextWidth(max(40.0, width))
        return doc

    def _width(self, option) -> float:
        return self.view.viewport().width() - 2 * self.PAD_X

    def sizeHint(self, option, index):
        """Measured with font metrics, not a text document: a search can list thousands of hits."""
        text = index.data(Qt.DisplayRole) or ""
        if index.data(Qt.UserRole) is None:          # "No matches"
            return QSize(0, 40)
        width = int(self._width(option))
        f = self.view.font()
        small = QFont(f)
        small.setPointSizeF(max(7.5, f.pointSizeF() - 1))
        h = QFontMetrics(small).height()
        snippet = text.partition("\n")[2]
        if snippet:
            bold = QFont(f)
            bold.setBold(True)                       # the match is bold: measure wide, never clip
            r = QFontMetrics(bold).boundingRect(0, 0, max(40, width), 10 ** 5, Qt.TextWordWrap, snippet)
            h += self.GAP + r.height()
        return QSize(width, h + 2 * self.PAD_Y + 1)

    def paint(self, painter, option, index):
        text = index.data(Qt.DisplayRole) or ""
        pal = option.palette
        r = option.rect
        painter.save()
        selected = bool(option.state & QStyle.State_Selected)
        if selected:
            painter.fillRect(r, pal.color(QPalette.Highlight))
            painter.fillRect(QRectF(r.left(), r.top(), 3, r.height()), pal.color(QPalette.Link))
        elif option.state & QStyle.State_MouseOver:
            c = pal.color(QPalette.Highlight)
            c.setAlpha(110)
            painter.fillRect(r, c)
        line = pal.color(QPalette.Midlight)
        painter.fillRect(QRectF(r.left() + self.PAD_X, r.bottom(), r.width() - 2 * self.PAD_X, 1), line)
        if index.data(Qt.UserRole) is None:
            painter.setPen(pal.color(QPalette.PlaceholderText))
            painter.drawText(r.adjusted(self.PAD_X, 0, -self.PAD_X, 0), Qt.AlignVCenter | Qt.AlignLeft, text)
        else:
            doc = self._doc(text, r.width() - 2 * self.PAD_X, pal, selected)
            painter.translate(QPointF(r.left() + self.PAD_X, r.top() + self.PAD_Y))
            ctx = QAbstractTextDocumentLayout.PaintContext()
            doc.documentLayout().draw(painter, ctx)
        painter.restore()


class SearchList(QListWidget):
    """Search results, one row per hit (row k is the view's hits[k]), filled in as the search finds them."""

    hit_clicked = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("searchList")
        self.query = ""
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(False)
        self.setMouseTracking(True)
        self.setItemDelegate(SearchDelegate(self))
        self.setAccessibleName("Search results")
        self.itemClicked.connect(lambda it: it.data(Qt.UserRole) is not None and self.hit_clicked.emit(self.row(it)))

    def start(self, query: str = ""):
        self.query = query or ""
        self.clear()

    def add(self, pos: int, entries: list):
        for k, (page, snippet) in enumerate(entries):
            it = QListWidgetItem(f"p.{page + 1}" + (f"\n{snippet[:140]}" if snippet else ""))
            it.setData(Qt.UserRole, page)
            self.insertItem(pos + k, it)

    def finish(self, n: int):
        if not n:
            it = QListWidgetItem("No matches")
            it.setFlags(Qt.NoItemFlags)
            self.addItem(it)

    def set_current(self, k: int):
        if 0 <= k < self.count():
            self.setCurrentRow(k)


class Sidebar(QTabWidget):
    page_clicked = Signal(int)

    def __init__(self, model):
        super().__init__()
        self.setDocumentMode(True)
        self.tabBar().setExpanding(True)            # Pages / Outline / Notes share the width evenly
        self.tabBar().setUsesScrollButtons(False)
        self.tabBar().setDrawBase(False)
        self.tabBar().setObjectName("sideTabs")
        self.thumbs = ThumbList(model)
        self.outline = OutlineTree(model)
        self.outline_panel = OutlinePanel(self.outline)
        self.annots = AnnotList(model)
        self.addTab(self.thumbs, "Pages")
        self.addTab(self.outline_panel, "Outline")
        self.addTab(self.annots, "Notes")
        for w in (self.thumbs, self.outline, self.annots):
            w.page_clicked.connect(self.page_clicked)
        self.search = SearchList()                  # its tab is there while a search is
        self._before_search = None
        self.setMinimumWidth(170)

    def show_search(self, query: str = ""):
        self.search.start(query)
        if self.indexOf(self.search) < 0:
            self._before_search = self.currentWidget()
            self.addTab(self.search, "Search")
        self.setCurrentWidget(self.search)

    def hide_search(self):
        i = self.indexOf(self.search)
        if i < 0:
            return
        back = self._before_search if self.currentWidget() is self.search else self.currentWidget()
        self.removeTab(i)
        self.search.clear()
        if back is not None and self.indexOf(back) >= 0:
            self.setCurrentWidget(back)
