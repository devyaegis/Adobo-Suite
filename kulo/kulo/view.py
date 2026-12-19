"""Continuous-scroll page view with Preview-style direct editing.

Everything you add (shapes, text, notes, images, signatures, drawings) stays a live object:
click to select, drag to move, pull the handles to resize, double-click to type, and restyle it
from the style bar. Text is typed straight onto the page, with no pop-up dialogs.
"""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QAbstractScrollArea, QScrollArea
# every name the old module defined stays importable from kulo.view
from .view_common import (ACCENT, BAND_TOOLS, BASE_DPI, CACHE_BYTES, CLICK_TOOLS, COVER, FACING, GAP, HAND, HANDLE,
                          HANDLE_CURSORS, HANDLE_EDGES, INK, InlineEditor, LAYOUTS, MARKUP, PageCanvas, SELECT, SINGLE,
                          SLOW_MS, STICKY, annots_style, log, qfont_for, qfont_spec, _icc_on, _pm_bytes)
from .view_layout import LayoutMixin
from .view_render import RenderMixin
from .view_paint import PaintMixin
from .view_select import SelectionMixin
from .view_input import InputMixin
from .view_edit import EditMixin
from .view_search import SearchMixin


class DocView(LayoutMixin, RenderMixin, PaintMixin, SelectionMixin, InputMixin, EditMixin, SearchMixin, QScrollArea):
    page_changed = Signal(int)
    zoom_changed = Signal(float)
    message = Signal(str)
    selection_changed = Signal(bool)
    annot_selected = Signal(object)   # info dict or None
    tool_done = Signal()              # a one-shot tool finished -> app switches back to Select
    editor_opened = Signal(object)    # text spec of the on-page editor (style bar shows its font)
    sign_field = Signal(str)          # an empty certificate-signature field was clicked: the app signs it
    # search (runs a slice at a time between events; see search()): results arrive as they're found
    search_started = Signal(str)      # the query
    search_found = Signal(int, list)  # position in `hits` the new hits were inserted at, [(page, snippet)]
    search_progress = Signal(int, int)  # pages searched, page count
    search_finished = Signal(int)     # number of hits
    search_cleared = Signal()
    search_current = Signal(int)      # the hit now shown (index into `hits`)
    layout_changed = Signal(str)      # single / facing / cover

    def __init__(self, model, settings):
        super().__init__()
        self.model = model
        self.settings = settings
        self.canvas = PageCanvas(self)
        self.setWidget(self.canvas)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignHCenter)
        self.setSizeAdjustPolicy(QAbstractScrollArea.AdjustIgnored)
        self.zoom = 1.0
        self.fit = "width"
        layout = settings.value("page_layout", SINGLE) if settings is not None else SINGLE
        self.page_layout = layout if layout in LAYOUTS else SINGLE
        self._rows: list = []       # rows of page indices (one page each, or a spread of two)
        self._row_of: list = []     # page -> its row
        self.tool = SELECT
        self.night = False
        # default look for new objects (the app's style bar edits these)
        self.style = {"stroke": (0.9, 0.1, 0.1), "fill": None, "width": 2.0, "opacity": 1.0,
                      "fontsize": 14.0, "text_color": (0, 0, 0), "highlight": (1.0, 0.85, 0.1),
                      "font": "Helvetica", "bold": False, "italic": False}
        self._cache: OrderedDict = OrderedDict()   # page -> (key, QPixmap)
        self._cache_bytes = 0
        self._requested: dict = {}  # page -> key asked of the background renderer
        self._failed: set = set()   # pages the background renderer couldn't do (render here)
        self._last_render_ms = 0.0
        self._sizes = None          # cached page geometry (reset on structural changes)
        self._tops: list = []
        self._bg: dict = {}         # page -> pixmap override (page rendered without the object being edited)
        # Heavy documents: an edit shows at once as a preview (what the drag/editor showed), until the
        # exact render arrives. A preview is only valid for the page version it was made for.
        self._preview: dict = {}    # page -> {"pv", "pm", "look", "early"}, see _edit_page
        self._bases: dict = {}      # page -> (key, QPixmap): page content without annotations (workers)
        self._ovcache: dict = {}    # (page, xref) -> (object source, look, overlay): objects drawn alone
        self._content_edit_v: dict = {}   # page -> renderer version made stale by a content edit
        self._bg_wait: dict = {}    # page -> xref whose drag/edit background is still being rendered
        self._editor_shot = None    # (QPixmap, QRectF) of the inline editor that just closed
        self._words: dict = {}
        self._links: dict = {}
        self._pages = []
        self._current = 0
        self.sel_page = None
        self.sel_words: list = []
        self.sel = None             # {"page": i, "xref": x}
        self.hits: list = []
        self.hit_idx = -1
        self.searching = False
        self._search_todo: list[int] = []
        self._search_q = None
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self._search_step)
        self._drag = None
        self._ghost = None          # Sign tool: where a click would put the signature (see InputMixin._update_ghost)
        self._ghost_timer = QTimer(self)
        self._ghost_timer.setSingleShot(True)
        self._ghost_timer.timeout.connect(self._ghost_dwell)
        self.editor: InlineEditor | None = None
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.model.changed.connect(self._on_model_changed)
        self.model.renderer.result.connect(self._on_rendered)
        self.model.renderer.dropped.connect(self._on_dropped)
        self.relayout()

    # backwards-compatible names used by the app/tests
    @property
    def pen_color(self):
        return self.style["stroke"]

    @pen_color.setter
    def pen_color(self, v):
        self.style["stroke"] = v

    @property
    def highlight_color(self):
        return self.style["highlight"]

    @highlight_color.setter
    def highlight_color(self, v):
        self.style["highlight"] = v

    @property
    def pen_width(self):
        return self.style["width"]

    @pen_width.setter
    def pen_width(self, v):
        self.style["width"] = v

    @property
    def sel_annot(self):
        return (self.sel["page"], self.sel["xref"]) if self.sel else None

    # ================= search =================
    # PDFium isn't thread-safe, so search runs here in slices of SEARCH_SLICE_S between events, from the current
    # page on (wrapping round): the window stays responsive, hits appear as they're found, a new query (or
    # clear_search) stops the old one. A small document is searched completely in the first slice.
    SEARCH_SLICE_S = 0.03
    SEARCH_SYNC_PAGES = 20      # documents this short are always searched completely at once, however busy the machine

    def set_night(self, on: bool):
        self.night = on
        self.canvas.update()
