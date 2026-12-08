"""Hain: a research word processor that checks citations, quotes and copied text."""
from __future__ import annotations

import os
import shutil
import sys
import threading
import traceback

from PySide6.QtCore import QObject, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFont, QIcon, QKeySequence, QTextCharFormat,
                           QTextCursor, QTextListFormat)
from PySide6.QtWidgets import (QApplication, QColorDialog, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from .. import activity, llm
from ..project import Project
from ..review import ERROR, run_review
from . import companion, docio, layout
from . import ribbon as ribbon_ui
from .editor import Anchor, PageEditor
from .markdown import is_markdown
from .panels import AssistantPanel, ReviewPanel
from .research import ResearchMixin, blank_out
from .sources_ui import SourcesPanel
from .viewer import SourcePane
from .word import WordMixin, count_words

APP = "Hain"
WORD_BLUE = "#2b579a"


_LIVE: set = set()


class Job(QObject):
    """Run a function on a thread; deliver the result on the GUI thread."""
    done = Signal(object, object)
    progress = Signal(str, float)

    def __init__(self, fn, *args, **kw):
        super().__init__()
        self.fn, self.args, self.kw = fn, args, kw

    def start(self):
        # keep a reference until the result has been delivered on the GUI thread
        _LIVE.add(self)
        self.done.connect(lambda *_: _LIVE.discard(self))
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        try:
            r = self.fn(*self.args, **self.kw)
            self.done.emit(r, None)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.done.emit(None, e)


def icon(name: str) -> QIcon:
    try:
        return QIcon.fromTheme(getattr(QIcon.ThemeIcon, name))
    except AttributeError:
        return QIcon()


class MainWindow(WordMixin, ResearchMixin, QMainWindow):
    def __init__(self, path: str | None = None):
        super().__init__()
        self.settings = QSettings("Verity", "VerityWrite")
        self.path: str | None = None
        self.project = Project()
        self.load_warnings: list[str] = []
        self.lossy_ok = False
        self.result = None
        self.full_running = False
        self.auto_job = None
        self._cite_anchors: list[Anchor] = []
        self._issue_anchors: list[Anchor] = []
        self._match_anchors: list[Anchor] = []
        self._plag_issue_anchors: list[Anchor] = []
        self.sources = []
        self.plag_score = None
        self.md_mode = False
        self.highlighter = None

        self.editor = PageEditor()
        docio.setup_document(self.editor.document())
        docio.set_line_height(self.editor.document())
        self.editor.document().setModified(False)
        self.editor.document().clearUndoRedoStacks()
        self.review_panel = ReviewPanel()
        self.sources_panel = SourcesPanel()
        self.source = SourcePane()
        self.assistant = AssistantPanel()

        self.banner = QLabel("", objectName="banner")
        self.banner.setWordWrap(True)
        self.banner.hide()
        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.banner)
        cl.addWidget(self.editor, 1)

        self.left = QTabWidget(objectName="side")
        self.left.addTab(self.review_panel, "Review")
        self.left.addTab(self.sources_panel, "Sources")
        self.right = QTabWidget(objectName="side")
        self.right.addTab(self.source, "Source")
        self.right.addTab(self.assistant, "Gisa")
        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.left)
        split.addWidget(center)
        split.addWidget(self.right)
        split.setStretchFactor(1, 1)
        self.left.setMinimumWidth(260)
        self.left.setMaximumWidth(460)
        self.editor.setMinimumWidth(480)
        self.right.setMinimumWidth(320)
        split.setSizes([340, 860, 520])
        split.setChildrenCollapsible(False)
        self.split = split

        self._build_actions()
        self._build_ribbon()
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        bl.addWidget(self.ribbon)
        bl.addWidget(split, 1)
        self.setCentralWidget(body)
        self.words = QLabel("")
        self.mode_label = QLabel("Rich text")
        self.mode_label.setToolTip("Markdown files are edited as source (Obsidian-safe) and exported to Word/PDF")
        self.statusBar().addPermanentWidget(self.mode_label)
        self.statusBar().addPermanentWidget(self.words)
        self.rich_only = [self.a_under, self.a_strike, self.a_sup, self.a_sub, self.a_color, self.a_mark,
                          self.a_clear, self.a_left, self.a_center, self.a_right, self.a_just, self.a_bullets,
                          self.a_numbers, self.a_indent, self.a_outdent, self.font_box, self.size_box]
        self._wire_word()

        # wiring
        doc = self.editor.document()
        doc.modificationChanged.connect(lambda _: self._title())
        doc.contentsChanged.connect(self._changed)
        self.editor.currentCharFormatChanged.connect(self._sync_format)
        self.editor.cursorPositionChanged.connect(self._sync_block)
        self.editor.anchor_entered.connect(self._cite_entered)
        self.review_panel.check_requested.connect(self.full_check)
        self.review_panel.issue_activated.connect(self._issue_clicked)
        self.review_panel.c_web.setChecked(self.settings.value("web", "false") == "true")
        self.review_panel.c_lib.setChecked(self.settings.value("library", "false") == "true")
        sp = self.sources_panel
        sp.add_pdfs.connect(self.add_pdfs)
        sp.choose_notes.connect(self.choose_notes_folder)
        sp.edit_source.connect(self.edit_source)
        sp.make_note.connect(self.make_note)
        sp.open_note.connect(self.open_note)
        sp.cite.connect(self.insert_citation_dialog)
        sp.link_entry.connect(self.link_entry)
        sp.insert_quote.connect(self.insert_highlight)
        sp.paraphrase.connect(self.paraphrase_highlight)
        sp.show_highlight.connect(self.show_highlight)
        sp.open_pdf.connect(lambda p, t: (self.source.show_pdf(p, t), self.right.setCurrentIndex(0)))
        self.source.insert_quote.connect(self.insert_pdf_selection)
        self.source.ask_support.connect(self.ai_support)
        self.assistant.critique.connect(self.ai_critique)
        self.assistant.support.connect(self.ai_support)
        self.assistant.ask.connect(self.ai_ask)
        self.assistant.b_refresh.clicked.connect(self._load_models)
        self.auto_timer = QTimer(self, singleShot=True, interval=1200, timeout=self.quick_check)

        self.setAcceptDrops(True)
        self.resize(self.settings.value("size", QSize(1600, 950)))
        self._title()
        self._load_models()
        if path:
            QTimer.singleShot(0, lambda: self.open_path(path))
        else:
            self.reload_sources()
        QTimer.singleShot(0, self._balance_panes)
        QTimer.singleShot(500, self.offer_recovery)

    # ================================================================ UI building
    def _act(self, text, slot=None, shortcut=None, checkable=False, tip=None, ic=None):
        a = QAction(text, self)
        if ic:
            a.setIcon(icon(ic))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setCheckable(checkable)
        # every command gets a tooltip that names its shortcut
        keys = a.shortcut().toString(QKeySequence.NativeText)
        tip = tip or text.rstrip("…")
        if keys and keys not in tip:
            tip += f" ({keys})"
        a.setToolTip(tip)
        if slot:
            a.triggered.connect(slot)
        self.addAction(a)
        return a

    def _build_actions(self):
        e = self.editor
        self.a_new = self._act("New", self.new_doc, QKeySequence.New, ic="DocumentNew")
        self.a_open = self._act("Open…", self.open_dialog, QKeySequence.Open, ic="DocumentOpen")
        self.a_save = self._act("Save", self.save, QKeySequence.Save, ic="DocumentSave")
        self.a_saveas = self._act("Save As…", self.save_as, QKeySequence.SaveAs, ic="DocumentSaveAs")
        self.a_both = self._act("Also save a .docx copy", checkable=True,
                                tip="Saving a .md paper also writes a Word copy for sharing (and a .docx paper a .md copy)")
        self.a_both.setChecked(self.settings.value("save_both", "false") == "true")
        self.a_both.toggled.connect(lambda on: self.settings.setValue("save_both", "true" if on else "false"))
        self.a_pdf = self._act("Export (Word / PDF)…", self.export_dialog, "Ctrl+Shift+E", ic="DocumentPrint")
        self.a_quit = self._act("Quit", self.close, QKeySequence.Quit)
        self.a_undo = self._act("Undo", e.undo, QKeySequence.Undo, ic="EditUndo")
        self.a_redo = self._act("Redo", e.redo, QKeySequence.Redo, ic="EditRedo")
        self.a_find = self._act("Find / Replace", self.find_dialog, QKeySequence.Find, ic="EditFind")
        self.a_bold = self._act("B", lambda on: self.md_wrap("**") if self.md_mode else
                                e.merge_format(self._cf(weight=QFont.Bold if on else QFont.Normal)),
                                QKeySequence.Bold, True, "Bold (Ctrl+B)")
        self.a_italic = self._act("I", lambda on: self.md_wrap("*") if self.md_mode else
                                  e.merge_format(self._cf(italic=on)), QKeySequence.Italic, True,
                                  "Italic (Ctrl+I)")
        self.a_under = self._act("U", lambda on: e.merge_format(self._cf(underline=on)), QKeySequence.Underline,
                                 True, "Underline (Ctrl+U)")
        self.a_strike = self._act("S", lambda on: e.merge_format(self._cf(strike=on)), None, True, "Strikethrough")
        self.a_sup = self._act("x²", lambda on: e.merge_format(self._cf(va=QTextCharFormat.AlignSuperScript if on
                                                                         else QTextCharFormat.AlignNormal)),
                               "Ctrl+Shift+=", True, "Superscript")
        self.a_sub = self._act("x₂", lambda on: e.merge_format(self._cf(va=QTextCharFormat.AlignSubScript if on
                                                                         else QTextCharFormat.AlignNormal)),
                               "Ctrl+=", True, "Subscript")
        for a, t in ((self.a_bold, "bold"), (self.a_italic, "italic"), (self.a_under, "underline"),
                     (self.a_strike, "strike")):
            f = a.font()
            if t == "bold":
                f.setBold(True)
            elif t == "italic":
                f.setItalic(True)
            elif t == "underline":
                f.setUnderline(True)
            else:
                f.setStrikeOut(True)
            a.setFont(f)
        self.align = QActionGroup(self)
        self.a_left = self._act("Left", lambda: e.setAlignment(Qt.AlignLeft), "Ctrl+L", True, ic="FormatJustifyLeft")
        self.a_center = self._act("Center", lambda: e.setAlignment(Qt.AlignHCenter), "Ctrl+E", True,
                                  ic="FormatJustifyCenter")
        self.a_right = self._act("Right", lambda: e.setAlignment(Qt.AlignRight), "Ctrl+R", True,
                                 ic="FormatJustifyRight")
        self.a_just = self._act("Justify", lambda: e.setAlignment(Qt.AlignJustify), "Ctrl+J", True,
                                ic="FormatJustifyFill")
        for a in (self.a_left, self.a_center, self.a_right, self.a_just):
            self.align.addAction(a)
        self.a_bullets = self._act("• List", lambda: self._list(QTextListFormat.ListDisc), "Ctrl+Shift+L",
                                   tip="Bulleted list")
        self.a_numbers = self._act("1. List", lambda: self._list(QTextListFormat.ListDecimal),
                                   tip="Numbered list")
        self.a_indent = self._act("Indent", lambda: self._indent(1), tip="Increase indent",
                                  ic="FormatIndentMore")
        self.a_outdent = self._act("Outdent", lambda: self._indent(-1), tip="Decrease indent",
                                   ic="FormatIndentLess")
        self.a_color = self._act("Text colour", self._pick_color)
        self.a_mark = self._act("Highlight", self._pick_highlight)
        self.a_clear = self._act("Clear formatting", self._clear_format)
        self.a_check = self._act("Check document", self.full_check, "F7", tip="Check citations, quotes, "
                                 "page numbers and copied text (F7)")
        self.a_next = self._act("Next issue", lambda: self._step_issue(1), "F8")
        self.a_prev = self._act("Previous issue", lambda: self._step_issue(-1), "Shift+F8")
        self.a_marks = self._act("Show highlights", self._toggle_marks, None, True,
                                 tip="Underline citations and issues in the text")
        self.a_marks.setChecked(True)
        self.a_cite = self._act("Citation…", lambda: self.insert_citation_dialog(), "Ctrl+Shift+C",
                                tip="Insert an in-text citation from your reference list")
        self.a_quote = self._act("Quote from PDF", self.source._quote, "Ctrl+Shift+Q",
                                 tip="Insert the text selected in the source PDF as a quotation with its page number")
        self.a_bib = self._act("Update bibliography", self.update_bibliography, "Ctrl+Shift+B",
                               tip="Build the reference list from the sources you cite, in the chosen style")
        self.a_convert = self._act("Convert citations", self.convert_citations,
                                   tip="Rewrite every in-text citation in the chosen style")
        self.a_notes = self._act("Notes folder…", self.choose_notes_folder,
                                 tip="Your Markdown source notes, e.g. an Obsidian vault folder")
        self.a_addpdf = self._act("Add PDFs…", self.add_pdfs, tip="Add reference PDFs to this document")
        self.a_addfolder = self._act("Add folder…", self.add_folder, tip="Add every PDF in a folder")
        self.a_crit = self._act("Critique selection", self.ai_critique,
                                tip="Ask Gisa (local AI) to critique the selection or current paragraph")
        self.a_aisup = self._act("Check citation support", self.ai_support,
                                 tip="Ask Gisa whether the cited page supports the sentence at the cursor")
        self._build_word_actions()

    def _build_ribbon(self):
        ribbon_ui.build(self)

    # ================================================================ files
    def _title(self):
        name = os.path.basename(self.path) if self.path else "Untitled"
        mod = " •" if self.editor.document().isModified() else ""
        self.setWindowTitle(f"{name}{mod} — {APP}")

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
        self.saved_words = count_words(self.editor.document().toPlainText())   # Sarsa counts words added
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
        words = count_words(self.editor.document().toPlainText())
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

    # ================================================================ formatting
    @staticmethod
    def _cf(weight=None, italic=None, underline=None, strike=None, va=None, family=None, size=None, color=None,
            bg=None) -> QTextCharFormat:
        f = QTextCharFormat()
        if weight is not None:
            f.setFontWeight(weight)
        if italic is not None:
            f.setFontItalic(italic)
        if underline is not None:
            f.setFontUnderline(underline)
        if strike is not None:
            f.setFontStrikeOut(strike)
        if va is not None:
            f.setVerticalAlignment(va)
        if family:
            f.setFontFamilies([family])
        if size:
            f.setFontPointSize(size)
        if color is not None:
            f.setForeground(color)
        if bg is not None:
            f.setBackground(bg)
        return f

    def _set_size(self, t):
        try:
            s = float(t)
        except ValueError:
            return
        if 1 <= s <= 400:
            self.editor.merge_format(self._cf(size=s))
            self.editor.setFocus()

    def _pick_color(self):
        c = QColorDialog.getColor(self.editor.textColor(), self, "Text colour")
        if c.isValid():
            self.editor.merge_format(self._cf(color=c))

    def _pick_highlight(self):
        c = QColorDialog.getColor(QColor("#fff200"), self, "Highlight colour")
        if c.isValid():
            self.editor.merge_format(self._cf(bg=c))

    def _clear_format(self):
        c = self.editor.textCursor()
        if c.hasSelection():
            c.setCharFormat(docio.base_char_format())

    def _list(self, style):
        c = self.editor.textCursor()
        lst = c.currentList()
        if lst and lst.format().style() == style:
            for i in reversed(range(lst.count())):
                b = lst.item(i)
                if c.selectionStart() <= b.position() + b.length() and b.position() <= c.selectionEnd() \
                        or b == c.block():
                    lst.remove(b)
                    bf = b.blockFormat()
                    bf.setIndent(0)
                    QTextCursor(b).setBlockFormat(bf)
            return
        f = QTextListFormat()
        f.setStyle(style)
        c.createList(f)

    def _indent(self, d):
        c = self.editor.textCursor()
        lst = c.currentList()
        if lst:
            f = lst.format()
            f.setIndent(max(1, f.indent() + d))
            lst.setFormat(f)
            return
        bf = c.blockFormat()
        bf.setIndent(max(0, bf.indent() + d))
        c.setBlockFormat(bf)

    def _sync_format(self, f: QTextCharFormat):
        for a, v in ((self.a_bold, f.fontWeight() >= QFont.DemiBold), (self.a_italic, f.fontItalic()),
                     (self.a_under, f.fontUnderline()), (self.a_strike, f.fontStrikeOut()),
                     (self.a_sup, f.verticalAlignment() == QTextCharFormat.AlignSuperScript),
                     (self.a_sub, f.verticalAlignment() == QTextCharFormat.AlignSubScript)):
            a.blockSignals(True)
            a.setChecked(v)
            a.blockSignals(False)
        fam = f.fontFamilies()
        if fam:
            self.font_box.blockSignals(True)
            self.font_box.setCurrentFont(QFont(fam[0]))
            if self.font_box.currentText() != fam[0]:      # e.g. "Calibri Light" is a style of Calibri to Qt
                self.font_box.setEditText(fam[0])
            self.font_box.blockSignals(False)
        if f.fontPointSize():
            self.size_box.setCurrentText(f"{f.fontPointSize():g}")

    def _sync_block(self):
        c = self.editor.textCursor()
        name = docio.style_name(c.blockFormat()) if not self.md_mode else "Normal"
        self.style_box.setCurrentIndex(docio.PARA_STYLES.index(name) if name in docio.PARA_STYLES else 0)
        al = self.editor.alignment()
        for a, v in ((self.a_center, Qt.AlignHCenter), (self.a_right, Qt.AlignRight),
                     (self.a_just, Qt.AlignJustify)):
            if al & v:
                a.setChecked(True)
                break
        else:
            self.a_left.setChecked(True)

    def find_dialog(self, replace=False):
        # one dialog, reused: Ctrl+F again brings it back with the current selection
        dlg = getattr(self, "_find_dlg", None)
        if dlg is None:
            dlg = self._find_dlg = FindDialog(self.editor, self)
        sel = self.editor.textCursor().selectedText()
        if sel and " " not in sel:
            dlg.find.setText(sel)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        (dlg.repl if replace and dlg.find.text() else dlg.find).setFocus()
        dlg.find.selectAll()

    # ================================================================ review
    def _changed(self):
        self._words()
        if self.editor.document().toPlainText().strip():
            self.auto_timer.start()

    def _words(self):
        n = count_words(self.editor.document().toPlainText())
        self.words.setText(f"{n:,} words")

    def _review_args(self):
        return dict(pdfs=self.project.existing_pdfs(), links=dict(self.project.links), sources=list(self.sources))

    def _review_text(self) -> str:
        t = self.editor.document().toPlainText()
        return blank_out(t) if self.md_mode else t

    def full_check(self):
        text = self.editor.document().toPlainText()
        if not text.strip() or self.full_running:
            return
        self.full_running = True
        self.auto_timer.stop()
        rev = self.editor.document().revision()
        store = None
        if self.review_panel.c_lib.isChecked():
            from ..app import store as web_store  # the same library the web app uses (~/.hain)
            store = web_store
        args = self._review_args()
        job = Job(run_review, self._review_text(), args["pdfs"], args["links"], plagiarism=True,
                  check_web=self.review_panel.c_web.isChecked(), check_library=store is not None, store=store,
                  sources=args["sources"])
        job.kw["progress"] = lambda m, f: job.progress.emit(m, f)
        job.progress.connect(self.review_panel.set_busy)
        job.done.connect(lambda r, err: self._full_done(r, err, rev, text))
        self.review_panel.set_busy("Checking…", 0)
        job.start()

    def _full_done(self, res, err, rev, text):
        self.full_running = False
        self.review_panel.set_busy(None)
        if err:
            QMessageBox.warning(self, APP, f"The check failed:\n{err}")
            return
        if self.editor.document().toPlainText() != text:
            self.full_check()  # document changed while checking: run again on the new text
            return
        self._set_result(res, full=True)

    def quick_check(self):
        """Citations/quotes/pages only (fast); keeps the last copied-text results."""
        if self.full_running:
            self.auto_timer.start()
            return
        text = self.editor.document().toPlainText()
        args = self._review_args()
        job = Job(run_review, self._review_text(), args["pdfs"], args["links"], plagiarism=False,
                  sources=args["sources"])
        self.auto_job = job

        def done(res, err):
            if job is not self.auto_job or err or self.editor.document().toPlainText() != text:
                return
            self._set_result(res, full=False)
        job.done.connect(done)
        job.start()

    def _set_result(self, res, full=True):
        self.result = res if res is not None else None
        ed = self.editor
        if res is None:
            self._cite_anchors, self._issue_anchors, self._match_anchors, self._plag_issue_anchors = [], [], [], []
            self.plag_score = None   # don't carry the last document's copied-text score over
        else:
            self._cite_anchors = []
            seen = set()
            for c in res.cites:
                if (c.start, c.end) in seen and not res.target_for(c):
                    continue
                seen.add((c.start, c.end))
                self._cite_anchors.append(ed.make_anchor(c.start, c.end, "cite",
                                                         {"cite": c, "target": res.target_for(c)}))
            self._issue_anchors = [ed.make_anchor(i.start, i.end, "issue", i) for i in res.issues
                                   if i.category != "plagiarism"]
            if full:
                self._match_anchors = [ed.make_anchor(m.start, m.end, "match", m) for m in res.matches]
                self._plag_issue_anchors = [ed.make_anchor(i.start, i.end, "issue", i) for i in res.issues
                                            if i.category == "plagiarism"]
                self.plag_score = res.score
            else:
                res.plagiarism_ran = bool(self._match_anchors) or self.plag_score is not None
                res.score = self.plag_score or 0.0
                res.issues = [a.obj for a in self._issue_anchors] + [a.obj for a in self._plag_issue_anchors]
        ed.set_anchors(self._match_anchors + self._cite_anchors + self._issue_anchors + self._plag_issue_anchors)
        issues = self._issue_anchors + self._plag_issue_anchors
        order = {"error": 0, "warning": 1, "info": 2}
        issues.sort(key=lambda a: (order[a.obj.severity], a.start))
        if res is not None:
            self.review_panel.set_result(res, issues, lambda a: a.cursor.selectedText().replace(" ", " "))
        else:
            self.review_panel.set_result(_Empty(), [], lambda a: "")
        self.sources_panel.style = self.style
        self.sources_panel.set_data(self.sources, res, self.notes_dirs())

    def _issue_clicked(self, a):
        if not isinstance(a, Anchor) or not a.alive:
            return
        self.editor.focus_anchor(a)
        i = a.obj
        if i.target:
            self.source.show_target(i.target, i.target.title)
            self.right.setCurrentIndex(0)
        elif i.entry is not None and self.result and self.result.pdf_for(i.entry):
            self.source.show_pdf(self.result.pdf_for(i.entry), i.entry.label)
            self.right.setCurrentIndex(0)
        self.editor.setFocus()

    def _cite_entered(self, a):
        t = a.obj.get("target")
        c = a.obj["cite"]
        if t:
            self.source.show_target(t, f"{c.entry.label}" if c.entry else t.title)
            self.right.setCurrentIndex(0)
            self.statusBar().showMessage(f"{c.text} → {t.title}, {t.describe()}", 6000)
        elif c.entry is None:
            self.statusBar().showMessage(f"{c.text}: not in your reference list", 6000)
        else:
            self.statusBar().showMessage(f"{c.text}: no PDF linked. Add or link one in the Sources tab.", 6000)

    def _step_issue(self, d):
        items = [self.review_panel.list.item(i) for i in range(self.review_panel.list.count())]
        anchors = [it.data(Qt.UserRole) for it in items if isinstance(it.data(Qt.UserRole), Anchor)]
        if not anchors:
            return
        pos = self.editor.textCursor().position()
        ordered = sorted(anchors, key=lambda a: a.start)
        if d > 0:
            nxt = next((a for a in ordered if a.start > pos), ordered[0])
        else:
            nxt = next((a for a in reversed(ordered) if a.start < pos), ordered[-1])
        self.review_panel.list.setCurrentRow(anchors.index(nxt))
        self._issue_clicked(nxt)

    def _toggle_marks(self, on):
        self.editor.show_marks = on
        self.editor.refresh_marks()

    # ================================================================ references
    def add_pdfs(self):
        start = os.path.dirname(self.path) if self.path else self.settings.value("last_dir", os.path.expanduser("~"))
        paths, _ = QFileDialog.getOpenFileNames(self, "Add reference PDFs", start, "PDF (*.pdf)")
        self._add_pdf_paths(paths)

    def add_folder(self):
        start = os.path.dirname(self.path) if self.path else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, "Add every PDF in a folder", start)
        if d:
            self._add_pdf_paths([os.path.join(r, f) for r, _, fs in os.walk(d) for f in fs if f.lower().endswith(".pdf")])

    def _add_pdf_paths(self, paths):
        added = sum(1 for p in paths if self.project.add_pdf(p))
        if added:
            self.project.save()
            self.statusBar().showMessage(f"Added {added} PDF(s). Re-checking…", 4000)
            self.left.setCurrentWidget(self.sources_panel)
            self.reload_sources(self.full_check)

    def link_entry(self, entry):
        start = os.path.dirname(self.project.pdfs[0]) if self.project.pdfs else (
            os.path.dirname(self.path) if self.path else os.path.expanduser("~"))
        path, _ = QFileDialog.getOpenFileName(self, f"PDF for {entry.label}", start, "PDF (*.pdf)")
        if path:
            path = os.path.normpath(os.path.abspath(path))
            self.project.add_pdf(path)
            self.project.links = {k: v for k, v in self.project.links.items() if v != path}
            self.project.links[entry.key] = path
            self.project.save()
            self.quick_check()

    def unlink_entry(self, entry):
        self.project.links[entry.key] = ""
        self.project.save()
        self.quick_check()

    # ================================================================ assistant
    def _load_models(self):
        job = Job(llm.models)
        job.done.connect(lambda names, err: self.assistant.set_models(names or [], llm.DEFAULT_MODEL))
        job.start()

    def _run_ai(self, title, fn, *args):
        self.right.setCurrentWidget(self.assistant)
        self.assistant.show_busy(title)
        job = Job(fn, *args, model=self.assistant.model.currentText() or llm.DEFAULT_MODEL)
        job.done.connect(lambda out, err: self.assistant.show_text(
            f"**{title}**\n\n" + (out if not err else f"Gisa couldn't answer. {llm.describe_error(err)}")))
        job.start()

    def _selection_or_paragraph(self) -> str:
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.BlockUnderCursor)
        return c.selectedText().replace(" ", "\n").strip()

    def ai_critique(self):
        text = self._selection_or_paragraph()
        if text:
            self._run_ai("Critique", llm.critique, text)

    def ai_ask(self, q):
        if self.assistant.scope.currentIndex() == 1:
            if not self.source.current:
                self.assistant.show_text("Open a source first: click a citation, or double-click a source.")
                return
            from ..refindex import get_refdoc
            rd = get_refdoc(self.source.current)
            s = next((x for x in self.sources if x.pdf and os.path.normcase(x.pdf) ==
                      os.path.normcase(self.source.current)), None)
            note = ""
            if s is not None and s.note:
                try:
                    with open(s.note, encoding="utf-8") as f:
                        note = f.read()
                except OSError:
                    pass
            title = s.label if s else rd.name
            self._run_ai(f"{q} ({title})", llm.ask_source, q, rd.top_passages(q, 6), title, note=note)
            return
        text = self._selection_or_paragraph()
        self._run_ai(q, lambda q, t, model: llm.chat(f"{q}\n\nTEXT:\n{t}", llm.WRITER, model), q, text)

    def ai_support(self):
        """Does the cited passage support the sentence that cites it?"""
        from ..citations import sentence_around
        res = self.result
        pos = self.editor.textCursor().position()
        a = next((x for x in self.editor.anchors_at(pos) if x.kind == "cite" and x.obj.get("target")), None)
        if a is None:
            # nearest cite before the cursor in the same paragraph
            cands = [x for x in self._cite_anchors if x.obj.get("target") and x.start <= pos + 200]
            a = min(cands, key=lambda x: abs(x.start - pos), default=None)
        if a is None or res is None:
            QMessageBox.information(self, APP, "Put the cursor on a citation whose PDF is linked, then try again.")
            return
        t = a.obj["target"]
        text = self.editor.document().toPlainText()
        s, e = sentence_around(text, a.start, a.end)
        claim = text[s:e]
        from ..refindex import get_refdoc
        rd = get_refdoc(t.pdf)
        idx = rd.text.find(t.snippet) if t.snippet else -1
        passage = rd.passage_around(idx, idx + len(t.snippet)) if idx >= 0 else rd.text[rd.page_starts[t.page]:][:1500]
        self._run_ai(f"Does {t.title}, {t.describe()} support this?", llm.check_support, claim, passage,
                     f"{t.title}, {t.describe()}")


