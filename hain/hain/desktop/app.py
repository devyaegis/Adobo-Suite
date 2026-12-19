"""Hain: a research word processor that checks citations, quotes and copied text.

MainWindow builds the window, its actions and ribbon, folds the right pane on narrow windows and switches theme;
its commands come from mixins:
  window_files   new/open/save/export, recent files, drag and drop
  window_format  character/paragraph formatting from the ribbon, find and replace
  window_checks  citation and quote checks, review list, linked PDFs, Gisa (AI)
  word.WordMixin the word-processor commands; research.ResearchMixin the research features
Helpers live in jobs (Job), look (stylesheet, apply_look) and finddialog; every name is re-exported here,
so `from .app import X` keeps working.
"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFont, QIcon, QKeySequence, QPalette, QTextCharFormat,
                           QTextListFormat)
from PySide6.QtWidgets import (QApplication, QLabel, QMainWindow, QMenu, QSplitter, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from ..project import Project
from . import docio
from . import ribbon as ribbon_ui
from .editor import Anchor, PageEditor
from .finddialog import FindDialog  # noqa: F401 - re-exported
from .jobs import _LIVE, Job  # noqa: F401 - re-exported (research.py imports Job from here)
from .look import (ACCENT, ACCENT_SOFT, CHEVRON, CHEVRON_UP, FAINT, INK, LINE, MUTED, STYLE,  # noqa: F401
                   STYLE_TEMPLATE, SURFACE, THEME, _theme_canvas, apply_look, look_tokens, style_for)
from .panels import AssistantPanel, ReviewPanel
from .research import ResearchMixin
from .sources_ui import SourcesPanel
from .viewer import SourcePane
from .window_checks import WindowChecksMixin, _Empty  # noqa: F401
from .window_files import WindowFilesMixin
from .window_format import WindowFormatMixin
from .word import WordMixin, count_words, doc_words  # noqa: F401

APP = "Hain"


def icon(name: str) -> QIcon:
    try:
        return QIcon.fromTheme(getattr(QIcon.ThemeIcon, name))
    except AttributeError:
        return QIcon()


class MainWindow(WindowFilesMixin, WindowFormatMixin, WindowChecksMixin, WordMixin, ResearchMixin, QMainWindow):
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
        self.editor.viewport().setStyleSheet("background: #ffffff;")   # the page is white paper in every theme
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
        # Small enough minimums that Hain works in an ~800 px window; the side panes can also be dragged shut, and
        # the right one folds away by itself when the window gets narrow (see resizeEvent).
        self.left.setMinimumWidth(210)
        self.left.setMaximumWidth(460)
        self.editor.setMinimumWidth(340)
        self.right.setMinimumWidth(250)
        split.setSizes([340, 860, 520])
        split.setChildrenCollapsible(False)
        split.setCollapsible(0, True)
        split.setCollapsible(2, True)
        self.split = split
        self._narrow = False
        self._right_width = 320
        self.right.currentChanged.connect(lambda _i: self.reveal_right())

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
        self.left.currentChanged.connect(lambda _: self._sync_review_marks())
        self._sync_review_marks()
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
        sp.open_pdf.connect(lambda p, t: (self.source.show_pdf(p, t), self.right.setCurrentIndex(0),
                                          self.reveal_right()))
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
        self.a_pdf = self._act("Export (Word / PDF)…", self.export_dialog, ic="DocumentPrint")  # Ctrl+Shift+E: Track changes
        self.a_quit = self._act("Quit", self.close, QKeySequence.Quit)
        self.a_about = self._act("About Hain", self.about)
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

    def _sync_review_marks(self):
        """Source-match tints in the text show while the Review panel is open (and for the match in focus)."""
        on = self.left.currentWidget() is self.review_panel
        if on != self.editor.review_open:
            self.editor.review_open = on
            self.editor.refresh_marks()

    def _build_ribbon(self):
        ribbon_ui.build(self)
        # View > Theme: the suite's light or dark look, or the system's
        self.theme_menu = QMenu(self)
        group = QActionGroup(self)
        current = self.settings.value("theme", "system")
        for name in ("System", "Light", "Dark"):
            a = self.theme_menu.addAction(name)
            a.setCheckable(True)
            a.setChecked(name.lower() == current)
            a.triggered.connect(lambda _=False, n=name.lower(): self.set_theme(n))
            group.addAction(a)
        for i in range(self.ribbon.count()):
            if self.ribbon.tabText(i) == "View":
                tb = self.ribbon.widget(i)
                tb.addSeparator()
                b = QToolButton(objectName="drop")
                b.setText("Theme")
                b.setToolTip("Light, dark, or as the system")
                b.setAccessibleName("Theme")
                b.setPopupMode(QToolButton.InstantPopup)
                b.setToolButtonStyle(Qt.ToolButtonTextOnly)
                b.setMenu(self.theme_menu)
                tb.addWidget(b)

    NARROW = 1000      # below this window width the right pane folds away until something is shown in it

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._fit_panes)       # after the splitter has taken its new width

    def _fit_panes(self):
        narrow = self.width() < self.NARROW
        if narrow == self._narrow:
            return
        self._narrow = narrow
        sizes, i, c = self.split.sizes(), self.split.indexOf(self.right), self.split.indexOf(self.editor.parentWidget())
        lp = self.split.indexOf(self.left)
        if narrow and sizes[i] > 0:
            self._right_width = max(sizes[i], self.right.minimumWidth())
            sizes[c], sizes[i] = sizes[c] + sizes[i], 0
            room = sizes[c] - self.editor.minimumWidth()      # and the left pane back to a comfortable width
            grow = max(0, min(250 - sizes[lp], room)) if sizes[lp] else 0
            sizes[lp], sizes[c] = sizes[lp] + grow, sizes[c] - grow
            self.split.setSizes(sizes)
        elif not narrow:
            self.reveal_right()

    def reveal_right(self):
        """Open the right pane if it was folded or dragged shut (a citation, comment or Gisa answer goes there)."""
        sizes, i, c = self.split.sizes(), self.split.indexOf(self.right), self.split.indexOf(self.editor.parentWidget())
        if not self.right.isVisible() or sizes[i] > 0 or c < 0:
            return
        want = max(self.right.minimumWidth(), min(self._right_width, sizes[c] - self.editor.minimumWidth()))
        sizes[c], sizes[i] = max(self.editor.minimumWidth(), sizes[c] - want), want
        self.split.setSizes(sizes)

    def set_theme(self, name: str):
        """Switch the look now: colours, the desk around the page, and every icon redrawn in the new ink."""
        from . import icons
        self.settings.setValue("theme", name)
        apply_look(QApplication.instance(), name)
        pal = self.editor.palette()
        pal.setColor(QPalette.Window, QColor(look_tokens(THEME["name"])["canvas"]))
        self.editor.setPalette(pal)
        icons.refresh(self)
        for w in self.findChildren(QWidget):          # panels that paint with theme colours of their own
            if hasattr(w, "apply_theme"):
                w.apply_theme()
        self.editor.viewport().update()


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
    apply_look(app, QSettings("Verity", "VerityWrite").value("theme", "system"))
    w = MainWindow(argv[0] if argv else None)
    w.show()
    return app.exec()
