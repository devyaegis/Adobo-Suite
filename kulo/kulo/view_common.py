"""Shared pieces of the page view: constants, font helpers, the inline text editor and the canvas widget."""
from __future__ import annotations

import logging
import os

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPixmap, QTextCursor, QTextOption
from PySide6.QtWidgets import QFrame, QPlainTextEdit, QWidget

from . import fonts

log = logging.getLogger("kulo.view")   # the name it had before the split

GAP = 14
BASE_DPI = 96
CACHE_BYTES = 320 * 1024 * 1024   # rendered pages kept in memory
# a page slower than this (ms) switches the document to background rendering (env override for tests)
SLOW_MS = float(os.environ.get("KULO_SLOW_MS", "120"))
HANDLE = 8
ACCENT = QColor(10, 132, 255)

# page layouts: one page per row, two side by side (1|2, 3|4, ...), or two with the first page alone like a
# book's cover (  |1, 2|3, 4|5, ...)
SINGLE, FACING, COVER = "single", "facing", "cover"
LAYOUTS = (SINGLE, FACING, COVER)

SELECT, HAND = "select", "hand"
MARKUP = ("highlight", "underline", "strike", "squiggly")
BAND_TOOLS = ("rect", "ellipse", "line", "arrow", "redact", "whiteout")
CLICK_TOOLS = ("note", "edittext", "signature", "textbox", "image")
INK = "ink"
SIGNATURE_WIDTH = 160          # pt: a placed signature's width (its height follows the image)
SIGNATURE_DWELL_MS = 900       # resting the pointer this long with the Sign tool shows the signature itself
STICKY = ("ink",) + MARKUP  # tools that stay active after use (everything else returns to Select)

# handle index -> which edges it moves (left, top, right, bottom)
HANDLE_EDGES = [(1, 1, 0, 0), (0, 1, 0, 0), (0, 1, 1, 0), (0, 0, 1, 0),
                (0, 0, 1, 1), (0, 0, 0, 1), (1, 0, 0, 1), (1, 0, 0, 0)]
HANDLE_CURSORS = [Qt.SizeFDiagCursor, Qt.SizeVerCursor, Qt.SizeBDiagCursor, Qt.SizeHorCursor,
                  Qt.SizeFDiagCursor, Qt.SizeVerCursor, Qt.SizeBDiagCursor, Qt.SizeHorCursor]


def qfont_spec(spec: dict, scale: float) -> QFont:
    """Qt font that looks like a text spec (font, bold, italic, size) at the current zoom."""
    name = spec.get("font")
    if name in (None, fonts.ORIGINAL):
        f = qfont_for(spec.get("base14") or "helv", spec.get("size", 12) * scale)
    else:
        f = QFont(fonts.qt_family(name))
        f.setStyleHint({"Courier": QFont.Monospace, "Times": QFont.Serif, "Charis": QFont.Serif}.get(name, QFont.SansSerif))
        f.setPixelSize(max(4, round(spec.get("size", 12) * scale)))
    f.setBold(bool(spec.get("bold")))
    f.setItalic(bool(spec.get("italic")))
    return f


def qfont_for(base14: str, px: float) -> QFont:
    fam = {"he": "Helvetica", "ti": "Times New Roman", "co": "Courier New"}[base14[:2]]
    f = QFont(fam)
    f.setStyleHint({"he": QFont.SansSerif, "ti": QFont.Serif, "co": QFont.Monospace}[base14[:2]])
    f.setBold(base14 in ("hebo", "hebi", "tibo", "tibi", "cobo", "cobi"))
    f.setItalic(base14 in ("heit", "hebi", "tiit", "tibi", "coit", "cobi"))
    f.setPixelSize(max(4, round(px)))
    return f


