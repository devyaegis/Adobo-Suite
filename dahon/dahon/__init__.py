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
"""
from __future__ import annotations

import builtins
import ctypes
import os
import re
import sys
from collections import OrderedDict

import pypdfium2 as _pdfium
import pypdfium2.raw as _raw

__all__ = ["open", "Document", "Page", "Annot", "Rect", "Quad", "Point", "Matrix", "Pixmap", "FileDataError",
           "TEXT_PRESERVE_LIGATURES", "TEXT_PRESERVE_WHITESPACE", "TEXT_PRESERVE_IMAGES", "TEXT_INHIBIT_SPACES",
           "TEXT_DEHYPHENATE", "TEXT_PRESERVE_SPANS", "TEXT_MEDIABOX_CLIP"]
VersionBind = "dahon 0.2"

# PyMuPDF's flag values, so existing flag expressions keep working
TEXT_PRESERVE_LIGATURES = 1
TEXT_PRESERVE_WHITESPACE = 2
TEXT_PRESERVE_IMAGES = 4
TEXT_INHIBIT_SPACES = 8
TEXT_DEHYPHENATE = 16
TEXT_PRESERVE_SPANS = 32
TEXT_MEDIABOX_CLIP = 64


class FileDataError(RuntimeError):
    """The file isn't a PDF Dahon can read (damaged, encrypted without a password, not a PDF)."""


# ------------------------------------------------------------------ geometry
class Point:
    __slots__ = ("x", "y")

    def __init__(self, x=0.0, y=0.0):
        if not isinstance(x, (int, float)):          # Point((x, y)) or Point(other_point)
            x, y = (x.x, x.y) if hasattr(x, "x") else (x[0], x[1])
        self.x, self.y = float(x), float(y)

    def __iter__(self):
        return iter((self.x, self.y))

    def __getitem__(self, i):
        return (self.x, self.y)[i]

    def __len__(self):
        return 2

    def __eq__(self, o):
        return tuple(self) == tuple(o)

    def __mul__(self, m):
        """The point moved by a Matrix (PyMuPDF: point * matrix)."""
        m = Matrix(m)
        return Point(self.x * m.a + self.y * m.c + m.e, self.x * m.b + self.y * m.d + m.f)

    def __add__(self, o):
        return Point(self.x + o[0], self.y + o[1])

    def __sub__(self, o):
        return Point(self.x - o[0], self.y - o[1])

    def __repr__(self):
        return f"Point({self.x:g}, {self.y:g})"


_PDFIUM_MARK = chr(0xFFFE)                       # how FPDFText_GetText shows PDFium's own marks (0, 2)


def _join_surrogates(chars: list) -> list:
    """PDFium gives a character beyond U+FFFF (𝑥, an emoji) as two UTF-16 halves at two indices: one character
    again, over both boxes (a half left alone, which can't be written out, is dropped)."""
    out, i, n = [], 0, len(chars)
    while i < n:
        c = chars[i]
        code = ord(c[0]) if len(c[0]) == 1 else 0
        if 0xD800 <= code <= 0xDBFF and i + 1 < n and len(chars[i + 1][0]) == 1 \
                and 0xDC00 <= ord(chars[i + 1][0]) <= 0xDFFF:
            d = chars[i + 1]
            ch = chr(0x10000 + ((code - 0xD800) << 10) + (ord(d[0]) - 0xDC00))
            boxes = [b for b in (c, d) if b[1] is not None]
            if boxes:
                out.append((ch, min(b[1] for b in boxes), min(b[2] for b in boxes), max(b[3] for b in boxes),
                            max(b[4] for b in boxes), c[5] or d[5]))
            else:
                out.append((ch, None, None, None, None, c[5]))
            i += 2
            continue
        if 0xD800 <= code <= 0xDFFF:
            i += 1
            continue
        out.append(c)
        i += 1
    return out


class Rect:
    __slots__ = ("x0", "y0", "x1", "y1")

    def __init__(self, *a):
        if len(a) == 1:
            a = tuple(a[0])
        if len(a) == 2:                               # Rect(top_left, bottom_right)
            a = (a[0][0], a[0][1], a[1][0], a[1][1])
        if len(a) not in (0, 4):
            raise ValueError("Rect needs 4 numbers")
        self.x0, self.y0, self.x1, self.y1 = (float(v) for v in (a or (0, 0, 0, 0)))

    width = property(lambda s: max(0.0, s.x1 - s.x0))
    height = property(lambda s: max(0.0, s.y1 - s.y0))
    tl = top_left = property(lambda s: Point(s.x0, s.y0))
    br = bottom_right = property(lambda s: Point(s.x1, s.y1))
    is_empty = property(lambda s: s.x0 >= s.x1 or s.y0 >= s.y1)

    def __iter__(self):
        return iter((self.x0, self.y0, self.x1, self.y1))

    def __getitem__(self, i):
        return tuple(self)[i]

    def __len__(self):
        return 4

    def __eq__(self, o):
        try:
            return tuple(self) == tuple(o)
        except TypeError:
            return False

    def __add__(self, o):
        """Rect + (dx0, dy0, dx1, dy1) moves each edge; Rect + number moves all four (PyMuPDF semantics)."""
        o = (o,) * 4 if isinstance(o, (int, float)) else tuple(o)
        return Rect(*(a + b for a, b in zip(self, o)))

    def __or__(self, o):                              # union
        if self.is_empty:
            return Rect(o)
        o = Rect(o)
        if o.is_empty:
            return Rect(self)
        return Rect(min(self.x0, o.x0), min(self.y0, o.y0), max(self.x1, o.x1), max(self.y1, o.y1))

    def __and__(self, o):                             # intersection
        o = Rect(o)
        r = Rect(max(self.x0, o.x0), max(self.y0, o.y0), min(self.x1, o.x1), min(self.y1, o.y1))
        return r if not r.is_empty else Rect()

    def __mul__(self, m):
        """The smallest rect around this one moved by a Matrix (PyMuPDF: rect * matrix)."""
        if isinstance(m, (int, float)):
            return Rect(self.x0 * m, self.y0 * m, self.x1 * m, self.y1 * m)
        pts = [Point(x, y) * m for x in (self.x0, self.x1) for y in (self.y0, self.y1)]
        return Rect(min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts))

    def normalize(self) -> "Rect":
        self.x0, self.x1 = min(self.x0, self.x1), max(self.x0, self.x1)
        self.y0, self.y1 = min(self.y0, self.y1), max(self.y0, self.y1)
        return self

    def intersects(self, o) -> bool:
        return not (self & o).is_empty

    def contains(self, o) -> bool:
        if len(o) == 2:
            return self.x0 <= o[0] <= self.x1 and self.y0 <= o[1] <= self.y1
        o = Rect(o)
        return self.x0 <= o.x0 and self.y0 <= o.y0 and o.x1 <= self.x1 and o.y1 <= self.y1

    __contains__ = contains

    def __repr__(self):
        return "Rect(%g, %g, %g, %g)" % tuple(self)


class Quad:
    """Four points (upper left, upper right, lower left, lower right), as in a highlight's QuadPoints."""

    def __init__(self, *pts):
        if len(pts) == 1:
            pts = tuple(pts[0])
        if len(pts) == 4 and all(isinstance(v, (int, float)) for v in pts):   # Quad(rect-like numbers)
            r = Rect(*pts)
            pts = (r.tl, (r.x1, r.y0), (r.x0, r.y1), r.br)
        self.ul, self.ur, self.ll, self.lr = (Point(p) for p in pts)

    @property
    def rect(self) -> Rect:
        xs = [p.x for p in (self.ul, self.ur, self.ll, self.lr)]
        ys = [p.y for p in (self.ul, self.ur, self.ll, self.lr)]
        return Rect(min(xs), min(ys), max(xs), max(ys))

    def __iter__(self):
        return iter((self.ul, self.ur, self.ll, self.lr))

    def __repr__(self):
        return f"Quad({self.ul!r}, {self.ur!r}, {self.ll!r}, {self.lr!r})"


class Matrix:
    """PyMuPDF's Matrix, for what Dahon draws: Matrix(s, s) (a scale) or Matrix(a, b, c, d, e, f)."""
    __slots__ = ("a", "b", "c", "d", "e", "f")

    def __init__(self, *v):
        if len(v) == 1:
            v = tuple(v[0])
        if len(v) == 2:
            v = (v[0], 0.0, 0.0, v[1], 0.0, 0.0)
        if len(v) != 6:
            raise ValueError("Matrix needs 2 or 6 numbers")
        self.a, self.b, self.c, self.d, self.e, self.f = (float(x) for x in v)

    def __iter__(self):
        return iter((self.a, self.b, self.c, self.d, self.e, self.f))

    def __getitem__(self, i):
        return tuple(self)[i]

    def __mul__(self, m):
        """self, then m (PyMuPDF's order)."""
        m = Matrix(m)
        return Matrix(self.a * m.a + self.b * m.c, self.a * m.b + self.b * m.d,
                      self.c * m.a + self.d * m.c, self.c * m.b + self.d * m.d,
                      self.e * m.a + self.f * m.c + m.e, self.e * m.b + self.f * m.d + m.f)

    def __invert__(self):
        det = self.a * self.d - self.b * self.c
        if not det:
            return Matrix(0, 0, 0, 0, 0, 0)
        a, b, c, d = self.d / det, -self.b / det, -self.c / det, self.a / det
        return Matrix(a, b, c, d, -(self.e * a + self.f * c), -(self.e * b + self.f * d))

    def __eq__(self, o):
        try:
            return all(abs(x - y) < 1e-9 for x, y in zip(self, Matrix(o)))
        except (TypeError, ValueError):
            return False

    def __repr__(self):
        return "Matrix(%g, %g, %g, %g, %g, %g)" % tuple(self)


