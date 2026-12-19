"""The ribbon's icon set, drawn in code on a 20×20 grid so it looks the same on every platform (and offscreen).

One stroke weight, ink lines with the theme's accent as the single accent; the disabled state is derived by Qt.
Colours come from the suite's theme tokens: call set_theme(tokens) when the look changes, then refresh(window) to
redraw the icons already handed out.
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton

# The drawing colours (light theme until set_theme). Read at paint time, never bound as defaults.
INK = QColor("#44477a")      # lines and glyphs
BLUE = QColor("#2b2db8")     # the one accent
SOFT = QColor("#e3e4fb")     # accent-tinted fills
RED = QColor("#c62f45")      # delete / clear / spelling
GREEN = QColor("#1f8a5b")    # "supported", markup on
PAPER = QColor("#ffffff")    # page and sheet fills (the surface colour, so dark mode has no white blocks)

_MADE: dict[int, tuple] = {}  # QIcon.cacheKey() -> (function, args), so refresh() can redraw it in a new theme


def set_theme(t: dict):
    """Take the drawing colours from adobo_theme tokens and forget the icons drawn in the old ones."""
    global INK, BLUE, SOFT, RED, GREEN, PAPER
    INK, BLUE, SOFT = QColor(t["ink_2"]), QColor(t["accent"]), QColor(t["soft"])
    RED, GREEN, PAPER = QColor(t["error"]), QColor(t["success"]), QColor(t["surface"])
    _icon.cache_clear()
    _tinted.cache_clear()


def refresh(root) -> int:
    """Redraw, in the current colours, every icon made here that root's actions and buttons show. Returns how many."""
    old = dict(_MADE)
    n = 0
    for kind in (QAction, QAbstractButton):
        for obj in root.findChildren(kind):
            src = old.get(obj.icon().cacheKey())
            if src is not None:
                obj.setIcon(src[0](*src[1]))
                n += 1
    return n