class _Empty:
    cites, entries, refdocs, warnings = [], [], {}, []
    plagiarism_ran = False
    score = 0
    empty = True

    def counts(self):
        return {"error": 0, "warning": 0, "info": 0}


class FindDialog(QDialog):
    def __init__(self, editor: PageEditor, parent):
        super().__init__(parent)
        self.setWindowTitle("Find and replace")
        self.editor = editor
        self.find = QLineEdit(editor.textCursor().selectedText())
        self.repl = QLineEdit()
        form = QFormLayout(self)
        form.setContentsMargins(16, 16, 16, 12)
        form.setSpacing(8)
        form.addRow("Find", self.find)
        form.addRow("Replace with", self.repl)
        row = QHBoxLayout()
        for text, fn in (("Find next", self.next), ("Replace", self.replace), ("Replace all", self.replace_all),
                         ("Close", self.close)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            row.addWidget(b)
            if text == "Close":
                row.insertStretch(row.count() - 1, 1)
        form.addRow(row)
        self.msg = QLabel("", objectName="muted")
        form.addRow(self.msg)
        self.find.returnPressed.connect(self.next)
        self.resize(420, 0)

    def next(self):
        if not self.find.text():
            return
        if not self.editor.find(self.find.text()):
            self.editor.moveCursor(QTextCursor.Start)
            if not self.editor.find(self.find.text()):
                self.msg.setText("Not found.")
                return
        self.msg.setText("")

    def replace(self):
        c = self.editor.textCursor()
        if c.hasSelection() and c.selectedText().lower() == self.find.text().lower():
            c.insertText(self.repl.text())
        self.next()

    def replace_all(self):
        doc = self.editor.document()
        c = QTextCursor(doc)
        c.beginEditBlock()
        n = 0
        cur = doc.find(self.find.text(), 0)
        while not cur.isNull():
            cur.insertText(self.repl.text())
            n += 1
            cur = doc.find(self.find.text(), cur)
        c.endEditBlock()
        self.msg.setText(f"Replaced {n}.")


# ---------------------------------------------------------------- look
# One small palette: Word blue for actions and selection, neutral greys for structure.
INK, MUTED, FAINT = "#1f2329", "#5f6670", "#9aa0a8"
LINE, SURFACE = "#dde1e6", "#f6f7f9"
ACCENT_DARK, ACCENT_SOFT = "#1e4378", "#dbe5f3"
CHEVRON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chevron-down.svg").replace("\\", "/")
CHEVRON_UP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chevron-up.svg").replace("\\", "/")

STYLE = f"""
QMainWindow, QWidget {{ font-family: 'Segoe UI', 'Noto Sans', sans-serif; font-size: 10pt; color: {INK}; }}
#page {{ font-family: '{docio.BASE_FONT}'; font-size: {docio.BASE_SIZE:g}pt; }}
QToolTip {{ background: white; color: {INK}; border: 1px solid {LINE}; padding: 5px 7px; }}

#ribbon::pane {{ border: 0; border-bottom: 1px solid {LINE}; background: {SURFACE}; }}
#ribbon QTabBar {{ background: {WORD_BLUE}; }}
#ribbon QTabBar::tab {{ color: white; padding: 6px 14px; background: {WORD_BLUE}; border: 0; }}
#ribbon QTabBar::tab:selected {{ background: {SURFACE}; color: {WORD_BLUE}; font-weight: 600; }}
#ribbon QTabBar::tab:hover:!selected {{ background: #3c6bb5; }}
#ribbon QToolBar {{ background: {SURFACE}; border: 0; padding: 5px 6px; spacing: 1px; }}
#ribbon QToolBar::separator {{ background: {LINE}; width: 1px; margin: 5px 5px; }}
#ribbon QToolButton {{ padding: 3px 4px; border: 1px solid transparent; border-radius: 4px; color: {INK}; }}
#ribbon QToolButton:hover {{ background: #e8ebef; border-color: {LINE}; }}
#ribbon QToolButton:pressed {{ background: {ACCENT_SOFT}; }}
#ribbon QToolButton:checked {{ background: {ACCENT_SOFT}; border-color: #b7c9e4; color: {ACCENT_DARK}; }}
#ribbon QToolButton:disabled {{ color: {FAINT}; }}
#ribbon QToolButton#fileBtn {{ background: {WORD_BLUE}; color: white; padding: 6px 16px; border: 0;
    border-radius: 0; font-weight: 600; }}
#ribbon QToolButton#fileBtn:hover {{ background: {ACCENT_DARK}; }}
#ribbon QToolButton#fileBtn::menu-indicator {{ image: none; width: 0; }}

QMenu {{ background: white; border: 1px solid {LINE}; padding: 4px 0; }}
QMenu::item {{ padding: 5px 28px 5px 14px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; color: {INK}; }}
QMenu::item:disabled {{ color: {FAINT}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 8px; }}

QLineEdit, QPlainTextEdit, QComboBox, QTextBrowser {{ background: white; border: 1px solid {LINE};
    border-radius: 4px; selection-background-color: {ACCENT_SOFT}; selection-color: {INK}; }}
QLineEdit, QComboBox {{ padding: 3px 6px; min-height: 18px; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QTextBrowser:focus {{ border-color: {WORD_BLUE}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {FAINT}; background: {SURFACE}; }}
QComboBox::drop-down {{ border: 0; width: 18px; }}
QComboBox::down-arrow {{ image: url("{CHEVRON}"); width: 10px; height: 6px; }}
QPlainTextEdit {{ padding: 2px 3px; }}
QComboBox QAbstractItemView {{ background: white; border: 1px solid {LINE}; selection-background-color: {ACCENT_SOFT};
    selection-color: {INK}; outline: 0; }}

QPushButton {{ background: white; border: 1px solid {LINE}; border-radius: 4px; padding: 5px 12px; color: {INK}; }}
QPushButton:hover {{ background: #f1f4f8; border-color: #c3cad3; }}
QPushButton:pressed {{ background: {ACCENT_SOFT}; }}
QPushButton:focus, QPushButton:default {{ border-color: {WORD_BLUE}; }}
QPushButton:disabled {{ color: {FAINT}; background: {SURFACE}; border-color: #e6e9ed; }}
#primary {{ background: {WORD_BLUE}; color: white; border: 1px solid {WORD_BLUE}; padding: 7px; font-weight: 600; }}
#primary:hover {{ background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; }}
#primary:focus {{ border-color: {ACCENT_DARK}; }}
#primary:disabled {{ background: #9fb3d3; border-color: #9fb3d3; color: white; }}
QCheckBox {{ spacing: 7px; }}
#iconBtn {{ padding: 4px 0; }}

QSplitter::handle {{ background: {LINE}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
#side::pane {{ border: 0; background: {SURFACE}; }}
#side QTabBar {{ background: {SURFACE}; }}
#side QTabBar::tab {{ padding: 7px 14px; border: 0; border-bottom: 2px solid transparent; background: transparent;
    color: {MUTED}; }}
#side QTabBar::tab:hover:!selected {{ color: {INK}; }}
#side QTabBar::tab:selected {{ color: {WORD_BLUE}; font-weight: 600; border-bottom: 2px solid {WORD_BLUE}; }}

QTreeWidget, QListWidget {{ background: white; border: 1px solid {LINE}; border-radius: 4px; outline: 0; }}
QTreeWidget::item, QListWidget::item {{ padding: 2px 0; }}
QTreeWidget::item:selected, QListWidget::item:selected {{ background: {ACCENT_SOFT}; color: {INK}; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: 0; border-bottom: 1px solid {LINE};
    padding: 4px 6px; font-weight: 600; }}
#issues {{ border: 0; background: transparent; }}
#issues::item {{ padding: 6px 4px; border-bottom: 1px solid #e9ecef; color: {INK}; }}
#issues::item:selected {{ background: {ACCENT_SOFT}; color: {INK}; }}

#banner {{ background: #fff4ce; color: #5c4400; padding: 8px 14px; border-bottom: 1px solid #f0d77a; }}
#summary {{ font-size: 11pt; }}
#muted {{ color: {MUTED}; }}
#sourceTitle {{ font-weight: 600; font-size: 11pt; }}
#section {{ font-weight: 600; color: {MUTED}; padding-top: 4px; }}
#sourceHead {{ background: {SURFACE}; border-bottom: 1px solid {LINE}; }}
QStatusBar {{ background: {SURFACE}; border-top: 1px solid {LINE}; color: {MUTED}; }}
QStatusBar::item {{ border: 0; }}
QStatusBar QLabel {{ color: {MUTED}; padding: 0 10px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #c8ccd2; border-radius: 4px; min-height: 30px; margin: 1px; }}
QScrollBar::handle:vertical:hover {{ background: #a7adb5; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: #c8ccd2; border-radius: 4px; min-width: 30px; margin: 1px; }}
#ribbon QToolButton#drop, #ribbon QToolButton[popupMode="2"] {{ padding-right: 15px; }}
#ribbon QToolButton::menu-indicator {{ image: url("{CHEVRON}"); width: 7px; height: 5px;
    subcontrol-position: right center; subcontrol-origin: padding; right: 4px; }}
#ribbon QToolButton#split {{ padding-right: 13px; }}
#ribbon QToolButton::menu-button {{ border: 0; width: 12px; }}
#ribbon QToolButton::menu-arrow {{ image: url("{CHEVRON}"); width: 7px; height: 5px; }}
#ribbon QComboBox {{ min-height: 20px; }}
#qat {{ background: {WORD_BLUE}; }}
#qatBtn {{ border: 0; padding: 5px 6px; background: transparent; }}
#qatBtn:hover {{ background: #3c6bb5; }}
#qatBtn:disabled {{ background: transparent; }}
#zoomBox QToolButton {{ border: 0; padding: 0 5px; color: {MUTED}; background: transparent; }}
#zoomBox QToolButton:hover {{ color: {INK}; }}
#zoomPct {{ min-width: 38px; }}
QSlider::groove:horizontal {{ height: 3px; background: #c8ccd2; border-radius: 1px; }}
QSlider::handle:horizontal {{ background: {MUTED}; width: 9px; height: 9px; margin: -4px 0; border-radius: 4px; }}
QSlider::handle:horizontal:hover {{ background: {WORD_BLUE}; }}
#nav {{ border: 0; background: transparent; }}
#nav::item {{ padding: 4px 4px; border-radius: 3px; }}
#nav::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT_DARK}; }}
QToolButton#symbol {{ font-size: 12pt; border: 1px solid transparent; border-radius: 3px; }}
QToolButton#symbol:hover {{ background: {ACCENT_SOFT}; border-color: #b7c9e4; }}
QLabel#count {{ color: {INK}; font-weight: 600; }}
QGroupBox {{ border: 1px solid {LINE}; border-radius: 4px; margin-top: 10px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {MUTED}; font-weight: 600; }}
QDoubleSpinBox, QSpinBox {{ background: white; border: 1px solid {LINE}; border-radius: 4px; padding: 3px 18px 3px 6px;
    selection-background-color: {ACCENT_SOFT}; selection-color: {INK}; }}
QDoubleSpinBox:focus, QSpinBox:focus {{ border-color: {WORD_BLUE}; }}
QDoubleSpinBox:disabled, QSpinBox:disabled {{ color: {FAINT}; background: {SURFACE}; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ subcontrol-origin: border; width: 16px; border: 0;
    background: transparent; }}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; margin-top: 2px; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; margin-bottom: 2px; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {ACCENT_SOFT}; }}
QAbstractSpinBox::up-arrow {{ image: url("{CHEVRON_UP}"); width: 8px; height: 5px; }}
QAbstractSpinBox::down-arrow {{ image: url("{CHEVRON}"); width: 8px; height: 5px; }}
QProgressBar {{ border: 0; background: #e3e6ea; border-radius: 3px; }}
QProgressBar::chunk {{ background: {WORD_BLUE}; border-radius: 3px; }}
"""

# Light, Word-like palette regardless of the OS theme (the stylesheet above refines it).
PALETTE = (("Window", SURFACE), ("Base", "#ffffff"), ("AlternateBase", SURFACE), ("Text", INK),
           ("WindowText", INK), ("Button", "#ffffff"), ("ButtonText", INK), ("Highlight", ACCENT_SOFT),
           ("HighlightedText", INK), ("ToolTipBase", "#ffffff"), ("ToolTipText", INK),
           ("PlaceholderText", FAINT), ("Link", WORD_BLUE))


def apply_look(app: QApplication):
    from PySide6.QtGui import QPalette
    app.setStyle("Fusion")
    pal = app.palette()
    for role, col in PALETTE:
        pal.setColor(getattr(QPalette, role), QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(APP)
    app.setDesktopFileName("hain")         # Linux: matched to hain.desktop, so the taskbar shows Hain's icon
    try:                                   # Dahon's PDF workers start in the background, ready for long books
        import dahon
        dahon.warm()
    except ImportError:
        pass
    app.setOrganizationName("Adobo")       # the suite
    icon_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icon.svg")
    if os.path.isfile(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    if sys.platform == "win32":            # its own taskbar button and icon, not Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Adobo.Hain")
        except Exception:  # noqa: BLE001
            pass
    apply_look(app)
    w = MainWindow(argv[0] if argv else None)
    w.show()
    return app.exec()
