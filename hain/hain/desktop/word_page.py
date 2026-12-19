"""Layout, References, View and File commands: page setup, header/footer and page numbers, table of contents,
statistics, view modes, printing, document properties and autosave/recovery.
"""
from __future__ import annotations

import os
import re

from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import QMenu, QMessageBox

from . import comments as cm
from . import dialogs, layout, notes, outline
from . import trackchanges as tc
from .recovery import Recovery
from .word_common import APP, count_words


class WordPageMixin:
    """Page layout, view, print, properties and recovery (mixed into WordMixin)."""

    # ---- header/footer, page numbers
    def _set_setup(self, s: layout.PageSetup, msg: str = ""):
        doc = self.editor.document()
        layout.set_setup(doc, s)
        doc.setModified(True)
        self.editor.apply_layout()
        if msg:
            self.statusBar().showMessage(msg, 4000)

    def header_footer_dialog(self):
        dlg = layout.HeaderFooterDialog(self.editor.setup, self)
        if dlg.exec():
            self._set_setup(dlg.result_setup())
            if not self.editor.paged:
                self.statusBar().showMessage("Headers and footers show in Print layout (View tab) and when printed.",
                                             6000)

    def _fill_numbers_menu(self, menu: QMenu):
        menu.clear()
        s = self.editor.setup
        for key, label in layout.NUMBER_POSITIONS.items():
            a = menu.addAction(label if key != "none" else "No page numbers")
            a.setCheckable(True)
            a.setChecked(s.numbers == key)
            a.triggered.connect(lambda _=False, k=key: self._set_numbers(position=k))
        menu.addSeparator()
        for key, label in layout.NUMBER_FORMATS.items():
            a = menu.addAction(f"Format: {label}")
            a.setCheckable(True)
            a.setChecked(s.number_format == key)
            a.setEnabled(s.numbers != "none")
            a.triggered.connect(lambda _=False, k=key: self._set_numbers(fmt=k))
        menu.addSeparator()
        menu.addAction(self.a_header_footer)

    def _set_numbers(self, position=None, fmt=None):
        s = self.editor.setup
        if position is not None:
            s.numbers = position
        if fmt is not None:
            s.number_format = fmt
        self._set_setup(s)

    # ================================================================ Layout
    def _fill_margins_menu(self):
        m = self.margins_menu
        m.clear()
        s = self.editor.setup
        cur = s.margin_preset()
        for name, (t, b, l_, r) in layout.MARGINS.items():
            a = m.addAction(f"{name}    top {t:g}″  bottom {b:g}″  left {l_:g}″  right {r:g}″")
            a.setCheckable(True)
            a.setChecked(cur == name)
            a.triggered.connect(lambda _=False, v=(t, b, l_, r), n=name: self._set_margins(v, n))
        m.addSeparator()
        m.addAction("Custom margins…", self.page_setup_dialog)

    def _set_margins(self, v, name):
        s = self.editor.setup
        s.top, s.bottom, s.left, s.right = v
        self._set_setup(s, f"Margins: {name}")

    def _fill_orient_menu(self):
        m = self.orient_menu
        m.clear()
        s = self.editor.setup
        for land, label in ((False, "Portrait"), (True, "Landscape")):
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(s.landscape == land)
            a.triggered.connect(lambda _=False, v=land: self._set_orientation(v))

    def _set_orientation(self, land: bool):
        s = self.editor.setup
        s.landscape = land
        self._set_setup(s)

    def _fill_size_menu(self):
        m = self.size_menu
        m.clear()
        s = self.editor.setup
        for key, label in layout.SIZE_LABELS.items():
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(s.size == key)
            a.triggered.connect(lambda _=False, k=key: self._set_size_name(k))
        m.addSeparator()
        m.addAction("More paper sizes…", lambda: self.page_setup_dialog("size"))

    def _set_size_name(self, key):
        s = self.editor.setup
        s.set_size(key)
        self._set_setup(s, f"Paper size: {key}")

    def page_setup_dialog(self, tab="margins"):
        dlg = layout.PageSetupDialog(self.editor.setup, self, tab if isinstance(tab, str) else "margins")
        if dlg.exec():
            self._set_setup(dlg.result_setup())

    # ================================================================ References
    def insert_toc(self):
        if self.md_mode:
            return
        n = outline.insert_or_update_toc(self.editor)
        self.statusBar().showMessage(f"Table of contents: {n} heading{'s' if n != 1 else ''}. "
                                     "Ctrl+click an entry to go there." if n else
                                     "Table of contents inserted. Add headings (Home ▸ Heading 1–3), then "
                                     "Update table.", 7000)

    def remove_toc(self):
        if not outline.remove_toc(self.editor):
            self.statusBar().showMessage("There's no table of contents in this document.", 4000)

    # ================================================================ Review
    def stats(self) -> tuple[dict, bool]:
        e = self.editor
        doc = e.document()
        c = e.textCursor()
        sel = c.hasSelection()
        # the text as it reads with its tracked changes accepted: deleted text doesn't count
        text = tc.visible_text(doc, c.selectionStart(), c.selectionEnd()) if sel else tc.visible_text(doc)
        lines = 0
        paras = 0
        lo, hi = (c.selectionStart(), c.selectionEnd()) if sel else (0, doc.characterCount())
        b = doc.findBlock(lo)
        first_page = last_page = None
        lay = doc.documentLayout()
        while b.isValid() and b.position() <= hi:
            if b.text().strip():
                paras += 1
            bl = b.layout()
            if bl is not None:
                for i in range(bl.lineCount()):
                    ln = bl.lineAt(i)
                    s = b.position() + ln.textStart()
                    if s + ln.textLength() >= lo and s <= hi:
                        lines += 1
            if e.paged:
                pg = e.page_of(lay.blockBoundingRect(b).top())
                first_page = pg if first_page is None else first_page
                last_page = pg
            b = b.next()
        if sel:
            pages = (last_page - first_page + 1) if e.paged and first_page else 1
        else:
            pages = e.page_count() if e.paged else layout.page_count(doc)
        clean = text.replace(" ", "\n").replace(" ", "\n").replace("￼", "")
        st = {"pages": pages, "words": count_words(clean), "chars": len(re.sub(r"\s", "", clean)),
              "chars_spaces": len(clean.replace("\n", "")), "paragraphs": paras, "lines": lines}
        return st, sel

    def word_count_dialog(self):
        st, sel = self.stats()
        dialogs.WordCountDialog(st, sel, self).exec()

    # ================================================================ View
    def set_view(self, paged: bool):
        notes.set_paged(self.editor.document(), paged)
        self.editor.set_paged(paged)
        self.a_print_layout.setChecked(paged)
        self.a_web_layout.setChecked(not paged)

    def toggle_nav(self, on: bool):
        self.nav.setVisible(on)
        if on:
            self.nav.refresh(self.editor.document(), self.editor.textCursor().blockNumber())
            sizes = self.split.sizes()
            if sizes and sizes[0] < 150:
                sizes[0] = 230
                self.split.setSizes(sizes)

    def _jump_block(self, bn: int):
        b = self.editor.document().findBlockByNumber(bn)
        if b.isValid():
            c = QTextCursor(b)
            self.editor.setTextCursor(c)
            self.editor.scroll_to_cursor(c)
            self.editor.setFocus()

    def toggle_focus(self, on: bool):
        if on:
            self._focus_state = (self.isFullScreen(), self.isMaximized(), self.left.isVisible(),
                                 self.right.isVisible(), self.nav.isVisible())
            for wdg in (self.ribbon, self.left, self.right, self.nav, self.statusBar()):
                wdg.hide()
            self.showFullScreen()
            self.statusBar().showMessage("")
        else:
            st = getattr(self, "_focus_state", (False, False, True, True, False))
            self.ribbon.show()
            self.statusBar().show()
            self.left.setVisible(st[2])
            self.right.setVisible(st[3])
            self.nav.setVisible(st[4])
            if st[0]:
                self.showFullScreen()
            elif st[1]:
                self.showMaximized()
            else:
                self.showNormal()
        self.a_focus_exit.setEnabled(on)
        self.editor.setFocus()

    # ================================================================ File
    def print_document(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageLayout(self.editor.setup.qpage_layout())
        printer.setDocName(os.path.splitext(os.path.basename(self.path or "Untitled"))[0])
        dlg = QPrintDialog(printer, self)
        dlg.setWindowTitle("Print")
        if dlg.exec():
            n = layout.render(self._print_document(), printer)
            self.statusBar().showMessage(f"Sent {n} page{'s' if n != 1 else ''} to the printer.", 5000)

    def print_preview(self):
        from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageLayout(self.editor.setup.qpage_layout())
        dlg = QPrintPreviewDialog(printer, self)
        dlg.setWindowTitle("Print preview")
        doc = self._print_document()
        dlg.paintRequested.connect(lambda p: layout.render(doc, p))
        dlg.resize(1000, 800)
        dlg.exec()

    def _print_document(self) -> QTextDocument:
        doc = self._export_document()
        if doc is not self.editor.document():
            layout.copy_meta(self.editor.document(), doc)
        return doc

    def properties_dialog(self):
        doc = self.editor.document()
        props = layout.get_meta(doc, "props", {}) or {}
        if not props.get("author"):
            props["author"] = cm.user_name(self.settings)
        st, _ = self.stats() if not self.editor.textCursor().hasSelection() else (None, None)
        info = ""
        if st:
            info = f"{st['pages']} page{'s' if st['pages'] != 1 else ''} · {st['words']:,} words · " \
                   f"{st['chars_spaces']:,} characters"
        dlg = dialogs.PropertiesDialog(props, info, self)
        if dlg.exec():
            new = dlg.props()
            if new != {k: props.get(k, "") for k in new}:
                layout.set_meta(doc, "props", new)
                doc.setMetaInformation(QTextDocument.DocumentTitle, new.get("title", ""))
                doc.setModified(True)
            if new.get("author"):
                self.settings.setValue("user_name", new["author"])
                self.editor.track_author = new["author"]

    # ---- autosave / recovery
    def autosave(self):
        doc = self.editor.document()
        if not doc.isModified():
            self.recovery.heartbeat()
            return
        try:
            self.recovery.save(doc, self.path, self.md_mode)
        except Exception as err:  # noqa: BLE001 - autosave must never interrupt writing
            self.statusBar().showMessage(f"Autosave failed: {err}", 5000)

    def offer_recovery(self):
        pending = Recovery.pending()
        if not pending:
            return
        info = pending[0]
        name = os.path.basename(info.get("path") or "") or "an untitled document"
        import datetime as dt
        when = dt.datetime.fromtimestamp(info.get("time", 0)).strftime("%d %b %Y, %H:%M")
        box = QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QMessageBox.Question)
        box.setText(f"{APP} didn't close properly last time.")
        box.setInformativeText(f"Recover your unsaved changes to {name} (autosaved {when})?")
        rec = box.addButton("Recover", QMessageBox.AcceptRole)
        box.addButton("Discard", QMessageBox.DestructiveRole)
        box.exec()
        if box.clickedButton() is rec:
            if not self._confirm_discard():
                return
            last_dir = self.settings.value("last_dir")
            self.open_path(info["data"])
            # the recovery copy is not a document of its own: keep it out of Recent and the last folder
            self.settings.setValue("recent", [p for p in (self.settings.value("recent", []) or [])
                                              if p != info["data"]])
            if last_dir:
                self.settings.setValue("last_dir", last_dir)
            self.path = None
            self.editor.document().setModified(True)
            self._title()
            orig = info.get("path")
            self.banner.setText("Recovered from autosave" + (f" of {os.path.basename(orig)}" if orig else "") +
                                ". Save it to keep these changes.")
            self.banner.show()
        Recovery.discard(info)
