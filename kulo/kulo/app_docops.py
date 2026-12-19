"""MainWindow's document operations: compress, OCR, export, print, merge / split, stamps, security."""
from __future__ import annotations

import os

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QInputDialog, QLabel, QMessageBox, QProgressDialog

from . import activity, ops
from .dialogs import MergeDialog, MetadataDialog, PageNumbersDialog, SecurityDialog


class DocOpsMixin:
    """Whole-document operations."""

    def save_compressed(self):
        m = self.model()
        base, _ = os.path.splitext(m.path or "Untitled.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save Compressed Copy", base + "_small.pdf", "PDF (*.pdf)")
        if not path:
            return
        copy = m.detached_copy()     # garbage collection and clean rewrite the document they run on
        try:
            before = len(copy.tobytes(no_new_id=True))
            opts = dict(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
            try:
                data = copy.tobytes(use_objstms=1, **opts)
            except TypeError:
                data = copy.tobytes(**opts)
        finally:
            copy.close()
        with open(path, "wb") as f:
            f.write(data)
        QMessageBox.information(self, "Compressed", f"{before / 1e6:.2f} MB → {len(data) / 1e6:.2f} MB\n\n"
                                "For scanned PDFs, also try Document → Downsample Images.")

    def downsample(self):
        m = self.model()
        dpi, ok = QInputDialog.getInt(self, "Downsample images", "Target resolution (DPI):", 150, 50, 600)
        if ok:
            res = m.edit(lambda d: ops.compress_images(d, dpi=dpi))
            if res is False:
                QMessageBox.information(self, "Downsample", "Downsampling needs Pillow: pip install pillow")
            else:
                self.statusBar().showMessage("Images downsampled. Save to keep.", 6000)

    # ================= text recognition =================
    def ocr_dialog(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout
        from . import ocr
        m, v = self.model(), self.view()
        if not m:
            return
        td = ocr.tessdata()
        langs = ocr.languages(td)
        if not td or not langs:
            QMessageBox.information(self, "Recognise Text", ocr.INSTALL_HELP)
            return
        scans = ocr.scanned_pages(m.doc)
        here = v.current_page if v else 0
        dlg = QDialog(self)
        dlg.setWindowTitle("Recognise Text (OCR)")
        form = QFormLayout(dlg)
        scope = QComboBox()
        choices = []
        if scans:
            choices.append((f"Pages without text ({len(scans)} of {m.page_count})", scans))
        choices += [(f"This page ({here + 1})", [here]), (f"Every page ({m.page_count})", list(range(m.page_count)))]
        for label, _ in choices:
            scope.addItem(label)
        lang = QComboBox()
        lang.setEditable(True)
        default = ocr.default_language(langs)
        lang.addItems([default] + [l for l in langs if l != default])
        form.addRow("Pages:", scope)
        form.addRow("Language:", lang)
        hint = QLabel("Adds an invisible text layer: the pages look the same, but their text becomes selectable "
                      "and searchable. About 2-5 seconds per page.")
        hint.setWordWrap(True)
        form.addRow(hint)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("Recognise")
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        form.addRow(box)
        if not dlg.exec():
            return
        language = lang.currentText().strip() or default
        err = ocr.check_language(language, langs)
        if err:
            QMessageBox.warning(self, "Recognise Text", err)
            return
        self.run_ocr(m, choices[scope.currentIndex()][1], language)

    def run_ocr(self, m, pages, language):
        """Recognise off the window's thread (in the OCR worker process, every build), then add all pages as one
        undo step."""
        from . import ocr
        from .jobs import OcrJob
        progress = QProgressDialog("Recognising text…", "Cancel", 0, len(pages), self)
        progress.setWindowModality(Qt.WindowModal)     # no edits to this document while it runs
        progress.setMinimumDuration(0)
        progress.setValue(0)
        results, errors = {}, []
        state = {"over": False}       # finished, cancelled or failed: later messages are ignored
        job = OcrJob(m.current_bytes(), pages, language, ocr.DPI, self)
        self._ocr_job = job

        def finish():
            progress.close()
            if not results:
                QMessageBox.warning(self, "Recognise Text", "No text was recognised."
                                    + (f"\n\n{errors[0]}" if errors else ""))
                return
            n = m.edit(lambda d: ocr.apply(d, results), pages=results.keys())
            for i in range(self.tabs.count()):            # the scan hint has done its job
                if self.tabs.widget(i).model is m:
                    self.tabs.widget(i).hint.hide()
            msg = f"Recognised {n} words on {len(results)} page(s). Save to keep."
            if errors:
                msg += f" {len(errors)} page(s) failed."
            self.statusBar().showMessage(msg, 10000)

        def on_message(msg):
            if msg.get("over"):
                self._ocr_job = None
            if state["over"]:
                return
            if "page" in msg:
                if "words" in msg:
                    results[msg["page"]] = msg["words"]
                else:
                    errors.append(f"page {msg['page'] + 1}: {msg.get('error')}")
                progress.setValue(len(results) + len(errors))
                progress.setLabelText(f"Recognising text… {len(results) + len(errors)} of {len(pages)} pages")
            elif msg.get("done"):
                state["over"] = True
                finish()
            elif msg.get("failed") or msg.get("over"):
                state["over"] = True
                progress.close()
                QMessageBox.warning(self, "Recognise Text", "Text recognition stopped."
                                    + (f"\n\n{msg['failed']}" if msg.get("failed") else ""))

        def cancel():
            state["over"] = True
            job.cancel()

        job.message.connect(on_message)
        progress.canceled.connect(cancel)
        job.start()

    def export_notes(self):
        from .notes_export import export_note
        path = export_note(self, self.model(), self.settings)
        if path:
            activity.record("kulo", "source-note", ref=path, note="highlights exported")
            self.statusBar().showMessage(f"Wrote {path}", 6000)

    def copy_notes(self):
        from .notes_export import copy_highlights
        n = copy_highlights(self, self.model())
        self.statusBar().showMessage(f"Copied {n} highlight(s) and note(s) as Markdown", 5000)

    def export_text(self):
        m = self.model()
        path, _ = QFileDialog.getSaveFileName(self, "Export text", os.path.splitext(m.title)[0] + ".txt", "Text (*.txt)")
        if path:
            ops.export_text(m.doc, path)

    def export_markdown(self):
        m = self.model()
        path, _ = QFileDialog.getSaveFileName(self, "Export as Markdown", os.path.splitext(m.title)[0] + ".md",
                                              "Markdown (*.md)")
        if not path:
            return
        from dahon.markdown import pdf_to_markdown, to_markdown
        images = os.path.splitext(path)[0] + "_images"
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if m.source_book:                            # the book's own structure, its pictures beside the note
                md = to_markdown(m.source_book, images, os.path.basename(images))
            else:
                md = pdf_to_markdown(m.doc)
            with open(path, "w", encoding="utf-8") as f:
                f.write(md)
        finally:
            QApplication.restoreOverrideCursor()
            if os.path.isdir(images) and not os.listdir(images):
                os.rmdir(images)
        if not md.strip():
            self.statusBar().showMessage("No text to export: if it's a scan, use Document > Recognise Text first",
                                         8000)
        else:
            self.statusBar().showMessage(f"Wrote {path}", 6000)

    def export_images(self):
        m = self.model()
        folder = QFileDialog.getExistingDirectory(self, "Export all pages to")
        if folder:
            dpi, ok = QInputDialog.getInt(self, "Resolution", "DPI:", 150, 36, 600)
            if ok:
                ops.export_images(m.doc, range(m.page_count), folder, os.path.splitext(m.title)[0], dpi)
                self.statusBar().showMessage(f"Exported {m.page_count} images to {folder}", 6000)

    def print_doc(self):
        """Pages are drawn at up to 300 dpi in the render worker, off the window's thread; this only hands them to
        the printer as they arrive."""
        from .jobs import PrintJob
        m = self.model()
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(m.title)
        printer.setFromTo(1, m.page_count)
        dlg = QPrintDialog(printer, self)
        if dlg.exec() != QPrintDialog.Accepted:
            return
        first, last = printer.fromPage() or 1, printer.toPage() or m.page_count
        dpi = min(printer.resolution(), 300)
        progress = QProgressDialog("Printing…", "Cancel", first - 1, last, self)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        painter = QPainter(printer)
        area = painter.viewport()
        job = PrintJob(m.current_bytes(), m.password, range(first - 1, last), dpi, area.size(), self)
        self._print_job = job
        state = {"printed": 0, "over": False}

        def end(error=None):
            if state["over"]:
                return
            state["over"] = True
            painter.end()
            progress.close()
            if error:
                QMessageBox.warning(self, "Print", f"Printing stopped.\n\n{error}")

        def on_message(msg):
            if msg.get("over"):
                self._print_job = None
                end()
            if state["over"]:
                return
            if "image" in msg:
                img = msg["image"]
                if state["printed"]:
                    printer.newPage()
                x = (area.width() - img.width()) // 2
                painter.drawImage(x, 0, img)
                state["printed"] += 1
                job.release()
                progress.setValue(msg["page"] + 1)
            elif msg.get("done"):
                end()
            elif msg.get("failed"):
                end(msg["failed"])

        def cancel():
            job.cancel()
            end()

        job.message.connect(on_message)
        progress.canceled.connect(cancel)
        job.start()

    # ================= document tools =================
    def merge(self):
        m = self.model()
        dlg = MergeDialog(self, [m.path] if m and m.path else [])
        if not dlg.exec() or len(dlg.paths()) < 1:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save merged PDF", "merged.pdf", "PDF (*.pdf)")
        if path:
            ops.merge_files(dlg.paths(), path)
            self.open_file(path)

    def split(self):
        m = self.model()
        text, ok = QInputDialog.getText(
            self, "Split", f"Page ranges, one output file per range (document has {m.page_count} pages).\n"
                           "Examples:  1-3, 4-10, 11-     or  'every 2'", text="every 1")
        if not ok or not text.strip():
            return
        t = text.strip().lower()
        if t.startswith("every"):
            n = max(1, int(t.split()[-1]))
            groups = [list(range(i, min(i + n, m.page_count))) for i in range(0, m.page_count, n)]
        else:
            groups = ops.parse_ranges(t, m.page_count)
        if not groups:
            return
        folder = QFileDialog.getExistingDirectory(self, "Save parts to", os.path.dirname(m.path or ""))
        if folder:
            paths = ops.split_doc(m.doc, groups, folder, os.path.splitext(m.title)[0])
            QMessageBox.information(self, "Split", f"Created {len(paths)} files in\n{folder}")

    def page_numbers(self):
        dlg = PageNumbersDialog(self)
        if dlg.exec():
            fmt, size, pos = dlg.values()
            self.model().edit(lambda d: ops.add_page_numbers(d, fmt, size, pos))

    def watermark(self):
        text, ok = QInputDialog.getText(self, "Watermark", "Watermark text:", text="CONFIDENTIAL")
        if ok and text:
            self.model().edit(lambda d: ops.add_watermark(d, text))

    def flatten(self):
        if QMessageBox.question(self, "Flatten", "Make all annotations and form fields part of the page?\n"
                                "They will no longer be editable.") == QMessageBox.Yes:
            self.model().edit(lambda d: d.bake(), structural=True)

    def protect(self):
        dlg = SecurityDialog(self)
        if dlg.exec():
            m = self.model()
            path, _ = QFileDialog.getSaveFileName(self, "Save protected copy",
                                                  os.path.splitext(m.path or "Untitled")[0] + "_protected.pdf", "PDF (*.pdf)")
            if path:
                data = dlg.values()
                copy = m.detached_copy()
                try:
                    copy.save(path, garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                              user_pw=data["user"], owner_pw=data["owner"], permissions=data["permissions"])
                finally:
                    copy.close()
                self.statusBar().showMessage(f"Saved protected copy: {path}", 6000)

    def check_signatures(self):
        from dahon import sign
        m = self.model()
        if m is None:
            return
        if not sign.available():
            QMessageBox.information(self, "Signatures", "Checking signatures needs pyHanko: pip install pyhanko")
            return
        sigs = sign.signatures(*m.signature_bytes())
        if not sigs:
            QMessageBox.information(self, "Signatures", "This document has no certificate signatures.")
            return
        note = "\n\nYou've changed it since opening: save a copy and check that." if m.dirty else ""
        QMessageBox.information(self, "Signatures", "\n\n".join(f"{s['field']}: {s['summary']}" for s in sigs) + note)

    def unprotect(self):
        m = self.model()
        if not m.password:
            QMessageBox.information(self, "Remove password", "This document isn't password protected.")
            return
        m.password = None
        m._file_bytes = None        # saved as a rewrite, without the password
        m._set_dirty(True)
        self.statusBar().showMessage("Password will be removed when you save.", 6000)

    def properties(self):
        m = self.model()
        meta = dict(m.doc.metadata or {})
        dlg = MetadataDialog(self, meta)
        if dlg.exec():
            vals = dlg.values()
            m.edit(lambda d: d.set_metadata({**meta, **vals}), pages=[])
