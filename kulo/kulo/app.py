"""Main window."""
from __future__ import annotations

import os
import sys
import time

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QImage, QKeySequence, QPainter, QPalette
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QFileDialog, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QSpinBox, QSplitter, QStyle, QTabBar,
                               QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget, QHBoxLayout,
                               QProgressDialog)

from . import __version__, activity, fonts, ops
from .dialogs import (CertSignDialog, ColorButton, MergeDialog, MetadataDialog, PageNumbersDialog,
                      SecurityDialog, SignatureDialog)
from .document import DocModel, OPENABLE, PasswordError
from .sidebar import Sidebar
from .view import DocView

FILTER = "Documents (" + " ".join(f"*.{e}" for e in sorted(OPENABLE)) + ");;PDF (*.pdf);;All files (*)"
ZOOMS = [25, 50, 75, 100, 125, 150, 200, 300, 400]


def open_settings() -> QSettings:
    """The app's settings. The first name (Folio) is kept so settings carry over through the renames
    (Folio -> Adobo -> Kulo). KULO_SETTINGS=<file.ini> uses a separate file instead (tests use it to leave yours alone)."""
    path = os.environ.get("KULO_SETTINGS")
    if path:
        return QSettings(path, QSettings.IniFormat)
    return QSettings("Folio", "Folio")


class DocumentTab(QSplitter):
    def __init__(self, model: DocModel, settings: QSettings):
        super().__init__(Qt.Horizontal)
        self.model = model
        self.sidebar = Sidebar(model)
        self.view = DocView(model, settings)
        # a slim bar above the pages, shown when the document looks like a scan (no text to search or select)
        self.hint = QWidget()
        self.hint.setObjectName("hintBar")
        self.hint.setAttribute(Qt.WA_StyledBackground, True)
        hl = QHBoxLayout(self.hint)
        hl.setContentsMargins(14, 6, 8, 6)
        self.hint_text = QLabel()
        self.hint_text.setObjectName("hintText")
        self.hint_go = QPushButton("Recognise Text")
        self.hint_go.setObjectName("hintPrimary")
        self.hint_no = QToolButton()
        self.hint_no.setText("Not now")
        self.hint_no.setObjectName("hintDismiss")
        hl.addWidget(self.hint_text, 1)
        hl.addWidget(self.hint_go)
        hl.addWidget(self.hint_no)
        self.hint.hide()
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self.hint)
        rl.addWidget(self.view, 1)
        self.addWidget(self.sidebar)
        self.addWidget(right)
        self.setStretchFactor(1, 1)
        self.setSizes([220, 1000])
        self.sidebar.page_clicked.connect(self.view.go_to_page)
        self.view.page_changed.connect(self.sidebar.thumbs.set_current)
        # reading, for Sarsa: a page counts once it has been on screen for READ_SECONDS
        self.opened_at = self._since = time.monotonic()
        self._page, self.pages_read = 0, set()
        self.view.page_changed.connect(self._track_page)
        if not self.sidebar.outline.is_empty():
            self.sidebar.setCurrentWidget(self.sidebar.outline)

    READ_SECONDS = 8

    def _track_page(self, i):
        now = time.monotonic()
        if now - self._since >= self.READ_SECONDS:
            self.pages_read.add(self._page)
        self._page, self._since = i, now

    def record_reading(self):
        """Tell Sarsa how many pages were read in this tab (does nothing if Sarsa isn't set up)."""
        self._track_page(self._page)
        if self.pages_read and self.model.path:
            minutes = round((time.monotonic() - self.opened_at) / 60)
            activity.record("kulo", "read", amount=len(self.pages_read), unit="pages", ref=self.model.path,
                            note=f"{minutes} min")
        self.pages_read = set()


