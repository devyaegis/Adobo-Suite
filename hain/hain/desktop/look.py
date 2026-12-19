"""Hain's look: the suite's stylesheet and palette (adobo_theme) with Hain's own tokens."""
from __future__ import annotations

import os

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from . import adobo_theme, docio


# ---------------------------------------------------------------- look
# The suite's look (adobo_theme: Sarsa's colours): a quiet tab strip for the ribbon, the indigo accent only for the
# current tab and the primary action, hairlines for structure. The page itself stays white paper in both themes.
CHEVRON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chevron-down.svg").replace("\\", "/")
CHEVRON_UP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chevron-up.svg").replace("\\", "/")

STYLE_TEMPLATE = f"""
QMainWindow, QWidget {{ font-family: {adobo_theme.FONT_CSS}; font-size: 10pt; color: @ink; }}
#page {{ font-family: '{docio.BASE_FONT}'; font-size: {docio.BASE_SIZE:g}pt; color: #111111;
    selection-background-color: #c9cbf4; selection-color: #111111; }}
QToolTip {{ background: @ink; color: @bg; border: 0; padding: 5px 8px; border-radius: 6px; }}

QTabWidget#ribbon {{ background: @bg; }}
#ribbon::pane {{ border: 0; border-top: 1px solid @line; border-bottom: 1px solid @line; background: @surface; }}
#ribbon QTabBar {{ background: @bg; qproperty-drawBase: 0; }}
#ribbon QTabBar::tab {{ color: @ink_2; padding: 7px 12px 6px 12px; margin: 2px 2px 0 2px; background: transparent;
    border: 0; border-bottom: 2px solid transparent; }}
#ribbon QTabBar::tab:selected {{ color: @ink; font-weight: 600; border-bottom-color: @accent; }}
#ribbon QTabBar::tab:hover:!selected {{ color: @ink; background: @hover; border-radius: 6px; }}
#ribbon QToolBar {{ background: @surface; border: 0; padding: 5px 8px; spacing: 1px; }}
#ribbon QToolBar::separator {{ background: @line; width: 1px; margin: 5px 6px; }}
#ribbon QToolButton {{ padding: 3px 4px; border: 1px solid transparent; border-radius: 6px; color: @ink; }}
#ribbon QToolButton:hover {{ background: @hover; }}
#ribbon QToolButton:pressed {{ background: @pressed; }}
#ribbon QToolButton:checked {{ background: @soft; border-color: transparent; color: @on_soft; }}
#ribbon QToolButton:disabled {{ color: @faint; }}
#ribbon QToolButton#fileBtn {{ background: transparent; color: @indigo; padding: 5px 14px; margin: 2px 4px 0 6px;
    border: 0; border-radius: 6px; font-weight: 600; }}
#ribbon QToolButton#fileBtn:hover {{ background: @hover; }}
#ribbon QToolButton#fileBtn::menu-indicator {{ image: none; width: 0; }}

QMenu {{ background: @surface; color: @ink; border: 1px solid @line_2; border-radius: 8px; padding: 5px 0; }}
QMenu::item {{ padding: 6px 28px 6px 12px; margin: 0 5px; border-radius: 6px; }}
QMenu::item:selected {{ background: @soft; color: @on_soft; }}
QMenu::item:disabled {{ color: @faint; }}
QMenu::separator {{ height: 1px; background: @line; margin: 5px 10px; }}

QLineEdit, QPlainTextEdit, QComboBox, QTextBrowser {{ background: @surface; border: 1px solid @line_2;
    border-radius: 6px; selection-background-color: @soft; selection-color: @ink; }}
QLineEdit, QComboBox {{ padding: 3px 7px; min-height: 18px; }}
QLineEdit:hover, QComboBox:hover {{ border-color: @peri_2; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QTextBrowser:focus {{ border-color: @focus; }}
QLineEdit:disabled, QComboBox:disabled {{ color: @faint; background: @card; border-color: @line; }}
QComboBox::drop-down {{ border: 0; width: 18px; }}
QComboBox::down-arrow {{ image: url("{CHEVRON}"); width: 10px; height: 6px; }}
QPlainTextEdit {{ padding: 2px 3px; }}
QComboBox QAbstractItemView {{ background: @surface; border: 1px solid @line_2; selection-background-color: @soft;
    selection-color: @on_soft; outline: 0; }}

QPushButton {{ background: @surface; border: 1px solid @line_2; border-radius: 6px; padding: 5px 12px; color: @ink; }}
QPushButton:hover {{ background: @card; border-color: @peri_2; }}
QPushButton:pressed {{ background: @soft; }}
QPushButton:focus, QPushButton:default {{ border-color: @focus; }}
QPushButton:disabled {{ color: @faint; background: @card; border-color: @line; }}
#primary {{ background: @accent; color: @on_accent; border: 1px solid @accent; padding: 7px; font-weight: 600;
    border-radius: 8px; }}
#primary:hover {{ background: @accent_hover; border-color: @accent_hover; }}
#primary:focus {{ border-color: @ink; }}
#primary:disabled {{ background: @line_2; border-color: @line_2; color: @surface; }}
QCheckBox {{ spacing: 7px; }}
#iconBtn {{ padding: 4px 0; }}

QSplitter::handle {{ background: @line; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
#side::pane {{ border: 0; border-top: 1px solid @line; background: @card; }}
#side QTabBar {{ background: @bg; }}
#side QTabBar::tab {{ padding: 8px 14px; border: 0; border-bottom: 2px solid transparent; background: transparent;
    color: @muted; }}
#side QTabBar::tab:hover:!selected {{ color: @ink; }}
#side QTabBar::tab:selected {{ color: @ink; font-weight: 600; border-bottom: 2px solid @accent; }}

QTreeWidget, QListWidget {{ background: @surface; border: 1px solid @line; border-radius: 8px; outline: 0; }}
QTreeWidget::item, QListWidget::item {{ padding: 2px 0; }}
QTreeWidget::item:selected, QListWidget::item:selected {{ background: @soft; color: @ink; }}
QHeaderView::section {{ background: @card; color: @muted; border: 0; border-bottom: 1px solid @line;
    padding: 4px 6px; font-weight: 600; }}
#issues {{ border: 0; background: transparent; }}
#issues::item {{ padding: 7px 4px; border-bottom: 1px solid @line; color: @ink; }}
#emptyState {{ color: @muted; }}
#issues::item:selected {{ background: @soft; color: @ink; }}

#banner {{ background: @warn_bg; color: @warn_ink; padding: 8px 14px; border-bottom: 1px solid @line; }}
#summary {{ font-size: 11pt; }}
#muted {{ color: @muted; }}
#sourceTitle {{ font-weight: 600; font-size: 11pt; }}
#section {{ font-weight: 600; color: @muted; padding-top: 4px; }}
#sourceHead {{ background: @card; border-bottom: 1px solid @line; }}
QStatusBar {{ background: @surface; border-top: 1px solid @line; color: @muted; }}
QStatusBar::item {{ border: 0; }}
QStatusBar QLabel {{ color: @muted; padding: 0 10px; }}

QScrollBar:vertical {{ background: transparent; width: 11px; }}
QScrollBar::handle:vertical {{ background: @scroll; border-radius: 4px; min-height: 30px; margin: 2px; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: @scroll_hover; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; }}
QScrollBar::handle:horizontal {{ background: @scroll; border-radius: 4px; min-width: 30px; margin: 2px; }}
#ribbon QToolButton#drop, #ribbon QToolButton[popupMode="2"] {{ padding-right: 15px; }}
#ribbon QToolButton::menu-indicator {{ image: url("{CHEVRON}"); width: 7px; height: 5px;
    subcontrol-position: right center; subcontrol-origin: padding; right: 4px; }}
#ribbon QToolButton#split {{ padding-right: 13px; }}
#ribbon QToolButton::menu-button {{ border: 0; width: 12px; }}
#ribbon QToolButton::menu-arrow {{ image: url("{CHEVRON}"); width: 7px; height: 5px; }}
#ribbon QComboBox {{ min-height: 20px; }}
#qat {{ background: @bg; }}
#qatBtn {{ border: 0; padding: 5px 6px; background: transparent; border-radius: 6px; }}
#qatBtn:hover {{ background: @hover; }}
#qatBtn:disabled {{ background: transparent; }}
#zoomBox QToolButton {{ border: 0; padding: 0 5px; color: @muted; background: transparent; }}
#zoomBox QToolButton:hover {{ color: @ink; }}
#zoomPct {{ min-width: 38px; }}
QSlider::groove:horizontal {{ height: 3px; background: @line_2; border-radius: 1px; }}
QSlider::handle:horizontal {{ background: @muted; width: 9px; height: 9px; margin: -4px 0; border-radius: 4px; }}
QSlider::handle:horizontal:hover {{ background: @accent; }}
#nav {{ border: 0; background: transparent; }}
#nav::item {{ padding: 4px 4px; border-radius: 6px; }}
#nav::item:selected {{ background: @soft; color: @on_soft; }}
QToolButton#symbol {{ font-size: 12pt; border: 1px solid transparent; border-radius: 6px; }}
QToolButton#symbol:hover {{ background: @soft; border-color: @soft_line; }}
QLabel#count {{ color: @ink; font-weight: 600; }}
QGroupBox {{ border: 1px solid @line; border-radius: 8px; margin-top: 10px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: @muted; font-weight: 600; }}
QDoubleSpinBox, QSpinBox {{ background: @surface; border: 1px solid @line_2; border-radius: 6px;
    padding: 3px 18px 3px 6px; selection-background-color: @soft; selection-color: @ink; }}
QDoubleSpinBox:focus, QSpinBox:focus {{ border-color: @focus; }}
QDoubleSpinBox:disabled, QSpinBox:disabled {{ color: @faint; background: @card; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ subcontrol-origin: border; width: 16px; border: 0;
    background: transparent; }}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; margin-top: 2px; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; margin-bottom: 2px; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: @soft; }}
QAbstractSpinBox::up-arrow {{ image: url("{CHEVRON_UP}"); width: 8px; height: 5px; }}
QAbstractSpinBox::down-arrow {{ image: url("{CHEVRON}"); width: 8px; height: 5px; }}
QProgressBar {{ border: 0; background: @sunken; border-radius: 3px; }}
QProgressBar::chunk {{ background: @accent; border-radius: 3px; }}
"""


