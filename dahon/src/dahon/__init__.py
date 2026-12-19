"""Dahon: the Adobo Suite's PDF engine, with PyMuPDF's interface on permissively licensed engines.

Built on pypdfium2 (PDFium, the PDF engine in Chrome; BSD-3/Apache-2.0) and pikepdf (qpdf; MPL-2.0) for editing. The names, shapes and coordinates match
PyMuPDF's, so code moves over by changing the import:

    import dahon as pymupdf
    with pymupdf.open("paper.pdf") as doc:            # or open(stream=pdf_bytes)
        for page in doc:
            page.get_text()                           # "text" (default), "words", "blocks" or "dict"
            page.annots()                             # highlights, notes ...: .type, .rect, .vertices, .info, .colors

What's here: documents (open from a path or bytes, page count, metadata, page labels), pages (size, rotation,
text in the four forms above with the dehyphenate / mediabox-clip flags, sorting, images), reading annotations,
and Rect / Quad / Point. Coordinates are PyMuPDF's: origin at the top left of the unrotated page, y growing
downwards (page.rect is the page as shown, so a rotated page's width and height are swapped).

Editing (annotations, pages, redaction, fonts, forms) is in edit.py, pages.py, redact.py, fonts.py and forms.py.
This file is only the public face: the reading side lives in _document.py, _page.py, _annot.py, _geometry.py,
_pixmap.py, _constants.py, _tools.py and _pool.py (worker processes), and every name is re-exported here.
"""
from __future__ import annotations

# kept so dahon.<name> stays what it always was (these were the single module's own imports)
import builtins  # noqa: F401
import ctypes  # noqa: F401
import os  # noqa: F401
import re  # noqa: F401
import sys  # noqa: F401
from collections import OrderedDict  # noqa: F401

import pypdfium2 as _pdfium  # noqa: F401
import pypdfium2.raw as _raw  # noqa: F401

__all__ = ["open", "Document", "Page", "Annot", "Rect", "Quad", "Point", "Matrix", "Pixmap", "FileDataError",
           "TEXT_PRESERVE_LIGATURES", "TEXT_PRESERVE_WHITESPACE", "TEXT_PRESERVE_IMAGES", "TEXT_INHIBIT_SPACES",
           "TEXT_DEHYPHENATE", "TEXT_PRESERVE_SPANS", "TEXT_MEDIABOX_CLIP"]

