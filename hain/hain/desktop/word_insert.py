"""Insert-tab commands: text and symbols, page breaks and rules, tables, pictures and hyperlinks."""
from __future__ import annotations

import os
import uuid

from PySide6.QtCore import QByteArray, QUrl
from PySide6.QtGui import (QColor, QImage, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat, QTextImageFormat,
                           QTextLength)
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox

from . import dialogs, docio, layout, tables
from .word_common import APP, IMAGE_FILTER, _fragments


class WordInsertMixin:
    """Insert commands, pictures and hyperlinks (mixed into WordMixin)."""

    # ================================================================ Insert
    def insert_text(self, text: str):
        c = self.editor.textCursor()
        if self.md_mode:
            c.insertText(text, QTextCharFormat())
        elif self.editor.tracking():
            self.editor.replace_text(c, text)
        else:
            c.insertText(text)      # Qt drops the picture format if the cursor sits right after an image
        self.editor.setFocus()

    def insert_symbol(self, ch: str):
        self.insert_text(ch)

    def date_dialog(self):
        dlg = dialogs.DateTimeDialog(self)
        if dlg.exec() and dlg.text():
            self.insert_text(dlg.text())

    def insert_page_break(self):
        if self.md_mode:
            return
        self.editor.insert_page_break()
        self.editor.setFocus()

    def insert_hr(self):
        if self.md_mode:
            return
        c = self.editor.textCursor()
        c.beginEditBlock()
        bf = docio.block_format()
        bf.setProperty(QTextFormat.BlockTrailingHorizontalRulerWidth, QTextLength(QTextLength.PercentageLength, 100))
        bf.setBottomMargin(8)
        if c.block().text():
            c.movePosition(QTextCursor.EndOfBlock)
            c.insertBlock(bf, docio.base_char_format())
        else:
            c.setBlockFormat(bf)
        nb = docio.block_format()
        docio.apply_style_to_block_format(nb, "Normal")
        c.insertBlock(nb, docio.base_char_format())
        c.endEditBlock()
        self.editor.setTextCursor(c)
        self.editor.setFocus()

    def _fill_table_menu(self):
        self.table_menu.clear()
        tables.fill_menu(self.table_menu, self.editor, True, self.insert_table, self.insert_table_dialog)

    def insert_table(self, rows: int, cols: int, header: bool = True):
        if self.md_mode:
            return
        tables.insert_table(self.editor, rows, cols, header)
        self.editor.setFocus()

    def insert_table_dialog(self):
        dlg = tables.InsertTableDialog(self)
        if dlg.exec():
            self.insert_table(dlg.rows.value(), dlg.cols.value(), dlg.header.isChecked())

    def _content_width_px(self) -> float:
        s = self.editor.setup
        return (s.page_inches()[0] - s.left - s.right) * layout.PPI

    def insert_picture(self, path: str | None = None):
        if self.md_mode:
            return
        if not path:
            start = self.settings.value("picture_dir", os.path.dirname(self.path) if self.path else
                                        os.path.expanduser("~"))
            path, _ = QFileDialog.getOpenFileName(self, "Insert picture", start, IMAGE_FILTER)
            if not path:
                return
            self.settings.setValue("picture_dir", os.path.dirname(path))
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as err:
            QMessageBox.warning(self, APP, f"Couldn't read the picture:\n{err}")
            return
        self.insert_image_data(data)

    def insert_image_data(self, data: bytes) -> bool:
        img = QImage.fromData(QByteArray(data))
        if img.isNull():
            QMessageBox.warning(self, APP, "That file isn't a picture Hain can read.")
            return False
        ok = data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:4] == b"GIF8" or \
            data[:2] == b"BM"
        ext = ".png" if data[:4] == b"\x89PNG" else ".jpg" if data[:3] == b"\xff\xd8\xff" else \
            ".gif" if data[:4] == b"GIF8" else ".bmp" if data[:2] == b"BM" else ".png"
        if not ok:   # webp, tiff…: store as PNG so Word can open it
            from PySide6.QtCore import QBuffer, QIODevice
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            data = bytes(ba)
        name = f"hain-img:{uuid.uuid4().hex[:12]}{ext}"
        doc = self.editor.document()
        doc.addResource(QTextDocument.ImageResource, QUrl(name), QByteArray(data))
        dpi = img.dotsPerMeterX() * 0.0254 if img.dotsPerMeterX() > 0 else 96
        w = img.width() * 96 / max(dpi, 1)
        h = img.height() * 96 / max(dpi, 1)
        maxw = self._content_width_px()
        if w > maxw:
            h, w = h * maxw / w, maxw
        f = QTextImageFormat()
        f.setName(name)
        f.setWidth(round(w, 1))
        f.setHeight(round(h, 1))
        self.editor.textCursor().insertImage(f)
        self.editor.setFocus()
        return True

    def _image_at(self, click: QTextCursor):
        for d in (0, -1):
            c = QTextCursor(click)
            c.clearSelection()
            if d:
                if not c.movePosition(QTextCursor.PreviousCharacter):
                    continue
            c.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
            f = c.charFormat()
            if f.isImageFormat() and c.selectedText() == "￼":
                return c, f.toImageFormat()
        return None, None

    def _image_hook(self, menu: QMenu, cursor, click):
        c, f = self._image_at(click)
        if c is None:
            return
        menu.addAction("Picture size…", lambda: self.picture_size(c, f))

    def picture_size(self, c: QTextCursor, f: QTextImageFormat):
        res = self.editor.document().resource(QTextDocument.ImageResource, QUrl(f.name()))
        img = QImage.fromData(res) if isinstance(res, QByteArray) else (res if isinstance(res, QImage) else QImage())
        nat = (img.width(), img.height()) if not img.isNull() else (int(f.width() or 100), int(f.height() or 100))
        w = f.width() or nat[0]
        h = f.height() or (nat[1] * w / nat[0] if nat[0] else nat[1])
        dlg = dialogs.PictureSizeDialog(w, h, nat, self._content_width_px(), self)
        if dlg.exec():
            nw, nh = dlg.size_px()
            nf = QTextImageFormat(f)
            nf.setWidth(round(nw, 1))
            nf.setHeight(round(nh, 1))
            c.setCharFormat(nf)

    # ---- hyperlinks
    def _link_extent(self, pos: int):
        """(start, end, href) of the link around `pos`, or None."""
        doc = self.editor.document()
        b = doc.findBlock(pos)
        it = b.begin()
        frs = []
        while not it.atEnd():
            fr = it.fragment()
            if fr.isValid():
                frs.append((fr.position(), fr.position() + fr.length(), fr.charFormat()))
            it += 1
        for i, (s, e, f) in enumerate(frs):
            if f.isAnchor() and f.anchorHref() and s <= pos <= e and (pos < e or i + 1 == len(frs) or
                                                                      not frs[i + 1][2].isAnchor()):
                href = f.anchorHref()
                lo, hi = i, i
                while lo > 0 and frs[lo - 1][2].anchorHref() == href:
                    lo -= 1
                while hi + 1 < len(frs) and frs[hi + 1][2].anchorHref() == href:
                    hi += 1
                return frs[lo][0], frs[hi][1], href
        return None

    def edit_hyperlink(self):
        c = self.editor.textCursor()
        ext = None if self.md_mode else self._link_extent(c.position() if not c.hasSelection() else
                                                         c.selectionStart())
        if ext:
            c.setPosition(ext[0])
            c.setPosition(ext[1], QTextCursor.KeepAnchor)
        text = c.selectedText().replace(" ", " ")
        dlg = dialogs.HyperlinkDialog(text, ext[2] if ext else "", bool(ext), self)
        if not dlg.exec():
            return
        if dlg.removed and ext:
            self._unlink(ext[0], ext[1])
            return
        url = dlg.address()
        shown = dlg.text.text() or url
        if not url:
            return
        if self.md_mode:
            c.insertText(f"[{shown}]({url})")
            return
        c.beginEditBlock()
        f = QTextCharFormat(c.charFormat())
        f.setAnchor(True)
        f.setAnchorHref(url)
        f.setForeground(QColor("#0563c1"))
        f.setFontUnderline(True)
        if c.hasSelection() and c.selectedText().replace(" ", " ") == shown:
            c.mergeCharFormat(f)
        else:
            c.insertText(shown, f)
        c.endEditBlock()
        plain = QTextCharFormat(f)
        plain.setAnchor(False)
        plain.clearProperty(QTextFormat.AnchorHref)
        plain.clearForeground()
        plain.setFontUnderline(False)
        self.editor.setTextCursor(c)
        self.editor.setCurrentCharFormat(plain)

    def _unlink(self, s: int, e: int):
        c = QTextCursor(self.editor.document())
        c.setPosition(s)
        c.setPosition(e, QTextCursor.KeepAnchor)
        c.beginEditBlock()
        for pos, n, fr in _fragments(c):
            nf = QTextCharFormat(fr)
            nf.setAnchor(False)
            nf.clearProperty(QTextFormat.AnchorHref)
            nf.clearForeground()
            nf.setFontUnderline(False)
            cc = QTextCursor(self.editor.document())
            cc.setPosition(pos)
            cc.setPosition(pos + n, QTextCursor.KeepAnchor)
            cc.setCharFormat(nf)
        c.endEditBlock()

    def _link_hook(self, menu: QMenu, cursor, click):
        ext = self._link_extent(click.position())
        if not ext or self.md_mode:
            return
        menu.addAction("Open link", lambda: self._follow_link(ext[2]))
        menu.addAction("Edit link…", self.edit_hyperlink)
        menu.addAction("Remove link", lambda: self._unlink(ext[0], ext[1]))

    def _follow_link(self, href: str):
        if not self.editor.follow_link(href):
            self.statusBar().showMessage(f"Couldn't find {href} in this document.", 5000)
