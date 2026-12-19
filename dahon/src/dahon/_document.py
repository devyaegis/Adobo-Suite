"""Document and open()."""
from __future__ import annotations

import builtins
import ctypes
import os
import re
from collections import OrderedDict

import pypdfium2 as _pdfium
import pypdfium2.raw as _raw

from ._constants import FileDataError, PDF_ENCRYPT_KEEP, PDF_ENCRYPT_NONE


# ------------------------------------------------------------------ documents
_META = {"Title": "title", "Author": "author", "Subject": "subject", "Keywords": "keywords", "Creator": "creator",
         "Producer": "producer", "CreationDate": "creationDate", "ModDate": "modDate"}
_PAGE_CACHE = 8          # pages kept loaded per document (PyMuPDF-style code often asks for the same page twice)


def open(filename=None, stream=None, filetype=None, password=None) -> "Document":   # noqa: A001 - PyMuPDF's name
    """Open a PDF from a path or from bytes: open("a.pdf"), open(stream=data), open(None, data, "pdf")."""
    return Document(filename, stream, filetype, password)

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
            from ._limits import check_picture
            from .pages import image_pdf
            self._image = src if isinstance(src, bytes) else _read(src)
            check_picture(self._image)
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
        """The outline: [[level, title, page number (from 1, -1 if none)], ...]. With simple=False each row also has
        PyMuPDF's dest dict: {"kind": LINK_GOTO, "page": index, "to": Point, "zoom": z} for an entry that goes to a
        page (by /Dest, named or not, or a GoTo action; "to" in PyMuPDF's page coordinates, so set_toc puts it back
        where it was), {"kind": LINK_URI, "uri": ...}, {"kind": LINK_LAUNCH, "file": ...}, {"kind": LINK_NAMED,
        "name": ...} or {"kind": LINK_GOTOR, "file": ..., "page": ...} for an entry with that action, and
        {"kind": LINK_NONE} otherwise; plus "xref", "collapse" (closed), "color", "bold" and "italic" when set, and
        "source": the entry's own destination or action as the file has it (see pages.OutlineSource). Feeding those
        rows to set_toc keeps every entry exactly as it was unless its page or target was changed."""
        from ._constants import LINK_GOTO, LINK_NONE
        from ._geometry import Point
        pdf = self._pdf
        items = list(pdf.get_toc())
        extras = None
        if not simple and items:
            from .pages import outline_sources
            extras = outline_sources(self)
            if extras is None or [lvl for lvl, _ in extras] != [it.level for it in items]:
                extras = None                       # a tree PDFium walks differently: targets only, as before
        out = []
        for k, item in enumerate(items):
            dest = item.get_dest()
            draw = dest.raw if dest is not None else None
            if draw is None:                        # no /Dest: a GoTo action's destination
                act = _raw.FPDFBookmark_GetAction(item.raw)
                if act and _raw.FPDFAction_GetType(act) == _raw.PDFACTION_GOTO:
                    draw = _raw.FPDFAction_GetDest(pdf.raw, act) or None
            idx = _raw.FPDFDest_GetDestPageIndex(pdf.raw, draw) if draw is not None else -1
            idx = idx if 0 <= idx < len(pdf) else None
            row = [item.level + 1, item.get_title(), (idx + 1) if idx is not None else -1]
            if not simple:
                info = {"kind": LINK_NONE}
                if idx is not None:
                    info = {"kind": LINK_GOTO, "page": idx, "to": Point(72, 36), "zoom": 0.0}
                    n = ctypes.c_ulong(0)
                    params = (_raw.FS_FLOAT * 4)()
                    mode = _raw.FPDFDest_GetView(draw, n, params)
                    if mode == _raw.PDFDEST_VIEW_XYZ and n.value >= 2:
                        l, _b, _r, t = self[idx]._box
                        has_x, has_y = _raw.FPDF_BOOL(), _raw.FPDF_BOOL()
                        has_z = _raw.FPDF_BOOL()
                        x, y, z = _raw.FS_FLOAT(), _raw.FS_FLOAT(), _raw.FS_FLOAT()
                        _raw.FPDFDest_GetLocationInPage(draw, has_x, has_y, has_z, x, y, z)
                        info["to"] = Point(x.value - l if has_x.value else 0.0, t - y.value if has_y.value else 0.0)
                        info["zoom"] = float(z.value) if has_z.value else 0.0
                if item.get_count() < 0:
                    info["collapse"] = True
                if extras is not None:
                    from .pages import OutlineSource
                    extra = dict(extras[k][1])
                    action, raw_dest = extra.pop("action"), extra.pop("dest")
                    if idx is not None:             # PDFium found its page: what the action says beyond that goes
                        for key in ("kind", "uri", "file", "name"):
                            extra.pop(key, None)
                        extra.pop("page", None)
                    info.update(extra)
                    info["source"] = OutlineSource(raw_dest, action, row[2], info)
                row.append(info)
            out.append(row)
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


# used inside functions only; imported last because these modules import this one too
from ._page import Page  # noqa: E402
from ._pool import _is_rect_list, _parallel, _run_job  # noqa: E402
