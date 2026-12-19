"""The main window's stylesheet, theme tokens and themed toolbar icons."""
from __future__ import annotations

import os

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")



def themed_icon(name: str, t: dict) -> QIcon | None:
    """One of kulo/icons/*.svg (monoline, 20 px grid, drawn in currentColor) in the theme's colours: ink-2 at rest,
    ink on hover, the accent when checked, faint when disabled. None if the file is missing."""
    try:
        with open(os.path.join(ICON_DIR, name + ".svg"), encoding="utf-8") as f:
            svg = f.read()
    except OSError:
        return None
    ic = QIcon()
    for mode, state, key in ((QIcon.Normal, QIcon.Off, "ink_2"), (QIcon.Active, QIcon.Off, "ink"),
                             (QIcon.Disabled, QIcon.Off, "faint"), (QIcon.Normal, QIcon.On, "accent"),
                             (QIcon.Active, QIcon.On, "accent"), (QIcon.Disabled, QIcon.On, "faint")):
        r = QSvgRenderer(QByteArray(svg.replace("currentColor", t[key]).encode()))
        for scale in (1, 2):
            pm = QPixmap(20 * scale, 20 * scale)
            pm.setDevicePixelRatio(scale)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            r.render(p, QRectF(0, 0, 20, 20))
            p.end()
            ic.addPixmap(pm, mode, state)
    return ic



THEME_TOKENS: dict = {}     # the current theme's colours (adobo_theme), for icons and painted widgets