from ._constants import (  # noqa: F401
    VersionBind, TEXT_PRESERVE_LIGATURES, TEXT_PRESERVE_WHITESPACE, TEXT_PRESERVE_IMAGES, TEXT_INHIBIT_SPACES,
    TEXT_DEHYPHENATE, TEXT_PRESERVE_SPANS, TEXT_MEDIABOX_CLIP, FileDataError, PDF_ENCRYPT_KEEP, PDF_ENCRYPT_NONE,
    PDF_ENCRYPT_RC4_40, PDF_ENCRYPT_RC4_128, PDF_ENCRYPT_AES_128, PDF_ENCRYPT_AES_256, PDF_PERM_PRINT,
    PDF_PERM_MODIFY, PDF_PERM_COPY, PDF_PERM_ANNOTATE, PDF_PERM_FORM, PDF_PERM_ACCESSIBILITY, PDF_PERM_ASSEMBLE,
    PDF_PERM_PRINT_HQ, TEXT_ALIGN_LEFT, TEXT_ALIGN_CENTER, TEXT_ALIGN_RIGHT, TEXT_ALIGN_JUSTIFY, LINK_FLAG_B_VALID,
    LINK_FLAG_FIT_H, LINK_FLAG_FIT_V, LINK_FLAG_L_VALID, LINK_FLAG_R_IS_ZOOM, LINK_FLAG_R_VALID, LINK_FLAG_T_VALID,
    LINK_GOTO, LINK_GOTOR, LINK_LAUNCH, LINK_NAMED, LINK_NONE, LINK_URI, PDF_ANNOT_3D, PDF_ANNOT_CARET,
    PDF_ANNOT_CIRCLE, PDF_ANNOT_FILE_ATTACHMENT, PDF_ANNOT_FREE_TEXT, PDF_ANNOT_HIGHLIGHT, PDF_ANNOT_INK,
    PDF_ANNOT_IS_HIDDEN, PDF_ANNOT_IS_INVISIBLE, PDF_ANNOT_IS_LOCKED, PDF_ANNOT_IS_LOCKED_CONTENTS,
    PDF_ANNOT_IS_NO_ROTATE, PDF_ANNOT_IS_NO_VIEW, PDF_ANNOT_IS_NO_ZOOM, PDF_ANNOT_IS_PRINT, PDF_ANNOT_IS_READ_ONLY,
    PDF_ANNOT_IS_TOGGLE_NO_VIEW, PDF_ANNOT_IT_DEFAULT, PDF_ANNOT_IT_FREETEXT_CALLOUT,
    PDF_ANNOT_IT_FREETEXT_TYPEWRITER, PDF_ANNOT_IT_LINE_ARROW, PDF_ANNOT_IT_LINE_DIMENSION,
    PDF_ANNOT_IT_POLYGON_CLOUD, PDF_ANNOT_IT_POLYGON_DIMENSION, PDF_ANNOT_IT_POLYLINE_DIMENSION,
    PDF_ANNOT_IT_STAMP_IMAGE, PDF_ANNOT_IT_STAMP_SNAPSHOT, PDF_ANNOT_IT_UNKNOWN, PDF_ANNOT_LE_BUTT,
    PDF_ANNOT_LE_CIRCLE, PDF_ANNOT_LE_CLOSED_ARROW, PDF_ANNOT_LE_DIAMOND, PDF_ANNOT_LE_NONE,
    PDF_ANNOT_LE_OPEN_ARROW, PDF_ANNOT_LE_R_CLOSED_ARROW, PDF_ANNOT_LE_R_OPEN_ARROW, PDF_ANNOT_LE_SLASH,
    PDF_ANNOT_LE_SQUARE, PDF_ANNOT_LINE, PDF_ANNOT_LINK, PDF_ANNOT_MOVIE, PDF_ANNOT_POLYGON, PDF_ANNOT_POLY_LINE,
    PDF_ANNOT_POPUP, PDF_ANNOT_PRINTER_MARK, PDF_ANNOT_PROJECTION, PDF_ANNOT_Q_CENTER, PDF_ANNOT_Q_LEFT,
    PDF_ANNOT_Q_RIGHT, PDF_ANNOT_REDACT, PDF_ANNOT_RICH_MEDIA, PDF_ANNOT_SCREEN, PDF_ANNOT_SOUND, PDF_ANNOT_SQUARE,
    PDF_ANNOT_SQUIGGLY, PDF_ANNOT_STAMP, PDF_ANNOT_STRIKE_OUT, PDF_ANNOT_TEXT, PDF_ANNOT_TRAP_NET,
    PDF_ANNOT_UNDERLINE, PDF_ANNOT_UNKNOWN, PDF_ANNOT_WATERMARK, PDF_ANNOT_WIDGET, PDF_REDACT_IMAGE_NONE,
    PDF_REDACT_IMAGE_PIXELS, PDF_REDACT_IMAGE_REMOVE, PDF_REDACT_IMAGE_REMOVE_UNLESS_INVISIBLE,
    PDF_REDACT_LINE_ART_NONE, PDF_REDACT_LINE_ART_REMOVE_IF_COVERED, PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
    PDF_REDACT_TEXT_NONE, PDF_REDACT_TEXT_REMOVE, PDF_REDACT_TEXT_REMOVE_INVISIBLE, PDF_WIDGET_TYPE_BUTTON,
    PDF_WIDGET_TYPE_CHECKBOX, PDF_WIDGET_TYPE_COMBOBOX, PDF_WIDGET_TYPE_LISTBOX, PDF_WIDGET_TYPE_RADIOBUTTON,
    PDF_WIDGET_TYPE_SIGNATURE, PDF_WIDGET_TYPE_TEXT, PDF_WIDGET_TYPE_UNKNOWN, TEXTFLAGS_BLOCKS, TEXTFLAGS_DICT,
    TEXTFLAGS_HTML, TEXTFLAGS_RAWDICT, TEXTFLAGS_SEARCH, TEXTFLAGS_TEXT, TEXTFLAGS_WORDS, TEXTFLAGS_XHTML,
    TEXTFLAGS_XML, VersionFitz,
)
from ._geometry import (  # noqa: F401
    Point, Rect, Quad, Matrix,
)
from ._pixmap import (  # noqa: F401
    Pixmap,
)
from ._tools import (  # noqa: F401
    _Tools, TOOLS, get_tessdata, get_text_length, paper_rect, get_pdf_str,
)
from ._document import (  # noqa: F401
    _META, _PAGE_CACHE, open, _read, _head, _empty_pdf, Document, _ESCAPED_NAME, _bytes_may_have_annots,
)
from ._pool import (  # noqa: F401
    _COST, _WORTH_STARTING, _BATCH_SECONDS, _BOOT, _worker_count, _Pool, warm, _close_pool, _parallel,
    _share, _annots_area, _is_rect_list, _run_job,
)
from ._page import (  # noqa: F401
    _PDFIUM_MARK, _join_surrogates, _HYPHENS, _WORD, _LINE, _SMALL_MARKS, _NL, _shown_rect, _OcrText, Page,
)
from ._annot import (  # noqa: F401
    _PDFIUM_SUBTYPES, _ANNOT_NAMES, _annot_string, _annot_color, Annot,
)


def __getattr__(name):                                   # Font and TextWriter come from fonts.py when first used
    if name in ("Font", "TextWriter"):
        from . import fonts
        return getattr(fonts, name)
    if name == "Widget":
        from .forms import Widget
        return Widget
    if name == "_POOL":                                  # the worker pool as it is now (it lives in _pool.py)
        from . import _pool
        return _pool._POOL
    raise AttributeError(name)


# Pickles (worker results, anything an app stores) and reprs keep naming the classes dahon.X, as before the split.
for _cls in (FileDataError, Point, Rect, Quad, Matrix, Pixmap, _Tools, Document, _Pool, _OcrText, Page, Annot):
    _cls.__module__ = __name__
del _cls
