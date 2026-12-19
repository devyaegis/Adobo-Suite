"""The ribbon: File menu + Home, Insert, Layout, References, Review, View and Gisa tabs (ONLYOFFICE / Word order).

One row of compact controls per tab, grouped by separators; icon-only buttons where the icon is unambiguous (the
tooltip names the command and its shortcut), text beside the icon for the less familiar commands.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont
from PySide6.QtWidgets import (QColorDialog, QComboBox, QFontComboBox, QGridLayout, QLabel, QMenu, QTabWidget,
                               QToolBar, QToolButton, QVBoxLayout, QWidget, QWidgetAction)

from .. import styles
from . import docio, icons
from .dialogs import SymbolPicker

TEXT_COLORS = ["#000000", "#404040", "#7f7f7f", "#c00000", "#ff0000", "#ffc000", "#00b050", "#00b0f0", "#0070c0",
               "#002060", "#7030a0", "#1f3864", "#2f5496", "#833c0b", "#375623"]
MARK_COLORS = ["#ffff00", "#00ff00", "#00ffff", "#ff00ff", "#ffc000", "#ff9999", "#b4c7e7", "#c5e0b4", "#d9d9d9",
               "#f4b183"]


class ColorGrid(QWidget):
    """A swatch grid for the colour split buttons; None = automatic / no colour."""
    picked = Signal(object)

    def __init__(self, colors, none_label, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        none = QToolButton(text=none_label)
        none.setAutoRaise(True)
        none.clicked.connect(lambda: self.picked.emit(None))
        lay.addWidget(none)
        grid = QGridLayout()
        grid.setSpacing(4)
        for i, c in enumerate(colors):
            b = QToolButton(objectName="swatch")
            b.setFixedSize(20, 20)
            b.setStyleSheet(f"QToolButton#swatch {{ background: {c}; border: 1px solid rgba(34, 36, 79, .25); "
                            f"border-radius: 4px; }}"
                            f"QToolButton#swatch:hover {{ border: 2px solid #2b2db8; }}")   # the suite's indigo
            b.setToolTip(c.upper())
            b.setAccessibleName(f"Colour {c.upper()}")
            b.clicked.connect(lambda _=False, c=c: self.picked.emit(QColor(c)))
            grid.addWidget(b, i // 5, i % 5)
        lay.addLayout(grid)
        more = QToolButton(text="More colours…")
        more.setAutoRaise(True)
        more.clicked.connect(self._more)
        lay.addWidget(more)
        self._last = QColor(colors[0])

    def _more(self):
        c = QColorDialog.getColor(self._last, self.window(), "Colour")
        if c.isValid():
            self.picked.emit(c)


class _Bar(QToolBar):
    """A ribbon row that degrades when the window is narrow: labelled buttons drop their labels, rightmost first and
    only as many as needed (the tooltip and accessible name still say what they do); then Qt's own » button holds
    whatever still doesn't fit."""

    def __init__(self):
        super().__init__()
        self._full = 0              # the row's width with every label showing
        self._gains: list = []      # (labelled button, width saved by dropping its label), left to right
        self._style_overflow()

    def _labelled(self):
        out = []
        for a in self.actions():
            b = self.widgetForAction(a)
            if isinstance(b, QToolButton) and b.property("beside"):
                out.append(b)
        return out

    def _measure(self):
        self.ensurePolished()
        self._gains = []
        for b in self._labelled():
            b.ensurePolished()
            full = b.sizeHint().width()
            b.setToolButtonStyle(Qt.ToolButtonIconOnly)
            self._gains.append((b, full - b.sizeHint().width()))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._full = self.sizeHint().width()

    def fit(self, width: int):
        if not self._full:
            self._measure()
        excess = self._full + 4 - width
        for b, gain in reversed(self._gains):
            drop = excess > 0
            style = Qt.ToolButtonIconOnly if drop else Qt.ToolButtonTextBesideIcon
            if b.toolButtonStyle() != style:
                b.setToolButtonStyle(style)
            if drop:
                excess -= gain

    def _style_overflow(self):
        """Qt's » button, drawn in the ribbon's own glyph (Qt resets the icon now and then, so this runs often)."""
        ext = self.findChild(QToolButton, "qt_toolbar_ext_button")
        if ext is None:
            return
        ic = icons.get("overflow")
        if ext.icon().cacheKey() != ic.cacheKey():
            ext.setIcon(ic)
        if not ext.property("adobo"):
            ext.setProperty("adobo", True)
            ext.setToolTip("More commands")
            ext.setAccessibleName("More commands")
            ext.setIconSize(QSize(16, 16))
            ext.setStyleSheet("padding: 0;")
            ext.setFixedWidth(18)   # Qt lays it out 12 px wide at the right edge; 18 still ends inside the padding

    def resizeEvent(self, e):
        self._style_overflow()
        self.fit(e.size().width())
        super().resizeEvent(e)
        self._style_overflow()


