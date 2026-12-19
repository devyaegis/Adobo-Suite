"""Main-window constants, the settings store and the document tab (view + sidebar)."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QLabel, QPushButton, QSplitter, QToolButton, QVBoxLayout, QWidget, QHBoxLayout

from . import activity
from .document import DocModel, OPENABLE
from .sidebar import Sidebar
from .view import DocView

PURPOSE = "PDF reader & annotator"     # shown beside the name: window title, About

FILTER = "Documents (" + " ".join(f"*.{e}" for e in sorted(OPENABLE)) + ");;PDF (*.pdf);;All files (*)"

ZOOMS = [25, 50, 75, 100, 125, 150, 200, 300, 400]

# tools whose new items take a style: picking one shows the style bar (with only the controls that tool uses)
TOOL_STYLE = {"highlight": ("Highlight", ("marker", "opacity")), "underline": ("Underline", ("stroke", "opacity")),
              "strike": ("Strikethrough", ("stroke", "opacity")), "note": ("Note", ("stroke", "opacity")),
              "textbox": ("Text box", ("font", "bold", "italic", "size", "text", "fill", "opacity")),
              "edittext": ("Page text", ("font", "bold", "italic", "size", "text")),
              "ink": ("Drawing", ("stroke", "width", "opacity")),
              "rect": ("Rectangle", ("stroke", "fill", "width", "opacity")),
              "ellipse": ("Ellipse", ("stroke", "fill", "width", "opacity")),
              "arrow": ("Arrow", ("stroke", "width", "opacity")), "line": ("Line", ("stroke", "width", "opacity"))}

SHAPES = ("rect", "ellipse", "arrow", "line")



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
        v, found = self.view, self.sidebar.search          # search results in the sidebar, as they come
        v.search_started.connect(self.sidebar.show_search)
        v.search_found.connect(found.add)
        v.search_finished.connect(found.finish)
        v.search_current.connect(found.set_current)
        v.search_cleared.connect(self.sidebar.hide_search)
        found.hit_clicked.connect(v.go_to_hit)
        # reading, for Sarsa: a page counts once it has been on screen for READ_SECONDS
        self.opened_at = self._since = time.monotonic()
        self._page, self.pages_read = 0, set()
        self.view.page_changed.connect(self._track_page)
        # bookmarks: new ones go to the page being read, named after the selected text
        self.sidebar.outline.reader_state = lambda: (self.view.current_page, self.view.selected_text())
        if not self.sidebar.outline.is_empty():
            self.sidebar.setCurrentWidget(self.sidebar.outline_panel)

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
