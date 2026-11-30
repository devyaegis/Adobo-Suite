"""Dahon: a lean, permissively licensed stand-in for the part of PyMuPDF the Adobo Suite uses to *read* PDFs.

Built on pypdfium2 (PDFium, the PDF engine in Chrome; BSD-3/Apache-2.0). The names, shapes and coordinates match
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

Not here (yet): rendering, editing, saving, OCR. Kulo keeps using PyMuPDF for those for now.
"""
from __future__ import annotations

import ctypes
import os
import re

import pypdfium2 as _pdfium
import pypdfium2.raw as _raw

__all__ = ["open", "Document", "Page", "Annot", "Rect", "Quad", "Point", "FileDataError",
           "TEXT_PRESERVE_LIGATURES", "TEXT_PRESERVE_WHITESPACE", "TEXT_PRESERVE_IMAGES", "TEXT_INHIBIT_SPACES",
           "TEXT_DEHYPHENATE", "TEXT_PRESERVE_SPANS", "TEXT_MEDIABOX_CLIP"]
VersionBind = "dahon 0.1"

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

    def __repr__(self):
        return f"Point({self.x:g}, {self.y:g})"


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


# ------------------------------------------------------------------ documents
_META = {"Title": "title", "Author": "author", "Subject": "subject", "Keywords": "keywords", "Creator": "creator",
         "Producer": "producer", "CreationDate": "creationDate", "ModDate": "modDate"}


def open(filename=None, stream=None, filetype=None, password=None) -> "Document":   # noqa: A001 - PyMuPDF's name
    """Open a PDF from a path or from bytes: open("a.pdf"), open(stream=data), open(None, data, "pdf")."""
    return Document(filename, stream, filetype, password)


class Document:
    def __init__(self, filename=None, stream=None, filetype=None, password=None):
        if filename is not None and not isinstance(filename, (str, os.PathLike)) and stream is None:
            filename, stream = None, filename                     # open(bytes)
        src = bytes(stream) if stream is not None else os.fspath(filename)
        if stream is None and not os.path.isfile(src):
            raise FileNotFoundError(f"no such file: '{src}'")
        try:
            self._pdf = _pdfium.PdfDocument(src, password=password)
        except _pdfium.PdfiumError as e:
            raise FileDataError(f"cannot open {'document' if stream is not None else src!r}: {e}") from e
        self.name = "" if stream is not None else os.path.abspath(src)
        self._pages: dict[int, Page] = {}
        self.is_closed = False

    # -- PyMuPDF surface
    page_count = property(lambda s: len(s._pdf))
    is_pdf = True
    needs_pass = False

    @property
    def metadata(self) -> dict:
        raw = self._pdf.get_metadata_dict(skip_empty=False)
        out = {"format": "PDF %.1f" % (self._pdf.get_version() / 10) if self._pdf.get_version() else "PDF",
               "encryption": None, "trapped": ""}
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
        if i not in self._pages:
            self._pages[i] = Page(self, i)
        return self._pages[i]

    def load_page(self, i: int = 0) -> "Page":
        return self[i]

    def __iter__(self):
        for i in range(self.page_count):
            yield self[i]

    def pages(self, start=0, stop=None, step=1):
        for i in range(*slice(start, stop, step).indices(self.page_count)):
            yield self[i]

    def close(self):
        if not self.is_closed:
            for p in self._pages.values():
                p._close()
            self._pages.clear()
            self._pdf.close()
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


# ------------------------------------------------------------------ pages
_HYPHENS = "-­‐‑"


