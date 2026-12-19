"""MainWindow's toolbars: the main bar, the shapes button and themed icons."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QComboBox, QLabel, QLineEdit, QMenu, QSizePolicy, QSpinBox, QToolBar, QToolButton,
                               QWidget, QHBoxLayout)

from . import adobo_theme
from .app_common import ZOOMS, SHAPES
from .app_theme import themed_icon, THEME_TOKENS


class ToolbarsMixin:
    """Builds the toolbars."""

    def _build_toolbars(self):
        """One quiet toolbar: sidebar, file, history and the tools on the left, night reading and search on the
        right. Page and zoom controls sit in the status bar (as in Hain); the style bar shows only when needed."""
        tb = QToolBar("Main")
        tb.setObjectName("main")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setIconSize(QSize(20, 20))
        tb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        tb.toggleViewAction().setVisible(False)
        self.addToolBar(tb)
        self.main_bar = tb
        tb.addAction(self.a_sidebar)
        tb.addSeparator()
        tb.addActions([self.a_open, self.a_save])
        tb.addSeparator()
        tb.addActions([self.a_undo, self.a_redo])
        tb.addSeparator()
        # the tools carry a short label under the icon, in groups: navigate, mark up, text, draw, insert, cover
        groups = [["select", "hand"], ["highlight", "underline", "strike", "note"], ["textbox", "edittext"],
                  ["ink", "shapes"], ["image", "signature"], ["whiteout", "redact"]]
        short = {"textbox": "Text", "edittext": "Edit", "signature": "Sign"}
        for gi, grp in enumerate(groups):
            if gi:
                tb.addSeparator()
            for k in grp:
                if k == "shapes":
                    w = self._shapes_button()
                    tb.addWidget(w)
                else:
                    a = self.tool_actions[k]
                    if k in short:
                        a.setIconText(short[k])
                    tb.addAction(a)
                    w = tb.widgetForAction(a)
                w.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                w.setProperty("labelled", True)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(self.a_night)
        tb.addSeparator()
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search")
        self.search.setToolTip("Search the document  (Ctrl+F; Enter for the next match, Shift+Enter for the previous)")
        self.search.setAccessibleName("Search the document")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(140)
        self.search.setMaximumWidth(240)
        self.search.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._search_icon = self.search.addAction(QIcon(), QLineEdit.LeadingPosition)
        self._icon_names[self._search_icon] = "search"
        self.search.returnPressed.connect(self._do_search)
        self.search.textChanged.connect(lambda t: not t and self.view() and self.view().clear_search())
        tb.addWidget(self.search)
        self.case_box = QToolButton()
        self.case_box.setText("Aa")
        self.case_box.setCheckable(True)
        self.case_box.setToolTip("Match case")
        self.case_box.setAccessibleName("Match case")
        self._icon_names[self.case_box] = "case"
        self.word_box = QToolButton()
        self.word_box.setText("ab")
        self.word_box.setCheckable(True)
        self.word_box.setToolTip("Whole words only")
        self.word_box.setAccessibleName("Whole words only")
        self._icon_names[self.word_box] = "word"
        for b in (self.case_box, self.word_box):        # a changed option re-runs the current search
            b.setObjectName("searchOption")
            b.setIconSize(QSize(20, 20))
            b.toggled.connect(lambda _on: self.search.text() and self._do_search())
            tb.addWidget(b)

        # page and zoom: bottom right, like Hain
        sb = self.statusBar()
        nav = QWidget()
        nav.setObjectName("statusNav")
        nl = QHBoxLayout(nav)
        nl.setContentsMargins(0, 0, 6, 0)
        nl.setSpacing(2)

        def button(action):
            b = QToolButton()
            b.setDefaultAction(action)
            b.setIconSize(QSize(18, 18))
            b.setAutoRaise(True)
            b.setAccessibleName(action.iconText() or action.text().replace("&", ""))
            return b

        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.setToolTip("Current page (Ctrl+G)")
        self.page_spin.setAccessibleName("Page number")
        self.page_spin.setAlignment(Qt.AlignRight)
        self.page_spin.setMinimumWidth(48)
        self.page_spin.valueChanged.connect(lambda v: self.view() and self.view().go_to_page(v - 1))
        self.page_total = QLabel(" / 0 ")
        self.page_total.setObjectName("pageTotal")
        self.zoom_box = QComboBox()
        self.zoom_box.setObjectName("zoomBox")
        self.zoom_box.setEditable(True)
        self.zoom_box.addItems(["Fit Width", "Fit Page"] + [f"{z}%" for z in ZOOMS])
        self.zoom_box.setMinimumContentsLength(8)
        self.zoom_box.setToolTip("Zoom: pick a level or type one, e.g. 140%  (Ctrl+wheel)")
        self.zoom_box.setAccessibleName("Zoom")
        self.zoom_box.activated.connect(lambda _: self._zoom_from_box())
        self.zoom_box.lineEdit().returnPressed.connect(self._zoom_from_box)
        for w in (button(self.a_prev), self.page_spin, self.page_total, button(self.a_next)):
            nl.addWidget(w)
        nl.addSpacing(10)
        self.layout_button = QToolButton()          # page layout: shows the current one, picks from a menu
        self.layout_button.setObjectName("layoutButton")
        self.layout_button.setPopupMode(QToolButton.InstantPopup)
        self.layout_button.setIconSize(QSize(18, 18))
        self.layout_button.setAutoRaise(True)
        lm = QMenu(self.layout_button)
        lm.addActions(list(self.a_layouts.values()))
        self.layout_button.setMenu(lm)
        self.layout_button.setAccessibleName("Page layout")
        nl.addWidget(self.layout_button)
        nl.addSpacing(10)
        for w in (button(self.a_zoom_out), self.zoom_box, button(self.a_zoom_in)):
            nl.addWidget(w)
        sb.addPermanentWidget(nav)
        self.status_nav = nav          # hidden while no document is open (no "1 / 0")
        self._build_stylebar()
        self._apply_icons()

    def _shapes_button(self) -> QToolButton:
        """Rectangle, ellipse, arrow and line share one button that shows the shape last picked (as in Preview)."""
        b = QToolButton()
        b.setObjectName("shapes")
        b.setPopupMode(QToolButton.MenuButtonPopup)
        m = QMenu(b)
        for k in SHAPES:
            m.addAction(self.tool_actions[k])
        b.setMenu(m)
        b.setDefaultAction(self.tool_actions["rect"])
        b.setAccessibleName("Shapes")
        b.setText("Shapes")
        self.shapes_button = b
        return b

    def _pick_shape(self, key):
        b = self.shapes_button
        b.setDefaultAction(self.tool_actions[key])
        b.setAccessibleName(self.tool_actions[key].text())
        b.setText("Shapes")

    def _apply_icons(self):
        """(Re)draw every icon in the current theme's colours; icon-only buttons get their accessible names."""
        t = THEME_TOKENS or adobo_theme.tokens("light")
        for owner, name in self._icon_names.items():
            ic = themed_icon(name, t)
            if ic is not None:
                owner.setIcon(ic)
        for i in range(self.tabs.count()) if hasattr(self, "tabs") else ():
            self.tabs.widget(i).sidebar.outline_panel.set_icons(lambda n: themed_icon(n, t))
        self._show_layout()
        for a in self.main_bar.actions():
            w = self.main_bar.widgetForAction(a)
            if isinstance(w, QToolButton) and not w.accessibleName():
                w.setAccessibleName(a.iconText().replace("&", "") or a.text().replace("&", ""))
        for b in (self.case_box, self.word_box):
            b.setToolButtonStyle(Qt.ToolButtonIconOnly if not b.icon().isNull() else Qt.ToolButtonTextOnly)