class InlineEditor(QPlainTextEdit):
    """A borderless text field placed right on the page. Click away or Ctrl+Enter to finish, Esc to cancel."""

    keep_alive = None  # callable(widget) -> True if focus moving there should not close the editor
    on_style_key = None  # callable(action) for style keys typed in a text box: "bold", "italic", "bigger", "smaller"

    def _style_key(self, e):
        """Ctrl+B / Ctrl+I, Ctrl+] / Ctrl+[ (or Ctrl+Shift+> / <): restyle the text being typed."""
        if self.spec is None or not (e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier)):
            return None
        return {Qt.Key_B: "bold", Qt.Key_I: "italic", Qt.Key_BracketRight: "bigger", Qt.Key_Greater: "bigger",
                Qt.Key_Period: "bigger", Qt.Key_BracketLeft: "smaller", Qt.Key_Less: "smaller",
                Qt.Key_Comma: "smaller"}.get(e.key())

    def event(self, e):
        # these keys are app shortcuts elsewhere (Ctrl+B adds a bookmark): while typing, they style the text
        if e.type() == QEvent.ShortcutOverride and self._style_key(e) and InlineEditor.on_style_key:
            e.accept()
            return True
        return super().event(e)

    def __init__(self, canvas, rect: QRectF, text, font, color, bg, multiline, on_done, min_w=60,
                 spec=None, scale=1.0):
        super().__init__(canvas)
        self._on_done = on_done
        self._done = False
        self.multiline = multiline
        self.min_w = min_w
        self.spec = dict(spec) if spec else None
        self.scale = scale
        self._bg = bg
        self.setFont(font)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.NoWrap)
        self.document().setDocumentMargin(1)
        self._colorize(color)
        self.setPlainText(text)
        self.move(int(rect.left()) - 2, int(rect.top()) - 2)
        self._base = rect
        self.textChanged.connect(self._fit)
        self._fit()
        self.show()
        self.setFocus()
        if text and not multiline:
            self.selectAll()
        else:
            self.moveCursor(QTextCursor.End)

    def _colorize(self, color):
        c = QColor.fromRgbF(*color)
        bgc = "transparent" if self._bg is None else QColor.fromRgbF(*self._bg).name()
        self.setStyleSheet(f"QPlainTextEdit {{ background:{bgc}; color:{c.name()}; "
                           f"border:1.5px solid {ACCENT.name()}; border-radius:2px; padding:0; }}")

    def set_spec(self, **kw):
        """Live change of font/bold/italic/size/colour from the style bar."""
        if self.spec is None:
            return
        self.spec.update(kw)
        if "fill" in kw:
            self._bg = kw["fill"] or self._bg
        self.setFont(qfont_spec(self.spec, self.scale))
        self._colorize(self.spec.get("color") or (0, 0, 0))
        self._fit()

    def _fit(self):
        fm = self.fontMetrics()
        lines = self.toPlainText().split("\n") or [""]
        w = max(fm.horizontalAdvance(ln) for ln in lines) + fm.averageCharWidth() * 2 + 8
        h = fm.lineSpacing() * len(lines) + 8
        self.resize(int(max(w, self.min_w, self._base.width() + 4)), int(max(h, self._base.height() + 4)))

    def keyPressEvent(self, e):
        action = self._style_key(e)
        if action and InlineEditor.on_style_key:
            InlineEditor.on_style_key(action)
            return
        if e.key() == Qt.Key_Escape:
            self.finish(cancel=True)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and (
                not self.multiline or e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier)):
            self.finish()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if e.reason() not in (Qt.PopupFocusReason, Qt.ActiveWindowFocusReason):
            QTimer.singleShot(0, self._maybe_finish)

    def _maybe_finish(self):
        from PySide6.QtWidgets import QApplication
        fw = QApplication.focusWidget()
        if fw is self or (fw is not None and InlineEditor.keep_alive and InlineEditor.keep_alive(fw)):
            return  # e.g. user is picking a font in the style bar
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return
        self.finish()

    def finish(self, cancel=False):
        if self._done:
            return
        self._done = True
        text = self.toPlainText()
        self.snapshot = None if cancel else (self.grab(), QRectF(self.geometry()))
        self.hide()
        self.deleteLater()
        self._on_done(None if cancel else text, self.spec)


class PageCanvas(QWidget):
    def __init__(self, view: "DocView"):
        super().__init__()
        self.v = view
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def paintEvent(self, e):
        self.v.paint(self, e.rect())

    def mousePressEvent(self, e):
        self.v.on_press(e)

    def mouseMoveEvent(self, e):
        self.v.on_move(e)

    def mouseReleaseEvent(self, e):
        self.v.on_release(e)

    def mouseDoubleClickEvent(self, e):
        self.v.on_double_click(e)

    def keyPressEvent(self, e):
        if not self.v.on_key(e):
            super().keyPressEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.v.zoom_by(1.1 if e.angleDelta().y() > 0 else 1 / 1.1)
            e.accept()
        else:
            e.ignore()

    def contextMenuEvent(self, e):
        self.v.on_context_menu(e)

    def leaveEvent(self, e):
        self.v.clear_ghost()
        super().leaveEvent(e)


def _pm_bytes(pm: QPixmap) -> int:
    return pm.width() * pm.height() * 4


_ICC_ON = None


def _icc_on() -> bool:
    """Is MuPDF's ICC colour management on? (PyMuPDF can set it but not read it, so test once.)

    With ICC on, an annotation drawn on its own (with transparency) gets a colour conversion that the
    whole-page render doesn't; drawing such overlays with ICC off matches the page render (<= 5/255).
    """
    global _ICC_ON
    if _ICC_ON is None:
        try:
            d = pymupdf.open()
            page = d.new_page(width=20, height=20)
            a = page.add_rect_annot(pymupdf.Rect(2, 2, 18, 18))
            a.set_colors(stroke=(1, 0, 0), fill=(1, 0, 0))
            a.update()
            pix = page.load_annot(a.xref).get_pixmap(alpha=True)
            _ICC_ON = tuple(pix.pixel(pix.width // 2, pix.height // 2)[:3]) != (255, 0, 0)
            d.close()
        except Exception:  # noqa: BLE001
            log.info("colour management check failed; treating it as off", exc_info=True)
            _ICC_ON = False
    return _ICC_ON


def annots_style(a, st, fill=True):
    a.set_colors(stroke=st["stroke"], fill=st["fill"] if fill else None)
    a.set_border(width=st["width"])
    if st["opacity"] < 1:
        a.set_opacity(st["opacity"])
    a.update()
    return a