def _pen(p: QPainter, color=None, w=1.4, style=Qt.SolidLine):
    pen = QPen(INK if color is None else color, w, style, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


def _lines(p, rows, x0=3, x1=17):
    for y, a, b in rows:
        p.drawLine(QPointF(a if a is not None else x0, y), QPointF(b if b is not None else x1, y))


def _text(p, rect, s, size=11, bold=False, italic=False, color=None, family="Segoe UI"):
    f = QFont(family)
    f.setPixelSize(size)
    f.setBold(bold)
    f.setItalic(italic)
    p.setFont(f)
    p.setPen(INK if color is None else color)
    p.drawText(QRectF(*rect), Qt.AlignCenter, s)


def _page(p, x=4.5, y=2.5, w=11, h=15, fill=None):
    p.setBrush(PAPER if fill is None else fill)
    p.drawRect(QRectF(x, y, w, h))
    p.setBrush(Qt.NoBrush)


def _arrow(p, x1, y1, x2, y2, head=2.6):
    import math
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    a = math.atan2(y2 - y1, x2 - x1)
    for s in (-0.6, 0.6):
        p.drawLine(QPointF(x2, y2), QPointF(x2 - head * math.cos(a + s), y2 - head * math.sin(a + s)))


def _magnifier(p, cx=8.5, cy=8.5, r=4.5):
    p.drawEllipse(QPointF(cx, cy), r, r)
    p.drawLine(QPointF(cx + r * 0.72, cy + r * 0.72), QPointF(17, 17))


def draw(name: str, p: QPainter, color: QColor | None = None):
    _pen(p)
    if name in ("undo", "redo"):
        if name == "redo":
            p.translate(20, 0)
            p.scale(-1, 1)
        path = QPainterPath(QPointF(4, 8))
        path.lineTo(12, 8)
        path.cubicTo(17.5, 8, 17.5, 16, 12, 16)
        path.lineTo(8, 16)
        p.drawPath(path)
        p.drawLine(QPointF(4, 8), QPointF(7.5, 4.5))
        p.drawLine(QPointF(4, 8), QPointF(7.5, 11.5))
    elif name == "save":
        path = QPainterPath(QPointF(3, 3))
        path.lineTo(14, 3)
        path.lineTo(17, 6)
        path.lineTo(17, 17)
        path.lineTo(3, 17)
        path.closeSubpath()
        p.drawPath(path)
        p.drawRect(QRectF(6, 3, 7, 4.5))
        p.drawRect(QRectF(5.5, 11, 9, 6))
    elif name == "cut":
        p.drawEllipse(QPointF(6, 15), 2.6, 2.6)
        p.drawEllipse(QPointF(14, 15), 2.6, 2.6)
        p.drawLine(QPointF(7.6, 12.8), QPointF(14, 3))
        p.drawLine(QPointF(12.4, 12.8), QPointF(6, 3))
    elif name == "copy":
        p.drawRoundedRect(QRectF(7.5, 2.5, 9, 11), 1.2, 1.2)
        p.setBrush(PAPER)
        p.drawRoundedRect(QRectF(3.5, 6.5, 9, 11), 1.2, 1.2)
    elif name in ("paste", "paste_text"):
        p.drawRoundedRect(QRectF(3.5, 4, 13, 14), 1.5, 1.5)
        p.setBrush(SOFT)
        p.drawRoundedRect(QRectF(7, 2.5, 6, 3.5), 1, 1)
        if name == "paste_text":
            _text(p, (4, 7, 12, 11), "T", 10, True, color=BLUE)
        else:
            _pen(p, BLUE)
            _lines(p, [(10, 6.5, 13.5), (13, 6.5, 13.5)])
    elif name == "painter":
        p.setBrush(SOFT)
        p.drawRoundedRect(QRectF(3, 2.5, 12, 5), 1.2, 1.2)
        p.setBrush(Qt.NoBrush)
        path = QPainterPath(QPointF(15, 5))
        path.lineTo(17, 5)
        path.lineTo(17, 9.5)
        path.lineTo(10, 9.5)
        path.lineTo(10, 11.5)
        p.drawPath(path)
        p.setBrush(INK)
        p.drawRoundedRect(QRectF(8.8, 11.5, 2.4, 6), 0.8, 0.8)
    elif name.startswith("align_"):
        kind = name[6:]
        rows = [(4.5, 14), (8.2, 9), (11.9, 14), (15.6, 9)]
        out = []
        for y, w in rows:
            if kind == "justify":
                out.append((y, 3, 17))
            elif kind == "left":
                out.append((y, 3, 3 + w))
            elif kind == "right":
                out.append((y, 17 - w, 17))
            else:
                out.append((y, 10 - w / 2, 10 + w / 2))
        _lines(p, out)
    elif name == "bullets":
        p.setBrush(INK)
        for y in (5, 10, 15):
            p.drawEllipse(QPointF(4.5, y), 1.2, 1.2)
        _lines(p, [(5, 8, 17), (10, 8, 17), (15, 8, 17)])
    elif name == "numbers":
        for i, y in enumerate((5, 10, 15)):
            _text(p, (0.5, y - 4, 6, 8), str(i + 1), 7, True)
        _pen(p)
        _lines(p, [(5, 8, 17), (10, 8, 17), (15, 8, 17)])
    elif name in ("indent", "outdent"):
        _lines(p, [(4, 3, 17), (8, 9, 17), (12, 9, 17), (16, 3, 17)])
        p.setBrush(BLUE)
        p.setPen(Qt.NoPen)
        tri = QPainterPath()
        if name == "indent":
            tri.moveTo(3, 7)
            tri.lineTo(6.5, 10)
            tri.lineTo(3, 13)
        else:
            tri.moveTo(6.5, 7)
            tri.lineTo(3, 10)
            tri.lineTo(6.5, 13)
        tri.closeSubpath()
        p.drawPath(tri)
    elif name == "pilcrow":
        _text(p, (0, 0, 20, 20), "¶", 15, True)
    elif name == "spacing":
        _lines(p, [(4.5, 9, 17), (8.2, 9, 17), (11.9, 9, 17), (15.6, 9, 17)])
        _pen(p, BLUE, 1.3)
        _arrow(p, 4.5, 10, 4.5, 3.2, 2.2)
        _arrow(p, 4.5, 10, 4.5, 16.8, 2.2)
    elif name in ("grow", "shrink"):
        _text(p, (0, 3, 14, 16), "A", 14, False)
        p.setBrush(BLUE)
        p.setPen(Qt.NoPen)
        tri = QPainterPath()
        if name == "grow":
            tri.moveTo(13.5, 8)
            tri.lineTo(16.5, 4)
            tri.lineTo(19.5, 8)
        else:
            tri.moveTo(13.5, 4.5)
            tri.lineTo(16.5, 8.5)
            tri.lineTo(19.5, 4.5)
        tri.closeSubpath()
        p.drawPath(tri)
    elif name == "case":
        _text(p, (0, 1, 20, 18), "Aa", 12)
    elif name == "clear":
        _text(p, (0, 0, 14, 17), "A", 13)
        _pen(p, RED, 1.6)
        p.drawLine(QPointF(11, 12), QPointF(17, 18))
        p.drawLine(QPointF(17, 12), QPointF(11, 18))
    elif name == "color":
        _text(p, (0, -1, 20, 16), "A", 13)
        p.fillRect(QRectF(3.5, 15, 13, 3), color or RED)
    elif name == "highlight":
        p.setBrush(PAPER)
        path = QPainterPath(QPointF(6, 12))
        path.lineTo(13, 4)
        path.lineTo(16, 7)
        path.lineTo(9, 15)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(6, 12), QPointF(4.5, 14.5))
        p.fillRect(QRectF(3.5, 15.5, 13, 2.8), color or QColor("#ffd400"))
    elif name == "find":
        _magnifier(p)
    elif name == "select_all":
        _pen(p, INK, 1.2, Qt.DashLine)
        p.drawRect(QRectF(3, 3, 14, 14))
        _pen(p, BLUE)
        _lines(p, [(8, 6, 14), (12, 6, 12)])
    elif name == "table":
        p.setBrush(SOFT)
        p.drawRect(QRectF(2.5, 3.5, 15, 4))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(2.5, 3.5, 15, 13))
        _lines(p, [(7.5, 2.5, 17.5), (12, 2.5, 17.5)])
        p.drawLine(QPointF(7.5, 3.5), QPointF(7.5, 16.5))
        p.drawLine(QPointF(12.5, 3.5), QPointF(12.5, 16.5))
    elif name == "image":
        p.drawRoundedRect(QRectF(2.5, 3.5, 15, 13), 1.2, 1.2)
        p.setBrush(SOFT)
        path = QPainterPath(QPointF(2.5, 14))
        path.lineTo(7.5, 9)
        path.lineTo(11, 12.5)
        path.lineTo(13, 10.5)
        path.lineTo(17.5, 14.5)
        p.drawPath(path)
        p.setBrush(BLUE)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(13.3, 7), 1.6, 1.6)
    elif name == "page_break":
        p.drawPolyline([QPointF(4.5, 2), QPointF(4.5, 7.5), QPointF(15.5, 7.5), QPointF(15.5, 2)])
        p.drawPolyline([QPointF(4.5, 18), QPointF(4.5, 12.5), QPointF(15.5, 12.5), QPointF(15.5, 18)])
        _pen(p, BLUE, 1.3, Qt.DashLine)
        p.drawLine(QPointF(1.5, 10), QPointF(18.5, 10))
    elif name == "link":
        p.translate(10, 10)
        p.rotate(-45)
        p.drawRoundedRect(QRectF(-8, -2.8, 8.5, 5.6), 2.8, 2.8)
        p.drawRoundedRect(QRectF(-0.5, -2.8, 8.5, 5.6), 2.8, 2.8)
    elif name == "symbol":
        _text(p, (0, 0, 20, 19), "Ω", 15)
    elif name == "date":
        p.drawRoundedRect(QRectF(3, 4, 14, 13), 1.5, 1.5)
        p.fillRect(QRectF(3.5, 4.5, 13, 3), BLUE)
        p.drawLine(QPointF(7, 2.5), QPointF(7, 5.5))
        p.drawLine(QPointF(13, 2.5), QPointF(13, 5.5))
        p.setBrush(INK)
        p.setPen(Qt.NoPen)
        for x in (6.5, 10, 13.5):
            for y in (10.5, 14):
                p.drawEllipse(QPointF(x, y), 0.9, 0.9)
    elif name == "hr":
        _pen(p, INK, 1.1)
        _lines(p, [(5, 5, 15), (15, 5, 15)])
        _pen(p, BLUE, 2)
        p.drawLine(QPointF(2.5, 10), QPointF(17.5, 10))
    elif name in ("header", "footer"):
        _page(p, 3.5, 2.5, 13, 15)
        p.fillRect(QRectF(4, 3, 12, 3.5) if name == "header" else QRectF(4, 13.5, 12, 3.5), BLUE)
        _pen(p, INK, 1)
        _lines(p, [(9, 6, 14), (11.5, 6, 14)] if name == "header" else [(6, 6, 14), (8.5, 6, 14)])
    elif name == "page_number":
        _page(p, 3.5, 2.5, 13, 15)
        _text(p, (3.5, 6, 13, 11), "#", 10, True, color=BLUE)
    elif name == "margins":
        _page(p, 3.5, 2.5, 13, 15)
        _pen(p, BLUE, 1.1, Qt.DashLine)
        p.drawRect(QRectF(6, 5, 8, 10))
    elif name == "orientation":
        _page(p, 2.5, 2.5, 9, 12)
        p.setBrush(SOFT)
        p.drawRect(QRectF(6.5, 9.5, 11, 8))
    elif name == "size":
        _page(p, 5.5, 2.5, 10, 15)
        _pen(p, BLUE, 1.2)
        _arrow(p, 2.5, 10, 2.5, 3, 2)
        _arrow(p, 2.5, 10, 2.5, 17, 2)
    elif name == "toc":
        for y, x in ((5, 3), (10, 6), (15, 6)):
            _pen(p)
            p.drawLine(QPointF(x, y), QPointF(x + 5, y))
            _pen(p, INK, 1.1, Qt.DotLine)
            p.drawLine(QPointF(x + 6.5, y), QPointF(15, y))
            _pen(p, BLUE)
            p.drawLine(QPointF(16, y), QPointF(17.5, y))
    elif name == "footnote":
        _text(p, (0, 4, 14, 14), "ab", 11)
        _text(p, (12, 1, 8, 9), "1", 8, True, color=BLUE)
        _pen(p, INK, 1.1)
        p.drawLine(QPointF(3, 17), QPointF(9, 17))
    elif name in ("comment", "comment_delete"):
        p.setBrush(SOFT if name == "comment" else PAPER)
        path = QPainterPath()
        path.addRoundedRect(QRectF(2.5, 3, 15, 10.5), 2, 2)
        path.moveTo(6, 13.5)
        path.lineTo(6, 17)
        path.lineTo(10, 13.5)
        p.drawPath(path.simplified())
        if name == "comment_delete":
            _pen(p, RED, 1.5)
            p.drawLine(QPointF(7.5, 5.8), QPointF(12.5, 10.8))
            p.drawLine(QPointF(12.5, 5.8), QPointF(7.5, 10.8))
        else:
            _pen(p, BLUE, 1.2)
            _lines(p, [(6.8, 5.5, 14.5), (9.8, 5.5, 12)])
    elif name in ("comment_next", "comment_prev"):
        p.setBrush(SOFT)
        p.drawRoundedRect(QRectF(2.5, 3, 11, 8), 2, 2)
        _pen(p, BLUE, 1.4)
        if name == "comment_next":
            _arrow(p, 14, 9, 14, 17.5, 2.4)
        else:
            _arrow(p, 14, 17.5, 14, 9, 2.4)
    elif name == "word_count":
        _text(p, (0, 0, 20, 13), "abc", 9)
        _text(p, (0, 8, 20, 12), "123", 8, True, color=BLUE)
    elif name == "spell":
        _text(p, (0, 0, 20, 15), "abc", 10)
        _pen(p, RED, 1.2)
        path = QPainterPath(QPointF(3, 15.5))
        for i in range(7):
            path.lineTo(4.5 + i * 2, 17.5 if i % 2 == 0 else 15.5)
        p.drawPath(path)
    elif name in ("zoom_in", "zoom_out"):
        _magnifier(p)
        p.drawLine(QPointF(6.3, 8.5), QPointF(10.7, 8.5))
        if name == "zoom_in":
            p.drawLine(QPointF(8.5, 6.3), QPointF(8.5, 10.7))
    elif name == "zoom_100":
        _text(p, (0, 1, 20, 18), "1:1", 9, True)
    elif name == "page_width":
        p.drawLine(QPointF(3, 4), QPointF(3, 16))
        p.drawLine(QPointF(17, 4), QPointF(17, 16))
        _pen(p, BLUE, 1.3)
        _arrow(p, 10, 10, 4.8, 10, 2.2)
        _arrow(p, 10, 10, 15.2, 10, 2.2)
    elif name == "one_page":
        _page(p, 5, 2.5, 10, 15)
        _pen(p, BLUE, 1)
        _lines(p, [(6.5, 7, 13), (9, 7, 13), (11.5, 7, 11)])
    elif name == "nav":
        p.drawRoundedRect(QRectF(2.5, 3, 15, 14), 1.2, 1.2)
        p.fillRect(QRectF(3, 3.5, 5, 13), SOFT)
        p.drawLine(QPointF(8, 3), QPointF(8, 17))
        _pen(p, BLUE, 1.1)
        _lines(p, [(6.5, 4, 7), (9.5, 4.8, 7), (12.5, 4.8, 7)])
    elif name == "focus":
        for (x, y, dx, dy) in ((3, 3, 1, 1), (17, 3, -1, 1), (3, 17, 1, -1), (17, 17, -1, -1)):
            p.drawPolyline([QPointF(x, y + 4 * dy), QPointF(x, y), QPointF(x + 4 * dx, y)])
    elif name == "print":
        p.drawRect(QRectF(6, 2.5, 8, 4.5))
        p.setBrush(SOFT)
        p.drawRoundedRect(QRectF(2.5, 7, 15, 7), 1.5, 1.5)
        p.setBrush(PAPER)
        p.drawRect(QRectF(6, 11.5, 8, 6))
    elif name == "preview":
        _page(p, 3, 2.5, 10, 14)
        p.setBrush(PAPER)
        _magnifier(p, 12, 12, 3.5)
    elif name == "properties":
        _page(p, 4.5, 2.5, 11, 15)
        _text(p, (4.5, 4, 11, 12), "i", 11, True, color=BLUE)
    elif name == "check":
        _page(p, 3.5, 2.5, 11, 15)
        _pen(p, BLUE, 2)
        p.drawPolyline([QPointF(9, 12), QPointF(12, 15), QPointF(18, 8)])
    elif name == "cite":
        _text(p, (0, 0, 20, 20), "“ ”", 15, True, color=BLUE)
    elif name == "quote_pdf":
        _page(p, 3.5, 2.5, 11, 15)
        _text(p, (8, 7, 12, 12), "“", 15, True, color=BLUE)
    elif name == "bibliography":
        _lines(p, [(5, 3, 17), (9, 6, 17), (13, 3, 17), (17, 6, 17)])
    elif name in ("next", "prev"):
        _pen(p, INK, 1.5)
        if name == "next":
            p.drawPolyline([QPointF(5, 7.5), QPointF(10, 12.5), QPointF(15, 7.5)])
        else:
            p.drawPolyline([QPointF(5, 12.5), QPointF(10, 7.5), QPointF(15, 12.5)])
    elif name == "marks":
        _text(p, (0, 0, 20, 15), "ab", 11)
        _pen(p, GREEN, 1.6)
        p.drawLine(QPointF(3.5, 16), QPointF(16.5, 16))
    elif name == "print_layout":
        _page(p, 5, 2.5, 10, 7)
        _page(p, 5, 11, 10, 7)
    elif name == "web_layout":
        p.drawPolyline([QPointF(5, 18), QPointF(5, 2.5), QPointF(15, 2.5), QPointF(15, 18)])
        _pen(p, INK, 1)
        _lines(p, [(6, 7, 13), (9, 7, 13), (12, 7, 11), (15, 7, 13)])
    elif name == "pdfs":
        _page(p, 4, 2.5, 12, 15)
        _text(p, (4, 6, 12, 10), "PDF", 6, True, color=RED)
    elif name == "folder":
        path = QPainterPath(QPointF(2.5, 5))
        path.lineTo(8, 5)
        path.lineTo(9.5, 6.5)
        path.lineTo(17.5, 6.5)
        path.lineTo(17.5, 16)
        path.lineTo(2.5, 16)
        path.closeSubpath()
        p.setBrush(SOFT)
        p.drawPath(path)
    elif name == "notes":
        _page(p, 4, 2.5, 12, 15)
        _text(p, (4, 5, 12, 11), "M↓", 7, True, color=BLUE)
    elif name == "convert":
        _pen(p, BLUE, 1.4)
        _arrow(p, 3, 7, 16, 7, 2.4)
        _arrow(p, 17, 13, 4, 13, 2.4)
    elif name == "ai":
        p.setBrush(SOFT)
        path = QPainterPath(QPointF(10, 2.5))
        path.quadTo(10.8, 9.2, 17.5, 10)
        path.quadTo(10.8, 10.8, 10, 17.5)
        path.quadTo(9.2, 10.8, 2.5, 10)
        path.quadTo(9.2, 9.2, 10, 2.5)
        _pen(p, BLUE, 1.3)
        p.setBrush(SOFT)
        p.drawPath(path)
    elif name == "support":
        _page(p, 3.5, 2.5, 11, 15)
        _pen(p, GREEN, 1.8)
        p.drawPolyline([QPointF(9, 12), QPointF(12, 15), QPointF(18, 8)])
    elif name == "overflow":
        _pen(p, INK, 1.5)
        for x in (5.5, 10.5):
            p.drawPolyline([QPointF(x, 6), QPointF(x + 4, 10), QPointF(x, 14)])
    elif name == "paragraph":
        _lines(p, [(4.5, 3, 17), (8.2, 6, 17), (11.9, 3, 17), (15.6, 3, 12)])
        _pen(p, BLUE, 1.2)
        p.drawLine(QPointF(3, 2.5), QPointF(3, 17.5))