def _tb() -> QToolBar:
    tb = _Bar()
    tb.setIconSize(QSize(18, 18))
    tb.setToolButtonStyle(Qt.ToolButtonIconOnly)
    tb.setMovable(False)
    return tb


def _name(w, a: QAction):
    """Icon-only buttons still have a name for screen readers: the command's."""
    if w is not None:
        w.setAccessibleName(a.text().replace("&", "").rstrip("…"))


def _add(tb: QToolBar, item):
    """item: QAction (icon only), ("text", QAction) (icon + text), or a widget."""
    if isinstance(item, tuple):
        a = item[1]
        tb.addAction(a)
        w = tb.widgetForAction(a)
        if w is not None:
            w.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if not a.icon().isNull() else Qt.ToolButtonTextOnly)
            w.setProperty("beside", not a.icon().isNull())
            _name(w, a)
    elif isinstance(item, QAction):
        tb.addAction(item)
        w = tb.widgetForAction(item)
        if w is not None and item.icon().isNull():
            w.setToolButtonStyle(Qt.ToolButtonTextOnly)
        _name(w, item)
    else:
        tb.addWidget(item)


def bar(*groups) -> QToolBar:
    tb = _tb()
    for gi, g in enumerate(groups):
        if gi:
            tb.addSeparator()
        for item in g:
            _add(tb, item)
    return tb


def drop(icon_name: str, text: str, tip: str, menu: QMenu, beside: bool = False) -> QToolButton:
    b = QToolButton(objectName="drop")
    b.setIcon(icons.get(icon_name))
    b.setText(text)
    b.setToolTip(tip)
    b.setAccessibleName(text)
    b.setPopupMode(QToolButton.InstantPopup)
    b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if beside else Qt.ToolButtonIconOnly)
    b.setProperty("beside", beside)
    b.setMenu(menu)
    b.setIconSize(QSize(18, 18))
    return b


def split(action: QAction, menu: QMenu) -> QToolButton:
    b = QToolButton(objectName="split")
    b.setDefaultAction(action)
    _name(b, action)
    b.setPopupMode(QToolButton.MenuButtonPopup)
    b.setToolButtonStyle(Qt.ToolButtonIconOnly)
    b.setMenu(menu)
    b.setIconSize(QSize(18, 18))
    return b


def _menu(win, *items) -> QMenu:
    m = QMenu(win)
    for it in items:
        if it is None:
            m.addSeparator()
        else:
            m.addAction(it)
    return m


