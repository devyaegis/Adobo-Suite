"""Annot: a read-only snapshot of one annotation."""
from __future__ import annotations

import ctypes

import pypdfium2.raw as _raw

from ._geometry import Point, Rect


# ------------------------------------------------------------------ annotations (read only)
_PDFIUM_SUBTYPES = ["Text", "Link", "FreeText", "Line", "Square", "Circle", "Polygon", "PolyLine", "Highlight",
                    "Underline", "Squiggly", "StrikeOut", "Stamp", "Caret", "Ink", "Popup", "FileAttachment", "Sound",
                    "Movie", "Widget", "Screen", "PrinterMark", "TrapNet", "Watermark", "3D", "RichMedia",
                    "XFAWidget", "Redact"]                       # PDFium's FPDF_ANNOT_* numbers, from 1
_ANNOT_NAMES = ["Text", "Link", "FreeText", "Line", "Square", "Circle", "Polygon", "PolyLine", "Highlight", "Underline",
                "Squiggly", "StrikeOut", "Redact", "Stamp", "Caret", "Ink", "Popup", "FileAttachment", "Sound", "Movie",
                "RichMedia", "Widget", "Screen", "PrinterMark", "TrapNet", "Watermark", "3D", "Projection"]


def _annot_string(handle, key: str) -> str:
    n = _raw.FPDFAnnot_GetStringValue(handle, key.encode(), None, 0)
    if n <= 2:
        return ""
    buf = ctypes.create_string_buffer(n)
    _raw.FPDFAnnot_GetStringValue(handle, key.encode(), ctypes.cast(buf, ctypes.POINTER(_raw.FPDF_WCHAR)), n)
    return buf.raw[:n - 2].decode("utf-16-le", errors="replace")


def _annot_color(handle, fill_first: bool) -> list[float] | None:
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    if _raw.FPDFAnnot_GetColor(handle, _raw.FPDFANNOT_COLORTYPE_Color, *(ctypes.byref(v) for v in (r, g, b, a))):
        return [r.value / 255, g.value / 255, b.value / 255]
    # PDFium won't report /C once an appearance is drawn: take the colour the appearance is painted with
    for i in range(_raw.FPDFAnnot_GetObjectCount(handle)):
        obj = _raw.FPDFAnnot_GetObject(handle, i)
        getters = (_raw.FPDFPageObj_GetFillColor, _raw.FPDFPageObj_GetStrokeColor)
        for getter in getters if fill_first else getters[::-1]:     # highlights are filled, underlines stroked
            if getter(obj, *(ctypes.byref(v) for v in (r, g, b, a))) and a.value:
                return [r.value / 255, g.value / 255, b.value / 255]
    return None


class Annot:
    """A snapshot of one annotation: everything is read when the page's annots() reaches it."""

    def __getstate__(self):                           # sent between processes without its page
        return {k: v for k, v in self.__dict__.items() if k != "parent"}

    def __setstate__(self, state):
        self.__dict__.update(state)
        self.parent = None

    _index = -1

    def __getattr__(self, name):
        """Anything a read-only snapshot doesn't have (border, set_colors, update, ...) comes from the live
        annotation, which makes the document editable (as PyMuPDF's annotations always are)."""
        if name.startswith("_") or name in ("parent", "type", "rect", "xref"):
            raise AttributeError(name)
        page = self.__dict__.get("parent")
        live = page.load_annot(self.xref) if page is not None and self.xref else None
        if live is None:
            raise AttributeError(name)
        return getattr(live, name)

    @property
    def xref(self) -> int:
        """Its object number (PyMuPDF's xref); asking makes the document's editable side (pikepdf) available."""
        if self.parent is None or self._index < 0:
            return 0
        from .edit import annots_array
        arr = annots_array(self.parent.parent._editable().pdf, self.parent._edit_obj())
        if arr is None or self._index >= len(arr):
            return 0
        ref = arr[self._index]
        return ref.objgen[0] if ref.is_indirect else 0

    def __init__(self, page: Page, handle):
        self.parent = page
        sub = _raw.FPDFAnnot_GetSubtype(handle)
        name = _PDFIUM_SUBTYPES[sub - 1] if 1 <= sub <= len(_PDFIUM_SUBTYPES) else "Unknown"
        self.type = (_ANNOT_NAMES.index(name) if name in _ANNOT_NAMES else -1, name)    # PyMuPDF's numbers
        box = _raw.FS_RECTF()
        self.rect = page._rect(box.left, box.bottom, box.right, box.top) if _raw.FPDFAnnot_GetRect(handle, box) else Rect()
        verts = []
        q = _raw.FS_QUADPOINTSF()
        for i in range(_raw.FPDFAnnot_CountAttachmentPoints(handle)):
            if _raw.FPDFAnnot_GetAttachmentPoints(handle, i, q):
                verts += [Point(page._pt(q.x1, q.y1)), Point(page._pt(q.x2, q.y2)),
                          Point(page._pt(q.x3, q.y3)), Point(page._pt(q.x4, q.y4))]
        self.vertices = verts or None
        self.info = {"content": _annot_string(handle, "Contents"), "title": _annot_string(handle, "T"),
                     "subject": _annot_string(handle, "Subj"), "name": _annot_string(handle, "Name"),
                     "creationDate": _annot_string(handle, "CreationDate"), "modDate": _annot_string(handle, "M"),
                     "id": _annot_string(handle, "NM")}
        stroke = _annot_color(handle, fill_first=name in ("Highlight", "Text", "FreeText", "Square", "Circle"))
        self.colors = {"stroke": stroke or [], "fill": []}

    def __repr__(self):
        return f"'{self.type[1]}' annotation on {self.parent!r}"


# used inside functions only; imported last because these modules import this one too
from ._page import Page  # noqa: E402
