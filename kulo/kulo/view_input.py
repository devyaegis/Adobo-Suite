"""DocView's input: tools, keys, mouse press / drag / release, hover cursors and the context menu."""
from __future__ import annotations

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QKeySequence, QPainter
from PySide6.QtWidgets import QMenu

from . import annots, ops
from .view_common import (SIGNATURE_DWELL_MS, SIGNATURE_WIDTH, MARKUP, BAND_TOOLS, CLICK_TOOLS, INK, STICKY, HANDLE_EDGES, HANDLE_CURSORS, annots_style,
                          SELECT, HAND)


class InputMixin:
    """Mouse, keyboard and tool handling for DocView."""

    def set_tool(self, tool):
        if self.editor:
            self.editor.finish()
        self.tool = tool
        self._drag = None
        self.clear_ghost()
        cursors = {SELECT: Qt.ArrowCursor, HAND: Qt.OpenHandCursor, INK: Qt.CrossCursor,
                   "edittext": Qt.IBeamCursor, "textbox": Qt.IBeamCursor, "note": Qt.PointingHandCursor,
                   "signature": Qt.PointingHandCursor, "image": Qt.PointingHandCursor}
        self.canvas.setCursor(cursors.get(tool, Qt.IBeamCursor if tool in MARKUP else Qt.CrossCursor))
        hints = {
            "edittext": "Click any text in the PDF to change it",
            "textbox": "Click where you want to type",
            "note": "Click to place a note",
            "signature": "Click where the signature should go (rest the pointer to preview it)",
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
        info = self.sel.get("info") if self.sel and self.sel["xref"] == xref else annots.info(self._page(i), xref)
        lock = bool(info) and info["type"] == pymupdf.PDF_ANNOT_STAMP     # images / signatures never stretch
        self._drag = {"kind": "xform", "page": i, "xref": xref, "start": pos, "handle": handle,
                      "orig": QRectF(wr), "cur": QRectF(wr), "moved": False, "img": None, "lock": lock}

    def _begin_live_preview(self, d):
        """First real movement of a drag: snapshot the object's look and the page without it."""
        d["img"], d["mode"] = self._object_picture(d["page"], d["xref"], d["orig"])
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
            d["cur"] = self._xform_rect(d, pos, d["lock"] or bool(e.modifiers() & Qt.ShiftModifier))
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
        ow, oh = o.width(), o.height()
        if keep_aspect and ow > 0 and oh > 0 and ((l or r) and (t or b) or d.get("lock")):
            # one scale for both sides, from whichever side the pointer pulled more; the opposite corner (or the
            # middle of the opposite edge) stays put
            sx, sy = (x1 - x0) / ow, (y1 - y0) / oh
            k = max(sx if (l or r) else 0, sy if (t or b) else 0, 6 / min(ow, oh))
            w, h = ow * k, oh * k
            if l:
                x0, x1 = o.right() - w, o.right()
            elif r:
                x0, x1 = o.left(), o.left() + w
            else:
                x0, x1 = o.center().x() - w / 2, o.center().x() + w / 2
            if t:
                y0, y1 = o.bottom() - h, o.bottom()
            elif b:
                y0, y1 = o.top(), o.top() + h
            else:
                y0, y1 = o.center().y() - h / 2, o.center().y() + h / 2
            return QRectF(QPointF(min(x0, x1), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1)))
        rect = QRectF(QPointF(min(x0, x1), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1)))
        if rect.width() < 6:
            rect.setWidth(6)
        if rect.height() < 6:
            rect.setHeight(6)
        return rect

    # ---- Sign tool: an outline where a click would put the signature; resting shows the signature itself
    def _signature_look(self):
        """QImage of the signature in use, cached until it changes; None if there's none."""
        import os
        from .dialogs import _sig_file, current_signature_name, signature_png
        name = current_signature_name()
        if name is None:
            return None
        try:
            key = (name, os.path.getmtime(_sig_file(name)))
        except OSError:
            return None
        c = getattr(self, "_sig_look", None)
        if c is None or c[0] != key:
            png = signature_png(name)
            img = QImage.fromData(png) if png else QImage()
            if img.isNull():
                return None
            c = self._sig_look = (key, img)
        return c[1]

    def _ghost_wrect(self):
        g = self._ghost
        return self.to_widget_rect(g["page"], g["rect"]).adjusted(-3, -3, 3, 3) if g else None

    def _update_ghost(self, pos):
        i = self.page_at(pos)
        img = self._signature_look() if i is not None else None
        if img is None:
            self.clear_ghost()
            return
        old = self._ghost_wrect()
        g = self._ghost
        rect = self._image_rect(i, self.to_pdf(i, pos), (img.width(), img.height()), SIGNATURE_WIDTH)
        if g is None or g["page"] != i or (pos - g["anchor"]).manhattanLength() > 6:
            g = self._ghost = {"page": i, "anchor": pos, "show": False}   # moved on: wait for the pointer to rest again
            self._ghost_timer.start(SIGNATURE_DWELL_MS)
        g["rect"], g["img"] = rect, img
        new = self._ghost_wrect()
        self.canvas.update((new.united(old) if old else new).toAlignedRect())

    def _ghost_dwell(self):
        if self._ghost and self.tool == "signature" and not self._drag:
            self._ghost["show"] = True
            self.canvas.update(self._ghost_wrect().toAlignedRect())

    def clear_ghost(self):
        self._ghost_timer.stop()
        if self._ghost:
            r = self._ghost_wrect()
            self._ghost = None
            self.canvas.update(r.toAlignedRect())

    def _hover(self, pos):
        h = self._handle_at(pos) if self.sel else None
        if h is not None:
            self.canvas.setCursor(HANDLE_CURSORS[h])
            return
        if self.tool != SELECT:
            self.set_cursor_for_tool()
            if self.tool == "signature":
                self._update_ghost(pos)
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
                early = self._compose_w(i, bg, [(d.get("img"), c, d.get("mode", QPainter.CompositionMode_SourceOver))]) \
                    if self.model.renderer.active else None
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
