"""Page: size, text, drawing, images and annotations of one page."""
from __future__ import annotations

import ctypes
import re

import pypdfium2.raw as _raw

from ._constants import LINK_GOTO, LINK_GOTOR, LINK_LAUNCH, LINK_NONE, LINK_URI, TEXT_DEHYPHENATE, TEXT_MEDIABOX_CLIP
from ._geometry import Matrix, Point, Quad, Rect
from ._pixmap import Pixmap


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


# used inside functions only; imported last because these modules import this one too
from ._annot import Annot, _PDFIUM_SUBTYPES  # noqa: E402
from ._document import Document  # noqa: E402
