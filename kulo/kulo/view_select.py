"""DocView's page text and selection: words, links, text selection and the selected object's commands."""
from __future__ import annotations

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtGui import QGuiApplication

from . import annots, ops
from .view_common import log


class SelectionMixin:
    """Text and object selection for DocView."""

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
            log.debug("no rect for annotation %s on page %s", xref, i, exc_info=True)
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