# Uses the adobo_theme tokens (@name) and the palette it sets; nothing else picks colours.
STYLESHEET = """
QMainWindow { background: @bg; }
QMenuBar { background: @surface; color: @ink_2; padding: 2px 6px; border: none; border-bottom: 1px solid @line; }
QMenuBar::item { background: transparent; padding: 4px 10px; border-radius: 6px; }
QMenuBar::item:selected, QMenuBar::item:pressed { background: @hover; color: @ink; }
QMenu { background: @surface; color: @ink; border: 1px solid @line_2; border-radius: 8px; padding: 4px 0; }
QMenu::item { padding: 6px 26px 6px 12px; border-radius: 6px; margin: 0 5px; }
QMenu::item:selected { background: @soft; color: @on_soft; }
QMenu::item:disabled { color: @faint; }
QMenu::separator { height: 1px; background: @line; margin: 5px 10px; }
QMenu::icon { padding-left: 6px; }
QToolTip { background: @ink; color: @bg; border: none; padding: 5px 8px; border-radius: 6px; }

QToolBar { background: @surface; spacing: 2px; padding: 4px 8px; border: none; }
QToolBar#main { border-bottom: 1px solid @line; }
QToolBar#style { background: @card; border-bottom: 1px solid @line; padding: 4px 10px; spacing: 6px; }
QToolBar::separator { width: 1px; background: @line; margin: 8px 6px; }
QToolBar QToolButton { padding: 3px; border: 1px solid transparent; border-radius: 6px; color: @ink_2; }
QToolBar QToolButton[labelled="true"] { padding: 3px 4px 2px 4px; min-width: 44px; font-size: 11px; color: @muted; }
QToolBar QToolButton[labelled="true"]:hover { color: @ink; }
QToolBar QToolButton[labelled="true"]:checked { color: @on_soft; font-weight: 600; }
QToolBar QToolButton:hover { background: @hover; color: @ink; }
QToolBar QToolButton:pressed { background: @pressed; }
QToolBar QToolButton:checked { background: @soft; border-color: transparent; color: @on_soft; }
QToolBar QToolButton:focus { border-color: @focus; }
QToolBar QToolButton#shapes { padding-right: 14px; }
QToolBar QToolButton#shapes::menu-button { border: none; width: 13px; border-top-right-radius: 8px;
    border-bottom-right-radius: 8px; }
QToolBar QToolButton#shapes::menu-arrow { width: 7px; height: 7px; }
QToolButton#boldBtn { font-weight: 700; min-width: 20px; }
QToolButton#italicBtn { font-style: italic; min-width: 20px; }
QLabel#styleLabel { color: @ink; font-weight: 700; padding: 0 8px 0 2px; }
QLabel#styleField { color: @muted; padding-left: 4px; }
QLabel#styleField:disabled { color: @faint; }

QLineEdit, QComboBox, QAbstractSpinBox { background: @surface; color: @ink; border: 1px solid @line_2;
    border-radius: 8px; padding: 3px 8px; min-height: 20px; selection-background-color: @soft;
    selection-color: @ink; }
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover { border-color: @peri_2; }
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus { border-color: @focus; }
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled { color: @faint; background: @card;
    border-color: @line; }
QLineEdit#search { background: @sunken; border-color: transparent; border-radius: 8px; padding: 4px 8px 4px 2px; min-height: 20px; }
QLineEdit#search:focus { background: @surface; border-color: @focus; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView { background: @surface; color: @ink; border: 1px solid @line_2; outline: 0;
    selection-background-color: @soft; selection-color: @on_soft; }
QAbstractSpinBox { padding-right: 18px; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { subcontrol-origin: border; width: 16px; border: none;
    background: transparent; }
QAbstractSpinBox::up-button { subcontrol-position: top right; }
QAbstractSpinBox::down-button { subcontrol-position: bottom right; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: @hover; border-radius: 4px; }
QAbstractSpinBox::up-arrow { image: url(@icon_dir/chevron-up.svg); width: 8px; height: 8px; }
QAbstractSpinBox::down-arrow { image: url(@icon_dir/chevron-down.svg); width: 8px; height: 8px; }
QComboBox::down-arrow { image: url(@icon_dir/chevron-down.svg); width: 9px; height: 9px; }

QPushButton { background: @surface; color: @ink; border: 1px solid @line_2; border-radius: 8px; padding: 5px 14px; }
QPushButton:hover { border-color: @peri_2; background: @card; }
QPushButton:pressed { background: @soft; }
QPushButton:focus { border-color: @focus; }
QPushButton:default { background: @accent; color: @on_accent; border-color: @accent; font-weight: 600; }
QPushButton:default:hover { background: @accent_hover; border-color: @accent_hover; }
QPushButton:disabled { color: @faint; background: @card; border-color: @line; }
QCheckBox, QRadioButton { color: @ink; spacing: 7px; }
QGroupBox { border: 1px solid @line; border-radius: 8px; margin-top: 12px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; color: @muted; font-weight: 600; }

QTabWidget::pane { border: none; }
QTabBar::tab { padding: 7px 12px; border: none; border-bottom: 2px solid transparent;
               background: transparent; color: @muted; }
QTabBar::tab:hover:!selected { color: @ink; background: @hover; }
QTabBar::tab:selected { color: @ink; border-bottom-color: @accent; }
QTabBar#sideTabs::tab { padding: 8px 4px; }
QTabBar#docTabs { background: @bg; border-bottom: 1px solid @line; }
QTabBar#docTabs::tab { padding: 7px 4px 7px 12px; max-width: 260px; }
QToolButton#tabClose { border: none; border-radius: 4px; padding: 0 0 1px 0; margin-left: 4px; font-size: 15px;
                       min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; color: @muted; }
QToolButton#tabClose:hover { background: @pressed; color: @ink; }

QSplitter::handle { background: @line; }
QSplitter::handle:horizontal { width: 1px; }
QListWidget, QTreeWidget { background: @surface; border: none; outline: none; color: @ink; }
QListWidget#thumbs { background: @canvas; }   /* same tint as behind the pages */
QListWidget#thumbs::item { border-radius: 8px; padding: 4px; color: @ink_2; }
QListWidget#thumbs::item:selected { background: @soft; color: @on_soft; }
QListWidget#annotList { padding: 0 8px; }
QListWidget#annotList::item { padding: 7px 2px; border-bottom: 1px solid @line; }
QTreeWidget::item { padding: 4px 2px; }
QListWidget#annotList::item:selected, QTreeWidget::item:selected { background: @soft; color: @ink; }
QListWidget#searchList { padding: 4px 0; }
QWidget#outlineBar { background: @surface; border-bottom: 1px solid @line; }
QFrame#outlineSep { background: @line; margin: 0 4px; }
QToolButton#outlineButton { border: none; border-radius: 6px; padding: 3px; }
QToolButton#outlineButton:hover { background: @hover; }
QToolButton#outlineButton:pressed { background: @pressed; }
QTreeWidget#outline QLineEdit { border: 1px solid @focus; border-radius: 4px; padding: 1px 3px; background: @surface; }

QScrollBar:vertical { background: transparent; width: 11px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 0; }
QScrollBar::handle { background: @scroll; border-radius: 4px; margin: 2px; }
QScrollBar::handle:vertical { min-height: 32px; }
QScrollBar::handle:horizontal { min-width: 32px; }
QScrollBar::handle:hover { background: @scroll_hover; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QWidget#hintBar { background: @soft; border-bottom: 1px solid @soft_line; }
QLabel#hintText { color: @on_soft; }
QPushButton#hintPrimary { background: @accent; color: @on_accent; border: none; border-radius: 8px; padding: 5px 14px;
                          font-weight: 600; }
QPushButton#hintPrimary:hover { background: @accent_hover; }
QToolButton#hintDismiss { border: none; border-radius: 8px; padding: 5px 10px; color: @on_soft; background: transparent; }
QToolButton#hintDismiss:hover { background: @hover; }

QLabel#emptyTitle { font-size: 20px; font-weight: 600; color: @ink; }
QLabel#emptyHint { color: @muted; }
QPushButton#emptyOpen { background: @accent; color: @on_accent; border-color: @accent; font-weight: 600; padding: 6px 16px; }
QPushButton#emptyOpen:hover { background: @accent_hover; border-color: @accent_hover; }
QStatusBar { background: @surface; color: @muted; border-top: 1px solid @line; min-height: 30px; }
QStatusBar::item { border: none; }
QStatusBar QToolButton { border: none; border-radius: 6px; padding: 2px; }
QStatusBar QToolButton:hover { background: @hover; }
QStatusBar QAbstractSpinBox, QStatusBar QComboBox { background: transparent; border-color: transparent;
    padding: 1px 6px; min-height: 18px; border-radius: 6px; }
QStatusBar QAbstractSpinBox:hover, QStatusBar QComboBox:hover { border-color: @line_2; }
QStatusBar QAbstractSpinBox:focus, QStatusBar QComboBox:focus { border-color: @focus; background: @surface; }
QStatusBar QAbstractSpinBox { padding-right: 6px; }
QStatusBar QAbstractSpinBox::up-button, QStatusBar QAbstractSpinBox::down-button { width: 0; }
QStatusBar QAbstractSpinBox::up-arrow, QStatusBar QAbstractSpinBox::down-arrow { image: none; width: 0; }
QLabel#pageTotal { color: @muted; }
QToolButton#layoutButton::menu-indicator { image: none; width: 0; }
"""
