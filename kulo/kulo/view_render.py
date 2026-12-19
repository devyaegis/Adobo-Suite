"""DocView's rendering: the page cache, background renders, overlays of single objects and edit previews."""
from __future__ import annotations

import time

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap

from . import annots
from .view_common import log, CACHE_BYTES, SLOW_MS, _pm_bytes, _icc_on


class RenderMixin:
    """Rendering and the pixmap cache for DocView."""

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

    def _object_picture(self, i, xref, wrect: QRectF):
        """(pixmap, composition mode) of object xref for a drag: the object drawn alone, so only the object
        moves, not the page under it. Falls back to the page crop where a lone drawing can't stand in."""
        if not self.model.doc[i].rotation:
            try:
                ov = self._annot_overlay(i, xref)
            except Exception:  # noqa: BLE001
                log.debug("object not drawn alone", exc_info=True)
                ov = None
            if ov is not None and not ov[0].isNull():
                return ov[0], ov[2]
        return self._crop(i, wrect), QPainter.CompositionMode_SourceOver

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
                log.debug("edit preview of page %s failed", i, exc_info=True)
                pm = None
        if pm is None and early is None and prev is not None and not content:
            # no exact image yet (e.g. the base is stale after Edit Text): keep the previous picture,
            # with any new topmost objects drawn on it, rather than showing the page before both edits
            try:
                pm = self._after_edit_image(i, prev, before, allow_inexact=True)
            except Exception:  # noqa: BLE001
                log.debug("inexact edit preview of page %s failed", i, exc_info=True)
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
