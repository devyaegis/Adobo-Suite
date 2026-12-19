"""The Adobo Suite's look for its Qt apps (Kulo, Hain), led by Sarsa's web design (sarsa/static/sarsa.css).

One set of colour tokens per theme, named as in sarsa.css (--ink -> "ink", --line-2 -> "line_2"), plus a few that
only desktop widgets need (hover, pressed, soft, canvas, ...). Stylesheets refer to tokens as @name; `qss()` fills
them in. Standard library + PySide6 only.

Canonical copy: kulo/kulo/adobo_theme.py; hain/hain/desktop/adobo_theme.py must stay identical
(sync_sourcenote.py checks).
"""
from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette

# Sarsa's Manrope first (bundled in typeface/ next to this file, loaded by load_fonts()), then each platform's own face.
FONT_FAMILIES = ["Manrope", "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Inter", "Noto Sans", "Cantarell",
                 "Ubuntu", "sans-serif"]
FONT_CSS = ", ".join(f"'{f}'" if " " in f else f for f in FONT_FAMILIES)

LIGHT = {
    # --- Sarsa's tokens (a quiet paper canvas, hairlines, one indigo accent)
    "bg": "#fbfbfa", "card": "#ffffff", "surface": "#ffffff", "sunken": "#f4f4f2",
    "peri": "#5e6ad2", "peri_2": "#c9cdf3", "peri_ink": "#ffffff",
    "indigo": "#4b55c8", "ink": "#1d1d22", "ink_2": "#4b4b55", "muted": "#6b6b76",
    "line": "#ebebe8", "line_2": "#dcdcd7", "focus": "#5e6ad2",
    "warn_bg": "#fbf1e4", "warn_ink": "#8a4b0f", "ok_bg": "#eef0fc", "ok_ink": "#3d47b5",
    # --- desktop additions
    "accent": "#5e6ad2", "accent_hover": "#4f5bd5", "on_accent": "#ffffff",
    "soft": "#eef0fc", "soft_line": "#cfd3f6", "on_soft": "#3d47b5",
    "hover": "rgba(29, 29, 34, 0.05)", "pressed": "rgba(29, 29, 34, 0.09)",
    "faint": "#a9a9b2", "canvas": "#f0f0ee", "scroll": "#d6d6d2", "scroll_hover": "#b9b9b3",
    "error": "#c62f45", "warning": "#b86a00", "success": "#1f8a5b",
    "cite": "#5e6ad2",
}

DARK = {
    "bg": "#111113", "card": "#18181b", "surface": "#1d1d21", "sunken": "#232328",
    "peri": "#5e6ad2", "peri_2": "#3c437f", "peri_ink": "#ffffff",
    "indigo": "#9aa2f5", "ink": "#ededf0", "ink_2": "#c5c5cc", "muted": "#9a9aa5",
    "line": "#2b2b31", "line_2": "#3a3a42", "focus": "#9aa2f5",
    "warn_bg": "#33261a", "warn_ink": "#f0c993", "ok_bg": "#1f2240", "ok_ink": "#c3c8ff",
    "accent": "#8c95f0", "accent_hover": "#a4abf6", "on_accent": "#111113",
    "soft": "#262a4a", "soft_line": "#3c437f", "on_soft": "#d4d7ff",
    "hover": "rgba(237, 237, 240, 0.06)", "pressed": "rgba(237, 237, 240, 0.11)",
    "faint": "#5e5e68", "canvas": "#0c0c0e", "scroll": "#3a3a42", "scroll_hover": "#50505a",
    "error": "#ff7d8e", "warning": "#f0b35a", "success": "#6fd3a4",
    "cite": "#9aa2f5",
}

THEMES = {"light": LIGHT, "dark": DARK}


def resolve(app, name: str) -> str:
    """'light' or 'dark' for a theme setting ('system' follows the OS where Qt can tell)."""
    if name in ("light", "dark"):
        return name
    try:
        return "dark" if app.styleHints().colorScheme() == Qt.ColorScheme.Dark else "light"
    except AttributeError:
        return "light"


def tokens(name: str) -> dict:
    return dict(THEMES["dark" if name == "dark" else "light"])


def current() -> dict:
    """The tokens of the theme in use, read from the application's palette (for widgets that paint their own
    colours: call it when drawing, and again when the theme changes)."""
    app = QGuiApplication.instance()
    dark = app is not None and app.palette().color(QPalette.Window).lightness() < 128
    return tokens("dark" if dark else "light")


def qss(template: str, t: dict) -> str:
    """Replace @token names in a stylesheet (longest names first, so @accent_hover is not read as @accent)."""
    names = sorted(t, key=len, reverse=True)
    pattern = re.compile("@(" + "|".join(re.escape(n) for n in names) + r")\b")
    return pattern.sub(lambda m: t[m.group(1)], template)


def color(value: str) -> QColor:
    """A QColor from a token value, including the rgba(r, g, b, a) form."""
    m = re.fullmatch(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)", value.strip())
    if m:
        r, g, b, a = m.groups()
        return QColor(int(r), int(g), int(b), round(float(a) * 255))
    return QColor(value)


def palette(t: dict) -> QPalette:
    """A full QPalette from the tokens, so widgets the stylesheet doesn't touch still match."""
    p = QPalette()
    c = lambda k: color(t[k])  # noqa: E731
    for role, k in ((QPalette.Window, "bg"), (QPalette.WindowText, "ink"), (QPalette.Base, "surface"),
                    (QPalette.AlternateBase, "card"), (QPalette.ToolTipBase, "surface"),
                    (QPalette.ToolTipText, "ink"), (QPalette.Text, "ink"), (QPalette.Button, "surface"),
                    (QPalette.ButtonText, "ink"), (QPalette.BrightText, "on_accent"), (QPalette.Highlight, "soft"),
                    (QPalette.HighlightedText, "ink"), (QPalette.Link, "accent"), (QPalette.LinkVisited, "accent"),
                    (QPalette.PlaceholderText, "muted"), (QPalette.Light, "surface"), (QPalette.Midlight, "line"),
                    (QPalette.Mid, "line_2"), (QPalette.Dark, "line_2"), (QPalette.Shadow, "line_2")):
        p.setColor(role, c(k))
    try:
        p.setColor(QPalette.Accent, c("accent"))
    except AttributeError:        # Qt < 6.6
        pass
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, c("faint"))
    return p


_FONTS_LOADED = False


def load_fonts() -> None:
    """Register the bundled Manrope (typeface/*.ttf, SIL OFL) with Qt, once, so the apps use the suite's typeface
    without it being installed. Static Regular/Medium/SemiBold/Bold cuts: Qt can't read Sarsa's woff2."""
    global _FONTS_LOADED
    if _FONTS_LOADED or QGuiApplication.instance() is None:
        return
    _FONTS_LOADED = True
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "typeface")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return
    for n in names:
        if n.lower().endswith((".ttf", ".otf")):
            QFontDatabase.addApplicationFont(os.path.join(folder, n))


def ui_font(point_size: float = 0) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    if point_size:
        f.setPointSizeF(point_size)
    return f


def apply(app, name: str, template: str = "") -> dict:
    """Fusion + the theme's palette + the app's stylesheet (with @tokens filled in). Returns the tokens."""
    t = tokens(resolve(app, name))
    load_fonts()
    app.setStyle("Fusion")
    app.setPalette(palette(t))
    app.setStyleSheet(qss(template, t) if template else "")
    return t
