"""The Adobo Suite's look for its Qt apps (Kulo, Hain), led by Sarsa's web design (sarsa/static/sarsa.css).

One set of colour tokens per theme, named as in sarsa.css (--ink -> "ink", --line-2 -> "line_2"), plus a few that
only desktop widgets need (hover, pressed, soft, canvas, ...). Stylesheets refer to tokens as @name; `qss()` fills
them in. Standard library + PySide6 only.

Canonical copy: kulo/kulo/adobo_theme.py; hain/hain/desktop/adobo_theme.py must stay identical
(sync_sourcenote.py checks).
"""
from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette

# Sarsa's Manrope first (when installed), then each platform's own UI face.
FONT_FAMILIES = ["Manrope", "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Inter", "Noto Sans", "Cantarell",
                 "Ubuntu", "sans-serif"]
FONT_CSS = ", ".join(f"'{f}'" if " " in f else f for f in FONT_FAMILIES)

LIGHT = {
    # --- Sarsa's tokens
    "bg": "#eef0fb", "card": "#f6f6fe", "surface": "#ffffff", "sunken": "#e8e9f8",
    "peri": "#8e93e3", "peri_2": "#a5a9ee", "peri_ink": "#ffffff",
    "indigo": "#2b2db8", "ink": "#22244f", "ink_2": "#44477a", "muted": "#6e7199",
    "line": "#e1e2f5", "line_2": "#cfd1ee", "focus": "#2b2db8",
    "warn_bg": "#fdeede", "warn_ink": "#7a4a12", "ok_bg": "#e5ecff", "ok_ink": "#2b2db8",
    # --- desktop additions
    "accent": "#2b2db8", "accent_hover": "#2224a0", "on_accent": "#ffffff",
    "soft": "#e3e4fb", "soft_line": "#c6c9f4", "on_soft": "#2b2db8",
    "hover": "rgba(43, 45, 184, 0.07)", "pressed": "rgba(43, 45, 184, 0.13)",
    "faint": "#a3a6c8", "canvas": "#dfe1f3", "scroll": "#c9cbe8", "scroll_hover": "#a9acd8",
    "error": "#c62f45", "warning": "#c27400", "success": "#1f8a5b",
    "cite": "#7f83cf",
}

DARK = {
    "bg": "#101128", "card": "#181a3a", "surface": "#1e2046", "sunken": "#23264f",
    "peri": "#4b4fae", "peri_2": "#5d62c4", "peri_ink": "#ffffff",
    "indigo": "#b9bbff", "ink": "#e9eaff", "ink_2": "#c5c7f0", "muted": "#9a9dcc",
    "line": "#2a2d5a", "line_2": "#383c70", "focus": "#b9bbff",
    "warn_bg": "#3a2a18", "warn_ink": "#f3cf98", "ok_bg": "#262a62", "ok_ink": "#c9cbff",
    "accent": "#b9bbff", "accent_hover": "#cfd0ff", "on_accent": "#14153a",
    "soft": "#2c2f6a", "soft_line": "#43478f", "on_soft": "#d4d5ff",
    "hover": "rgba(185, 187, 255, 0.09)", "pressed": "rgba(185, 187, 255, 0.16)",
    "faint": "#5f6296", "canvas": "#14152f", "scroll": "#3a3e74", "scroll_hover": "#50559a",
    "error": "#ff7d8e", "warning": "#f0b35a", "success": "#6fd3a4",
    "cite": "#9a9ef0",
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


def ui_font(point_size: float = 0) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    if point_size:
        f.setPointSizeF(point_size)
    return f


def apply(app, name: str, template: str = "") -> dict:
    """Fusion + the theme's palette + the app's stylesheet (with @tokens filled in). Returns the tokens."""
    t = tokens(resolve(app, name))
    app.setStyle("Fusion")
    app.setPalette(palette(t))
    app.setStyleSheet(qss(template, t) if template else "")
    return t
