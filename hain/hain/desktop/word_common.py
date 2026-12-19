"""Constants and small helpers shared by the word-processor mixins (word.py and word_*.py)."""
from __future__ import annotations

import re

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QTextCharFormat, QTextCursor, QTextDocument

from . import trackchanges as tc


APP = "Hain"
PURPOSE = "word processor that checks your citations"     # beside the name: window title, About
SPACINGS = (1.0, 1.15, 1.5, 2.0, 2.5, 3.0)
SIZES = (8, 9, 10, 10.5, 11, 12, 14, 16, 18, 20, 22, 24, 26, 28, 36, 48, 72)
IMAGE_FILTER = "Pictures (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tif *.tiff);;All files (*)"


def count_words(text: str) -> int:
    """Words as Word counts them: runs of non-space characters."""
    return len(re.findall(r"[^\s￼  ]+", text))


def doc_words(doc: QTextDocument) -> int:
    """Words in a document as it reads with its tracked changes accepted (deleted text doesn't count)."""
    return count_words(tc.visible_text(doc))


# ------------------------------------------------------------------ helpers
def _track_icon() -> QIcon:
    """Track changes: a page whose lines carry a struck-through line and an insertion caret."""
    ic = QIcon()
    for scale in (1, 2):
        pm = QPixmap(20 * scale, 20 * scale)
        pm.setDevicePixelRatio(scale)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#5f6670"), 1.3))
        p.setBrush(QColor("white"))
        p.drawRect(3.5, 2.5, 13, 15)
        p.setPen(QPen(QColor("#9aa0a8"), 1.4))
        p.drawLine(QPointF(6, 6.5), QPointF(14, 6.5))
        p.setPen(QPen(QColor("#c42b1c"), 1.6))
        p.drawLine(QPointF(6, 10.5), QPointF(14, 10.5))
        pen = QPen(QColor("#1d63b8"), 1.6)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawPolyline([QPointF(6.5, 16), QPointF(8.5, 13), QPointF(10.5, 16)])
        p.drawLine(QPointF(10.5, 14.5), QPointF(14, 14.5))
        p.end()
        ic.addPixmap(pm)
    return ic


def _review_icon(accept: bool) -> QIcon:
    """A tick (accept) or a cross (reject) for the tracked-change commands."""
    ic = QIcon()
    for scale in (1, 2):
        pm = QPixmap(20 * scale, 20 * scale)
        pm.setDevicePixelRatio(scale)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor("#2a7a3b" if accept else "#c42b1c"), 2.2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        if accept:
            p.drawPolyline([QPointF(4.5, 10.5), QPointF(8.5, 14.5), QPointF(15.5, 5.5)])
        else:
            p.drawLine(QPointF(5.5, 5.5), QPointF(14.5, 14.5))
            p.drawLine(QPointF(14.5, 5.5), QPointF(5.5, 14.5))
        p.end()
        ic.addPixmap(pm)
    return ic

def _fragments(c: QTextCursor) -> list[tuple[int, int, QTextCharFormat]]:
    """(position, length, format) of the text fragments inside a selection, clipped to it."""
    doc = c.document()
    s, e = c.selectionStart(), c.selectionEnd()
    out = []
    b = doc.findBlock(s)
    while b.isValid() and b.position() <= e:
        it = b.begin()
        while not it.atEnd():
            fr = it.fragment()
            if fr.isValid():
                a, z = max(s, fr.position()), min(e, fr.position() + fr.length())
                if a < z:
                    out.append((a, z - a, fr.charFormat()))
            it += 1
        b = b.next()
    return out


def _step_size(size: float, d: int) -> float:
    if d > 0:
        return next((s for s in SIZES if s > size + 0.01), size + 10)
    return next((s for s in reversed(SIZES) if s < size - 0.01), max(1, size - 1))


def _slider_zoom(v: int) -> float:
    return 0.25 + 0.75 * v / 50 if v <= 50 else 1 + 4 * (v - 50) / 50


def _zoom_slider(z: float) -> int:
    return round((z - 0.25) / 0.75 * 50) if z <= 1 else round(50 + (z - 1) / 4 * 50)