class Page:
    def __init__(self, doc: Document, number: int):
        self.parent, self.number = doc, number
        self._page = doc._pdf[number]
        self._tp = None
        self._chars = None
        l, b, r, t = self._page.get_cropbox()
        self._box = (l, b, r, t)                       # PDF space, origin bottom left
        self._rot = self._page.get_rotation() % 360
        w, h = r - l, t - b
        self.rect = Rect(0, 0, h, w) if self._rot in (90, 270) else Rect(0, 0, w, h)
        ml, mb, mr, mt = self._page.get_mediabox()
        self.mediabox = Rect(ml, mb, mr, mt)
        self.cropbox = Rect(l, b, r, t)

    rotation = property(lambda s: s._rot)

    def _close(self):
        if self._tp is not None:
            self._tp.close()
        self._page.close()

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

    # -- characters: (char, Rect, font size), with PDFium's generated spaces and line breaks
    def _textpage(self):
        if self._tp is None:
            self._tp = self._page.get_textpage()
        return self._tp

    def _load_chars(self, sizes: bool = False):
        """(char, x0, y0, x1, y1, font size) per character, x0 None when it has no box. Line ends are ("\\n", None...).
        Font sizes cost an extra call per character, so they're only read when asked for ("dict")."""
        if self._chars is not None and (self._chars[0] or not sizes):
            return self._chars[1]
        tp = self._textpage()
        raw = tp.raw
        out = []
        box = _raw.FS_RECTF()
        get_char, get_box, get_size = _raw.FPDFText_GetUnicode, _raw.FPDFText_GetLooseCharBox, _raw.FPDFText_GetFontSize
        l0, t0 = self._box[0], self._box[3]
        nl = ("\n", None, 0, 0, 0, 0.0)
        for i in range(tp.count_chars()):
            code = get_char(raw, i)
            if code in (10, 13):
                out.append(nl)
                continue
            ch = chr(code) if code else ""
            if get_box(raw, i, box):
                x0, y0, x1, y1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
            else:
                x0 = y0 = x1 = y1 = None
            size = float(get_size(raw, i)) if sizes else 0.0
            if code == 2:                              # PDFium's mark for a hyphen at the end of a line: keep the
                out += [("-", x0, y0, x1, y1, size), nl]          # hyphen, and end the line (PDFium adds no break)
                continue
            out.append((ch, x0, y0, x1, y1, size))
        self._chars = (sizes, out)
        return out

    def _lines(self, clip: bool, sizes: bool = False) -> list[list[list]]:
        """Lines of words; a word is [x0, y0, x1, y1, text, sizes, last char's x0]."""
        W, H = self._unrotated.x1, self._unrotated.y1
        lines, words, cur = [], [], None

        def end_word():
            nonlocal cur
            if cur is not None and cur[4]:
                words.append(cur)
            cur = None

        def end_line():
            nonlocal words
            end_word()
            if words:
                lines.append(words)
            words = []

        for ch, x0, y0, x1, y1, size in self._load_chars(sizes):
            if ch == "\n":
                end_line()
                continue
            if not ch or x0 is None or ch.isspace():
                end_word()
                continue
            if clip and (x1 <= 0 or y1 <= 0 or x0 >= W or y0 >= H):
                continue
            em = max(y1 - y0, 1.0) * 0.85              # about the font size, from the character's box
            if cur is not None and (x0 - cur[2] > em                 # a wide gap with no space character
                                    or x1 <= cur[6]):                # or it starts left of the last one
                end_word()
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
        end_line()
        return lines

    def _annot_lines(self) -> list[list[list]]:
        """Typed comment boxes (FreeText annotations) show text on the page, and MuPDF counts it as page text.
        PDFium doesn't, so add it after the page's own text, spread over the box line by line."""
        out = []
        for a in self.annots():
            text = a.info.get("content", "").strip() if a.type[1] == "FreeText" else ""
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
                    line.append([x, r.y0 + n * h, x + wx, r.y0 + (n + 1) * h, w, [h * 0.8]])
                    x += wx + r.width / max(total, 1)
                out.append(line)
        return out

    def _blocks(self, clip: bool, sort: bool, sizes: bool = False) -> list[list[list]]:
        """Lines grouped into blocks: a new block where the gap to the line above is larger than a line's height."""
        blocks, prev = [], None
        lines = self._lines(clip, sizes)
        if self._rot:                    # PDFium reads a rotated page as shown; PyMuPDF goes top to bottom unrotated
            lines.sort(key=lambda ln: (round(min(w[1] for w in ln)), min(w[0] for w in ln)))
        for line in lines + self._annot_lines():
            y0, y1 = min(w[1] for w in line), max(w[3] for w in line)
            x0 = min(w[0] for w in line)
            h = y1 - y0
            # new block: a gap bigger than ~a line, or the text jumps back up (the next column)
            if prev is None or y0 - prev[1] > h * 0.9 or y1 < prev[0] - h * 0.5:
                blocks.append([])
            blocks[-1].append(line)
            prev = (y0, y1, x0)
        if sort:
            for b in blocks:
                b.sort(key=lambda ln: (round(min(w[3] for w in ln), 1), min(w[0] for w in ln)))
            blocks.sort(key=lambda b: (round(max(w[3] for ln in b for w in ln), 1), min(w[0] for ln in b for w in ln)))
        return blocks

    def _plain_text(self, dehy: bool) -> str:
        tp = self._textpage()
        text = tp.get_text_range() if tp.count_chars() else ""
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x02", "-\n")
        lines = [" ".join(ln.split()) for ln in text.split("\n")]
        text = "".join(ln + "\n" for ln in lines if ln)
        extra = "".join(" ".join(w[4] for w in ln) + "\n" for ln in self._annot_lines())
        text += extra
        return self._dehyphenate(text) if dehy else text

    @staticmethod
    def _dehyphenate(text: str) -> str:
        return re.sub(r"(\w)[" + _HYPHENS + r"]\n(\w)", r"\1\2", text)

    def get_text(self, option: str = "text", clip=None, flags: int | None = None, sort: bool = False, **_ignored):
        """PyMuPDF's page.get_text for the options "text", "words", "blocks" and "dict"."""
        flags = TEXT_MEDIABOX_CLIP if flags is None else flags
        clipping = bool(flags & TEXT_MEDIABOX_CLIP)
        dehy = bool(flags & TEXT_DEHYPHENATE)
        area = Rect(clip) if clip is not None else None
        if option == "text" and area is None and not sort and not self._rot:
            return self._plain_text(dehy)                # fast path: PDFium's own reading order, one call
        blocks = self._blocks(clipping, sort, sizes=option == "dict")
        if area is not None:
            blocks = [[[w for w in ln if area.intersects(w[:4])] for ln in b] for b in blocks]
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
                r = Rect()
                for ln in b:
                    for w in ln:
                        r = r | Rect(w[:4])
                out.append((r.x0, r.y0, r.x1, r.y1, text, bn, 0))
            return out

        if option == "dict":
            out_blocks = []
            for bn, b in enumerate(blocks):
                lines, br = [], Rect()
                for ln in b:
                    spans, lr = [], Rect()
                    for w in ln:                       # a span: neighbouring words of the same size
                        size = max(set(w[5]), key=w[5].count)
                        wr = Rect(w[:4])
                        if spans and abs(spans[-1]["size"] - size) < 0.05:
                            s = spans[-1]
                            s["text"] += " " + w[4]
                            s["bbox"] = tuple(Rect(s["bbox"]) | wr)
                        else:
                            spans.append({"size": size, "text": w[4], "bbox": tuple(wr), "flags": 0, "font": "",
                                          "color": 0, "origin": (wr.x0, wr.y1)})
                        lr = lr | wr
                    lines.append({"spans": spans, "bbox": tuple(lr), "wmode": 0, "dir": (1.0, 0.0)})
                    br = br | lr
                out_blocks.append({"number": bn, "type": 0, "bbox": tuple(br), "lines": lines})
            return {"width": self.rect.width, "height": self.rect.height, "blocks": out_blocks}

        if option != "text":
            raise ValueError(f"Dahon supports get_text 'text', 'words', 'blocks' and 'dict', not {option!r}")
        text = "".join("\n".join(line_text(ln) for ln in b) + "\n" for b in blocks)
        return self._dehyphenate(text) if dehy else text

    def search_for(self, needle: str, quads: bool = False) -> list:
        """Where `needle` appears on the page (case-insensitive), one Rect per line it spans."""
        out = []
        tp = self._textpage()
        searcher = tp.search(needle, match_case=False, match_whole_word=False)
        while True:
            hit = searcher.get_next()
            if not hit:
                break
            index, count = hit
            for i in range(tp.count_rects(index, count)):
                r = self._rect(*tp.get_rect(i))
                out.append(Quad(r.tl, (r.x1, r.y0), (r.x0, r.y1), r.br) if quads else r)
        searcher.close()
        return out

    def get_images(self, full: bool = False) -> list[tuple]:
        """One entry per image drawn on the page (PyMuPDF's tuple shape; only the image size is filled in)."""
        out = []
        for obj in self._page.get_objects(filter=[_raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
            try:
                w, h = obj.get_px_size()
            except Exception:  # noqa: BLE001
                w = h = 0
            out.append((0, 0, w, h, 8, "", "", "", "", 0) if full else (0, 0, w, h, 8, "", "", "", ""))
        return out

    def annots(self, types=None):
        """The page's annotations, in file order (filtered by PyMuPDF type numbers when `types` is given)."""
        raw = self._page.raw
        for i in range(_raw.FPDFPage_GetAnnotCount(raw)):
            handle = _raw.FPDFPage_GetAnnot(raw, i)
            if not handle:
                continue
            try:
                a = Annot(self, handle)
            finally:
                _raw.FPDFPage_CloseAnnot(handle)
            if a.type[1] in ("Link", "Widget", "Popup"):  # PyMuPDF's annots() leaves these out too
                continue
            if types is None or a.type[0] in types:
                yield a

    def first_annot(self):
        return next(self.annots(), None)

    def __repr__(self):
        return f"page {self.number} of {self.parent!r}"


# ------------------------------------------------------------------ annotations (read only)
_ANNOT_NAMES = ["Text", "Link", "FreeText", "Line", "Square", "Circle", "Polygon", "PolyLine", "Highlight",
                "Underline", "Squiggly", "StrikeOut", "Stamp", "Caret", "Ink", "Popup", "FileAttachment", "Sound",
                "Movie", "Widget", "Screen", "PrinterMark", "TrapNet", "Watermark", "3D", "Redact"]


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

    def __init__(self, page: Page, handle):
        self.parent = page
        sub = _raw.FPDFAnnot_GetSubtype(handle)
        name = _ANNOT_NAMES[sub - 1] if 1 <= sub <= len(_ANNOT_NAMES) else "Unknown"
        self.type = (sub - 1, name)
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