def look_tokens(theme: str = "light") -> dict:
    """adobo_theme's tokens plus Hain's own (indigo_band: kept for older stylesheets; the ribbon no longer uses it)."""
    t = adobo_theme.tokens(theme)
    t["indigo_band"], t["indigo_band_hover"] = ("#2b2db8", "#2224a0") if theme != "dark" else ("#3b3fb0", "#4a4fc4")
    return t


def style_for(theme: str = "light") -> str:
    return adobo_theme.qss(STYLE_TEMPLATE, look_tokens(theme))


STYLE = style_for("light")          # the light stylesheet, ready to use (tests set it directly)
INK, MUTED, FAINT = adobo_theme.LIGHT["ink"], adobo_theme.LIGHT["muted"], adobo_theme.LIGHT["faint"]
LINE, SURFACE = adobo_theme.LIGHT["line"], adobo_theme.LIGHT["card"]
ACCENT, ACCENT_SOFT = adobo_theme.LIGHT["accent"], adobo_theme.LIGHT["soft"]
THEME = {"name": "light"}           # the theme in use (apply_look)


def _theme_canvas(t: dict):
    """The editor's desk around the pages and the ribbon icons in the theme's colours."""
    from . import editor as editor_mod, icons
    editor_mod.DESK = QColor(t["canvas"])
    editor_mod.PAGE_EDGE = QColor(t["line_2"])
    icons.set_theme(t)


def apply_look(app: QApplication, theme: str = "light"):
    """The suite's look; theme is 'light', 'dark' or 'system' (follow the OS)."""
    name = adobo_theme.resolve(app, theme)
    THEME["name"] = name
    t = look_tokens(name)
    adobo_theme.load_fonts()
    app.setStyle("Fusion")
    app.setPalette(adobo_theme.palette(t))
    _theme_canvas(t)
    app.setStyleSheet(adobo_theme.qss(STYLE_TEMPLATE, t))
    return t
