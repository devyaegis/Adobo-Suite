"""File commands of the main window: new, open, save, save as, export, recent files, close, drag and drop."""
from __future__ import annotations

import os
import shutil

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from .. import activity
from ..project import Project
from . import companion, docio, layout
from .markdown import is_markdown
from .word_common import APP, PURPOSE, doc_words


class WindowFilesMixin:
    """Opening and saving documents (mixed into MainWindow)."""

    # ================================================================ files
    def _title(self):
        name = os.path.basename(self.path) if self.path else "Untitled"
        mod = " •" if self.editor.document().isModified() else ""
        self.setWindowTitle(f"{name}{mod} — {APP}" if self.path else f"{name}{mod} — {APP}, {PURPOSE}")

    def about(self):
        QMessageBox.about(self, f"About {APP}", f"<b>{APP}</b> — a {PURPOSE}.<br>Part of the Adobo Suite. "
                          "Checks quotes, page numbers and the reference list against your source PDFs, offline.")

    def _confirm_discard(self) -> bool:
        if not self.editor.document().isModified():
            return True
        r = QMessageBox.question(self, APP, "Save changes to this document?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def new_doc(self):
        if not self._confirm_discard():
            return
        self.editor.clear()
        docio.setup_document(self.editor.document())
        docio.set_line_height(self.editor.document())
        self.path, self.project, self.load_warnings = None, Project(), []
        self.saved_words = 0
        self.set_md_mode(False)
        self.editor.apply_layout()
        self.editor.document().setModified(False)
        self.editor.document().clearUndoRedoStacks()
        self.recovery.clear()
        self._refresh_side()
        self._set_result(None)
        self.banner.hide()
        self._title()
        self.reload_sources()

    def open_dialog(self):
        if not self._confirm_discard():
            return
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        path, _ = QFileDialog.getOpenFileName(self, "Open document", start, docio.OPEN_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path: str):
        was_md, before = self.md_mode, self.editor.document().toPlainText()
        err = None
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.set_md_mode(is_markdown(path))
            self.editor.document().blockSignals(True)
            warnings = docio.load(path, self.editor.document())
        except Exception as e:  # noqa: BLE001
            err = e
        finally:
            self.editor.document().blockSignals(False)
            QApplication.restoreOverrideCursor()
        if err is not None:
            # Put the mode back so the current file isn't saved in the wrong format; if loading got as far as
            # replacing the text, detach it from the old file so Save can't overwrite that with a partial copy.
            self.set_md_mode(was_md)
            if self.editor.document().toPlainText() != before:
                self.path = None
                self.editor.document().setModified(True)
                self._title()
            QMessageBox.critical(self, APP, f"Couldn't open {os.path.basename(path)}:\n{err}")
            return
        docio.set_line_height(self.editor.document())
        self.editor.apply_layout()
        if not self.md_mode:
            self.editor.moveCursor(QTextCursor.Start)     # like Word; Markdown keeps the cursor where it was
        if self.highlighter is not None:
            self.highlighter.rehighlight()
        self.editor.document().setModified(False)
        self.editor.document().clearUndoRedoStacks()
        ext = os.path.splitext(path)[1].lower()
        self.path = path if ext != ".pdf" else None
        self.saved_words = doc_words(self.editor.document())   # Sarsa counts words added
        self.project = Project.for_document(path)
        self.load_warnings = warnings
        self.lossy_ok = False
        if warnings:
            self.banner.setText("⚠ " + ("; ".join(warnings) if ext == ".pdf" else
                                       "This document contains " + ", ".join(warnings) + ". The editor shows the "
                                       "text but can't keep these when saving. Use Save As to keep your original."))
            self.banner.show()
        else:
            self.banner.hide()
        self.settings.setValue("last_dir", os.path.dirname(path))
        recent = [p for p in (self.settings.value("recent", []) or []) if p != path]
        self.settings.setValue("recent", [path] + recent[:9])
        self._title()
        self._words()
        self._set_result(None)
        self.recovery.clear()
        self._refresh_side()
        self.cite_style.setCurrentText(self.style)
        self.reload_sources(self.full_check)

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self.settings.value("recent", []) or []:
            if os.path.exists(p):
                self.recent_menu.addAction(os.path.basename(p), lambda p=p: self._confirm_discard()
                                           and self.open_path(p)).setToolTip(p)

    def save(self) -> bool:
        if not self.path:
            return self.save_as()
        if self.path.lower().endswith(".docx") and self.load_warnings and not self.lossy_ok:
            box = QMessageBox(self)
            box.setWindowTitle(APP)
            box.setIcon(QMessageBox.Warning)
            box.setText("Saving over the original will remove: " + ", ".join(self.load_warnings) + ".")
            box.setInformativeText("Save a copy instead? Overwriting keeps a backup of the original "
                                   "next to the document.")
            copy = box.addButton("Save a copy…", QMessageBox.AcceptRole)
            over = box.addButton("Overwrite (keep backup)", QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is copy:
                return self.save_as()
            if box.clickedButton() is not over:
                return False
            backup = os.path.splitext(self.path)[0] + ".original.docx"
            if not os.path.exists(backup):
                shutil.copy2(self.path, backup)
            self.lossy_ok = True
        return self._write(self.path)

    def save_as(self) -> bool:
        ext0 = ".md"                                     # Markdown by default (Obsidian reads it)
        start = self.path or os.path.join(self.settings.value("last_dir", os.path.expanduser("~")), "Untitled" + ext0)
        start = os.path.splitext(start)[0] + ext0
        filt = "Markdown (*.md);;Word document (*.docx);;Plain text (*.txt);;Web page (*.html)"
        path, _ = QFileDialog.getSaveFileName(self, "Save as", start, filt)
        if not path:
            return False
        if not os.path.splitext(path)[1]:
            path += ext0
        if self._write(path):
            old = self.project
            self.path = path
            self.project = Project.for_document(path)
            for p in old.pdfs:
                self.project.add_pdf(p)
            self.project.links.update(old.links)
            self.project.note_dirs = list(dict.fromkeys(self.project.note_dirs + old.note_dirs))
            self.project.meta.update(old.meta)
            self.project.settings = {**old.settings, **self.project.settings}
            self.project.save()
            self.load_warnings, self.lossy_ok = [], False
            self.banner.hide()
            self._title()
            return True
        return False

    def _write(self, path) -> bool:
        before = os.path.getmtime(path) if os.path.exists(path) else 0.0
        try:
            ext = os.path.splitext(path)[1].lower()
            if self.md_mode and ext not in (".md", ".markdown", ".txt"):
                docio.save(path, self._export_document())   # rendered Markdown -> Word/HTML
            else:
                docio.save(path, self.editor.document(), source_mode=self.md_mode)
        except PermissionError:
            QMessageBox.critical(self, APP, f"Couldn't save {os.path.basename(path)}. Is it open in Word?")
            return False
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, APP, f"Couldn't save:\n{e}")
            return False
        self.editor.document().setModified(False)
        self.recovery.clear()
        msg = f"Saved {os.path.basename(path)}"
        if self.a_both.isChecked() and companion.other_path(path):
            try:
                skipped = companion.write(path, before, self.editor.document(), self._export_document, self.md_mode)
                msg = skipped or f"{msg} and {os.path.basename(companion.other_path(path))}"
            except Exception as e:  # noqa: BLE001 - the copy failing must not lose the save
                msg = f"{msg}; the {os.path.splitext(companion.other_path(path))[1]} copy failed: {e}"
        self.statusBar().showMessage(msg, 5000)
        words = doc_words(self.editor.document())
        if words > getattr(self, "saved_words", 0):
            activity.record("hain", "write", amount=words - getattr(self, "saved_words", 0), unit="words", ref=path)
        self.saved_words = words
        return True

    def export_pdf(self):
        start = os.path.splitext(self.path or "Untitled")[0] + ".pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Export PDF", start, "PDF (*.pdf)")
        if path:
            layout.export_pdf(path, self.editor.document())
            self.statusBar().showMessage(f"Exported {os.path.basename(path)}", 3000)

    def closeEvent(self, e):
        if self._confirm_discard():
            self.settings.setValue("size", self.size())
            self.settings.setValue("web", "true" if self.review_panel.c_web.isChecked() else "false")
            self.settings.setValue("library", "true" if self.review_panel.c_lib.isChecked() else "false")
            self.autosave_timer.stop()
            self.recovery.clear()
            e.accept()
        else:
            e.ignore()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        pics = [p for p in paths if os.path.splitext(p)[1].lower() in (".png", ".jpg", ".jpeg", ".gif", ".bmp",
                                                                       ".webp", ".tif", ".tiff")]
        pdfs = [p for p in paths if p.lower().endswith(".pdf")]
        docs = [p for p in paths if not p.lower().endswith(".pdf") and p not in pics]
        if pics and not self.md_mode:
            for p in pics:
                self.insert_picture(p)
        if docs and self._confirm_discard():
            self.open_path(docs[0])
        if pdfs:
            self._add_pdf_paths(pdfs)
