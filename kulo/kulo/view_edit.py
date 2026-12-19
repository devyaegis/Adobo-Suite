"""DocView's objects: the inline editor, text edits, shapes, notes, images, links, signatures, form fields."""
from __future__ import annotations

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QPointF, QRectF, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QImage
from PySide6.QtWidgets import QFileDialog, QMessageBox

from . import annots, fonts, ops
from .dialogs import FormFieldDialog, SignatureDialog, load_signature
from .view_common import SIGNATURE_WIDTH, log, qfont_spec, qfont_for, InlineEditor, annots_style


class EditMixin:
    """Creating and editing page objects for DocView."""

    # ================= inline text editing =================
    def _open_editor(self, wrect, text, font, color, bg, multiline, on_done, min_w=80, spec=None):
        if self.editor:
            self.editor.finish()

        def done(result, final_spec):
            self._editor_shot = getattr(holder.get("editor"), "snapshot", None)
            self.editor = None
            self.canvas.setFocus()
            on_done(result, final_spec)
            self._editor_shot = None
            self.canvas.update()
            self.annot_selected.emit(self.sel.get("info") if self.sel else None)
        holder = {}
        self.editor = InlineEditor(self.canvas, wrect, text, font, color, bg, multiline, done, min_w,
                                   spec=spec, scale=self.scale)
        holder["editor"] = self.editor
        if spec is not None:
            self.editor_opened.emit(dict(spec))
        self.canvas.update()

    def _edit_with_editor_preview(self, i, base, shot, fn, content=False):
        """An edit made in the inline editor: the typed text stays on screen (the editor's picture)
        while the edit is recorded, then the exact object (or page) follows."""
        early = None
        if self.model.renderer.active and shot is not None:
            early = self._compose_w(i, base, [shot])
        return self._edit_page(i, fn, early=early, content=content)

    def edit_selected_text(self):
        """Type into the selected text box or note."""
        if not self.sel:
            return
        i, xref = self.sel["page"], self.sel["xref"]
        inf = self.sel.get("info") or annots.info(self._page(i), xref)
        if inf is None:
            return
        wr = self.to_widget_rect(i, inf["rect"])
        if inf["is_text"]:
            bg = self._background_without(i, xref)
            if bg is not None:
                self._bg[i] = bg
            spec = dict(inf["spec"])
            original = dict(spec)

            def done(text, final):
                shot = self._editor_shot
                bg = self._bg.pop(i, None)
                self._bg_wait.pop(i, None)
                if text is None:
                    self.canvas.update()
                    return
                if not text.strip():
                    self.delete_selected_annot()
                    return
                changes = {k: final[k] for k in ("font", "bold", "italic", "size", "color")
                           if final.get(k) != original.get(k)}
                if text == original["text"] and not changes:
                    return
                new = self._edit_with_editor_preview(
                    i, bg, shot, lambda d: annots.restyle_text(d[i], xref, text=text, **changes))
                self.select_annot(i, new)
            self._open_editor(wr, spec["text"], qfont_spec(spec, self.scale), spec["color"], spec.get("fill"),
                              True, done, spec=spec)
        else:
            # notes and other objects: edit their comment in a little yellow card next to them
            font = QFont()
            font.setPixelSize(13)
            card = QRectF(wr.right() + 6, wr.top(), 220, 60)

            def done(text, _spec):
                if text is not None:
                    self._edit_page(i, lambda d: annots.set_text(d[i], xref, text))
            self._open_editor(card, inf["content"], font, (0.1, 0.1, 0.1), (1.0, 0.96, 0.7), True, done, 220)
            self.message.emit("Type your comment — click away or Ctrl+Enter to finish")

    def _edit_pdf_line(self, i, line):
        """Edit a line of the PDF's own text right where it is."""
        wr = self.to_widget_rect(i, line["bbox"])
        b14 = ops.base14_for(line["font"], line["flags"])
        bold, italic = ops.line_style(line)
        color = ops.int_to_rgb(line["color"])
        spec = {"font": fonts.ORIGINAL, "base14": b14, "bold": bold, "italic": italic,
                "size": line["size"], "color": color}
        original = dict(spec, text=line["text"])
        bg = (0.16, 0.16, 0.16) if self.night else (1, 1, 1)
        shown = tuple(1 - c for c in color) if self.night else color

        def done(text, final):
            if text is None:
                return
            same_style = all(final.get(k) == original.get(k) for k in ("font", "bold", "italic", "size", "color"))
            if text == original["text"] and same_style:
                return
            self._edit_with_editor_preview(i, self._display_pixmap(i), self._editor_shot, lambda d: ops.replace_line(
                d[i], line, text.replace("\n", " "), final["size"], final["color"],
                font=final["font"], bold=final["bold"], italic=final["italic"]), content=True)
            self.message.emit("Text updated (Ctrl+Z to undo)")
        self._open_editor(wr, line["text"], qfont_spec(spec, self.scale), shown, bg, False, done,
                          min_w=int(wr.width()) + 4, spec=spec)
        self.message.emit("Editing text — Enter to apply, Esc to cancel")

    # ================= tool actions =================
    def _finish_band(self, d):
        i, t = d["page"], d["tool"]
        if (d["pos"] - d["start"]).manhattanLength() < 6:
            return
        rect = self.band_to_pdf_rect(i, d["start"], d["pos"])
        st = dict(self.style)
        new = None
        if t == "rect":
            new = self._edit_page(i, lambda doc: annots_style(doc[i].add_rect_annot(rect), st).xref)
        elif t == "ellipse":
            new = self._edit_page(i, lambda doc: annots_style(doc[i].add_circle_annot(rect), st).xref)
        elif t in ("line", "arrow"):
            p0, p1 = self.to_pdf(i, d["start"]), self.to_pdf(i, d["pos"])

            def fn(doc):
                a = doc[i].add_line_annot(p0, p1)
                if t == "arrow":
                    a.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_CLOSED_ARROW)
                    a.set_colors(stroke=st["stroke"], fill=st["stroke"])
                    a.set_border(width=st["width"])
                    if st["opacity"] < 1:
                        a.set_opacity(st["opacity"])
                    a.update()
                    return a.xref
                return annots_style(a, st, fill=False).xref
            new = self._edit_page(i, fn)
        elif t == "redact":
            if QMessageBox.question(self, "Redact", "Permanently remove everything inside this area?\n"
                                    "Text, images and graphics under it are deleted, not just covered.") \
                    == QMessageBox.Yes:
                self._edit_page(i, lambda doc: ops.redact(doc[i], rect), content=True)
        elif t == "whiteout":
            self._edit_page(i, lambda doc: ops.whiteout(doc[i], rect), content=True)
        if new:
            self.select_annot(i, new)
        self._finish_tool()

    def _click_tool(self, i, pos):
        pt = self.to_pdf(i, pos)
        t = self.tool
        if t == "textbox":
            self._new_text_box(i, pos)
        elif t == "note":
            self._new_note(i, pt)
        elif t == "edittext":
            line = ops.line_at(self._page(i), pt)
            if not line or not line["text"].strip():
                self.message.emit("No text there. Use Add Text to type somewhere new.")
                return
            self._edit_pdf_line(i, line)
        elif t == "signature":
            png = load_signature()
            if png is None:
                if not SignatureDialog(self).exec():
                    return
                png = load_signature()
                if png is None:
                    return
            self._place_image(i, pt, png, SIGNATURE_WIDTH)
        elif t == "image":
            path, _ = QFileDialog.getOpenFileName(self, "Choose image", "",
                                                  "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)")
            if path:
                img = QImage(path)
                if img.isNull():
                    self.message.emit("Couldn't read that image")
                    return
                from PySide6.QtCore import QBuffer, QIODevice
                buf = QBuffer()
                buf.open(QIODevice.WriteOnly)
                img.save(buf, "PNG")
                self._place_image(i, pt, bytes(buf.data()), 220)

    def _image_rect(self, i, pt, size, width):
        """Where an image of `size` (w, h px) clicked at pt goes: `width` pt wide, centred on the click."""
        w = float(width)
        h = w * size[1] / max(size[0], 1)
        page_rect = self._page(i).rect
        if w > page_rect.width * 0.9:
            w, h = page_rect.width * 0.9, page_rect.width * 0.9 * h / w
        q = pymupdf.Point(pt) * self._pages[i]["rot"]
        rect = pymupdf.Rect(q.x - w / 2, q.y - h / 2, q.x + w / 2, q.y + h / 2) * self._pages[i]["derot"]
        rect.normalize()
        return rect

    def _place_image(self, i, pt, png, width):
        img = QImage.fromData(png)
        rect = self._image_rect(i, pt, (img.width(), img.height()), width)
        self._ghost = None
        new = self._edit_page(i, lambda doc: annots.add_image_stamp(doc[i], rect, png))
        self.select_annot(i, new)
        self.message.emit("Drag to move, pull a handle to resize (proportions are kept)")
        self._finish_tool()

    def _new_text_box(self, i, pos):
        st = dict(self.style)
        spec = {"font": fonts.nearest_builtin(st["font"]), "bold": st["bold"], "italic": st["italic"],
                "size": st["fontsize"], "color": st["text_color"], "fill": st["fill"]}
        size = spec["size"]
        wr = QRectF(pos.x(), pos.y() - size * self.scale * 0.6, 40, size * self.scale * 1.3)

        def done(text, final):
            if not text or not text.strip():
                return
            tl = self.to_pdf(i, QPointF(wr.left(), wr.top()))
            final = dict(final, font=fonts.nearest_builtin(final.get("font")))
            new = self._edit_with_editor_preview(
                i, self._display_pixmap(i), self._editor_shot,
                lambda doc: annots.add_text_box(doc[i], tl, text, final, opacity=st["opacity"]))
            self.select_annot(i, new)
        self._finish_tool()
        self._open_editor(wr, "", qfont_spec(spec, self.scale), spec["color"], spec["fill"], True, done,
                          min_w=60, spec=spec)
        self.message.emit("Type your text — click away or Ctrl+Enter to finish")

    def _new_note(self, i, pt):
        wr = self.to_widget_rect(i, pymupdf.Rect(pt.x, pt.y, pt.x + 20, pt.y + 20))
        color = self.style["highlight"]
        font = QFont()
        font.setPixelSize(13)
        card = QRectF(wr.right() + 6, wr.top(), 220, 60)

        def done(text, _spec):
            if not text or not text.strip():
                return

            def fn(doc):
                a = doc[i].add_text_annot(pt, text, icon="Note")
                a.set_colors(stroke=color)
                a.update()
                return a.xref
            self.select_annot(i, self._edit_page(i, fn))
        self._finish_tool()
        self._open_editor(card, "", font, (0.1, 0.1, 0.1), (1.0, 0.96, 0.7), True, done, 220)
        self.message.emit("Type your note — click away or Ctrl+Enter to finish")

    def apply_markup(self, kind):
        if not self.sel_words:
            return
        i, rects = self.sel_page, ops.merge_line_rects(self.sel_words)
        color = self.style["highlight"] if kind == "highlight" else self.style["stroke"]
        self._edit_page(i, lambda d: ops.add_markup(d[i], kind, rects, color))
        self.model.marks_made += 1
        self.sel_words, self.sel_page = [], None
        self.selection_changed.emit(False)
        self.canvas.update()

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

    def _is_signed(self, name) -> bool:
        try:
            return any(s["field"] == name for s in self._signatures())
        except Exception:  # noqa: BLE001 - no signing support installed: treat as not signed
            log.debug("signatures can't be read", exc_info=True)
            return False

    def _signatures(self):
        from dahon import sign
        if not sign.available():
            return []
        return sign.signatures(*self.model.signature_bytes())

    def _show_signature(self, name):
        try:
            info = next((s for s in self._signatures() if s["field"] == name), None)
        except Exception as e:  # noqa: BLE001
            info = {"summary": f"This signature can't be checked: {e}"}
        if info is None:
            self.message.emit("This signature field is signed, but the signature can't be read.")
            return
        extra = []
        if info.get("reason"):
            extra.append(f"Reason: {info['reason']}")
        if info.get("location"):
            extra.append(f"Place: {info['location']}")
        QMessageBox.information(self, "Signature", info["summary"] + ("\n\n" + "\n".join(extra) if extra else ""))

    def _fill_widget(self, i, xref):
        page = self._page(i)
        wdg = next((w for w in page.widgets() if w.xref == xref), None)
        if wdg is None:
            return

        def setter(val_fn):
            def fn(doc):
                for w in doc[i].widgets():
                    if w.xref == xref:
                        w.field_value = val_fn(w)
                        w.update()
            return fn
        ft = wdg.field_type
        if ft == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
            off = wdg.field_value in (False, "Off", "")
            self.model.edit(setter(lambda w: (w.on_state() or True) if off else False))
        elif ft == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
            self.model.edit(setter(lambda w: w.on_state() or True))
        elif ft == pymupdf.PDF_WIDGET_TYPE_TEXT:
            # type straight into the field
            wr = self.to_widget_rect(i, wdg.rect)
            size = wdg.text_fontsize or 11
            font = qfont_for("helv", (size if size > 0 else 11) * self.scale)
            multiline = bool(wdg.field_flags & 4096)

            def done(text, _spec):
                if text is not None and text != (wdg_value or ""):
                    self.model.edit(setter(lambda w: text))
            wdg_value = str(wdg.field_value or "")
            self._open_editor(wr, wdg_value, font, (0, 0, 0), (0.92, 0.95, 1.0), multiline, done,
                              min_w=int(wr.width()))
        elif ft in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX):
            dlg = FormFieldDialog(self, wdg)
            if dlg.exec():
                val = dlg.value()
                self.model.edit(setter(lambda w: val))
        elif ft == pymupdf.PDF_WIDGET_TYPE_SIGNATURE:
            if wdg.field_value or self._is_signed(wdg.field_name):
                self._show_signature(wdg.field_name)
            else:
                self.sign_field.emit(wdg.field_name)