def build(win):
    """Create win.ribbon (and the style/font/size/citation-style boxes) from the window's actions."""
    w = win
    rb = QTabWidget(objectName="ribbon")
    rb.setDocumentMode(True)
    w.ribbon = rb

    # ---------------------------------------------------------------- File menu + quick access
    file_btn = QToolButton(text="File", objectName="fileBtn")
    file_btn.setPopupMode(QToolButton.InstantPopup)
    m = QMenu(w)
    m.addActions([w.a_new, w.a_open])
    w.recent_menu = m.addMenu("Open recent")
    w.recent_menu.aboutToShow.connect(w._fill_recent)
    m.addSeparator()
    m.addActions([w.a_save, w.a_saveas, w.a_both, w.a_pdf])
    m.addSeparator()
    m.addActions([w.a_print, w.a_preview, w.a_page_setup])
    m.addSeparator()
    m.addAction(w.a_props)
    m.addSeparator()
    m.addActions([w.a_about, w.a_quit])
    file_btn.setMenu(m)
    rb.setCornerWidget(file_btn, Qt.TopLeftCorner)
    qat = QWidget(objectName="qat")
    ql = QGridLayout(qat)
    ql.setContentsMargins(0, 0, 6, 0)
    ql.setSpacing(0)
    for i, (a, ic) in enumerate(((w.a_save, "save"), (w.a_undo, "undo"), (w.a_redo, "redo"))):
        # not setDefaultAction: the quick-access buttons keep their own (theme-coloured) icon and size
        b = QToolButton(objectName="qatBtn")
        b.setIcon(icons.get(ic))
        b.setIconSize(QSize(16, 16))
        b.setToolTip(a.toolTip())
        _name(b, a)
        b.setAutoRaise(True)
        b.clicked.connect(a.trigger)
        a.changed.connect(lambda b=b, a=a: b.setEnabled(a.isEnabled()))
        ql.addWidget(b, 0, i)
    rb.setCornerWidget(qat, Qt.TopRightCorner)

    # ---------------------------------------------------------------- Home
    w.style_box = QComboBox(objectName="styleBox")
    for name in docio.PARA_STYLES:
        w.style_box.addItem(name)
        f = QFont("Segoe UI")
        cf = docio.style_char_format(name)
        f.setPointSizeF(min(12.5, max(9.5, cf.fontPointSize() * 0.62 + 3)))
        f.setBold(cf.fontWeight() >= 600)
        f.setItalic(cf.fontItalic())
        w.style_box.setItemData(w.style_box.count() - 1, f, Qt.FontRole)   # size and weight preview the style;
        # not its (navy) colour, which is for white paper and unreadable on the dark theme's lists
    w.style_box.setMinimumWidth(108)
    w.style_box.setToolTip("Paragraph style (Normal Ctrl+Shift+N, Heading 1–3 Ctrl+Alt+1–3)")
    w.style_box.activated.connect(lambda i: w.apply_style(docio.PARA_STYLES[i]))
    w.font_box = QFontComboBox()
    w.font_box.setCurrentFont(QFont(docio.BASE_FONT))
    w.font_box.setMaximumWidth(138)
    w.font_box.setToolTip("Font")
    w.font_box.textActivated.connect(lambda f: w.editor.merge_format(w._cf(family=f)))
    w.size_box = QComboBox()
    w.size_box.setEditable(True)
    w.size_box.addItems([str(s) for s in (8, 9, 10, 10.5, 11, 12, 14, 16, 18, 20, 22, 24, 26, 28, 36, 48, 72)])
    w.size_box.setCurrentText("11")
    w.size_box.setFixedWidth(58)
    w.size_box.setToolTip("Font size")
    w.size_box.textActivated.connect(w._set_size)

    paste_menu = _menu(w, w.a_paste, w.a_paste_plain)
    case_menu = _menu(w, *w.case_actions)
    w.color_grid = ColorGrid(TEXT_COLORS, "Automatic")
    w.mark_grid = ColorGrid(MARK_COLORS, "No colour")
    color_menu, mark_menu = QMenu(w), QMenu(w)
    for menu, grid, fn in ((color_menu, w.color_grid, w.set_text_color), (mark_menu, w.mark_grid, w.set_mark_color)):
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(grid)
        menu.addAction(wa)
        grid.picked.connect(lambda c, menu=menu, fn=fn: (menu.close(), fn(c)))
    w.spacing_menu = QMenu(w)
    w.spacing_menu.addActions(w.spacing_actions)
    w.spacing_menu.addSeparator()
    w.spacing_menu.addActions([w.a_space_before, w.a_space_after])
    w.spacing_menu.addSeparator()
    w.spacing_menu.addAction(w.a_paragraph)
    w.spacing_menu.aboutToShow.connect(w._sync_spacing_menu)
    find_menu = _menu(w, w.a_find, w.a_replace, None, w.a_select_all)
    w.color_btn = split(w.a_color, color_menu)
    w.mark_btn = split(w.a_mark, mark_menu)
    home = bar([split(w.a_paste, paste_menu), w.a_cut, w.a_copy, w.a_painter],
               [w.style_box, w.font_box, w.size_box, w.a_grow, w.a_shrink],
               [w.a_bold, w.a_italic, w.a_under, w.a_strike, w.a_sup, w.a_sub,
                drop("case", "Change case", "Change case (Shift+F3)", case_menu)],
               [w.color_btn, w.mark_btn, w.a_clear],
               [w.a_left, w.a_center, w.a_right, w.a_just,
                drop("spacing", "Line spacing", "Line and paragraph spacing", w.spacing_menu)],
               [w.a_bullets, w.a_numbers, w.a_outdent, w.a_indent, w.a_pilcrow],
               [split(w.a_find, find_menu)])

    # ---------------------------------------------------------------- Insert
    w.table_menu = QMenu(w)
    w.table_menu.addAction("Insert table…")      # filled when opened; non-empty so the arrow shows
    w.table_menu.aboutToShow.connect(w._fill_table_menu)
    w.symbol_menu = QMenu(w)
    sp = SymbolPicker()
    wa = QWidgetAction(w.symbol_menu)
    wa.setDefaultWidget(sp)
    w.symbol_menu.addAction(wa)
    sp.chosen.connect(lambda ch: (w.symbol_menu.close(), w.insert_symbol(ch)))
    date_menu = _menu(w, w.a_date, w.a_date_dialog)
    w.numbers_menu = QMenu(w)
    w.numbers_menu.aboutToShow.connect(lambda: w._fill_numbers_menu(w.numbers_menu))
    w.numbers_menu2 = QMenu(w)
    w.numbers_menu2.aboutToShow.connect(lambda: w._fill_numbers_menu(w.numbers_menu2))
    insert = bar([drop("table", "Table", "Insert a table", w.table_menu, True), ("t", w.a_picture)],
                 [("t", w.a_page_break), w.a_hr],
                 [("t", w.a_link), drop("symbol", "Symbol", "Insert a symbol or special character", w.symbol_menu,
                                        True), split(w.a_date, date_menu)],
                 [("t", w.a_header_footer), drop("page_number", "Page numbers", "Page numbers", w.numbers_menu,
                                                 True)],
                 [("t", w.a_comment), ("t", w.a_footnote)],
                 [("t", w.a_cite), ("t", w.a_quote)])

    # ---------------------------------------------------------------- Layout
    w.margins_menu = QMenu(w)
    w.margins_menu.aboutToShow.connect(w._fill_margins_menu)
    w.orient_menu = QMenu(w)
    w.orient_menu.aboutToShow.connect(w._fill_orient_menu)
    w.size_menu = QMenu(w)
    w.size_menu.aboutToShow.connect(w._fill_size_menu)
    spacing2 = QMenu(w)
    spacing2.addActions(w.spacing_actions)
    spacing2.addSeparator()
    spacing2.addActions([w.a_space_before, w.a_space_after])
    spacing2.aboutToShow.connect(w._sync_spacing_menu)
    lay = bar([drop("margins", "Margins", "Page margins", w.margins_menu, True),
               drop("orientation", "Orientation", "Portrait or landscape pages", w.orient_menu, True),
               drop("size", "Size", "Paper size", w.size_menu, True), ("t", w.a_page_setup)],
              [("t", w.a_header_footer), drop("page_number", "Page numbers", "Page numbers", w.numbers_menu2, True)],
              [("t", w.a_page_break)],
              [drop("spacing", "Spacing", "Line and paragraph spacing", spacing2, True), ("t", w.a_paragraph),
               w.a_outdent, w.a_indent])

    # ---------------------------------------------------------------- References
    w.cite_style = QComboBox()
    w.cite_style.addItems(styles.STYLES)
    w.cite_style.setToolTip("Citation style")
    w.cite_style.textActivated.connect(w.set_style)
    toc_menu = _menu(w, w.a_toc, w.a_toc_update, None, w.a_toc_remove)
    style_lab = QLabel(" Style ")
    style_lab.setObjectName("muted")
    refs = bar([drop("toc", "Table of contents", "Insert or update a table of contents", toc_menu, True)],
               [("t", w.a_footnote), ("t", w.a_endnote)],
               [style_lab, w.cite_style, ("t", w.a_cite), ("t", w.a_bib), ("t", w.a_convert)],
               [("t", w.a_addpdf), w.a_addfolder, w.a_notes])

    # ---------------------------------------------------------------- Review
    review = bar([("t", w.a_check), w.a_prev, w.a_next, ("t", w.a_marks)],
                 [("t", w.a_spell), ("t", w.a_word_count)],
                 [("t", w.a_comment), w.a_comment_delete, w.a_comment_prev, w.a_comment_next,
                  ("t", w.a_show_comments)],
                 [("t", w.a_track), split(w.a_accept, w.accept_menu), split(w.a_reject, w.reject_menu),
                  w.a_change_prev, w.a_change_next])     # tracked changes: record, accept / reject

    # ---------------------------------------------------------------- View
    view = bar([("t", w.a_print_layout), ("t", w.a_web_layout)],
               [("t", w.a_nav), ("t", w.a_pilcrow_view)],
               [w.a_zoom_out, w.a_zoom_in, ("t", w.a_zoom_100), ("t", w.a_page_width), ("t", w.a_one_page)],
               [("t", w.a_focus)])

    # ---------------------------------------------------------------- Gisa
    ai = bar([("t", w.a_crit), ("t", w.a_aisup)])

    for tb, name in ((home, "Home"), (insert, "Insert"), (lay, "Layout"), (refs, "References"),
                     (review, "Review"), (view, "View"), (ai, "Gisa")):
        rb.addTab(tb, name)
    rb.setFixedHeight(76)
    return rb