class MainWindow(QMainWindow):
    def __init__(self, files=()):
        super().__init__()
        self.settings = open_settings()
        self.setWindowTitle("Kulo")
        self.setAcceptDrops(True)
        self.resize(self.settings.value("size", QSize(1280, 860)))
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setObjectName("docTabs")
        self.tabs.tabBar().setDrawBase(False)          # the stylesheet draws one quiet line instead
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.empty = self._empty_state()
        self.tabs.hide()
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tabs)
        lay.addWidget(self.empty)
        self.setCentralWidget(holder)
        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._update_actions()
        self.statusBar().showMessage("Ready")
        for f in files:
            self.open_file(f)

    def _empty_state(self) -> QWidget:
        """Shown when no document is open: what to do, and one button to do it."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)
        lay.addStretch(1)
        title = QLabel("No document open")
        title.setObjectName("emptyTitle")
        hint = QLabel("Open a PDF with Ctrl+O, or drop files here.")
        hint.setObjectName("emptyHint")
        button = QPushButton("Open…")
        button.setMinimumWidth(110)
        button.clicked.connect(lambda: self.a_open.trigger())
        for x in (title, hint):
            x.setAlignment(Qt.AlignCenter)
            lay.addWidget(x)
        lay.addSpacing(10)
        lay.addWidget(button, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        return w

    # ================= helpers =================
    def tab(self) -> DocumentTab | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, DocumentTab) else None

    def view(self) -> DocView | None:
        t = self.tab()
        return t.view if t else None

    def model(self) -> DocModel | None:
        t = self.tab()
        return t.model if t else None

    def act(self, text, slot, shortcut=None, tip=None, checkable=False, icon=None):
        a = QAction(text, self)
        if icon is not None:
            a.setIcon(self.style().standardIcon(icon))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip or shortcut:
            a.setToolTip(f"{tip or text}" + (f"  ({QKeySequence(shortcut).toString()})" if shortcut else ""))
        a.setCheckable(checkable)
        a.triggered.connect(slot)
        return a

    def _guard(self, fn):
        """Wrap an action so errors become a message box instead of a crash."""
        def run(*_):
            try:
                fn()
            except Exception as ex:  # noqa: BLE001
                QMessageBox.critical(self, "Kulo", f"{type(ex).__name__}: {ex}")
        return run

    # ================= actions =================
    def _build_actions(self):
        S = QStyle.StandardPixmap
        g = self._guard
        self.a_open = self.act("&Open…", g(self.open_dialog), QKeySequence.Open, icon=S.SP_DialogOpenButton)
        self.a_save = self.act("&Save", g(self.save), QKeySequence.Save, icon=S.SP_DialogSaveButton)
        self.a_save_as = self.act("Save &As…", g(self.save_as), QKeySequence.SaveAs)
        self.a_optimize = self.act("Save Compressed Copy…", g(self.save_compressed))
        self.a_print = self.act("&Print…", g(self.print_doc), QKeySequence.Print)
        self.a_close = self.act("Close Tab", lambda: self.close_tab(self.tabs.currentIndex()), QKeySequence.Close)
        self.a_props = self.act("Document Properties…", g(self.properties), "Ctrl+I")
        self.a_export_text = self.act("Export Text…", g(self.export_text))
        self.a_export_img = self.act("Export Pages as Images…", g(self.export_images))
        self.a_export_md = self.act("Export as Markdown…", g(self.export_markdown), None,
                                    "The document as Markdown: headings, paragraphs, lists, emphasis (a book opened "
                                    "from an EPUB keeps its chapters and pictures)")
        self.a_export_notes = self.act("Export Highlights && Notes to Markdown…", g(self.export_notes),
                                       "Ctrl+Shift+M", "Write your highlights and notes (with page numbers) to a "
                                       "Markdown note, e.g. in Obsidian")
        self.a_copy_notes = self.act("Copy Highlights as Markdown", g(self.copy_notes))
        self.a_quit = self.act("&Quit", self.close, QKeySequence.Quit)

        self.a_undo = self.act("Undo", g(lambda: self.model().undo()), QKeySequence.Undo)
        self.a_redo = self.act("Redo", g(lambda: self.model().redo()), QKeySequence.Redo)
        self.a_copy = self.act("Copy", lambda: self.view() and self.view().copy_selection())
        self.a_find = self.act("Find…", self.focus_search, QKeySequence.Find)
        self.a_find_next = self.act("Find Next", lambda: self.view() and self.view().next_hit(1), QKeySequence.FindNext)
        self.a_find_prev = self.act("Find Previous", lambda: self.view() and self.view().next_hit(-1),
                                    QKeySequence.FindPrevious)

        self.a_zoom_in = self.act("Zoom In", lambda: self.view() and self.view().zoom_by(1.2), QKeySequence.ZoomIn)
        self.a_zoom_in.setShortcuts([QKeySequence.ZoomIn, QKeySequence("Ctrl+=")])
        self.a_zoom_out = self.act("Zoom Out", lambda: self.view() and self.view().zoom_by(1 / 1.2), QKeySequence.ZoomOut)
        self.a_zoom_100 = self.act("Actual Size", lambda: self.view() and self.view().set_zoom(1.0), "Ctrl+0")
        self.a_fit_w = self.act("Fit Width", lambda: self.view() and self.view().set_zoom(0, "width"), "Ctrl+2")
        self.a_fit_p = self.act("Fit Page", lambda: self.view() and self.view().set_zoom(0, "page"), "Ctrl+1")
        self.a_next = self.act("Next Page", lambda: self.view() and self.view().next_page(), "Ctrl+PgDown")
        self.a_prev = self.act("Previous Page", lambda: self.view() and self.view().prev_page(), "Ctrl+PgUp")
        self.a_first = self.act("First Page", lambda: self.view() and self.view().go_to_page(0), "Ctrl+Home")
        self.a_last = self.act("Last Page", lambda: self.view() and self.view().go_to_page(10 ** 6), "Ctrl+End")
        self.a_goto = self.act("Go to Page…", self.goto_dialog, "Ctrl+G")
        self.a_sidebar = self.act("Sidebar", self.toggle_sidebar, "F4", checkable=True)
        self.a_sidebar.setChecked(True)
        self.a_night = self.act("Night Reading (invert pages)", self.toggle_night, "Ctrl+Shift+N", checkable=True)
        self.a_full = self.act("Full Screen", self.toggle_full, "F11", checkable=True)
        for a, t in ((self.a_open, "Open"), (self.a_save, "Save"),
                     (self.a_prev, "‹ Prev"), (self.a_next, "Next ›"), (self.a_zoom_out, " − "),
                     (self.a_zoom_in, " + "), (self.a_night, "Night")):
            a.setIconText(t)

        self.theme_group = QActionGroup(self)
        self.a_themes = {}
        for name in ("System", "Light", "Dark"):
            a = QAction(name, self, checkable=True)
            a.triggered.connect(lambda _=False, n=name.lower(): self.set_theme(n))
            self.theme_group.addAction(a)
            self.a_themes[name.lower()] = a
        self.a_themes[self.settings.value("theme", "system")].setChecked(True)

        # document tools
        self.a_merge = self.act("Merge Files…", g(self.merge))
        self.a_split = self.act("Split Document…", g(self.split))
        self.a_insert = self.act("Insert Pages from File…", g(lambda: self.tab().sidebar.thumbs.insert_from_file()))
        self.a_rot_all = self.act("Rotate All Pages Right", g(
            lambda: self.model().edit(lambda d: ops.rotate_pages(d, range(d.page_count), 90), structural=True)))
        self.a_numbers = self.act("Add Page Numbers…", g(self.page_numbers))
        self.a_watermark = self.act("Add Watermark…", g(self.watermark))
        self.a_flatten = self.act("Flatten Annotations && Forms", g(self.flatten))
        self.a_protect = self.act("Password Protect…", g(self.protect))
        self.a_unprotect = self.act("Remove Password", g(self.unprotect))
        self.a_cert_sign = self.act("Sign with Certificate…", g(lambda: self.sign_with_certificate()),
                                    None, "Add a digital signature (from a .pfx / .p12 certificate) to a signed copy")
        self.a_cert_check = self.act("Check Signatures", g(self.check_signatures))
        self.a_compress_imgs = self.act("Downsample Images (smaller file)", g(self.downsample))
        self.a_ocr = self.act("Recognise Text (OCR)…", g(self.ocr_dialog), "Ctrl+Shift+R",
                              "Make scanned pages searchable and selectable: adds an invisible text layer")
        self.a_signature = self.act("Change My Signature…", lambda: SignatureDialog(self).exec())

        self.a_about = self.act("About Kulo", self.about)
        self.a_keys = self.act("Keyboard Shortcuts", self.shortcuts, "F1")

        # editing tools (exclusive)
        self.tool_group = QActionGroup(self)
        self.tool_actions = {}
        tools = [
            ("select", "Select", "V", "Select text, click links, fill forms, pick annotations"),
            ("hand", "Hand", "H", "Pan the page"),
            ("highlight", "Highlight", "Ctrl+Shift+H", "Highlight text"),
            ("underline", "Underline", None, "Underline text"),
            ("strike", "Strike", None, "Strike out text"),
            ("note", "Note", "N", "Sticky note"),
            ("textbox", "Add Text", "T", "Add a text box"),
            ("edittext", "Edit Text", "E", "Edit existing text in the PDF"),
            ("ink", "Draw", "D", "Freehand drawing"),
            ("rect", "Rect", "R", "Rectangle"),
            ("ellipse", "Ellipse", None, "Ellipse"),
            ("arrow", "Arrow", "A", "Arrow"),
            ("line", "Line", "L", "Line"),
            ("image", "Image", None, "Insert an image"),
            ("signature", "Sign", "S", "Place your signature"),
            ("whiteout", "Whiteout", "W", "Cover content with white"),
            ("redact", "Redact", None, "Permanently remove content"),
        ]
        for key, label, sc, tip in tools:
            a = self.act(label, lambda _=False, k=key: self.set_tool(k), sc, tip, checkable=True)
            # single-letter shortcuts must not fire while typing in the search box
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut if sc and len(sc) == 1 else Qt.WindowShortcut)
            self.tool_group.addAction(a)
            self.tool_actions[key] = a
        self.tool_actions["select"].setChecked(True)

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("&File")
        f.addActions([self.a_open])
        self.recent_menu = f.addMenu("Open Recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        f.addSeparator()
        f.addActions([self.a_save, self.a_save_as, self.a_optimize])
        f.addSeparator()
        f.addActions([self.a_export_text, self.a_export_md, self.a_export_img, self.a_print])
        f.addActions([self.a_export_notes, self.a_copy_notes])
        f.addSeparator()
        f.addActions([self.a_props, self.a_close, self.a_quit])
        e = mb.addMenu("&Edit")
        e.addActions([self.a_undo, self.a_redo])
        e.addSeparator()
        e.addActions([self.a_copy, self.a_find, self.a_find_next, self.a_find_prev])
        e.addSeparator()
        tm = e.addMenu("Tools")
        tm.addActions(list(self.tool_actions.values()))
        e.addAction(self.a_signature)
        v = mb.addMenu("&View")
        v.addActions([self.a_zoom_in, self.a_zoom_out, self.a_zoom_100, self.a_fit_w, self.a_fit_p])
        v.addSeparator()
        v.addActions([self.a_first, self.a_prev, self.a_next, self.a_last, self.a_goto])
        v.addSeparator()
        v.addActions([self.a_sidebar, self.a_night, self.a_full])
        th = v.addMenu("Theme")
        th.addActions(list(self.a_themes.values()))
        d = mb.addMenu("&Document")
        d.addActions([self.a_merge, self.a_split, self.a_insert, self.a_rot_all])
        d.addSeparator()
        d.addActions([self.a_numbers, self.a_watermark, self.a_flatten])
        d.addSeparator()
        d.addAction(self.a_ocr)
        d.addSeparator()
        d.addActions([self.a_protect, self.a_unprotect, self.a_compress_imgs])
        d.addSeparator()
        d.addActions([self.a_cert_sign, self.a_cert_check])
        h = mb.addMenu("&Help")
        h.addActions([self.a_keys, self.a_about])

    def _build_toolbars(self):
        tb = QToolBar("Main")
        tb.setObjectName("main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)   # words, like the tool and style bars below
        self.addToolBar(tb)
        tb.addActions([self.a_open, self.a_save])
        tb.addSeparator()
        tb.addActions([self.a_undo, self.a_redo])
        tb.addSeparator()
        tb.addAction(self.a_prev)
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.setToolTip("Current page (Ctrl+G)")
        self.page_spin.setAlignment(Qt.AlignRight)
        self.page_spin.valueChanged.connect(lambda v: self.view() and self.view().go_to_page(v - 1))
        tb.addWidget(self.page_spin)
        self.page_total = QLabel(" / 0 ")
        tb.addWidget(self.page_total)
        tb.addAction(self.a_next)
        tb.addSeparator()
        tb.addAction(self.a_zoom_out)
        self.zoom_box = QComboBox()
        self.zoom_box.setEditable(True)
        self.zoom_box.addItems(["Fit Width", "Fit Page"] + [f"{z}%" for z in ZOOMS])
        self.zoom_box.setMinimumContentsLength(7)
        self.zoom_box.setToolTip("Zoom: pick a level or type one, e.g. 140%  (Ctrl+wheel)")
        self.zoom_box.activated.connect(lambda _: self._zoom_from_box())
        self.zoom_box.lineEdit().returnPressed.connect(self._zoom_from_box)
        tb.addWidget(self.zoom_box)
        tb.addAction(self.a_zoom_in)
        tb.addSeparator()
        tb.addActions([self.a_sidebar, self.a_night])
        spacer = QWidget()
        spacer.setSizePolicy(spacer.sizePolicy().horizontalPolicy().Expanding,
                             spacer.sizePolicy().verticalPolicy().Preferred)
        tb.addWidget(spacer)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        self.search.returnPressed.connect(self._do_search)
        self.search.textChanged.connect(lambda t: not t and self.view() and self.view().clear_search())
        tb.addWidget(self.search)
        self.case_box = QToolButton()
        self.case_box.setText("Aa")
        self.case_box.setCheckable(True)
        self.case_box.setToolTip("Match case")
        tb.addWidget(self.case_box)

        self.addToolBarBreak()
        tt = QToolBar("Tools")
        tt.setObjectName("tools")
        tt.setMovable(False)
        tt.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tt)
        groups = [["select", "hand"], ["highlight", "underline", "strike", "note"],
                  ["textbox", "edittext"], ["ink", "rect", "ellipse", "arrow", "line"],
                  ["image", "signature"], ["whiteout", "redact"]]
        for grp in groups:
            for k in grp:
                tt.addAction(self.tool_actions[k])
            tt.addSeparator()
        self._build_stylebar()

    # ================= style bar (Preview-like inspector) =================
    def _rgb_setting(self, key, default):
        v = self.settings.value(key, default)
        if v in (None, "none", "", []):
            return None
        try:
            return tuple(float(x) for x in v)
        except (TypeError, ValueError):
            return default

    def _build_stylebar(self):
        self.addToolBarBreak()
        sb = QToolBar("Style")
        sb.setObjectName("style")
        sb.setMovable(False)
        self.addToolBar(sb)
        self.style_label = QLabel()
        self.style_label.setObjectName("styleLabel")
        self.style_label.setMinimumWidth(150)
        sb.addWidget(self.style_label)
        self.c_stroke = ColorButton(self._rgb_setting("pen", (0.9, 0.1, 0.1)), tip="Line / border colour")
        self.c_fill = ColorButton(self._rgb_setting("fill", None), allow_none=True, tip="Fill colour")
        self.s_width = QDoubleSpinBox()
        self.s_width.setRange(0.5, 20)
        self.s_width.setSingleStep(0.5)
        self.s_width.setSuffix(" pt")
        self.s_width.setValue(float(self.settings.value("width", 2)))
        self.c_text = ColorButton(self._rgb_setting("textcolor", (0, 0, 0)), tip="Text colour")
        self.f_font = QComboBox()
        self.f_font.setEditable(True)
        self.f_font.setInsertPolicy(QComboBox.NoInsert)
        self.f_font.setMinimumContentsLength(14)
        self.f_font.setMaxVisibleItems(24)
        self.f_font.setToolTip("Font. Text boxes use Helvetica, Times, Courier or Charis.\n"
                               "Edit Text can use any font installed on this computer.")
        self.f_font.addItem(fonts.ORIGINAL, fonts.ORIGINAL)
        for name in fonts.BUILTIN:
            self.f_font.addItem(name, name)
        self.f_font.insertSeparator(self.f_font.count())
        for fam in fonts.families():
            self.f_font.addItem(fam, fam)
        self.f_font.lineEdit().setPlaceholderText("Font")
        start_font = self.settings.value("font", "Helvetica")
        self._set_font_combo(start_font if self.f_font.findData(start_font) >= 0 else "Helvetica")
        self.b_bold = QToolButton()
        self.b_bold.setText("B")
        self.b_bold.setCheckable(True)
        self.b_bold.setToolTip("Bold")
        self.b_bold.setStyleSheet("QToolButton { font-weight: bold; min-width: 22px; }")
        self.b_bold.setChecked(self.settings.value("bold", "false") in (True, "true"))
        self.b_italic = QToolButton()
        self.b_italic.setText("I")
        self.b_italic.setCheckable(True)
        self.b_italic.setToolTip("Italic")
        self.b_italic.setStyleSheet("QToolButton { font-style: italic; min-width: 22px; }")
        self.b_italic.setChecked(self.settings.value("italic", "false") in (True, "true"))
        self.s_size = QSpinBox()
        self.s_size.setRange(5, 144)
        self.s_size.setSuffix(" pt")
        self.s_size.setValue(int(float(self.settings.value("fontsize", 14))))
        self.c_marker = ColorButton(self._rgb_setting("hl", (1.0, 0.85, 0.1)), tip="Highlighter colour")
        self.s_opacity = QSpinBox()
        self.s_opacity.setRange(10, 100)
        self.s_opacity.setSingleStep(10)
        self.s_opacity.setSuffix(" %")
        self.s_opacity.setValue(int(float(self.settings.value("opacity", 100))))
        self.style_widgets = {}
        layout = ((" Line ", "stroke", self.c_stroke), (" Fill ", "fill", self.c_fill),
                  (" Width ", "width", self.s_width), (None, None, None),
                  (" Font ", "font", self.f_font), ("", "bold", self.b_bold), ("", "italic", self.b_italic),
                  (" Size ", "size", self.s_size), ("", "text", self.c_text), (None, None, None),
                  (" Marker ", "marker", self.c_marker), (" Opacity ", "opacity", self.s_opacity))
        for label, key, w in layout:
            if w is None:
                sb.addSeparator()
                continue
            lab = QLabel(label)
            if label:                 # B, I and the text colour sit right next to the font
                sb.addWidget(lab)
            sb.addWidget(w)
            self.style_widgets[key] = (lab, w)
            if isinstance(w, ColorButton):
                w.changed.connect(lambda k=key: self._style_changed(k))
            elif isinstance(w, QToolButton):
                w.toggled.connect(lambda _=False, k=key: self._style_changed(k))
            elif isinstance(w, QComboBox):
                w.activated.connect(lambda _=0, k=key: self._style_changed(k))
            else:
                w.valueChanged.connect(lambda _=None, k=key: self._style_changed(k))
        sb.addSeparator()
        self.a_dup = self.act("Duplicate", lambda: self.view() and self.view().duplicate_selected(), None,
                              "Duplicate selected object (Ctrl+D)")
        self.a_del_obj = self.act("Delete", lambda: self.view() and self.view().delete_selected_annot(), None,
                                  "Delete selected object (Del)")
        sb.addActions([self.a_dup, self.a_del_obj])
        self.style_bar = sb
        from .view import InlineEditor
        InlineEditor.keep_alive = lambda w: w is self.style_bar or self.style_bar.isAncestorOf(w)
        self._push_defaults()
        self._show_style(None)

    def _set_font_combo(self, name):
        idx = self.f_font.findData(name)
        if idx < 0:
            idx = self.f_font.findData("Helvetica")
        self.f_font.setCurrentIndex(idx)

    def _font_value(self):
        idx = self.f_font.findText(self.f_font.currentText())
        return self.f_font.itemData(idx) if idx >= 0 else "Helvetica"

    def _style_value(self, key):
        if key == "font":
            return self._font_value()
        if key == "bold":
            return self.b_bold.isChecked()
        if key == "italic":
            return self.b_italic.isChecked()
        return {"stroke": self.c_stroke.rgb, "fill": self.c_fill.rgb, "width": self.s_width.value(),
                "text": self.c_text.rgb, "size": float(self.s_size.value()), "marker": self.c_marker.rgb,
                "opacity": self.s_opacity.value() / 100}[key]

    def _style_changed(self, key):
        v = self.view()
        val = self._style_value(key)
        text_keys = {"font": "font", "bold": "bold", "italic": "italic", "size": "size", "text": "color"}
        if v and v.editor is not None:
            if key in text_keys:
                typing_box = bool(v.editor.spec) and "base14" not in v.editor.spec
                if key == "font" and typing_box and not fonts.is_builtin(val):
                    self.statusBar().showMessage(f"Text boxes can't embed {val}; using "
                                                 f"{fonts.nearest_builtin(val)}. Edit Text can use any font.", 7000)
                    val = fonts.nearest_builtin(val)
                    self.f_font.blockSignals(True)
                    self._set_font_combo(val)
                    self.f_font.blockSignals(False)
                v.editor_set(**{text_keys[key]: val})
                if key in ("font", "bold", "italic", "text"):
                    QTimer.singleShot(0, lambda: v.editor and v.editor.setFocus())
            return
        if v and v.sel and (v.sel.get("info") or {}).get("is_text") and key in ("font", "bold", "italic"):
            if key == "font" and not fonts.is_builtin(val):
                self.statusBar().showMessage(f"Text boxes can't embed {val}; using {fonts.nearest_builtin(val)}. "
                                             "Use Edit Text to write with any installed font.", 7000)
                val = fonts.nearest_builtin(val)
            v.restyle_text_selected(**{key: val})
            return
        if key in ("font", "bold", "italic") and not (v and v.sel):
            self.settings.setValue(key, val)
            self._push_defaults()
            return
        if v and v.sel:
            inf = v.sel.get("info") or {}
            kw = {"stroke": {"stroke": val}, "fill": {"fill": val}, "width": {"width": val},
                  "text": {"text_color": val}, "size": {"fontsize": val},
                  "marker": {"stroke": val}, "opacity": {"opacity": val}}[key]
            if inf.get("is_text") and key == "stroke":
                return
            try:
                v.restyle_selected(**kw)
            except Exception as ex:  # noqa: BLE001
                self.statusBar().showMessage(f"Can't change that on this object ({ex})", 5000)
            return
        # nothing selected: these become the defaults for new objects
        store = {"stroke": "pen", "fill": "fill", "width": "width", "text": "textcolor", "size": "fontsize",
                 "marker": "hl", "opacity": "opacity"}[key]
        sv = self.s_opacity.value() if key == "opacity" else val
        self.settings.setValue(store, "none" if sv is None else (list(sv) if isinstance(sv, tuple) else sv))
        self._push_defaults()

    def _push_defaults(self):
        st = {"stroke": self.c_stroke.rgb or (0, 0, 0), "fill": self.c_fill.rgb, "width": self.s_width.value(),
              "opacity": self.s_opacity.value() / 100, "fontsize": float(self.s_size.value()),
              "text_color": self.c_text.rgb or (0, 0, 0), "highlight": self.c_marker.rgb or (1, 0.85, 0.1),
              "font": self._font_value(), "bold": self.b_bold.isChecked(), "italic": self.b_italic.isChecked()}
        self._defaults = st
        for i in range(self.tabs.count()):
            self.tabs.widget(i).view.style.update(st)

    def _show_style(self, info):
        """Show the selected object's style in the bar (or the defaults when nothing is selected)."""
        ctrls = [w for _, w in self.style_widgets.values()]
        for w in ctrls:
            w.blockSignals(True)
        try:
            if info is None:
                d = self._defaults
                self.c_stroke.set_rgb(d["stroke"])
                self.c_fill.set_rgb(d["fill"])
                self.s_width.setValue(d["width"])
                self.c_text.set_rgb(d["text_color"])
                self.s_size.setValue(int(d["fontsize"]))
                self.c_marker.set_rgb(d["highlight"])
                self.s_opacity.setValue(int(round(d["opacity"] * 100)))
                self._set_font_combo(d["font"])
                self.b_bold.setChecked(d["bold"])
                self.b_italic.setChecked(d["italic"])
                self.style_label.setText("Style for new items:")
                enabled = {k: True for k in self.style_widgets}
                self.a_dup.setEnabled(False)
                self.a_del_obj.setEnabled(False)
            else:
                markup = info["type"] in (pymupdf.PDF_ANNOT_HIGHLIGHT, pymupdf.PDF_ANNOT_UNDERLINE,
                                          pymupdf.PDF_ANNOT_STRIKE_OUT, pymupdf.PDF_ANNOT_SQUIGGLY)
                stamp = info["type"] == pymupdf.PDF_ANNOT_STAMP
                is_text = info["is_text"]
                names = {"Square": "Rectangle", "Circle": "Ellipse", "FreeText": "Text box", "Text": "Note",
                         "Stamp": "Image", "Ink": "Drawing", "StrikeOut": "Strikethrough"}
                self.style_label.setText(f"{names.get(info['name'], info['name'])} selected:")
                if info.get("stroke"):
                    (self.c_marker if markup else self.c_stroke).set_rgb(info["stroke"])
                self.c_fill.set_rgb(info.get("fill"))
                self.s_width.setValue(info.get("width") or 1)
                self.s_opacity.setValue(int(round((info.get("opacity") or 1) * 100)))
                if is_text:
                    self.c_text.set_rgb(info.get("text_color"))
                    self.s_size.setValue(int(round(info.get("fontsize") or 12)))
                    self._set_font_combo(info.get("font", "Helvetica"))
                    self.b_bold.setChecked(bool(info.get("bold")))
                    self.b_italic.setChecked(bool(info.get("italic")))
                enabled = {"stroke": not (markup or stamp or is_text), "fill": info["fillable"],
                           "width": not (markup or stamp or is_text or info["type"] == pymupdf.PDF_ANNOT_TEXT),
                           "text": is_text, "size": is_text, "marker": markup, "opacity": True,
                           "font": is_text, "bold": is_text, "italic": is_text}
                self.a_dup.setEnabled(True)
                self.a_del_obj.setEnabled(True)
            for k, (lab, w) in self.style_widgets.items():
                lab.setEnabled(enabled[k])
                w.setEnabled(enabled[k])
        finally:
            for w in ctrls:
                w.blockSignals(False)

    def _show_editor_style(self, spec):
        """While typing on the page, the style bar edits the text being typed."""
        ctrls = [w for _, w in self.style_widgets.values()]
        for w in ctrls:
            w.blockSignals(True)
        try:
            self._set_font_combo(spec.get("font") or fonts.ORIGINAL)
            self.b_bold.setChecked(bool(spec.get("bold")))
            self.b_italic.setChecked(bool(spec.get("italic")))
            self.s_size.setValue(int(round(spec.get("size") or 12)))
            self.c_text.set_rgb(spec.get("color") or (0, 0, 0))
            self.style_label.setText("Editing page text:" if "base14" in spec else "Typing:")
            for k, (lab, w) in self.style_widgets.items():
                on = k in ("font", "bold", "italic", "size", "text")
                lab.setEnabled(on)
                w.setEnabled(on)
            self.a_dup.setEnabled(False)
            self.a_del_obj.setEnabled(False)
        finally:
            for w in ctrls:
                w.blockSignals(False)

    # ================= tabs / files =================
    def open_dialog(self):
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        paths, _ = QFileDialog.getOpenFileNames(self, "Open", start, FILTER)
        for p in paths:
            self.open_file(p)

    def open_file(self, path):
        path = os.path.abspath(path)
        for i in range(self.tabs.count()):
            t = self.tabs.widget(i)
            if t.model.path and os.path.normcase(t.model.path) == os.path.normcase(path):
                self.tabs.setCurrentIndex(i)
                return
        if not os.path.exists(path):
            QMessageBox.warning(self, "Open", f"File not found:\n{path}")
            self._remove_recent(path)
            return
        name = os.path.basename(path)
        password, prompt = None, f"{name} is protected.\nPassword:"
        while True:
            try:
                model = DocModel(path, password)   # raises PasswordError if a password is needed
                break
            except PasswordError:
                password, ok = QInputDialog.getText(self, "Password", prompt, QLineEdit.Password)
                if not ok:
                    return
                prompt = f"Wrong password for {name}. Try again:"
            except Exception as ex:  # noqa: BLE001
                QMessageBox.critical(self, "Open", f"Couldn't open {name}:\n{ex}")
                return
        self._add_tab(model)
        self._add_recent(path)
        self.settings.setValue("last_dir", os.path.dirname(path))

    def _add_tab(self, model):
        tab = DocumentTab(model, self.settings)
        v = tab.view
        v.page_changed.connect(self._on_page)
        v.zoom_changed.connect(self._on_zoom)
        v.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        v.sign_field.connect(lambda name, m=model: m is self.model() and self.sign_with_certificate(name))
        model.changed.connect(lambda _: self._update_actions())
        model.dirty_changed.connect(lambda _: self._update_titles())
        idx = self.tabs.addTab(tab, model.title)
        self.tabs.setTabToolTip(idx, model.path or "")
        close = QToolButton()           # a quiet × instead of the style's red close icon
        close.setObjectName("tabClose")
        close.setText("×")
        close.setToolTip("Close (Ctrl+W)")
        close.setFocusPolicy(Qt.NoFocus)
        close.setCursor(Qt.ArrowCursor)
        close.clicked.connect(lambda: self.close_tab(self.tabs.indexOf(tab)))
        self.tabs.tabBar().setTabButton(idx, QTabBar.RightSide, close)
        self.tabs.setCurrentIndex(idx)
        self.tabs.show()
        self.empty.hide()
        v.style.update(self._defaults)
        v.annot_selected.connect(lambda info, v=v: v is self.view() and self._show_style(info))
        v.tool_done.connect(lambda: self.set_tool("select"))
        v.editor_opened.connect(lambda spec, v=v: v is self.view() and self._show_editor_style(spec))
        v.set_tool(self._current_tool())
        v.set_night(self.a_night.isChecked())
        tab.sidebar.setVisible(self.a_sidebar.isChecked())   # F4 applies to every tab, new ones too
        QTimer.singleShot(0, v.relayout)
        tab.hint_go.clicked.connect(lambda: self._hint_recognise(tab))
        tab.hint_no.clicked.connect(lambda: self._hint_not_now(tab))
        QTimer.singleShot(150, lambda: self._check_scan(tab))

    # ---- "this looks like a scan" ----
    SCAN_SAMPLE = 12

    def _check_scan(self, tab):
        """Offer text recognition when most of the first pages are images without text. Never runs it by itself."""
        from . import ocr
        m = tab.model
        if m.path and m.path in (self.settings.value("ocr_not_now", [], type=list) or []):
            return
        n = min(m.page_count, self.SCAN_SAMPLE)
        if not n:
            return
        try:
            scans = sum(1 for i in range(n) if ocr.needs_ocr(m.doc[i]))
        except RuntimeError:      # the tab was closed meanwhile
            return
        if scans < max(1, round(n * 0.6)):
            return
        whole = "This document" if m.page_count <= n and scans == n else "This looks like a scan: it"
        tab.hint_text.setText(f"{whole} has pages without text, so they can't be searched or selected yet.")
        tab.hint.show()

    def _hint_recognise(self, tab):
        self.tabs.setCurrentWidget(tab)
        self.ocr_dialog()

    def _hint_not_now(self, tab):
        tab.hint.hide()
        if tab.model.path:
            seen = list(self.settings.value("ocr_not_now", [], type=list) or [])
            if tab.model.path not in seen:
                self.settings.setValue("ocr_not_now", (seen + [tab.model.path])[-200:])

    def close_tab(self, idx):
        if idx < 0:
            return False
        t = self.tabs.widget(idx)
        if t.model.dirty:
            self.tabs.setCurrentIndex(idx)
            r = QMessageBox.question(self, "Unsaved changes", f"Save changes to {t.model.title}?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                return False
            if r == QMessageBox.Save and not self.save():
                return False
        t.record_reading()
        self.tabs.removeTab(idx)
        t.model.close()          # stops its background renderer, if any
        t.deleteLater()
        if self.tabs.count() == 0:
            self.tabs.hide()
            self.empty.show()
        self._update_actions()
        return True

    def _on_tab_changed(self, _):
        self._update_actions()
        v = self.view()
        if v:
            self._on_page(v.current_page)
            self._on_zoom(v.zoom)
            v.set_tool(self._current_tool())
            self._show_style(v.sel.get("info") if v.sel else None)

    def _update_titles(self):
        for i in range(self.tabs.count()):
            m = self.tabs.widget(i).model
            self.tabs.setTabText(i, ("● " if m.dirty else "") + m.title)
        m = self.model()
        self.setWindowTitle(f"{('● ' if m.dirty else '')}{m.title} — Kulo" if m else "Kulo")

    def _update_actions(self):
        m = self.model()
        has = m is not None
        for a in self.findChildren(QAction):
            if a in (self.a_open, self.a_quit, self.a_about, self.a_keys, self.a_merge, self.a_signature,
                     self.a_dup, self.a_del_obj,
                     self.a_full, self.a_sidebar) or a in self.a_themes.values() or a.menu():
                continue
            a.setEnabled(has)
        if has:
            self.a_undo.setEnabled(m.can_undo())
            self.a_redo.setEnabled(m.can_redo())
            self.page_spin.setMaximum(m.page_count)
            self.page_total.setText(f" / {m.page_count} ")
        else:
            self.page_total.setText(" / 0 ")
        self._update_titles()

    def _on_page(self, i):
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(i + 1)
        self.page_spin.blockSignals(False)

    def _on_zoom(self, z):
        v = self.view()
        if v and v.fit == "width":
            text = "Fit Width"
        elif v and v.fit == "page":
            text = "Fit Page"
        else:
            text = f"{round(z * 100)}%"
        self.zoom_box.setEditText(text)

    def _zoom_from_box(self):
        v = self.view()
        if not v:
            return
        t = self.zoom_box.currentText().strip().lower()
        if t.startswith("fit w"):
            v.set_zoom(0, "width")
        elif t.startswith("fit p"):
            v.set_zoom(0, "page")
        else:
            try:
                v.set_zoom(float(t.rstrip("%")) / 100)
            except ValueError:
                pass
        v.canvas.setFocus()

    # ---------- recent ----------
    def _recent(self):
        r = self.settings.value("recent", [])
        return [r] if isinstance(r, str) else list(r or [])

    def _add_recent(self, path):
        r = [p for p in self._recent() if os.path.normcase(p) != os.path.normcase(path)]
        self.settings.setValue("recent", ([path] + r)[:12])

    def _remove_recent(self, path):
        self.settings.setValue("recent", [p for p in self._recent() if p != path])

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self._recent():
            self.recent_menu.addAction(p, lambda p=p: self.open_file(p))
        if not self._recent():
            self.recent_menu.addAction("(none)").setEnabled(False)

    # ================= saving =================
    def _write(self, m, path=None) -> bool:
        """Save m; on failure (file open in another app, read-only folder…) say so and return False,
        so closing a tab or the window never discards changes that weren't written."""
        try:
            m.save(path)
        except Exception as ex:  # noqa: BLE001
            QMessageBox.critical(self, "Couldn't save",
                                 f"{os.path.basename(path or m.path or m.title)} wasn't saved:\n{ex}")
            return False
        if m.marks_made:
            activity.record("kulo", "highlight", amount=m.marks_made, unit="highlights", ref=path or m.path)
            m.marks_made = 0
        return True

    def save(self):
        m = self.model()
        if not m:
            return False
        # converted documents (EPUB, images…) ask where to save, instead of writing next to the original
        if not m.path or not m.path.lower().endswith(".pdf") or m.converted:
            return self.save_as()
        if not self._write(m):
            return False
        self.statusBar().showMessage(f"Saved {m.path}", 5000)
        self._update_titles()
        return True

    def save_as(self):
        m = self.model()
        if not m:
            return False
        path, _ = QFileDialog.getSaveFileName(self, "Save As", m.path or "Untitled.pdf", "PDF (*.pdf)")
        if not path:
            return False
        if not self._write(m, path):
            return False
        idx = self.tabs.currentIndex()
        self.tabs.setTabToolTip(idx, path)
        self._add_recent(path)
        self.statusBar().showMessage(f"Saved {path}", 5000)
        self._update_titles()
        return True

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
        """Recognise in a background process (the window stays responsive), then add all pages as one undo step."""
        import json
        from PySide6.QtCore import QProcess, QProcessEnvironment
        from . import ocr
        from .render import _python, workers_supported
        progress = QProgressDialog("Recognising text…", "Cancel", 0, len(pages), self)
        progress.setWindowModality(Qt.WindowModal)     # no edits to this document while it runs
        progress.setMinimumDuration(0)
        progress.setValue(0)
        results, errors = {}, []
        state = {"over": False}       # finished, cancelled or failed: later signals are ignored

        def finish():
            if state["over"]:
                return
            state["over"] = True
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

        if not workers_supported():          # frozen builds: page by page in this process
            td = ocr.tessdata()
            for i, p in enumerate(pages):
                if progress.wasCanceled():
                    return
                try:
                    results[p] = ocr.recognise(m.doc[p], language, ocr.DPI, td)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"page {p + 1}: {e}")
                progress.setValue(i + 1)
                QApplication.processEvents()
            finish()
            return

        proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env.insert("PYTHONPATH", root + os.pathsep + env.value("PYTHONPATH", ""))
        proc.setProcessEnvironment(env)
        buf = {"out": b""}

        def read():
            buf["out"] += bytes(proc.readAllStandardOutput())
            *lines, buf["out"] = buf["out"].split(b"\n")
            for line in lines:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if "page" in msg:
                    if "words" in msg:
                        results[msg["page"]] = [tuple(w) for w in msg["words"]]
                    else:
                        errors.append(f"page {msg['page'] + 1}: {msg.get('error')}")
                    progress.setValue(len(results) + len(errors))
                    progress.setLabelText(f"Recognising text… {len(results) + len(errors)} of {len(pages)} pages")
                elif msg.get("done"):
                    finish()

        def failed(*_):
            if state["over"]:
                return
            state["over"] = True
            progress.close()
            err = bytes(proc.readAllStandardError()).decode(errors="replace").strip().splitlines()
            QMessageBox.warning(self, "Recognise Text", "Text recognition stopped."
                                + (f"\n\n{err[-1]}" if err else ""))

        def cancel():
            state["over"] = True
            proc.kill()

        proc.readyReadStandardOutput.connect(read)
        proc.finished.connect(lambda code, _st: failed() if code else None)
        proc.errorOccurred.connect(failed)
        progress.canceled.connect(cancel)
        proc.start(_python(), ["-m", "kulo.ocr", "--worker", "--lang", language, "--dpi", str(ocr.DPI)]
                   + [str(p) for p in pages])
        proc.write(m.current_bytes())     # the document goes through the pipe; nothing is written to disk
        proc.closeWriteChannel()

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
        painter = QPainter(printer)
        for n in range(first - 1, last):
            if progress.wasCanceled():
                break
            if n > first - 1:
                printer.newPage()
            pix = m.doc[n].get_pixmap(dpi=dpi, alpha=False)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
            area = painter.viewport()
            size = img.size().scaled(area.size(), Qt.KeepAspectRatio)
            x = (area.width() - size.width()) // 2
            painter.drawImage(x, 0, img.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            progress.setValue(n + 1)
            QApplication.processEvents()
        painter.end()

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

    def sign_with_certificate(self, field=None):
        """Sign the document as it is now with a certificate, into a signed copy (opened in a new tab)."""
        from dahon import sign
        m = self.model()
        if m is None:
            return False
        if not sign.available():
            QMessageBox.information(self, "Sign with Certificate",
                                    "Certificate signatures need pyHanko: pip install pyhanko")
            return False
        dlg = CertSignDialog(self, field, self.settings)
        try:
            if not dlg.exec():
                return False
            vals = dlg.values()
        finally:
            dlg.password.clear()                         # don't keep the certificate's password around
            dlg.deleteLater()
        if m.password and QMessageBox.question(
                self, "Sign with Certificate",
                "The signed copy won't be password protected. Sign anyway?") != QMessageBox.Yes:
            return False
        base, _ = os.path.splitext(m.path or "Untitled.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save signed copy", base + "_signed.pdf", "PDF (*.pdf)")
        if not path:
            return False
        data = m.unchanged_bytes() if not m.password else None
        if data is None:                                 # edited (or protected): a clean, compacted copy
            copy = m.detached_copy()
            try:
                data = copy.tobytes(garbage=3)
            finally:
                copy.close()
        try:
            signed = sign.sign_pdf(data, vals["pfx"], vals["password"], field=field, reason=vals["reason"],
                                   location=vals["location"])
        except Exception as e:  # noqa: BLE001 - shown, never a crash
            QMessageBox.warning(self, "Sign with Certificate", f"Signing failed: {e}")
            return False
        try:
            with open(path, "wb") as f:
                f.write(signed)
        except OSError as e:
            QMessageBox.warning(self, "Sign with Certificate", f"Couldn't save the signed copy: {e}")
            return False
        self.open_file(path)
        self.statusBar().showMessage(f"Signed copy saved: {path}", 8000)
        return True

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

    # ================= view =================
    def _current_tool(self):
        for k, a in self.tool_actions.items():
            if a.isChecked():
                return k
        return "select"

    def set_tool(self, key):
        self.tool_actions[key].setChecked(True)
        v = self.view()
        if v:
            v.set_tool(key)
            v.canvas.setFocus()

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _do_search(self):
        v = self.view()
        if not v:
            return
        text = self.search.text()
        if v.hits and getattr(v, "_last_q", None) == (text, self.case_box.isChecked()):
            v.next_hit(-1 if QApplication.keyboardModifiers() & Qt.ShiftModifier else 1)
            return
        v._last_q = (text, self.case_box.isChecked())
        n = v.search(text, self.case_box.isChecked())
        if not n:
            self.statusBar().showMessage(f"No matches for “{text}”", 5000)

    def goto_dialog(self):
        m = self.model()
        if m:
            n, ok = QInputDialog.getInt(self, "Go to page", "Page:", self.view().current_page + 1, 1, m.page_count)
            if ok:
                self.view().go_to_page(n - 1)

    def toggle_sidebar(self):
        for i in range(self.tabs.count()):
            self.tabs.widget(i).sidebar.setVisible(self.a_sidebar.isChecked())

    def toggle_night(self):
        for i in range(self.tabs.count()):
            self.tabs.widget(i).view.set_night(self.a_night.isChecked())

    def toggle_full(self):
        if self.a_full.isChecked():
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
        elif getattr(self, "_was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()

    def set_theme(self, name):
        self.settings.setValue("theme", name)
        apply_theme(QApplication.instance(), name)

    # ================= misc =================
    def about(self):
        QMessageBox.about(self, "About Kulo",
                          f"<b>Kulo {__version__}</b><br>A fast PDF reader & editor for Windows and Linux.<br><br>"
                          f"{pymupdf.VersionBind} · {pymupdf.VersionFitz}")

    def shortcuts(self):
        rows = []
        for a in self.findChildren(QAction):
            if not a.shortcut().isEmpty() and a.text():
                rows.append(f"<tr><td>{a.text().replace('&', '')}</td><td><b>{a.shortcut().toString()}</b></td></tr>")
        QMessageBox.information(self, "Keyboard shortcuts",
                                "<table cellpadding=3>" + "".join(sorted(set(rows))) + "</table>"
                                "<p>Ctrl+wheel zooms · middle-drag pans · Del removes selected annotation/page</p>")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.open_file(u.toLocalFile())

    def closeEvent(self, e):
        while self.tabs.count():
            if not self.close_tab(self.tabs.count() - 1):
                e.ignore()
                return
        full = self.isMaximized() or self.isFullScreen()
        size = self.normalGeometry().size() if full else self.size()
        if not size.isEmpty():
            self.settings.setValue("size", size)
        e.accept()


def apply_theme(app: QApplication, name: str):
    app.setStyle("Fusion")
    dark = name == "dark"
    if name == "system":
        try:
            dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
        except AttributeError:
            dark = False
    if dark:
        p = QPalette()
        base, alt, text = QColor("#1f2023"), QColor("#2b2d31"), QColor("#e6e6e6")
        p.setColor(QPalette.Window, alt)
        p.setColor(QPalette.WindowText, text)
        p.setColor(QPalette.Base, base)
        p.setColor(QPalette.AlternateBase, alt)
        p.setColor(QPalette.ToolTipBase, alt)
        p.setColor(QPalette.ToolTipText, text)
        p.setColor(QPalette.Text, text)
        p.setColor(QPalette.Button, alt)
        p.setColor(QPalette.ButtonText, text)
        p.setColor(QPalette.Highlight, QColor("#3d7eff"))
        p.setColor(QPalette.HighlightedText, Qt.white)
        p.setColor(QPalette.Link, QColor("#6aa3ff"))
        p.setColor(QPalette.PlaceholderText, QColor("#8a8a8a"))
        # bevel/frame colours: left at their defaults, Fusion draws white lines on the dark window
        for role, c in ((QPalette.Light, "#3a3d43"), (QPalette.Midlight, "#33363b"), (QPalette.Mid, "#26282c"),
                        (QPalette.Dark, "#18191c"), (QPalette.Shadow, "#0e0f10")):
            p.setColor(role, QColor(c))
        for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
            p.setColor(QPalette.Disabled, role, QColor("#6b6b6b"))
        app.setPalette(p)
    else:
        p = app.style().standardPalette()
        p.setColor(QPalette.Highlight, QColor(THEMES["light"]["accent"]))   # one accent everywhere
        app.setPalette(p)
    t = THEMES["dark" if dark else "light"]
    qss = STYLESHEET
    for k, v in sorted(t.items(), key=lambda kv: -len(kv[0])):   # @accent_hover before @accent
        qss = qss.replace("@" + k, v)
    app.setStyleSheet(qss)


# One small set of colours per theme; the stylesheet below only uses these (and the palette).
THEMES = {
    "light": {"accent": "#2a6fdb", "accent_hover": "#1f5cc0", "on_soft": "#1a56b8", "soft": "rgba(42, 111, 219, 0.14)",
              "hover": "rgba(0, 0, 0, 0.06)", "pressed": "rgba(0, 0, 0, 0.11)", "line": "#d3d6dc",
              "muted": "#6b7078", "canvas": "#d9dbe0"},
    "dark": {"accent": "#3d7eff", "accent_hover": "#2f6be0", "on_soft": "#9dbcff", "soft": "rgba(61, 126, 255, 0.24)",
             "hover": "rgba(255, 255, 255, 0.07)", "pressed": "rgba(255, 255, 255, 0.12)", "line": "#3a3d43",
             "muted": "#9a9ea6", "canvas": "#1e1f22"},
}

STYLESHEET = """
QToolBar { spacing: 2px; padding: 3px 6px; border: none; }
QToolBar#style { border-bottom: 1px solid @line; padding-bottom: 4px; }
QToolBar::separator { width: 1px; background: @line; margin: 5px 6px; }
QToolBar QToolButton { padding: 3px 8px; border: 1px solid transparent; border-radius: 6px; }
QToolBar QToolButton:hover { background: @hover; }
QToolBar QToolButton:pressed { background: @pressed; }
QToolBar QToolButton:checked { background: @soft; color: @on_soft; }
QToolBar QToolButton:focus { border-color: @accent; }
QToolBar QLabel { color: @muted; }
QLabel#styleLabel { color: palette(window-text); font-weight: 600; padding: 0 6px 0 2px; }

QTabWidget::pane { border: none; }
QTabBar::tab { padding: 6px 12px; border: none; border-bottom: 2px solid transparent;
               background: transparent; color: @muted; }
QTabBar::tab:hover:!selected { color: palette(window-text); background: @hover; }
QTabBar::tab:selected { color: palette(window-text); border-bottom-color: @accent; }
QTabBar#docTabs { border-bottom: 1px solid @line; }
QTabBar#docTabs::tab { padding: 6px 4px 6px 12px; max-width: 260px; }
QToolButton#tabClose { border: none; border-radius: 4px; padding: 0 0 1px 0; margin-left: 4px; font-size: 15px;
                       min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; color: @muted; }
QToolButton#tabClose:hover { background: @pressed; color: palette(window-text); }

QListWidget, QTreeWidget { border: none; outline: none; }
QListWidget#thumbs { background: @canvas; }   /* same grey as behind the pages */
QListWidget#thumbs::item { border-radius: 6px; padding: 4px; color: palette(window-text); }
QListWidget#thumbs::item:selected { background: @soft; }
QListWidget#annotList { padding: 0 8px; background: palette(base); }
QListWidget#annotList::item { padding: 6px 0; border-bottom: 1px solid @line; }
QTreeWidget::item { padding: 3px 2px; }
QListWidget#annotList::item:selected, QTreeWidget::item:selected { background: @soft; color: palette(window-text); }

QWidget#hintBar { background: @soft; border-bottom: 1px solid @line; }
QLabel#hintText { color: @on_soft; }
QPushButton#hintPrimary { background: @accent; color: white; border: none; border-radius: 6px; padding: 4px 12px;
                          font-weight: 600; }
QPushButton#hintPrimary:hover { background: @accent_hover; }
QToolButton#hintDismiss { border: none; border-radius: 6px; padding: 4px 10px; color: @on_soft; background: transparent; }
QToolButton#hintDismiss:hover { background: @hover; }

QLabel#emptyTitle { font-size: 17px; font-weight: 600; }
QLabel#emptyHint { color: @muted; }
QStatusBar { color: @muted; border-top: 1px solid @line; }
QStatusBar::item { border: none; }
"""


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "ocr":      # kulo ocr scan.pdf: no window
        from .ocr import cli
        sys.exit(cli(sys.argv[2:]))
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
    app = QApplication(sys.argv)
    app.setApplicationName("Kulo")
    app.setOrganizationName("Adobo")       # the suite
    app.setDesktopFileName("kulo")
    icon_path = os.path.join(os.path.dirname(__file__), "icon.svg")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    if sys.platform == "win32":            # its own taskbar button and icon, not Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Adobo.Kulo")
        except Exception:  # noqa: BLE001
            pass
    settings = open_settings()
    apply_theme(app, settings.value("theme", "system"))
    w = MainWindow([a for a in sys.argv[1:] if not a.startswith("-")])
    w.show()
    sys.exit(app.exec())