def _paint(name: str, color: QColor | None, tint: QColor | None = None) -> QIcon:
    ic = QIcon()
    for scale in (1, 2):
        pm = QPixmap(20 * scale, 20 * scale)
        pm.setDevicePixelRatio(scale)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        draw(name, p, color)
        if tint is not None:
            p.setCompositionMode(QPainter.CompositionMode_SourceIn)
            p.fillRect(QRectF(0, 0, 20, 20), tint)
        p.end()
        ic.addPixmap(pm)
    return ic


@lru_cache(maxsize=None)
def _icon(name: str, color_name: str) -> QIcon:
    return _paint(name, QColor(color_name) if color_name else None)


@lru_cache(maxsize=None)
def _tinted(name: str, color: str) -> QIcon:
    return _paint(name, None, QColor(color))


def get(name: str, color: QColor | str | None = None) -> QIcon:
    c = QColor(color).name() if color is not None else ""
    ic = _icon(name, c)
    _MADE[ic.cacheKey()] = (get, (name, color))
    return ic


def tinted(name: str, color: str = "#ffffff") -> QIcon:
    """The icon in one flat colour (for the white quick-access buttons on the indigo tab bar)."""
    ic = _tinted(name, QColor(color).name())
    _MADE[ic.cacheKey()] = (tinted, (name, color))
    return ic