class Pixmap:
    """A drawn page: `samples` (RGB, or RGBA with straight alpha), width, height, stride, n (3 or 4), and
    x, y: where it sits on the whole-page image (non-zero for a clip). Like PyMuPDF's Pixmap, for those parts."""

    def __init__(self, width, height, stride, n, samples, x=0, y=0, alpha=False):
        self.width, self.height, self.stride, self.n = width, height, stride, n
        self.samples, self.x, self.y, self.alpha = samples, x, y, bool(alpha)
        self.premultiplied = False                     # PyMuPDF's are; Dahon's alpha is straight

    w = property(lambda s: s.width)
    h = property(lambda s: s.height)
    irect = property(lambda s: (s.x, s.y, s.x + s.width, s.y + s.height))
    samples_mv = property(lambda s: memoryview(s.samples))

    def pixel(self, x: int, y: int) -> tuple:
        o = y * self.stride + x * self.n
        return tuple(self.samples[o:o + self.n])

    def tobytes(self, output: str = "png") -> bytes:
        """The image as a PNG (the only format Dahon writes)."""
        import struct
        import zlib
        if output.lower() != "png":
            raise ValueError("Dahon writes PNG only")
        row = self.width * self.n
        raw = b"".join(b"\x00" + self.samples[y * self.stride:y * self.stride + row] for y in range(self.height))

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        head = struct.pack(">IIBBBBB", self.width, self.height, 8, 6 if self.alpha else 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")

    def save(self, path: str, output: str = "png"):
        with builtins.open(path, "wb") as f:
            f.write(self.tobytes(output))

    def __repr__(self):
        return f"Pixmap({self.width} x {self.height}, {'RGBA' if self.alpha else 'RGB'})"


# ------------------------------------------------------------------ documents
_META = {"Title": "title", "Author": "author", "Subject": "subject", "Keywords": "keywords", "Creator": "creator",
         "Producer": "producer", "CreationDate": "creationDate", "ModDate": "modDate"}
_PAGE_CACHE = 8          # pages kept loaded per document (PyMuPDF-style code often asks for the same page twice)


def open(filename=None, stream=None, filetype=None, password=None) -> "Document":   # noqa: A001 - PyMuPDF's name
    """Open a PDF from a path or from bytes: open("a.pdf"), open(stream=data), open(None, data, "pdf")."""
    return Document(filename, stream, filetype, password)


PDF_ENCRYPT_KEEP, PDF_ENCRYPT_NONE, PDF_ENCRYPT_RC4_40, PDF_ENCRYPT_RC4_128 = 0, 1, 2, 3
PDF_ENCRYPT_AES_128, PDF_ENCRYPT_AES_256 = 4, 5
PDF_PERM_PRINT, PDF_PERM_MODIFY, PDF_PERM_COPY, PDF_PERM_ANNOTATE = 4, 8, 16, 32
PDF_PERM_FORM, PDF_PERM_ACCESSIBILITY, PDF_PERM_ASSEMBLE, PDF_PERM_PRINT_HQ = 256, 512, 1024, 2048
TEXT_ALIGN_LEFT, TEXT_ALIGN_CENTER, TEXT_ALIGN_RIGHT, TEXT_ALIGN_JUSTIFY = 0, 1, 2, 3
# annotation, link, form field, redaction and text-flag numbers: PyMuPDF's, so existing code keeps working
LINK_FLAG_B_VALID = 8
LINK_FLAG_FIT_H = 16
LINK_FLAG_FIT_V = 32
LINK_FLAG_L_VALID = 1
LINK_FLAG_R_IS_ZOOM = 64
LINK_FLAG_R_VALID = 4
LINK_FLAG_T_VALID = 2
LINK_GOTO = 1
LINK_GOTOR = 5
LINK_LAUNCH = 3
LINK_NAMED = 4
LINK_NONE = 0
LINK_URI = 2
PDF_ANNOT_3D = 26
PDF_ANNOT_CARET = 14
PDF_ANNOT_CIRCLE = 5
PDF_ANNOT_FILE_ATTACHMENT = 17
PDF_ANNOT_FREE_TEXT = 2
PDF_ANNOT_HIGHLIGHT = 8
PDF_ANNOT_INK = 15
PDF_ANNOT_IS_HIDDEN = 2
PDF_ANNOT_IS_INVISIBLE = 1
PDF_ANNOT_IS_LOCKED = 128
PDF_ANNOT_IS_LOCKED_CONTENTS = 512
PDF_ANNOT_IS_NO_ROTATE = 16
PDF_ANNOT_IS_NO_VIEW = 32
PDF_ANNOT_IS_NO_ZOOM = 8
PDF_ANNOT_IS_PRINT = 4
PDF_ANNOT_IS_READ_ONLY = 64
PDF_ANNOT_IS_TOGGLE_NO_VIEW = 256
PDF_ANNOT_IT_DEFAULT = 0
PDF_ANNOT_IT_FREETEXT_CALLOUT = 1
PDF_ANNOT_IT_FREETEXT_TYPEWRITER = 2
PDF_ANNOT_IT_LINE_ARROW = 3
PDF_ANNOT_IT_LINE_DIMENSION = 4
PDF_ANNOT_IT_POLYGON_CLOUD = 6
PDF_ANNOT_IT_POLYGON_DIMENSION = 7
PDF_ANNOT_IT_POLYLINE_DIMENSION = 5
PDF_ANNOT_IT_STAMP_IMAGE = 8
PDF_ANNOT_IT_STAMP_SNAPSHOT = 9
PDF_ANNOT_IT_UNKNOWN = 255
PDF_ANNOT_LE_BUTT = 6
PDF_ANNOT_LE_CIRCLE = 2
PDF_ANNOT_LE_CLOSED_ARROW = 5
PDF_ANNOT_LE_DIAMOND = 3
PDF_ANNOT_LE_NONE = 0
PDF_ANNOT_LE_OPEN_ARROW = 4
PDF_ANNOT_LE_R_CLOSED_ARROW = 8
PDF_ANNOT_LE_R_OPEN_ARROW = 7
PDF_ANNOT_LE_SLASH = 9
PDF_ANNOT_LE_SQUARE = 1
PDF_ANNOT_LINE = 3
PDF_ANNOT_LINK = 1
PDF_ANNOT_MOVIE = 19
PDF_ANNOT_POLYGON = 6
PDF_ANNOT_POLY_LINE = 7
PDF_ANNOT_POPUP = 16
PDF_ANNOT_PRINTER_MARK = 23
PDF_ANNOT_PROJECTION = 27
PDF_ANNOT_Q_CENTER = 1
PDF_ANNOT_Q_LEFT = 0
PDF_ANNOT_Q_RIGHT = 2
PDF_ANNOT_REDACT = 12
PDF_ANNOT_RICH_MEDIA = 20
PDF_ANNOT_SCREEN = 22
PDF_ANNOT_SOUND = 18
PDF_ANNOT_SQUARE = 4
PDF_ANNOT_SQUIGGLY = 10
PDF_ANNOT_STAMP = 13
PDF_ANNOT_STRIKE_OUT = 11
PDF_ANNOT_TEXT = 0
PDF_ANNOT_TRAP_NET = 24
PDF_ANNOT_UNDERLINE = 9
PDF_ANNOT_UNKNOWN = -1
PDF_ANNOT_WATERMARK = 25
PDF_ANNOT_WIDGET = 21
PDF_REDACT_IMAGE_NONE = 0
PDF_REDACT_IMAGE_PIXELS = 2
PDF_REDACT_IMAGE_REMOVE = 1
PDF_REDACT_IMAGE_REMOVE_UNLESS_INVISIBLE = 3
PDF_REDACT_LINE_ART_NONE = 0
PDF_REDACT_LINE_ART_REMOVE_IF_COVERED = 1
PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED = 2
PDF_REDACT_TEXT_NONE = 1
PDF_REDACT_TEXT_REMOVE = 0
PDF_REDACT_TEXT_REMOVE_INVISIBLE = 2
PDF_WIDGET_TYPE_BUTTON = 1
PDF_WIDGET_TYPE_CHECKBOX = 2
PDF_WIDGET_TYPE_COMBOBOX = 3
PDF_WIDGET_TYPE_LISTBOX = 4
PDF_WIDGET_TYPE_RADIOBUTTON = 5
PDF_WIDGET_TYPE_SIGNATURE = 6
PDF_WIDGET_TYPE_TEXT = 7
PDF_WIDGET_TYPE_UNKNOWN = 0
TEXTFLAGS_BLOCKS = 195
TEXTFLAGS_DICT = 199
TEXTFLAGS_HTML = 199
TEXTFLAGS_RAWDICT = 199
TEXTFLAGS_SEARCH = 210
TEXTFLAGS_TEXT = 195
TEXTFLAGS_WORDS = 195
TEXTFLAGS_XHTML = 199
TEXTFLAGS_XML = 195
VersionFitz = "PDFium " + str(getattr(getattr(_pdfium, "PDFIUM_INFO", None), "build", "")) + " + pikepdf"


class _Tools:
    """PyMuPDF's TOOLS, for the settings code may change: nothing to set for PDFium (accepted and ignored)."""
    store_maxsize = 0

    def mupdf_display_errors(self, *_a, **_k):
        return False

    def set_icc(self, *_a, **_k):
        return None

    def __getattr__(self, name):
        return lambda *_a, **_k: None


TOOLS = _Tools()


def get_tessdata(*_a, **_k) -> str | None:
    """Tesseract's language folder (Dahon runs the Tesseract program; see dahon.ocr)."""
    from .ocr import tessdata_dir
    return tessdata_dir()


def __getattr__(name):                                   # Font and TextWriter come from fonts.py when first used
    if name in ("Font", "TextWriter"):
        from . import fonts
        return getattr(fonts, name)
    if name == "Widget":
        from .forms import Widget
        return Widget
    raise AttributeError(name)


def _read(path) -> bytes:
    with builtins.open(path, "rb") as f:
        return f.read()


def _head(path) -> bytes:
    with builtins.open(path, "rb") as f:
        return f.read(16)


def _empty_pdf() -> bytes:
    import io

    import pikepdf
    buf = io.BytesIO()
    pikepdf.new().save(buf)
    return buf.getvalue()


def get_text_length(text: str, fontname: str = "helv", fontsize: float = 11, **_ignored) -> float:
    """Width in points of `text` in a standard font (PyMuPDF's call)."""
    from .pages import text_length
    return text_length(text, fontname, fontsize)


def paper_rect(name: str = "a4") -> "Rect":
    from .pages import paper_rect as _paper
    return _paper(name)


def get_pdf_str(s: str) -> str:
    """`s` as PDF string source (for xref_set_key): (literal) when it fits Latin-1, else <FEFF...> UTF-16 hex."""
    try:
        s.encode("latin-1")
    except UnicodeEncodeError:
        return "<FEFF" + s.encode("utf-16-be").hex().upper() + ">"
    out = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    out = out.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return "(" + out + ")"


class Document:
    def __init__(self, filename=None, stream=None, filetype=None, password=None):
        if filename is not None and not isinstance(filename, (str, os.PathLike)) and stream is None:
            filename, stream = None, filename                     # open(bytes)
        blank = filename is None and stream is None
        if blank:                                                  # open(): a new, empty document
            stream = _empty_pdf()
        src = bytes(stream) if stream is not None else os.fspath(filename)
        if stream is None and not os.path.isfile(src):
            raise FileNotFoundError(f"no such file: '{src}'")
        self.is_pdf, self._image = True, None
        head = src[:16] if isinstance(src, bytes) else _head(src)
        from .pages import is_picture
        if is_picture(head):                           # a picture (PNG, JPEG, TIFF, BMP, GIF, WebP): a page a frame
            from .pages import image_pdf
            self._image = src if isinstance(src, bytes) else _read(src)
            src, self.is_pdf = image_pdf(self._image), False
        elif head[:4] == b"PK\x03\x04":                  # a zip: a comic book (CBZ), or an EPUB / XPS book
            from .pages import zip_pdf
            src, self.is_pdf = zip_pdf(src if isinstance(src, bytes) else _read(src)), False
        self.needs_pass = False
        try:
            # (PDFium won't open a document without pages: a new one has none until new_page)
            self._pdfium = None if blank else self._open_pdfium(src, password)
        except _pdfium.PdfiumError as e:
            if getattr(e, "err_code", None) == _raw.FPDF_ERR_PASSWORD and not password:
                self._pdfium, self.needs_pass = None, True           # locked: authenticate(password) opens it
            else:
                raise FileDataError(f"cannot open {'document' if stream is not None else src!r}: {e}") from e
        self._src, self._password = src, password                # for worker processes
        self._keep_pw = password or None                         # saving keeps the password it was opened with
        self.is_encrypted = bool(self.needs_pass or password)
        self.name = "" if stream is not None or filename is None else os.path.abspath(os.fspath(filename))
        self._cache: OrderedDict[int, Page] = OrderedDict()
        self.is_closed = False
        self._ed = None                  # the editable (pikepdf) side, made on the first edit (see edit.py)
        self._stale = False              # edited since PDFium last opened it
        self._gen = 0                    # bumps each time PDFium reopens the edited document
        import weakref
        self._pages = weakref.WeakSet()  # every Page handed out: they forget what they read when it changes

    @staticmethod
    def _open_pdfium(src, password):
        pdf = _pdfium.PdfDocument(src, password=password)
        if _raw.FPDF_GetFormType(pdf.raw) != _raw.FORMTYPE_NONE:
            pdf.init_forms()                           # form fields are drawn by PDFium's form layer, which must
        return pdf                                     # exist before any page is loaded

    def authenticate(self, password: str) -> int:
        """Open a locked document with its password: non-zero if the password was right (PyMuPDF's call)."""
        if not self.needs_pass:
            return 1
        try:
            self._pdfium = self._open_pdfium(self._src, password)
        except _pdfium.PdfiumError:
            return 0
        self._password = self._keep_pw = password
        self.needs_pass = False
        return 2

    @property
    def _pdf(self):
        """PDFium's document, reopened from the edited state first if there were edits."""
        if self._stale:
            self._sync()
        if self._pdfium is None:
            raise ValueError("document is locked: authenticate(password) first" if self.needs_pass else
                             "document has no pages")
        return self._pdfium

    # -- editing (see edit.py)
    def _editable(self):
        if self._ed is None:
            from .edit import Editable
            self._ed = Editable(self)
        return self._ed

    def _edited(self):
        self._stale = True

    def _sync(self):
        data = self._ed.tobytes()
        for p in list(self._pages):
            p._close()
        self._cache.clear()
        old = self._pdfium
        self._pdfium = self._open_pdfium(data, None)   # the edited state is already decrypted
        if old is not None:
            old.close()
        self._src, self._password = data, None
        self._gen += 1
        self._stale = False

    @property
    def is_dirty(self) -> bool:
        return self._ed is not None

    def tobytes(self, encryption: int = 1, user_pw: str = "", owner_pw: str = "", permissions: int = -1,
                use_objstms: int = 0, garbage: int = 0, **_ignored) -> bytes:
        """The document as PDF bytes (PyMuPDF's call): the edited state, or the bytes it was opened from.
        As in PyMuPDF, the default (PDF_ENCRYPT_NONE) writes it without a password; PDF_ENCRYPT_KEEP keeps the one
        it was opened with; PDF_ENCRYPT_AES_256 (etc.) with user_pw / owner_pw / permissions sets a new one.
        use_objstms=1 packs objects (smaller files)."""
        # garbage=0 (an undo snapshot): every object keeps its number, and objects nothing uses any more stay in.
        # garbage >= 1 (and every save to disk): those are dropped (removed text and pictures with them), and the
        # objects renumbered, as PyMuPDF does
        plain = encryption in (PDF_ENCRYPT_KEEP, PDF_ENCRYPT_NONE) and not use_objstms and not garbage and             not (encryption == PDF_ENCRYPT_KEEP and self._keep_pw)
        if plain and self._ed is None and not self.is_encrypted:
            return _read(self._src) if not isinstance(self._src, bytes) else self._src
        if plain and self._ed is not None and (self._stale or self._gen or not self.is_encrypted):
            # the edited state, written once: the same bytes PDFium reopens from (an edit, then an undo snapshot,
            # then drawing costs one write, not two); it is kept without a password
            if self._stale:
                self._sync()
            return self._src if isinstance(self._src, bytes) else _read(self._src)
        from .pages import to_bytes
        return to_bytes(self, encryption=encryption, user_pw=user_pw, owner_pw=owner_pw, permissions=permissions,
                        use_objstms=use_objstms)

    def save(self, path, **kwargs):
        """Write the document to a file. Always compacted (garbage >= 1): what was removed (redacted text, old
        pictures) never stays in a saved file."""
        kwargs["garbage"] = max(1, int(kwargs.get("garbage") or 0))
        data = self.tobytes(**kwargs)
        with builtins.open(path, "wb") as f:
            f.write(data)

    def convert_to_pdf(self, *_args, **_kw) -> bytes:
        """The document as PDF bytes (a picture becomes a one-page PDF)."""
        return self.tobytes()

    # -- pages: reorder, delete, copy, insert (see pages.py)
    def select(self, order):
        from .pages import select
        select(self, list(order))

    def delete_pages(self, *args, **kw):
        from .pages import delete_pages
        delete_pages(self, *args, **kw)

    def delete_page(self, pno: int = -1):
        self.delete_pages([pno])

    def fullcopy_page(self, pno: int, to: int = -1):
        from .pages import copy_page
        copy_page(self, pno, to)

    copy_page = fullcopy_page

    def move_page(self, pno: int, to: int = -1):
        from .pages import move_page
        move_page(self, pno, to)

    def new_page(self, pno: int = -1, width: float = 595, height: float = 842) -> "Page":
        from .pages import new_page
        return self[new_page(self, pno, width, height)]

    def insert_page(self, pno: int = -1, text=None, fontsize: float = 11, width: float = 595, height: float = 842,
                    fontname: str = "helv", fontfile=None, color=None) -> int:
        """A new page, with `text` from (50, 72) as PyMuPDF writes it. Returns the number of lines written."""
        page = self.new_page(pno, width, height)
        if not text:
            return 0
        return page.insert_text((50, 72), text, fontsize=fontsize, fontname=fontname, fontfile=fontfile, color=color)

    def set_toc(self, toc: list, collapse: int = 1) -> int:
        """Replace the outline with [[level, title, page number (from 1; -1 for none)], ...] (see pages.set_toc)."""
        from .pages import set_toc
        return set_toc(self, toc, collapse)

    def insert_pdf(self, docsrc, from_page: int = -1, to_page: int = -1, start_at: int = -1, rotate: int = -1,
                   **kw):
        from .pages import insert_pdf
        insert_pdf(self, docsrc, from_page, to_page, start_at, rotate, **kw)

    def insert_file(self, infile, from_page: int = -1, to_page: int = -1, start_at: int = -1, **kw):
        src = infile if isinstance(infile, Document) else open(infile)
        self.insert_pdf(src, from_page, to_page, start_at, **kw)

    def rewrite_images(self, dpi_threshold=None, dpi_target=0, quality=0, lossy=True, lossless=True, **kw) -> int:
        """Smaller pictures: those shown above dpi_threshold resampled to dpi_target (see images.py)."""
        from .images import rewrite_images
        return rewrite_images(self, dpi_threshold, dpi_target, quality, lossy, lossless, **kw)

    def set_metadata(self, meta: dict):
        from .pages import set_metadata
        set_metadata(self, meta)

    def bake(self, annots: bool = True, widgets: bool = True):
        from .pages import bake
        bake(self, annots, widgets)

    def get_toc(self, simple: bool = True) -> list:
        """The outline: [[level, title, page number (from 1, -1 if none)], ...]."""
        out = []
        for item in self._pdf.get_toc():
            dest = item.get_dest()
            idx = dest.get_index() if dest is not None else None
            out.append([item.level + 1, item.get_title(), (idx + 1) if idx is not None else -1])
        return out

    def xref_stream(self, xref: int) -> bytes:
        return bytes(self._xref(xref).read_bytes())

    def update_stream(self, xref: int, data: bytes, **_ignored):
        self._xref(xref).write(bytes(data))
        self._edited()

    def xref_length(self) -> int:
        return len(self._editable().pdf.objects) + 1

    # -- PyMuPDF surface
    page_count = property(lambda s: 0 if s.needs_pass or (s._pdfium is None and not s._stale) else len(s._pdf))

    @property
    def metadata(self) -> dict:
        if self.needs_pass:
            return {}
        raw = self._pdf.get_metadata_dict(skip_empty=False)
        v = self._pdf.get_version()
        out = {"format": "PDF %.1f" % (v / 10) if v else "PDF", "encryption": "Standard" if self._keep_pw else None,
               "trapped": ""}
        out.update({_META[k]: (raw.get(k) or "") for k in _META})
        return out

    def __len__(self):
        return self.page_count

    def __getitem__(self, i: int) -> "Page":
        n = self.page_count
        if i < 0:
            i += n
        if not 0 <= i < n:
            raise IndexError("page not in document")
        page = self._cache.pop(i, None) or Page(self, i)
        self._pages.add(page)
        self._cache[i] = page                                     # most recently used last
        while len(self._cache) > _PAGE_CACHE:
            self._cache.popitem(last=False)                       # pages still referenced elsewhere stay usable
        return page

    def load_page(self, i: int = 0) -> "Page":
        return self[i]

    def __iter__(self):
        for i in range(self.page_count):
            yield self[i]

    def pages(self, start=0, stop=None, step=1):
        for i in range(*slice(start, stop, step).indices(self.page_count)):
            yield self[i]

    # -- whole-document jobs (Dahon's own; PyMuPDF code can use them when present: hasattr(doc, "get_texts"))
    def get_texts(self, option: str = "text", flags: int | None = None, sort: bool = False, pages=None,
                  clips=None) -> list:
        """[page.get_text(option, flags=flags, sort=sort, clip=clip) for each page], shared with worker processes for
        long documents. The result is exactly what the page-by-page loop gives. `clips`: one clip per page (in the
        order of `pages`), or None; a clip may also be a list of rects, whose results are joined."""
        pages = list(range(self.page_count) if pages is None else pages)
        clipmap = None
        if clips is not None:
            clipmap = {}
            for p, c in zip(pages, clips):
                clipmap[p] = (None if c is None else [tuple(r) for r in c] if _is_rect_list(c) else tuple(c))
        job = ("text", option, flags, sort, clipmap)
        res = _parallel(self, job, pages)
        if res is None:
            res = _run_job(self, job, pages)
        return res

    def get_annots(self, pages=None, near_words: bool = False, sort: bool = True) -> list:
        """[list(page.annots()) for each page], shared with worker processes for long documents. Each annotation
        is a snapshot (type, rect, vertices, info, colors); a file that provably has none is answered at once.
        near_words: [(annots, words), ...] instead, where words = page.get_text("words", sort=sort, clip=...) for
        the area the page's annotations cover (3 pt around it), or None on a page without annotations: read in the
        same pass, while the page is loaded anyway."""
        pages = list(range(self.page_count) if pages is None else pages)
        if not self._may_have_annots():
            return [([], None) if near_words else [] for _ in pages]
        job = ("annots", (sort,) if near_words else None)
        res = _parallel(self, job, pages)
        if res is None:
            res = _run_job(self, job, pages)
        for item in res:                              # snapshots: they don't keep their page
            for a in (item[0] if near_words else item):
                a.parent = None
        return res

    def page_size(self, i: int) -> tuple[float, float]:
        """(width, height) of page.rect, without loading the page."""
        s = _raw.FS_SIZEF()
        if _raw.FPDF_GetPageSizeByIndexF(self._pdf.raw, i, s):
            return float(s.width), float(s.height)
        r = self[i].rect
        return r.width, r.height

    def annot_pages(self) -> list[int]:
        """Numbers of the pages that have annotations page.annots() would list (no links, form fields, pop-ups)."""
        pages = list(range(self.page_count))
        if not self._may_have_annots():
            return []
        res = _parallel(self, ("annot_pages",), pages)
        if res is None:
            res = [i for i in pages if self[i]._has_annots()]
        else:
            res = [i for i, has in zip(pages, res) if has]
        return res

    # -- objects by number (PyMuPDF's xref_* calls; the document becomes editable)
    def _xref(self, xref: int):
        return self._editable().pdf.get_object((int(xref), 0))

    def xref_get_key(self, xref: int, key: str) -> tuple[str, str]:
        """(kind, value) of one key of object `xref`, as PyMuPDF gives it ("string", "name", "array", "null", ...)."""
        from .edit import obj_kind
        obj = self._xref(xref)
        node = obj
        for part in key.split("/"):                    # "AP/N" walks into sub-dictionaries
            try:
                node = node.get("/" + part)
            except AttributeError:
                node = None
            if node is None:
                return "null", "null"
        return obj_kind(node)

    def xref_set_key(self, xref: int, key: str, value: str):
        """Set one key of object `xref` from PDF source text ("(text)", "/Name", "[1 2]", "null", "12 0 R")."""
        import re

        import pikepdf
        obj = self._xref(xref)
        *path, last = key.split("/")
        for part in path:
            obj = obj["/" + part]
        value = value.strip()
        if value == "null":
            if ("/" + last) in obj:
                del obj["/" + last]
        elif re.fullmatch(r"\d+\s+0\s+R", value):
            obj["/" + last] = self._xref(int(value.split()[0]))
        else:
            obj["/" + last] = pikepdf.Object.parse(value.encode("latin-1"))
        self._edited()

    def xref_object(self, xref: int, compressed: bool = False, **_ignored) -> str:
        """Object `xref`'s source (its dictionary, for a stream)."""
        obj = self._xref(xref)
        src = obj.unparse(resolved=True) if hasattr(obj, "unparse") else str(obj)
        return src.decode("latin-1") if isinstance(src, bytes) else src

    def _form(self):
        """PDFium's form handle (for drawing form fields), or None when the document has no forms."""
        env = getattr(self._pdf, "formenv", None)
        return env.raw if env is not None else None

    def _may_have_annots(self) -> bool:
        """False only when the file provably has no annotations: no "/Annots" key anywhere in its bytes, and nothing
        that could hide one (compressed object streams, or a name written with #-escapes). Saves loading every page."""
        import mmap
        try:
            if isinstance(self._src, bytes):
                return _bytes_may_have_annots(self._src)
            with builtins.open(self._src, "rb") as f:
                if os.fstat(f.fileno()).st_size == 0:
                    return False
                with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    return _bytes_may_have_annots(data)
        except (OSError, ValueError):
            return True                                # can't tell: look at the pages

    def close(self):
        if not self.is_closed:
            for p in self._cache.values():
                p._close()
            self._cache.clear()
            if self._pdfium is not None:
                self._pdfium.close()
            self.is_closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass

    def __repr__(self):
        return f"Document('{self.name}')" if self.name else "Document(<memory>)"


_ESCAPED_NAME = re.compile(rb"/[!-~]*?#[0-9A-Fa-f]{2}")


def _bytes_may_have_annots(data) -> bool:
    return (data.find(b"/Annots") >= 0 or data.find(b"/ObjStm") >= 0
            or _ESCAPED_NAME.search(data) is not None)


# ------------------------------------------------------------------ worker processes for long documents
# PDFium isn't thread-safe, so long whole-document jobs are shared with worker processes. Each opens the file
# itself and runs the same page code as here, so results are identical.
#
# How the work is shared: the pages are cut into small batches; this process and every worker that is up take
# the next batch whenever they're free. Fast cores do more, slow ones less (laptops mix both), and workers still
# starting up simply join in late, so nothing waits for them. Any batch a worker fails to return (it crashed,
# hung, or answered oddly) is done here instead, so a result is never missing or wrong; only slower.
#
# The workers stay up (a pool) for later jobs, and leave after 10 idle minutes. An app that stays open can start
# them early with dahon.warm(). Nothing runs in workers for short jobs, or in a frozen app.
_COST = {"text": 0.003, "words": 0.0065, "blocks": 0.0035, "dict": 0.012, "annot_pages": 0.0017,
         "annots": 0.0018}  # s per page
_WORTH_STARTING = 0.35    # s of work at least, before starting workers (they take ~0.3 s to come up)
_BATCH_SECONDS = 0.05     # aim for this much work per batch: small enough to balance, big enough to be cheap
# started with -I -S (no site, no environment): it gets exactly the two folders it needs, which is faster
_BOOT = "import sys; sys.path[:0] = sys.argv[1:3]; from dahon._worker import main; main()"
_POOL = None


def _worker_count() -> int:
    if getattr(sys, "frozen", False) or not sys.executable:
        return 0
    env = os.environ.get("DAHON_WORKERS", "")
    # every core but this process's (measured: 7 workers on an 8-thread laptop beat 3 by ~1.8x)
    return int(env) if env.strip().isdigit() else min(max((os.cpu_count() or 2) - 1, 0), 12)


class _Pool:
    def __init__(self, n: int):
        import threading
        self.n = n
        self.lock = threading.Lock()             # one job at a time; a second caller just works alone
        self.procs: list = [None] * n
        self.ready = [threading.Event() for _ in range(n)]
        self.closed = False
        threading.Thread(target=self._spawn, daemon=True).start()   # never makes the caller wait

    def _spawn(self):
        import subprocess
        import threading
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        pkg_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        lib_dir = os.path.dirname(os.path.dirname(os.path.abspath(_pdfium.__file__)))
        for i in range(self.n):
            if self.closed:
                return
            try:
                p = subprocess.Popen([sys.executable, "-I", "-S", "-c", _BOOT, pkg_dir, lib_dir, "serve"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=flags)
            except OSError:
                return
            self.procs[i] = p
            threading.Thread(target=self._await_ready, args=(i, p), daemon=True).start()

    def _await_ready(self, i: int, p):
        try:
            if p.stdout.read(1) == b"R":           # the worker has loaded PDFium and waits for work
                self.ready[i].set()
        except (OSError, ValueError):
            pass

    def usable(self) -> bool:
        return not self.closed and any(p is None or p.poll() is None for p in self.procs)

    def close(self):
        self.closed = True
        for p in self.procs:                      # workers hold nothing worth finishing: stop them now
            if p is not None:
                try:
                    p.kill()
                    p.wait(timeout=2)
                except Exception:  # noqa: BLE001
                    pass


def warm(workers: int | None = None) -> int:
    """Start Dahon's worker processes now, in the background, so a later long-document job doesn't wait for them.
    For apps that stay open; harmless to call again. Returns how many workers are (being) started."""
    global _POOL
    n = _worker_count() if workers is None else max(int(workers), 0)
    if n < 1:
        return 0
    if _POOL is not None and _POOL.usable() and _POOL.n == n:
        return n
    _close_pool()
    _POOL = _Pool(n)
    import atexit
    atexit.register(_close_pool)
    return n


def _close_pool():
    global _POOL
    if _POOL is not None:
        _POOL.close()
        _POOL = None


def _parallel(doc: Document, job: tuple, pages: list[int]):
    """The job's per-page results, shared with worker processes; None to run it here as usual instead."""
    global _POOL
    c = _COST.get(job[1] if job[0] == "text" else job[0], 0.005)
    pool = _POOL
    if pool is not None and not pool.usable():     # its workers left after idling: start again for later
        _close_pool()
        pool = None
    if pool is None:
        if len(pages) * c < _WORTH_STARTING or _worker_count() < 1:
            return None
        # started by a job (not by an app's warm()): one worker per physical core, so starting them doesn't
        # crowd out the job itself; an app that wants every core calls dahon.warm() early
        warm(max(min(_worker_count(), (os.cpu_count() or 2) // 2), 1))
        pool = _POOL
        if pool is None:
            return None
    elif len(pages) * c < 0.02:                     # a couple of pages: not worth even a message
        return None
    if not pool.lock.acquire(blocking=False):
        return None
    try:
        return _share(pool, doc, job, pages, c)
    finally:
        pool.lock.release()


def _share(pool: _Pool, doc: Document, job: tuple, pages: list[int], c: float) -> list:
    import pickle
    import tempfile
    import threading
    import time
    size = max(1, int(_BATCH_SECONDS / c))
    batches = [pages[i:i + size] for i in range(0, len(pages), size)]
    results: list = [None] * len(batches)
    queue = list(range(len(batches)))[::-1]        # pop() takes the next batch, in page order
    qlock = threading.Lock()
    trouble = []

    def take():
        with qlock:
            return queue.pop() if queue else None

    src, tmp = doc._src, None
    if isinstance(src, bytes):                     # opened from memory: workers read one temporary copy
        fd, tmp = tempfile.mkstemp(prefix="dahon-", suffix=".pdf")
        with os.fdopen(fd, "wb") as f:
            f.write(src)
        src = tmp

    def feed(i: int):
        while not pool.ready[i].wait(0.01):        # not up yet: join in later, unless there's nothing left
            with qlock:
                if not queue:
                    return
            if pool.closed:
                return
        p = pool.procs[i]
        while True:
            k = take()
            if k is None:
                return
            try:
                data = pickle.dumps({"src": src, "password": doc._password, "job": job, "pages": batches[k]},
                                    protocol=pickle.HIGHEST_PROTOCOL)
                p.stdin.write(len(data).to_bytes(8, "little") + data)
                p.stdin.flush()
                from dahon._worker import _read
                head = _read(p.stdout, 8)
                body = _read(p.stdout, int.from_bytes(head, "little")) if head else None
                if body is None:
                    raise OSError("a Dahon worker stopped")
                ok, value = pickle.loads(body)
                if not ok or not isinstance(value, list) or len(value) != len(batches[k]):
                    raise ValueError("a Dahon worker answered oddly")
                results[k] = value
            except Exception:  # noqa: BLE001 - this worker is out; its batch gets done here
                trouble.append(i)
                return

    try:
        feeders = [threading.Thread(target=feed, args=(i,), daemon=True) for i in range(pool.n)]
        for t in feeders:
            t.start()
        start = time.perf_counter()
        while True:                                # this process works through batches too
            k = take()
            if k is None:
                break
            results[k] = _run_job(doc, job, batches[k])
        # wait for batches still out with workers, but never long: a slow one is redone here
        deadline = time.perf_counter() + max(5.0, 4 * (time.perf_counter() - start))
        for t in feeders:
            t.join(max(0.0, deadline - time.perf_counter()))
        stuck = any(t.is_alive() for t in feeders)
        done = list(results)                       # a snapshot: a late worker can't change it now
        if not stuck and not trouble:              # workers keep the file open between batches: release it
            try:
                rel = pickle.dumps({"release": True}, protocol=pickle.HIGHEST_PROTOCOL)
                from dahon._worker import _read
                for i, p in enumerate(pool.procs):
                    if p is not None and pool.ready[i].is_set() and p.poll() is None:
                        p.stdin.write(len(rel).to_bytes(8, "little") + rel)
                        p.stdin.flush()
                        head = _read(p.stdout, 8)
                        if not head or _read(p.stdout, int.from_bytes(head, "little")) is None:
                            raise OSError("a Dahon worker stopped")
            except (OSError, ValueError):
                trouble.append(-1)
        for k, r in enumerate(done):
            if r is None:
                done[k] = _run_job(doc, job, batches[k])
        if stuck or trouble:                       # a worker misbehaved: start clean next time
            pool.close()
            if _POOL is pool:
                _close_pool()
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
    out = []
    for r in done:
        out += r
    return out


def _annots_area(anns) -> tuple:
    """The area a page's annotations cover (their rects and quad points), 3 pt around it."""
    xs, ys = [], []
    for a in anns:
        for p in (a.vertices or []):
            xs.append(p[0])
            ys.append(p[1])
        xs += [a.rect[0], a.rect[2]]
        ys += [a.rect[1], a.rect[3]]
    return (min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3)


def _is_rect_list(c) -> bool:
    return isinstance(c, (list, tuple)) and len(c) > 0 and isinstance(c[0], (list, tuple, Rect))


def _run_job(doc: Document, job: tuple, pages: list[int]) -> list:
    if job[0] == "text":
        _, option, flags, sort, clipmap = job
        out = []
        for i in pages:
            clip = clipmap.get(i) if clipmap else None
            if clip is not None and _is_rect_list(clip):
                if option == "dict":
                    raise ValueError("several clips at once work for text, words and blocks, not dict")
                parts = [doc[i].get_text(option, flags=flags, sort=sort, clip=c) for c in clip]
                out.append("".join(parts) if option == "text" else [x for part in parts for x in part])
            else:
                out.append(doc[i].get_text(option, flags=flags, sort=sort, clip=clip))
        return out
    if job[0] == "annot_pages":
        return [doc[i]._has_annots() for i in pages]
    if job[0] == "annots":
        near = job[1]
        out = []
        for i in pages:
            anns = list(doc[i].annots())
            if near is None:
                out.append(anns)
            elif not anns:
                out.append((anns, None))
            else:
                out.append((anns, doc[i].get_text("words", sort=near[0], clip=_annots_area(anns))))
        return out
    raise ValueError(f"unknown job {job[0]!r}")


# ------------------------------------------------------------------ pages
_HYPHENS = "-­‐‑"
_WORD = re.compile(r"[^\s\x00\x02]+\x02?|\x02")      # a word as PDFium's text has it (\x02: hyphen at a line end)
_LINE = re.compile(r"[^\r\n\x02]*\x02|[^\r\n\x02]+")    # a line: up to a line break, or through a line-end hyphen
_SMALL_MARKS = re.compile(r"[^\w]")                    # anything but letters and digits: punctuation boxes are small
_NL = ("\n", None, 0, 0, 0, 0.0)


def _shown_rect(page, r) -> tuple:
    """A rect in PyMuPDF coordinates (the unrotated page) -> where it is on the page as shown (page.rect)."""
    rot = page.rotation
    w, h = page.rect.width, page.rect.height
    uw, uh = (h, w) if rot in (90, 270) else (w, h)

    def pt(x, y):
        if rot == 90:
            return uh - y, x
        if rot == 180:
            return uw - x, uh - y
        if rot == 270:
            return y, uw - x
        return x, y
    (ax, ay), (bx, by) = pt(r[0], r[1]), pt(r[2], r[3])
    return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


class _OcrText:
    """Words recognised on a page (page.get_textpage_ocr), read back with get_text(..., textpage=...)."""

    def __init__(self, page, words):
        self.page, self.words = page, words

    def get(self, option: str, clip=None):
        words = self.words
        if clip is not None:
            r = Rect(clip)
            words = [w for w in words if r.intersects(w[:4])]
        if option == "words":
            return list(words)
        lines, last = [], None
        for w in words:
            key = (w[5], w[6])
            if key != last:
                lines.append([])
                last = key
            lines[-1].append(w[4])
        return "\n".join(" ".join(ln) for ln in lines) + ("\n" if lines else "")


class Page:
    """A page. PDFium only loads it (about 1.5 ms) when something needs it: page.get_label() doesn't."""

    def __init__(self, doc: Document, number: int):
        self.parent, self.number = doc, number
        self._pg = None
        self._tp = None
        self._text = None            # PDFium's text for the page, one character per character index
        self._chars = None           # (with_sizes, [(char, x0, y0, x1, y1, size), ...]) for the careful path
        self._rough = None           # rough line positions (see _rough_lines)

    @property
    def _page(self):
        self._fresh()
        if self._pg is None:
            self._pg = self.parent._pdf[self.number]
            l, b, r, t = self._pg.get_cropbox()
            self.__box = (l, b, r, t)                  # PDF space, origin bottom left
            self.__rot = self._pg.get_rotation() % 360
        return self._pg

    @property
    def _box(self) -> tuple:
        self._page                                     # noqa: B018 - loads the page
        return self.__box

    @property
    def _rot(self) -> int:
        self._page                                     # noqa: B018
        return self.__rot

    rotation = property(lambda s: s._rot)

    @property
    def rect(self) -> Rect:
        l, b, r, t = self._box
        return Rect(0, 0, t - b, r - l) if self._rot in (90, 270) else Rect(0, 0, r - l, t - b)

    @property
    def cropbox(self) -> Rect:
        return Rect(*self._box)

    @property
    def mediabox(self) -> Rect:
        return Rect(*self._page.get_mediabox())

    @property
    def rotation_matrix(self) -> Matrix:
        """Unrotated page coordinates -> the page as shown (PyMuPDF's)."""
        l, b, r, t = self._box
        w, h = r - l, t - b
        return {0: Matrix(1, 0, 0, 1, 0, 0), 90: Matrix(0, 1, -1, 0, h, 0), 180: Matrix(-1, 0, 0, -1, w, h),
                270: Matrix(0, -1, 1, 0, 0, w)}[self._rot]

    @property
    def derotation_matrix(self) -> Matrix:
        """The page as shown -> unrotated page coordinates."""
        return ~self.rotation_matrix

    def set_rotation(self, rotation: int):
        from .pages import set_rotation
        set_rotation(self, rotation)

    def get_links(self) -> list[dict]:
        """Links on the page, PyMuPDF's way: {"kind": LINK_GOTO / LINK_URI / ..., "from": Rect, "page", "to",
        "uri", "file"}."""
        out = []
        doc_raw = self.parent._pdf.raw
        raw = self._page.raw
        pos = ctypes.c_int(0)
        link = _raw.FPDF_LINK()
        rect = _raw.FS_RECTF()
        l, t = self._box[0], self._box[3]
        while _raw.FPDFLink_Enumerate(raw, ctypes.byref(pos), ctypes.byref(link)):
            if not _raw.FPDFLink_GetAnnotRect(link, rect):
                continue
            item = {"kind": LINK_NONE, "from": Rect(min(rect.left, rect.right) - l, t - max(rect.top, rect.bottom),
                                                    max(rect.left, rect.right) - l, t - min(rect.top, rect.bottom)),
                    "xref": 0}
            dest = _raw.FPDFLink_GetDest(doc_raw, link)
            action = _raw.FPDFLink_GetAction(link)
            kind = _raw.FPDFAction_GetType(action) if action else 0
            if not dest and kind == _raw.PDFACTION_GOTO:
                dest = _raw.FPDFAction_GetDest(doc_raw, action)
            if dest:
                item["kind"] = LINK_GOTO
                item["page"] = _raw.FPDFDest_GetDestPageIndex(doc_raw, dest)
                item["to"] = self._dest_point(dest, item["page"])
                item["zoom"] = 0.0
            elif kind == _raw.PDFACTION_URI:
                n = _raw.FPDFAction_GetURIPath(doc_raw, action, None, 0)
                buf = ctypes.create_string_buffer(n)
                _raw.FPDFAction_GetURIPath(doc_raw, action, buf, n)
                item.update(kind=LINK_URI, uri=buf.value.decode("utf-8", "replace"))
            elif kind in (_raw.PDFACTION_LAUNCH, _raw.PDFACTION_REMOTEGOTO):
                n = _raw.FPDFAction_GetFilePath(action, None, 0)
                buf = ctypes.create_string_buffer(n)
                _raw.FPDFAction_GetFilePath(action, buf, n)
                item.update(kind=LINK_LAUNCH if kind == _raw.PDFACTION_LAUNCH else LINK_GOTOR,
                            file=buf.value.decode("utf-8", "replace"), page=-1)
            out.append(item)
        return out

    def _dest_point(self, dest, page_no: int):
        hx, hy, hz = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        x, y, z = ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
        if page_no < 0 or not _raw.FPDFDest_GetLocationInPage(dest, ctypes.byref(hx), ctypes.byref(hy),
                                                              ctypes.byref(hz), ctypes.byref(x), ctypes.byref(y),
                                                              ctypes.byref(z)):
            return Point(0, 0)
        try:
            l, b, r, t = self.parent[page_no]._box
        except IndexError:
            return Point(0, 0)
        return Point((x.value - l) if hx.value else 0.0, (t - y.value) if hy.value else 0.0)

    def _span_style(self, span: dict) -> dict:
        """Fill in a span's font name, style flags, colour and baseline origin from its first character."""
        x0, y0, x1, y1 = span["bbox"]
        l, t = self._box[0], self._box[3]
        tp = self._textpage().raw
        h = max(y1 - y0, 1.0)
        idx = _raw.FPDFText_GetCharIndexAtPos(tp, x0 + min(h * 0.25, (x1 - x0) / 2) + l, t - (y0 + y1) / 2,
                                              h * 0.3, h * 0.3)
        if idx < 0:
            return span
        flags = ctypes.c_int()
        n = _raw.FPDFText_GetFontInfo(tp, idx, None, 0, ctypes.byref(flags))
        if n > 0:
            buf = ctypes.create_string_buffer(n)
            _raw.FPDFText_GetFontInfo(tp, idx, buf, n, ctypes.byref(flags))
            name = buf.value.decode("utf-8", "replace")
            span["font"] = name.split("+", 1)[1] if len(name) > 7 and name[6] == "+" else name
        f = flags.value
        weight = _raw.FPDFText_GetFontWeight(tp, idx)
        low = span["font"].lower()
        serif = bool(f & 2) or ("sans" not in low and any(k in low for k in ("times", "serif", "roman", "georgia",
                                                                                "garamond", "cambria", "minion")))
        span["flags"] = ((2 if f & 64 or "italic" in low or "oblique" in low else 0) | (4 if serif else 0) |
                         (8 if f & 1 else 0) |
                         (16 if weight >= 600 or f & (1 << 18) or "bold" in low or "black" in low else 0))
        r, g, b, a = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
        if _raw.FPDFText_GetFillColor(tp, idx, ctypes.byref(r), ctypes.byref(g), ctypes.byref(b), ctypes.byref(a)):
            span["color"] = (r.value << 16) | (g.value << 8) | b.value
        ox, oy = ctypes.c_double(), ctypes.c_double()
        if _raw.FPDFText_GetCharOrigin(tp, idx, ctypes.byref(ox), ctypes.byref(oy)):
            span["origin"] = (ox.value - l, t - oy.value)
        return span

    def get_textbox(self, rect) -> str:
        """The text inside `rect`: words whose middle is in it, a line per line."""
        r = Rect(rect)
        lines, last = [], None
        for w in self.get_text("words", clip=r):
            cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            if not (r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1):
                continue
            key = (w[5], w[6])
            if key != last:
                lines.append([])
                last = key
            lines[-1].append(w[4])
        return "\n".join(" ".join(ln) for ln in lines)

    def widgets(self, types=None):
        """Form fields on the page (see forms.py)."""
        from .forms import widgets
        return widgets(self, types)

    def add_widget(self, widget):
        """Put a new form field on the page (see forms.py)."""
        from .forms import add_widget
        return add_widget(self, widget)

    @property
    def first_widget(self):
        """The page's first form field, or None (PyMuPDF's property). PDFium answers "none" without making the
        document editable."""
        if self.parent._ed is None:
            raw = self._page.raw
            has = False
            for i in range(_raw.FPDFPage_GetAnnotCount(raw)):
                h = _raw.FPDFPage_GetAnnot(raw, i)
                if h:
                    has = _raw.FPDFAnnot_GetSubtype(h) == _raw.FPDF_ANNOT_WIDGET
                    _raw.FPDFPage_CloseAnnot(h)
                    if has:
                        break
            if not has:
                return None
        return next(iter(self.widgets()), None)

    def get_fonts(self, full: bool = False) -> list:
        from .fonts import get_fonts
        return get_fonts(self, full)

    def add_redact_annot(self, quad, text=None, **kw):
        """Mark an area for removal (see redact.py); apply_redactions() removes what's under it."""
        from .redact import add_redact_annot
        return add_redact_annot(self, quad, text, **kw)

    def apply_redactions(self, images: int = 2, graphics: int = 1, text: int = 0) -> bool:
        from .redact import apply_redactions
        return apply_redactions(self, images, graphics, text)

    def get_textpage_ocr(self, flags: int = 0, language: str = "eng", dpi: int = 72, full: bool = False,
                         tessdata=None, **_ignored):
        """The page's words read from its picture by Tesseract, for get_text(..., textpage=this)."""
        from .ocr import recognise
        return _OcrText(self, recognise(self, language, dpi))

    def insert_text(self, point, text, **kw) -> int:
        """Text in a standard font, its first baseline at `point` (see pages.insert_text)."""
        from .pages import insert_text
        return insert_text(self, point, text, **kw)

    def insert_textbox(self, rect, text, **kw) -> float:
        from .pages import insert_textbox
        return insert_textbox(self, rect, text, **kw)

    def draw_rect(self, rect, **kw):
        from .pages import draw_rect
        draw_rect(self, rect, **kw)

    def insert_image(self, rect, **kw) -> int:
        """A picture in `rect` (see pages.insert_image)."""
        from .pages import insert_image
        return insert_image(self, rect, **kw)

    def insert_link(self, link: dict, mark: bool = True):
        """A link from a dict like page.get_links() gives (see pages.insert_link)."""
        from .pages import insert_link
        insert_link(self, link, mark)

    def annot_xrefs(self) -> list[tuple]:
        """Every annotation on the page, links, form fields and pop-ups included, as PyMuPDF lists them:
        [(xref, type number, /NM id), ...] in file order."""
        import pikepdf
        from .edit import TYPES
        out = []
        for a in self._edit_obj().get("/Annots") or []:
            if not isinstance(a, pikepdf.Dictionary) or not a.is_indirect:
                continue
            sub = str(a.get("/Subtype", ""))[1:]
            nm = a.get("/NM")
            out.append((a.objgen[0], TYPES.index(sub) if sub in TYPES else -1, str(nm) if nm is not None else ""))
        return out

    def _close(self):
        """Let go of PDFium's page and everything read from it (the document changed, or is closing)."""
        if self._tp is not None:
            self._tp.close()
            self._tp = None
        if self._pg is not None:
            self._pg.close()
            self._pg = None
        self._text = self._chars = self._rough = None

    # -- editing: annotations (see edit.py; the document becomes editable on the first change)
    def _edit_obj(self):
        return self.parent._editable().page(self.number)

    def _geom(self):
        from .edit import Geometry
        return Geometry(self._edit_obj())

    def _quad_points(self, quads) -> list:
        """Rects or Quads (PyMuPDF coordinates; one or a list) -> QuadPoints in PDF space (ul, ur, ll, lr)."""
        if isinstance(quads, (Rect, Quad)) or (isinstance(quads, (tuple, list)) and len(quads) == 4
                                                and all(isinstance(v, (int, float)) for v in quads)):
            quads = [quads]
        g, out = self._geom(), []
        for q in quads:
            q = q if isinstance(q, Quad) else Quad(Rect(q))
            for p in (q.ul, q.ur, q.ll, q.lr):
                out += list(g.pdf(p.x, p.y))
        return out

    def _markup(self, subtype: str, quads):
        from pikepdf import Array
        from .edit import new_annot
        qp = self._quad_points(quads)
        xs, ys = qp[0::2], qp[1::2]
        a = new_annot(self, subtype, (min(xs), min(ys), max(xs), max(ys)), QuadPoints=Array(qp))
        a.update()
        return a

    def add_highlight_annot(self, quads=None, **_ignored):
        return self._markup("Highlight", quads)

    def add_underline_annot(self, quads=None, **_ignored):
        return self._markup("Underline", quads)

    def add_strikeout_annot(self, quads=None, **_ignored):
        return self._markup("StrikeOut", quads)

    def add_squiggly_annot(self, quads=None, **_ignored):
        return self._markup("Squiggly", quads)

    def _shape(self, subtype: str, rect_pdf, **keys):
        from pikepdf import Array, Dictionary, Name
        from .edit import new_annot
        keys.setdefault("C", Array([1, 0, 0]))
        a = new_annot(self, subtype, rect_pdf, BS=Dictionary(Type=Name.Border, W=1, S=Name.S), **keys)
        a.update()
        return a

    def add_rect_annot(self, rect):
        """A rectangle whose outline runs along `rect` (its /Rect is 1 pt bigger all round, as in PyMuPDF)."""
        return self._shape("Square", self._geom().rect_pdf(Rect(rect) + (-1, -1, 1, 1)))

    def add_circle_annot(self, rect):
        return self._shape("Circle", self._geom().rect_pdf(Rect(rect) + (-1, -1, 1, 1)))

    def add_line_annot(self, p1, p2):
        from pikepdf import Array
        g = self._geom()
        a, b = g.pdf(*Point(p1)), g.pdf(*Point(p2))
        return self._shape("Line", (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])),
                           L=Array([a[0], a[1], b[0], b[1]]))

    def _poly(self, subtype, points):
        from pikepdf import Array
        g = self._geom()
        pts = [g.pdf(*Point(p)) for p in points]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return self._shape(subtype, (min(xs), min(ys), max(xs), max(ys)),
                           Vertices=Array([c for p in pts for c in p]))

    def add_polyline_annot(self, points):
        return self._poly("PolyLine", points)

    def add_polygon_annot(self, points):
        return self._poly("Polygon", points)

    def add_ink_annot(self, handwriting):
        from pikepdf import Array
        g = self._geom()
        strokes = [[g.pdf(*Point(p)) for p in s] for s in handwriting]
        pts = [p for s in strokes for p in s]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return self._shape("Ink", (min(xs), min(ys), max(xs), max(ys)),
                           InkList=Array([Array([c for p in s for c in p]) for s in strokes]))

    def add_text_annot(self, point, text, icon="Note"):
        """A sticky note: a 16 x 16 icon with its top left at `point`, and its pop-up."""
        from pikepdf import Array, Dictionary, Name, String
        from .edit import F_NOROTATE, F_NOZOOM, F_PRINT, annots_array, new_annot
        x, y = self._geom().pdf(*Point(point))
        a = new_annot(self, "Text", (x, y - 16, x + 16, y), Contents=String(text), Name=Name("/" + icon),
                      C=Array([1, 1, 0]))
        a.obj.F = F_PRINT | F_NOZOOM | F_NOROTATE
        pdf = self.parent._editable().pdf
        popup = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Parent=a.obj, F=0,
                                             Rect=Array([x + 16, y - 120, x + 216, y]), Open=False))
        a.obj.Popup = popup
        annots_array(pdf, self._edit_obj()).append(popup)
        a.update()
        return a

    def add_freetext_annot(self, rect, text, fontsize=11, fontname="Helv", text_color=None, fill_color=None,
                           rotate=0, richtext=False, style=None, opacity=1, align=0, **_ignored):
        """A text box (PyMuPDF's call). The words are drawn in a standard PDF font; with richtext, `style` is the
        CSS-like /DS (font-family, weight, style, size, color) and `text` may be simple HTML (its text is kept)."""
        import html
        import re

        from pikepdf import Array, Name, String
        from .edit import _DA_NAMES, base14, css, new_annot, parse_style
        if richtext:
            st = parse_style(style or "")
            plain = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>|</p>\s*<p[^>]*>", "\n", text or "")))
        else:
            name = (fontname or "Helv").lower()
            fam = "Times" if name.startswith("ti") else "Courier" if name.startswith("co") else "Helvetica"
            st = {"family": fam, "bold": name in ("hebo", "tibo", "cobo"), "italic": False, "size": float(fontsize),
                  "color": tuple(text_color or (0, 0, 0))}
            plain = text or ""
        keys = dict(Contents=String(plain), Q=int(align),
                    DA=String(f"0 0 0 rg /{_DA_NAMES[base14(st['family'], st['bold'], st['italic'])]} "
                              f"{st['size']:g} Tf"))
        if richtext:
            keys["DS"] = String(style if style else css(**st))
            keys["RC"] = String(text or "")
        if fill_color:
            keys["C"] = Array([float(c) for c in fill_color])
        if rotate:
            keys["Rotate"] = int(rotate) % 360
        from pikepdf import Dictionary
        a = new_annot(self, "FreeText", self._geom().rect_pdf(Rect(rect)), BS=Dictionary(W=0), **keys)
        if not richtext and text_color:
            r, g, b = (float(c) for c in text_color)
            a.obj.DA = String(f"{r:g} {g:g} {b:g} rg /{fontname} {float(fontsize):g} Tf")
        if opacity is not None and 0 <= opacity < 1:
            a.set_opacity(opacity)
        a.update()
        return a

    def add_stamp_annot(self, rect, stamp=0, **_ignored):
        """An image stamp (`stamp` = PNG or JPEG bytes) filling `rect`. Text stamps (a number) aren't drawn yet."""
        from pikepdf import Name, String
        from .edit import draw_stamp, image_xobject, new_annot
        if not isinstance(stamp, (bytes, bytearray)):
            raise NotImplementedError("Dahon draws image stamps only (pass the image's bytes)")
        a = new_annot(self, "Stamp", self._geom().rect_pdf(Rect(rect)), Name=Name.ImageStamp,
                      Contents=String("Image Stamp"))
        draw_stamp(a, image_xobject(self.parent._editable().pdf, bytes(stamp)))
        return a

    def load_annot(self, ident):
        """The annotation with this xref (a number) or name (/NM), or None."""
        from .edit import live_annots
        for a in live_annots(self):
            if a.xref == ident or (isinstance(ident, str) and a.info["id"] == ident):
                return a
        return None

    def delete_annot(self, annot):
        from .edit import delete_annot
        delete_annot(self, annot)

    def _annot_pixmap(self, annot, matrix=None, dpi=None, alpha=True):
        """One annotation drawn alone, by PDFium (so it matches a whole-page drawing pixel for pixel): it's copied
        onto an empty page of the same size and rotation, drawn there, and cropped to its rect."""
        import io
        import pikepdf
        mini = pikepdf.new()
        src = self._edit_obj()
        mini.add_blank_page()
        mp = mini.pages[0].obj
        g = annot._g
        mp.MediaBox = pikepdf.Array([g.x0, g.y0, g.x1, g.y1])
        rot = src.get("/Rotate")
        node = src
        while rot is None and node.get("/Parent") is not None:
            node = node.Parent
            rot = node.get("/Rotate")
        if rot is not None:
            mp.Rotate = int(rot)
        saved = {}
        for k in ("/P", "/Popup", "/IRT", "/Parent"):            # don't drag the original page along
            if k in annot.obj:
                saved[k] = annot.obj[k]
                del annot.obj[k]
        try:
            copy = mini.copy_foreign(annot.obj)
        finally:
            for k, v in saved.items():
                annot.obj[k] = v
        copy.F = int(copy.get("/F", 0)) & ~2 & ~32               # drawn even if hidden on the page
        mp.Annots = mini.make_indirect(pikepdf.Array([copy]))
        buf = io.BytesIO()
        mini.save(buf)
        with Document(stream=buf.getvalue()) as one:
            page = one[0]
            r = annot.rect
            if rot:
                r = Rect(*_shown_rect(page, r))
            clip = Rect(r) & page.rect
            if clip.is_empty:
                clip = page.rect
            return page.get_pixmap(matrix=matrix, dpi=dpi, alpha=alpha, clip=clip,
                                   _same_glyphs=annot.type[1] in ("FreeText", "Stamp"))

    def get_label(self) -> str:
        try:
            return self.parent._pdf.get_page_label(self.number) or ""
        except Exception:  # noqa: BLE001
            return ""

    # -- coordinates: PDF space -> PyMuPDF space: top left of the *unrotated* page, y down (PyMuPDF's text and
    #    annotation coordinates ignore /Rotate; only page.rect is the page as shown)
    def _pt(self, x: float, y: float) -> tuple[float, float]:
        l, b, r, t = self._box
        return x - l, t - y

    @property
    def _unrotated(self) -> Rect:
        l, b, r, t = self._box
        return Rect(0, 0, r - l, t - b)

    def _rect(self, left, bottom, right, top) -> Rect:
        (ax, ay), (bx, by) = self._pt(left, top), self._pt(right, bottom)
        return Rect(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))

    # -- text
    def _fresh(self):
        """Edited since PDFium last opened the document? Reopen it first (which empties every page's caches), so
        nothing read or drawn ever comes from before an edit."""
        if self.parent._stale:
            self.parent._sync()

    def _textpage(self):
        self._fresh()
        if self._tp is None:
            self._tp = self._page.get_textpage()
        return self._tp

    def _all_text(self) -> str | None:
        """The page's characters as one string, in one call. None if it doesn't line up one-to-one with PDFium's
        character indices (it always should; the careful path is used if not)."""
        self._fresh()
        if self._text is None:
            tp = self._textpage()
            n = tp.count_chars()
            if n <= 0:
                self._text = ""
            else:
                buf = ctypes.create_string_buffer((n + 1) * 2)
                got = _raw.FPDFText_GetText(tp.raw, 0, n, ctypes.cast(buf, ctypes.POINTER(ctypes.c_ushort)))
                s = buf.raw[:max(got - 1, 0) * 2].decode("utf-16-le", errors="replace")
                self._text = s if len(s) == n else False
        return self._text if self._text is not False else None

    def _load_chars(self, sizes: bool = False, start: int = 0, stop: int | None = None) -> list[tuple]:
        """The careful path: (char, x0, y0, x1, y1, font size) per character, x0 None when it has no box.
        Line ends are ("\\n", None, ...). Font sizes cost an extra call each, so they're read only when asked for."""
        self._fresh()
        whole = start == 0 and stop is None
        if whole and self._chars is not None and (self._chars[0] or not sizes):
            return self._chars[1]
        tp = self._textpage()
        raw = tp.raw
        out = []
        box = _raw.FS_RECTF()
        pbox = ctypes.byref(box)
        get_char, get_box, get_size = _raw.FPDFText_GetUnicode, _raw.FPDFText_GetLooseCharBox, _raw.FPDFText_GetFontSize
        l0, t0 = self._box[0], self._box[3]
        text = self._all_text()                        # one call for every character's code (when it lines up)
        surrogates = False
        for i in range(start, tp.count_chars() if stop is None else stop):
            if text is not None:
                ch = text[i]
                code = ord(ch) if ch != _PDFIUM_MARK else get_char(raw, i)   # (marks 0, 2: asked for)
            else:
                code = get_char(raw, i)
            if code in (10, 13):
                out.append(_NL)
                continue
            ch = chr(code) if code else ""
            if code != 2 and ch.isspace():             # a space only ends a word: its box and size aren't read
                out.append((ch, None, None, None, None, 0.0))
                continue
            if get_box(raw, i, pbox):
                x0, y0, x1, y1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
            else:
                x0 = y0 = x1 = y1 = None
            size = float(get_size(raw, i)) if sizes else 0.0
            if code == 2:                              # PDFium's mark for a hyphen at the end of a line: keep the
                out += [("-", x0, y0, x1, y1, size), _NL]         # hyphen, and end the line (PDFium adds no break)
                continue
            out.append((ch, x0, y0, x1, y1, size))
            if 0xDC00 <= code <= 0xDFFF:
                surrogates = True
        if surrogates:
            out = _join_surrogates(out)
        if whole:
            self._chars = (sizes, out)
        return out

    def _split(self, chars, clip: bool, lines: list, words: list) -> list:
        """The careful rules, character by character: words end at spaces, at a wide gap with no space, or where
        the text jumps back left; lines end at line breaks. Appends to `lines`; returns the open line's words."""
        W, H = self._unrotated.x1, self._unrotated.y1
        cur = None
        for ch, x0, y0, x1, y1, size in chars:
            if ch == "\n":
                if cur is not None:
                    words.append(cur)
                    cur = None
                if words:
                    lines.append(words)
                words = []
                continue
            if not ch or x0 is None or ch.isspace():
                if cur is not None:
                    words.append(cur)
                cur = None
                continue
            if clip and (x1 <= 0 or y1 <= 0 or x0 >= W or y0 >= H):
                continue
            em = max(y1 - y0, 1.0) * 0.85              # about the font size, from the character's box
            if cur is not None and (x0 - cur[2] > em or x1 <= cur[6]):
                words.append(cur)
                cur = None
            if cur is None:
                cur = [x0, y0, x1, y1, ch, [size], x0]
            else:
                if x0 < cur[0]:
                    cur[0] = x0
                if y0 < cur[1]:
                    cur[1] = y0
                if x1 > cur[2]:
                    cur[2] = x1
                if y1 > cur[3]:
                    cur[3] = y1
                cur[4] += ch
                cur[5].append(size)
                cur[6] = x0
        if cur is not None:
            words.append(cur)
        return words

    def _segments(self, clip: bool) -> list[tuple] | None:
        """The page's text lines, measured cheaply: (start, end, box or None, text) per line, where box is
        [x0, y0, x1, y1] from the line's first and last character, and None when the line looks unusual (letters
        running backwards, uneven heights, partly off the page, no box) and needs word-by-word treatment.
        None when the page's text can't be used this way."""
        text = self._all_text()
        if text is None:
            return None
        raw = self._textpage().raw
        get_box = _raw.FPDFText_GetLooseCharBox
        box = _raw.FS_RECTF()
        l0, t0 = self._box[0], self._box[3]
        W, H = self._unrotated.x1, self._unrotated.y1
        out = []
        for m in _LINE.finditer(text):
            s, e = m.span()
            seg = m.group()
            spans = [t.span() for t in _WORD.finditer(text, s, e)]
            if not spans:
                continue
            tokens = [text[x:y] for x, y in spans]
            a = s + len(seg) - len(seg.lstrip())
            b = s + len(seg.rstrip()) - 1
            ok = text[a] not in "\x00" and get_box(raw, a, box)
            if ok:
                ax0, ay0, ax1, ay1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
                ok = get_box(raw, b, box)
            if ok:
                bx0, by0, bx1, by1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
                h = ay1 - ay0
                tol = 0.3 * h
                ok = (bx0 >= ax0 and bx1 >= ax1 and -tol <= by0 - ay0 <= tol and -tol <= by1 - ay1 <= tol
                      and (not clip or (ax0 >= 0 and ay0 >= 0 and bx1 <= W and ay1 <= H)))
                # Words that are long or hold small punctuation (whose boxes are tiny: a heading run into its dot
                # leader, "etc.", "a,b") get the word path's own test; if any would be treated word by word there,
                # the whole line is. Plain short words can't hide a gap, so they cost nothing here.
                for x, y in spans if ok else ():
                    if y - x < 8 and not _SMALL_MARKS.search(text, x, y):
                        continue
                    if not get_box(raw, x, box):
                        ok = False
                        break
                    wx0, wy0, wx1, wy1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
                    if y - 1 != x and not get_box(raw, y - 1, box):
                        ok = False
                        break
                    vx0, vy0, vx1, vy1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
                    wh = wy1 - wy0
                    wt = 0.3 * wh
                    if not (vx0 >= wx0 and vx1 >= wx1 and -wt <= vy0 - wy0 <= wt and -wt <= vy1 - wy1 <= wt
                            and vx1 - wx0 <= (wh if wh > 1.0 else 1.0) * 0.85 * (0.7 * (y - x) + 0.3)):
                        ok = False
                        break
            words = " ".join(t[:-1] + "-" if t[-1] == "\x02" else t for t in tokens)
            out.append((s, e, [ax0, ay0 if ay0 < by0 else by0, bx1, ay1 if ay1 > by1 else by1, bx0] if ok else None,
                        words))
        return out

    def _coarse_lines(self, clip: bool) -> list[list[list]]:
        """Lines as one "word" each (the line's words joined by spaces, the line's box): all that blocks and plain
        text need, at one measurement per line instead of per word. Unusual lines get the word-by-word path."""
        segs = self._segments(clip)
        if segs is None:
            return self._lines(clip)
        lines, zero = [], [0.0]
        for s, e, bx, words in segs:
            if bx is None:
                lines += self._lines(clip, False, s, e)
            else:
                lines.append([[bx[0], bx[1], bx[2], bx[3], words, zero, bx[4]]])
        return lines

    def _rough_lines(self) -> list[tuple] | None:
        """(start, end, box or None) per text line, box = the span of its first and last characters' boxes.
        Two measurements per line, kept for the page: enough to tell where a line roughly is."""
        self._fresh()
        if self._rough is not None:
            return self._rough or None
        text = self._all_text()
        if text is None:
            self._rough = False
            return None
        raw = self._textpage().raw
        get_box = _raw.FPDFText_GetLooseCharBox
        box = _raw.FS_RECTF()
        l0, t0 = self._box[0], self._box[3]
        out = []
        for m in _LINE.finditer(text):
            s, e = m.span()
            seg = m.group()
            a = s + len(seg) - len(seg.lstrip())
            b = s + len(seg.rstrip()) - 1
            if b < a:
                continue
            bx = None
            if get_box(raw, a, box):
                x0, y0, x1, y1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
                if get_box(raw, b, box):
                    bx = (min(x0, box.left - l0), min(y0, t0 - box.top), max(x1, box.right - l0),
                          max(y1, t0 - box.bottom))
            out.append((s, e, bx))
        self._rough = out
        return out

    def _lines_in(self, clip: bool, area: Rect) -> list[list[list]]:
        """Word lines, but only for lines that can reach `area` (a clip): lines located roughly first, so a page's
        header or footer costs a few lines' work, not the whole page's. The words are then filtered exactly."""
        rough = self._rough_lines()
        if rough is None:
            return self._lines(clip)
        lines = []
        ax0, ay0, ax1, ay1 = area
        for s, e, bx in rough:
            if bx is not None:
                pad = 2 * max(bx[3] - bx[1], 2.0)      # generous slack: the rough box only sees two characters
                if bx[2] + pad < ax0 or bx[0] - pad > ax1 or bx[3] + pad < ay0 or bx[1] - pad > ay1:
                    continue
            lines += self._lines(clip, False, s, e)
        return lines

    def _lines(self, clip: bool, sizes: bool = False, start: int = 0, stop: int | None = None) -> list[list[list]]:
        """Lines of words; a word is [x0, y0, x1, y1, text, sizes, last char's x0]. `start`/`stop`: only that part
        of the page's text (character indices).

        Fast path: the words come from the page's text in one call, and each word's box from its first and last
        characters. A word that looks unusual (letters out of order, uneven heights, gaps, partly off the page, a
        character without a box) is redone with the careful per-character rules, so the result is the same."""
        text = None if sizes else self._all_text()
        if text is None:
            lines = []
            rest = self._split(self._load_chars(sizes), clip, lines, [])
            if rest:
                lines.append(rest)
            return lines
        raw = self._textpage().raw
        get_box = _raw.FPDFText_GetLooseCharBox
        box = _raw.FS_RECTF()
        l0, t0 = self._box[0], self._box[3]
        W, H = self._unrotated.x1, self._unrotated.y1
        lines, words, end = [], [], start
        zero = [0.0]
        for m in _WORD.finditer(text, start, len(text) if stop is None else stop):
            a, end2 = m.span()
            b = end2 - 1
            if words and a > end and ("\n" in text[end:a] or "\r" in text[end:a]):
                lines.append(words)
                words = []
            end = end2
            token = m.group()
            fine = get_box(raw, a, box)
            if fine:
                ax0 = box.left - l0
                ay0 = t0 - box.top
                ax1 = box.right - l0
                ay1 = t0 - box.bottom
                if b != a:
                    fine = get_box(raw, b, box)
                    bx0 = box.left - l0
                    by0 = t0 - box.top
                    bx1 = box.right - l0
                    by1 = t0 - box.bottom
                else:
                    bx0, by0, bx1, by1 = ax0, ay0, ax1, ay1
            if fine:
                h = ay1 - ay0
                tol = 0.3 * h
                # in reading order, on one baseline, no hidden gaps, inside the page: the common case
                fine = (bx0 >= ax0 and bx1 >= ax1 and -tol <= by0 - ay0 <= tol and -tol <= by1 - ay1 <= tol
                        and bx1 - ax0 <= (h if h > 1.0 else 1.0) * 0.85 * (0.7 * len(token) + 0.3)
                        and (not clip or (ax0 >= 0 and ay0 >= 0 and bx1 <= W and ay1 <= H)))
            if not fine:                               # anything unusual: the careful per-character rules
                words = self._split(self._load_chars(False, a, b + 1), clip, lines, words)
            else:
                if token[-1] == "\x02":
                    token = token[:-1] + "-"
                words.append([ax0, ay0 if ay0 < by0 else by0, bx1, ay1 if ay1 > by1 else by1, token, zero, bx0])
            if text[b] == "\x02" and words:            # a hyphen at a line end also ends the line
                lines.append(words)
                words = []
        if words:
            lines.append(words)
        return lines

    def _annot_lines(self) -> list[list[list]]:
        """Typed comment boxes (FreeText annotations) show text on the page, and MuPDF counts it as page text.
        PDFium doesn't, so add it after the page's own text, spread over the box line by line."""
        raw = self._page.raw
        n = _raw.FPDFPage_GetAnnotCount(raw)
        if not n:
            return []
        boxes = []                                     # only FreeText: skip the (often many) links cheaply
        for i in range(n):
            h = _raw.FPDFPage_GetAnnot(raw, i)
            if h:
                if _raw.FPDFAnnot_GetSubtype(h) == _raw.FPDF_ANNOT_FREETEXT:
                    boxes.append(Annot(self, h))
                _raw.FPDFPage_CloseAnnot(h)
        out = []
        for a in boxes:
            text = a.info.get("content", "").strip()
            if not text:
                continue
            rows = [r.split() for r in text.splitlines() if r.split()]
            r = a.rect
            h = r.height / max(len(rows), 1)
            for n, row in enumerate(rows):
                total = sum(len(w) for w in row) + len(row) - 1
                x, line = r.x0, []
                for w in row:
                    wx = r.width * len(w) / max(total, 1)
                    line.append([x, r.y0 + n * h, x + wx, r.y0 + (n + 1) * h, w, [h * 0.8], x])
                    x += wx + r.width / max(total, 1)
                out.append(line)
        return out

    def _blocks(self, clip: bool, sort: bool, sizes: bool = False, lines: list | None = None) -> list[list[list]]:
        """Lines grouped into blocks: a new block where the gap to the line above is larger than a line's height."""
        blocks, prev = [], None
        if lines is None:
            lines = self._lines(clip, sizes)
        if self._rot:                    # PDFium reads a rotated page as shown; PyMuPDF goes top to bottom unrotated
            lines.sort(key=lambda ln: (round(min(w[1] for w in ln)), min(w[0] for w in ln)))
        metas = []                       # per block: [x0, y1 max] and per line: (y3 min, x0) for sorting
        for line in lines + self._annot_lines():
            y0 = y1 = x0 = y3 = None
            for w in line:               # one pass for the line's extent
                if y0 is None or w[1] < y0:
                    y0 = w[1]
                if y1 is None or w[3] > y1:
                    y1 = w[3]
                if x0 is None or w[0] < x0:
                    x0 = w[0]
                if y3 is None or w[3] < y3:
                    y3 = w[3]
            h = y1 - y0
            # new block: a gap bigger than ~a line, or the text jumps back up (the next column)
            if prev is None or y0 - prev[1] > h * 0.9 or y1 < prev[0] - h * 0.5:
                blocks.append([])
                metas.append([x0, y1, []])
            blocks[-1].append(line)
            m = metas[-1]
            if x0 < m[0]:
                m[0] = x0
            if y1 > m[1]:
                m[1] = y1
            m[2].append((round(y3, 1), x0))
            prev = (y0, y1)
        if sort:
            order = sorted(range(len(blocks)), key=lambda i: (round(metas[i][1], 1), metas[i][0]))
            out = []
            for i in order:
                keys = metas[i][2]
                out.append([ln for _, ln in sorted(zip(keys, blocks[i]), key=lambda kl: kl[0])])
            blocks = out
        return blocks

    def _plain_text(self, dehy: bool) -> str:
        text = self._all_text()
        if text is None:
            text = self._textpage().get_text_range()
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x02", "-\n")
        out = "".join(ln + "\n" for ln in (" ".join(x.split()) for x in text.split("\n")) if ln)
        out += "".join(" ".join(w[4] for w in ln) + "\n" for ln in self._annot_lines())
        return self._dehyphenate(out) if dehy else out

    @staticmethod
    def _dehyphenate(text: str) -> str:
        return re.sub(r"(\w)[" + _HYPHENS + r"]\n(\w)", r"\1\2", text)

    def get_text(self, option: str = "text", clip=None, flags: int | None = None, sort: bool = False,
                 textpage=None, **_ignored):
        """PyMuPDF's page.get_text for the options "text", "words", "blocks" and "dict"."""
        if isinstance(textpage, _OcrText):
            return textpage.get(option, clip)
        flags = TEXT_MEDIABOX_CLIP if flags is None else flags
        clipping = bool(flags & TEXT_MEDIABOX_CLIP)
        dehy = bool(flags & TEXT_DEHYPHENATE)
        area = Rect(clip) if clip is not None else None
        if option == "text" and area is None and not sort and not self._rot:
            return self._plain_text(dehy)                # PDFium's own reading order, one call
        if option not in ("text", "words", "blocks", "dict"):
            raise ValueError(f"Dahon supports get_text 'text', 'words', 'blocks' and 'dict', not {option!r}")
        if area is not None and option == "words":
            lines = self._lines_in(clipping, area)           # only lines that can reach the clip
        elif option in ("blocks", "text"):
            lines = self._coarse_lines(clipping)              # these need lines, not each word's box
        else:
            lines = self._lines(clipping, option == "dict")
        blocks = self._blocks(clipping, sort, sizes=option == "dict", lines=lines)
        if area is not None:
            cx0, cy0, cx1, cy1 = area                # same test as Rect.intersects, without building Rects
            blocks = [[[w for w in ln if max(cx0, w[0]) < min(cx1, w[2]) and max(cy0, w[1]) < min(cy1, w[3])]
                       for ln in b] for b in blocks]
            blocks = [[ln for ln in b if ln] for b in blocks]
            blocks = [b for b in blocks if b]

        if option == "words":
            out = []
            for bn, b in enumerate(blocks):
                for ln_no, ln in enumerate(b):
                    for wn, w in enumerate(ln):
                        out.append((w[0], w[1], w[2], w[3], w[4], bn, ln_no, wn))
            if dehy:                                   # "exam-" + "ple" at a line end -> "example"
                merged = []
                for w in out:
                    if (merged and merged[-1][4][-1:] in _HYPHENS and len(merged[-1][4]) > 1
                            and merged[-1][5] == w[5] and merged[-1][6] == w[6] - 1 and w[7] == 0):
                        p = merged.pop()
                        w = (p[0], p[1], p[2], p[3], p[4][:-1] + w[4], p[5], p[6], p[7])
                    merged.append(w)
                out = merged
            return out

        def line_text(ln):
            return " ".join(w[4] for w in ln)

        if option == "blocks":
            out = []
            for bn, b in enumerate(blocks):
                text = "\n".join(line_text(ln) for ln in b) + "\n"
                if dehy:
                    text = self._dehyphenate(text)
                x0 = min(w[0] for ln in b for w in ln)
                y0 = min(w[1] for ln in b for w in ln)
                x1 = max(w[2] for ln in b for w in ln)
                y1 = max(w[3] for ln in b for w in ln)
                out.append((x0, y0, x1, y1, text, bn, 0))
            return out

        if option == "dict":
            def union(a, b):                           # Rect(a) | Rect(b) on tuples: an empty box doesn't count
                if a[0] >= a[2] or a[1] >= a[3]:
                    return b
                if b[0] >= b[2] or b[1] >= b[3]:
                    return a
                return (a[0] if a[0] < b[0] else b[0], a[1] if a[1] < b[1] else b[1],
                        a[2] if a[2] > b[2] else b[2], a[3] if a[3] > b[3] else b[3])
            none = (0.0, 0.0, 0.0, 0.0)
            out_blocks = []
            for bn, b in enumerate(blocks):
                lines, br = [], none
                for ln in b:
                    spans, lr = [], none
                    for w in ln:                       # a span: neighbouring words of the same size
                        size = max(set(w[5]), key=w[5].count)
                        wr = (float(w[0]), float(w[1]), float(w[2]), float(w[3]))
                        if spans and abs(spans[-1]["size"] - size) < 0.05:
                            s = spans[-1]
                            s["text"] += " " + w[4]
                            s["bbox"] = union(s["bbox"], wr)
                        else:
                            spans.append(self._span_style({"size": size, "text": w[4], "bbox": wr, "flags": 0,
                                                           "font": "", "color": 0, "origin": (wr[0], wr[3])}))
                        lr = union(lr, wr)
                    lines.append({"spans": spans, "bbox": lr, "wmode": 0, "dir": (1.0, 0.0)})
                    br = union(br, lr)
                out_blocks.append({"number": bn, "type": 0, "bbox": br, "lines": lines})
            return {"width": self.rect.width, "height": self.rect.height, "blocks": out_blocks}

        text = "".join("\n".join(line_text(ln) for ln in b) + "\n" for b in blocks)
        return self._dehyphenate(text) if dehy else text

    # -- drawing
    def get_pixmap(self, matrix=None, dpi=None, alpha: bool = False, annots: bool = True, clip=None,
                   colorspace=None, _same_glyphs: bool = False, **_ignored) -> "Pixmap":
        """The page drawn as an image, like PyMuPDF's: `matrix` (a scale; Matrix(s, s)) or `dpi`, the page as shown
        (rotation applied), sized like MuPDF sizes it. alpha=True: transparent background, RGBA with straight
        (not premultiplied) alpha, unlike PyMuPDF: Pixmap.premultiplied says so (Qt: QImage.Format_RGBA8888).
        annots=False: the page content without annotations or form fields. `clip`: only that part of the page
        (page.rect coordinates); the Pixmap's x, y say where it sits on the whole-page image."""
        import math
        if matrix is not None:
            a, b, c, d = matrix[0], matrix[1], matrix[2], matrix[3]
            if b or c or a <= 0 or abs(a - d) > 1e-9:
                raise ValueError("Dahon draws pages with an even scale only: Matrix(s, s)")
            s = float(a)
        else:
            s = (dpi / 72.0) if dpi else 1.0
        r = self.rect
        full_w = max(1, math.ceil(r.width * s - 0.001))         # MuPDF's rounding (fz_round_rect)
        full_h = max(1, math.ceil(r.height * s - 0.001))
        if clip is not None:
            c = Rect(clip) & r
            if c.is_empty:
                raise ValueError("clip is outside the page")
            x0, y0 = math.floor(c.x0 * s + 0.001), math.floor(c.y0 * s + 0.001)
            x1, y1 = min(math.ceil(c.x1 * s - 0.001), full_w), min(math.ceil(c.y1 * s - 0.001), full_h)
        else:
            x0, y0, x1, y1 = 0, 0, full_w, full_h
        w, h = max(1, x1 - x0), max(1, y1 - y0)
        if _same_glyphs and (x0 or y0):
            # PDFium places glyphs a pixel differently when the drawing is shifted, so text drawn in a clip can
            # differ from the whole page's: draw from the page's corner and cut the clip out (text previews)
            whole = self.get_pixmap(matrix=Matrix(s, s), alpha=alpha, annots=annots, clip=Rect(r.x0, r.y0, c.x1, c.y1))
            n, row = whole.n, w * whole.n
            samples = b"".join(whole.samples[y * whole.stride + x0 * n:y * whole.stride + x0 * n + row]
                               for y in range(y0, y0 + h))
            return Pixmap(w, h, row, n, samples, x0, y0, alpha)
        fmt = _raw.FPDFBitmap_BGRA if alpha else _raw.FPDFBitmap_BGR     # (this PDFium can't make premultiplied)
        bitmap = _raw.FPDFBitmap_CreateEx(w, h, fmt, None, 0)
        if not bitmap:
            raise MemoryError(f"cannot make a {w} x {h} image")
        try:
            _raw.FPDFBitmap_FillRect(bitmap, 0, 0, w, h, 0x00000000 if alpha else 0xFFFFFFFF)
            flags = _raw.FPDF_REVERSE_BYTE_ORDER | (_raw.FPDF_ANNOT if annots else 0)
            raw_page = self._page.raw
            _raw.FPDF_RenderPageBitmap(bitmap, raw_page, -x0, -y0, full_w, full_h, 0, flags)
            form = self.parent._form()
            if annots and form is not None:                         # form fields are drawn by the form layer
                _raw.FPDF_FFLDraw(form, bitmap, raw_page, -x0, -y0, full_w, full_h, 0, flags)
            stride = _raw.FPDFBitmap_GetStride(bitmap)
            buf = _raw.FPDFBitmap_GetBuffer(bitmap)
            samples = ctypes.string_at(buf, stride * h)
        finally:
            _raw.FPDFBitmap_Destroy(bitmap)
        return Pixmap(w, h, stride, 4 if alpha else 3, samples, x0, y0, alpha)

    def search_for(self, needle: str, quads: bool = False) -> list:
        """Where `needle` appears on the page (case-insensitive), one Rect per line it spans. The boxes are line
        height (from the font, like PyMuPDF's and like get_text("words")), so a highlight made from them covers
        the letters fully."""
        out = []
        tp = self._textpage()
        raw = tp.raw
        box = _raw.FS_RECTF()
        l0, t0 = self._box[0], self._box[3]
        searcher = tp.search(needle, match_case=False, match_whole_word=False)
        while True:
            hit = searcher.get_next()
            if not hit:
                break
            index, count = hit
            line = None                                    # [x0, y0, x1, y1] of the current line's part
            for i in range(index, index + count):
                code = _raw.FPDFText_GetUnicode(raw, i)
                if code in (10, 13) or not _raw.FPDFText_GetLooseCharBox(raw, i, box):
                    continue
                x0, y0, x1, y1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
                if code in (32, 0xA0) and line is None:
                    continue
                if line is not None and (y0 >= line[3] - 0.2 * (line[3] - line[1]) or x0 < line[0] - 1):
                    out.append(Rect(*line))                # the match goes on to the next line
                    line = None
                if line is None:
                    line = [x0, y0, x1, y1]
                else:
                    line = [min(line[0], x0), min(line[1], y0), max(line[2], x1), max(line[3], y1)]
            if line is not None:
                out.append(Rect(*line))
        searcher.close()
        return [Quad(r.tl, (r.x1, r.y0), (r.x0, r.y1), r.br) for r in out] if quads else out

    def get_images(self, full: bool = False) -> list[tuple]:
        """One entry per image drawn on the page, including inside forms (PyMuPDF's tuple shape; only the pixel
        size is filled in)."""
        out = []
        w, h = ctypes.c_uint(), ctypes.c_uint()

        def walk(count, get, depth):
            for i in range(count):
                obj = get(i)
                kind = _raw.FPDFPageObj_GetType(obj)
                if kind == _raw.FPDF_PAGEOBJ_IMAGE:
                    if not _raw.FPDFImageObj_GetImagePixelSize(obj, ctypes.byref(w), ctypes.byref(h)):
                        w.value = h.value = 0
                    out.append((0, 0, w.value, h.value, 8, "", "", "", "", 0) if full
                               else (0, 0, w.value, h.value, 8, "", "", "", ""))
                elif kind == _raw.FPDF_PAGEOBJ_FORM and depth < 3:
                    walk(_raw.FPDFFormObj_CountObjects(obj), lambda j, o=obj: _raw.FPDFFormObj_GetObject(o, j),
                         depth + 1)

        raw = self._page.raw
        walk(_raw.FPDFPage_CountObjects(raw), lambda i: _raw.FPDFPage_GetObject(raw, i), 0)
        return out

    def _has_annots(self) -> bool:
        raw = self._page.raw
        for i in range(_raw.FPDFPage_GetAnnotCount(raw)):
            handle = _raw.FPDFPage_GetAnnot(raw, i)
            if handle:
                sub = _raw.FPDFAnnot_GetSubtype(handle)
                _raw.FPDFPage_CloseAnnot(handle)
                if _PDFIUM_SUBTYPES[sub - 1:sub] not in (["Link"], ["Widget"], ["Popup"]):
                    return True
        return False

    def annots(self, types=None):
        """The page's annotations, in file order, without links, form fields and pop-ups (as in PyMuPDF);
        filtered by PyMuPDF type numbers when `types` is given. Once the document is being edited they are
        live (changeable, with an xref); before that, read-only snapshots."""
        if self.parent._ed is not None:
            from .edit import live_annots
            for a in live_annots(self):
                if types is None or a.type[0] in types:
                    yield a
            return
        raw = self._page.raw
        for i in range(_raw.FPDFPage_GetAnnotCount(raw)):
            handle = _raw.FPDFPage_GetAnnot(raw, i)
            if not handle:
                continue
            try:
                a = Annot(self, handle)
                a._index = i                             # its place in the page's /Annots (for xref)
            finally:
                _raw.FPDFPage_CloseAnnot(handle)
            if a.type[1] in ("Link", "Widget", "Popup"):  # PyMuPDF's annots() leaves these out too
                continue
            if types is None or a.type[0] in types:
                yield a

    @property
    def first_annot(self):
        return next(self.annots(), None)

    def __repr__(self):
        return f"page {self.number} of {self.parent!r}"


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
