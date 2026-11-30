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

import builtins
import ctypes
import os
import re
import sys
from collections import OrderedDict

import pypdfium2 as _pdfium
import pypdfium2.raw as _raw

__all__ = ["open", "Document", "Page", "Annot", "Rect", "Quad", "Point", "FileDataError",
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
_PAGE_CACHE = 8          # pages kept loaded per document (PyMuPDF-style code often asks for the same page twice)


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
        self._src, self._password = src, password                # for worker processes
        self.name = "" if stream is not None else os.path.abspath(src)
        self._cache: OrderedDict[int, Page] = OrderedDict()
        self.is_closed = False

    # -- PyMuPDF surface
    page_count = property(lambda s: len(s._pdf))
    is_pdf = True
    needs_pass = False

    @property
    def metadata(self) -> dict:
        raw = self._pdf.get_metadata_dict(skip_empty=False)
        v = self._pdf.get_version()
        out = {"format": "PDF %.1f" % (v / 10) if v else "PDF", "encryption": None, "trapped": ""}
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
    def get_texts(self, option: str = "text", flags: int | None = None, sort: bool = False, pages=None) -> list:
        """[page.get_text(option, flags=flags, sort=sort) for each page], computed in parallel worker processes for
        long documents. The result is exactly what the page-by-page loop gives."""
        pages = list(range(self.page_count) if pages is None else pages)
        job = ("text", option, flags, sort)
        res = _parallel(self, job, pages)
        if res is None:
            res = [self[i].get_text(option, flags=flags, sort=sort) for i in pages]
        return res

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


_ESCAPED_NAME = re.compile(rb"/[!-~]*?#[0-9A-Fa-f]{2}")


def _bytes_may_have_annots(data) -> bool:
    return (data.find(b"/Annots") >= 0 or data.find(b"/ObjStm") >= 0
            or _ESCAPED_NAME.search(data) is not None)


# ------------------------------------------------------------------ worker processes for long documents
# PDFium isn't thread-safe, so long whole-document jobs are split over a few processes. Each opens the file itself
# and runs the same page code as here, so results are identical. Anything going wrong (no Python to start, a
# frozen app, a worker crash, a timeout) means the job simply runs in this process instead.
_COST = {"text": 0.003, "words": 0.0065, "blocks": 0.0065, "dict": 0.012, "annot_pages": 0.0017}  # s per page
_STARTUP = (0.30, 0.06)   # s for w workers to start and open the file: 0.30 + 0.06 * w (measured on Windows,
                          # including the slowdown when several start at once)
# started with -I -S (no site, no environment): it gets exactly the two folders it needs, which is faster
_BOOT = "import sys; sys.path[:0] = sys.argv[1:3]; from dahon._worker import main; main()"


def _plan(job: tuple, n_pages: int) -> tuple[int, int]:
    """(worker processes, pages this process does itself), or (0, n) when splitting wouldn't save time.
    This process starts on its share at once, so it takes the pages it can do while the workers start up."""
    env = os.environ.get("DAHON_WORKERS", "")
    # one worker per physical core, roughly: os.cpu_count() counts hyper-threads, which don't help here
    cap = int(env) if env.strip().isdigit() else min((os.cpu_count() or 2) // 2, 6)
    if cap < 1 or getattr(sys, "frozen", False) or not sys.executable:
        return 0, n_pages
    c = _COST.get(job[1] if job[0] == "text" else job[0], 0.005)
    alone = n_pages * c
    best = (0, n_pages, alone)
    for w in range(1, cap + 1):
        s = _STARTUP[0] + _STARTUP[1] * w
        mine = int((w * s / c + n_pages) / (w + 1))              # equal finish: mine*c == s + rest/w*c
        if mine >= n_pages:
            continue
        t = max(mine * c, s + (n_pages - mine) / w * c)
        if t < best[2]:
            best = (w, mine, t)
    w, mine, t = best
    return (w, mine) if w and t < alone * 0.8 else (0, n_pages)


def _parallel(doc: Document, job: tuple, pages: list[int]):
    """The job's per-page results, from worker processes plus this one; None to run it here instead."""
    w, mine = _plan(job, len(pages))
    if not w:
        return None
    here, rest = pages[:mine], pages[mine:]
    size = -(-len(rest) // w)
    there = [rest[i:i + size] for i in range(0, len(rest), size)]
    import pickle
    import subprocess
    import tempfile
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    pkg_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    lib_dir = os.path.dirname(os.path.dirname(os.path.abspath(_pdfium.__file__)))   # where pypdfium2 is installed
    src, tmp, procs = doc._src, None, []
    try:
        if isinstance(src, bytes):                 # opened from memory: workers read one temporary copy
            fd, tmp = tempfile.mkstemp(prefix="dahon-", suffix=".pdf")
            with os.fdopen(fd, "wb") as f:
                f.write(src)
            src = tmp
        for chunk in there:
            p = subprocess.Popen([sys.executable, "-I", "-S", "-c", _BOOT, pkg_dir, lib_dir], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)
            procs.append(p)
            # the job is a few hundred bytes, so this never waits: workers get it the moment they're up
            p.stdin.write(pickle.dumps({"src": src, "password": doc._password, "job": job, "pages": chunk},
                                       protocol=pickle.HIGHEST_PROTOCOL))
            p.stdin.close()
        mine_res = _run_job(doc, job, here)        # this process's share, while the workers do theirs
        theirs = []
        for p, chunk in zip(procs, there):
            out, _ = p.communicate(timeout=300)
            r = pickle.loads(out) if p.returncode == 0 and out else None
            if not isinstance(r, list) or len(r) != len(chunk):
                return None
            theirs.append(r)
    except (OSError, ValueError, EOFError, pickle.UnpicklingError, subprocess.TimeoutExpired):
        return None                                # any trouble: the caller does it all here instead
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait()
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
    out = list(mine_res)
    for r in theirs:
        out += r
    return out


def _run_job(doc: Document, job: tuple, pages: list[int]) -> list:
    if job[0] == "text":
        _, option, flags, sort = job
        return [doc[i].get_text(option, flags=flags, sort=sort) for i in pages]
    if job[0] == "annot_pages":
        return [doc[i]._has_annots() for i in pages]
    raise ValueError(f"unknown job {job[0]!r}")


# ------------------------------------------------------------------ pages
_HYPHENS = "-­‐‑"
_WORD = re.compile(r"[^\s\x00\x02]+\x02?|\x02")      # a word as PDFium's text has it (\x02: hyphen at a line end)
_NL = ("\n", None, 0, 0, 0, 0.0)


class Page:
    """A page. PDFium only loads it (about 1.5 ms) when something needs it: page.get_label() doesn't."""

    def __init__(self, doc: Document, number: int):
        self.parent, self.number = doc, number
        self._pg = None
        self._tp = None
        self._text = None            # PDFium's text for the page, one character per character index
        self._chars = None           # (with_sizes, [(char, x0, y0, x1, y1, size), ...]) for the careful path

    @property
    def _page(self):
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

    def _close(self):
        if self._tp is not None:
            self._tp.close()
            self._tp = None
        if self._pg is not None:
            self._pg.close()
            self._pg = None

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
    def _textpage(self):
        if self._tp is None:
            self._tp = self._page.get_textpage()
        return self._tp

    def _all_text(self) -> str | None:
        """The page's characters as one string, in one call. None if it doesn't line up one-to-one with PDFium's
        character indices (it always should; the careful path is used if not)."""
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
        whole = start == 0 and stop is None
        if whole and self._chars is not None and (self._chars[0] or not sizes):
            return self._chars[1]
        tp = self._textpage()
        raw = tp.raw
        out = []
        box = _raw.FS_RECTF()
        get_char, get_box, get_size = _raw.FPDFText_GetUnicode, _raw.FPDFText_GetLooseCharBox, _raw.FPDFText_GetFontSize
        l0, t0 = self._box[0], self._box[3]
        for i in range(start, tp.count_chars() if stop is None else stop):
            code = get_char(raw, i)
            if code in (10, 13):
                out.append(_NL)
                continue
            ch = chr(code) if code else ""
            if get_box(raw, i, box):
                x0, y0, x1, y1 = box.left - l0, t0 - box.top, box.right - l0, t0 - box.bottom
            else:
                x0 = y0 = x1 = y1 = None
            size = float(get_size(raw, i)) if sizes else 0.0
            if code == 2:                              # PDFium's mark for a hyphen at the end of a line: keep the
                out += [("-", x0, y0, x1, y1, size), _NL]         # hyphen, and end the line (PDFium adds no break)
                continue
            out.append((ch, x0, y0, x1, y1, size))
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

    def _lines(self, clip: bool, sizes: bool = False) -> list[list[list]]:
        """Lines of words; a word is [x0, y0, x1, y1, text, sizes, last char's x0].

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
        lines, words, end = [], [], 0
        zero = [0.0]
        for m in _WORD.finditer(text):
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

    def _blocks(self, clip: bool, sort: bool, sizes: bool = False) -> list[list[list]]:
        """Lines grouped into blocks: a new block where the gap to the line above is larger than a line's height."""
        blocks, prev = [], None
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

    def get_text(self, option: str = "text", clip=None, flags: int | None = None, sort: bool = False, **_ignored):
        """PyMuPDF's page.get_text for the options "text", "words", "blocks" and "dict"."""
        flags = TEXT_MEDIABOX_CLIP if flags is None else flags
        clipping = bool(flags & TEXT_MEDIABOX_CLIP)
        dehy = bool(flags & TEXT_DEHYPHENATE)
        area = Rect(clip) if clip is not None else None
        if option == "text" and area is None and not sort and not self._rot:
            return self._plain_text(dehy)                # PDFium's own reading order, one call
        if option not in ("text", "words", "blocks", "dict"):
            raise ValueError(f"Dahon supports get_text 'text', 'words', 'blocks' and 'dict', not {option!r}")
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
                x0 = min(w[0] for ln in b for w in ln)
                y0 = min(w[1] for ln in b for w in ln)
                x1 = max(w[2] for ln in b for w in ln)
                y1 = max(w[3] for ln in b for w in ln)
                out.append((x0, y0, x1, y1, text, bn, 0))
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
                if _ANNOT_NAMES[sub - 1:sub] not in (["Link"], ["Widget"], ["Popup"]):
                    return True
        return False

    def annots(self, types=None):
        """The page's annotations, in file order, without links, form fields and pop-ups (as in PyMuPDF);
        filtered by PyMuPDF type numbers when `types` is given."""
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
