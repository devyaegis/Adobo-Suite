"""Dahon's page tools, on the editable (pikepdf) side: reorder, delete, copy, insert, rotate and merge pages; write
text and rectangles onto pages (page numbers, watermarks, white-out); document info; saving with a password.

The calls are PyMuPDF's (doc.select, doc.insert_pdf, page.insert_text, doc.save(encryption=...), ...), and so are
their coordinates and their results, which tests/pages_test.py checks against PyMuPDF.
"""
from __future__ import annotations

import hashlib
import io
import math

import pikepdf
from pikepdf import Array, Dictionary, Name

from .edit import _f, _rgb_ops, Geometry, text_width, wrap, _pdf_text

# PyMuPDF's short font names -> the standard PDF fonts, with MuPDF's ascender / descender for each
FONTS = {"helv": "Helvetica", "hebo": "Helvetica-Bold", "heit": "Helvetica-Oblique", "hebi": "Helvetica-BoldOblique",
         "tiro": "Times-Roman", "tibo": "Times-Bold", "tiit": "Times-Italic", "tibi": "Times-BoldItalic",
         "cour": "Courier", "cobo": "Courier-Bold", "coit": "Courier-Oblique", "cobi": "Courier-BoldOblique"}
METRICS = {"Helvetica": (1.075, -0.299), "Helvetica-Bold": (1.07, -0.307), "Helvetica-Oblique": (1.07, -0.284),
           "Helvetica-BoldOblique": (1.073, -0.309), "Times-Roman": (1.053, -0.281), "Times-Bold": (1.044, -0.341),
           "Times-Italic": (0.951, -0.27), "Times-BoldItalic": (0.972, -0.324), "Courier": (0.932, -0.317),
           "Courier-Bold": (1.007, -0.393), "Courier-Oblique": (0.92, -0.317), "Courier-BoldOblique": (0.997, -0.393)}
PAPER = {"a3": (842, 1191), "a4": (595, 842), "a5": (420, 595), "b4": (709, 1001), "b5": (499, 709),
         "letter": (612, 792), "legal": (612, 1008), "tabloid": (792, 1224), "ledger": (1224, 792)}


def font_of(fontname: str) -> tuple[str, str]:
    """(resource name, standard font) for a PyMuPDF font name ("helv", "Helvetica", "tibo", ...)."""
    n = (fontname or "helv").strip()
    low = n.lower()
    if low in FONTS:
        return low, FONTS[low]
    for short, full in FONTS.items():
        if full.lower() == low:
            return short, full
    if low in ("times", "times-roman", "serif"):
        return "tiro", "Times-Roman"
    if low in ("courier", "mono", "monospace"):
        return "cour", "Courier"
    return "helv", "Helvetica"


def text_length(text: str, fontname: str = "helv", fontsize: float = 11) -> float:
    return text_width(text, font_of(fontname)[1], fontsize)


def paper_rect(name: str = "a4"):
    from . import Rect
    n = (name or "a4").lower()
    landscape = n.endswith("-l")
    w, h = PAPER.get(n[:-2] if n.endswith(("-l", "-p")) else n, PAPER["a4"])
    return Rect(0, 0, h, w) if landscape else Rect(0, 0, w, h)


# ------------------------------------------------------------------ page order
def _pages(doc):
    return doc._editable().pdf.pages


def _norm(doc, i: int) -> int:
    n = len(_pages(doc))
    if i < 0:
        i += n
    if not 0 <= i < n:
        raise IndexError(f"page {i} not in document")
    return i


def _fresh_copy(pdf, obj):
    """A copy of a page object: its own dictionary, contents and annotations; resources stay shared."""
    new = Dictionary({k: obj[k] for k in obj.keys() if k not in ("/Contents", "/Annots", "/Parent")})
    contents = obj.get("/Contents")
    if contents is not None:
        streams = contents if isinstance(contents, Array) else [contents]
        copies = []
        for s in streams:
            c = pikepdf.Stream(pdf, s.read_raw_bytes())
            for k in s.keys():
                if k != "/Length":
                    c[k] = s[k]
            copies.append(pdf.make_indirect(c))
        new.Contents = Array(copies) if isinstance(contents, Array) else copies[0]
    ref = pdf.make_indirect(new)
    annots = obj.get("/Annots")
    if annots is not None:
        mapping, out = {}, []
        for a in annots:
            if not isinstance(a, Dictionary):
                continue
            c = pdf.make_indirect(Dictionary({k: a[k] for k in a.keys()}))
            c.P = ref
            if "/NM" in c:
                import uuid
                c.NM = pikepdf.String("dahon-" + uuid.uuid4().hex[:12])
            mapping[a.objgen] = c
            out.append(c)
        for c in out:                                   # keep note <-> pop-up links inside the copy
            for key in ("/Popup", "/Parent", "/IRT"):
                v = c.get(key)
                if v is not None and v.objgen in mapping:
                    c[key] = mapping[v.objgen]
        ref.Annots = Array(out)
        for c in out:                                   # a copied form field shows the same field again
            if str(c.get("/Subtype", "")) != "/Widget":
                continue
            parent = c.get("/Parent")
            if parent is not None and parent.objgen not in mapping:
                kids = parent.get("/Kids")
                if kids is None:
                    parent.Kids = Array([c])
                else:
                    kids.append(c)
            else:
                _add_field(pdf, c)
    return ref


def _acroform(pdf):
    acro = pdf.Root.get("/AcroForm")
    if acro is None:
        acro = pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array()))
    if acro.get("/Fields") is None:
        acro.Fields = Array()
    return acro


def _add_field(pdf, field):
    """List a field (its top-most parent) in the document's form, once."""
    top, depth = field, 0
    while top.get("/Parent") is not None and depth < 32:
        top = top.Parent
        depth += 1
    acro = _acroform(pdf)
    if all(f.objgen != top.objgen for f in acro.Fields):
        acro.Fields.append(top)


def _copy_in(pdf, obj):
    """`obj` from another document, as a value for this one: indirect objects are copied over (with what they
    refer to); a direct dictionary or array is rebuilt here around copies of its parts, so the other document is
    never changed."""
    if isinstance(obj, pikepdf.Object):
        if getattr(obj, "is_indirect", False):
            return pdf.copy_foreign(obj)
        if isinstance(obj, Dictionary):
            return Dictionary({k: _copy_in(pdf, obj[k]) for k in obj.keys()})
        if isinstance(obj, Array):
            return Array([_copy_in(pdf, v) for v in obj])
    return obj


def _adopt_form(pdf, other, page_obj):
    """After copying a page from another document: its form fields join this document's form."""
    widgets = [a for a in (page_obj.get("/Annots") or []) if isinstance(a, Dictionary)
               and str(a.get("/Subtype", "")) == "/Widget"]
    if not widgets:
        return
    acro = _acroform(pdf)
    src = other.Root.get("/AcroForm")
    if src is not None:
        for k in ("/DA", "/DR", "/NeedAppearances"):
            if k in src and k not in acro:
                acro[k] = _copy_in(pdf, src[k])
    for w in widgets:
        _add_field(pdf, w)


def select(doc, order):
    """Keep only the pages in `order`, in that order (a page may appear more than once)."""
    pdf = doc._editable().pdf
    n = len(pdf.pages)
    order = [i + n if i < 0 else i for i in order]
    if any(not 0 <= i < n for i in order):
        raise ValueError("bad page numbers in select")
    objs = [pdf.pages[i].obj for i in range(n)]
    seen, wanted = set(), []
    for i in order:
        if i in seen:
            wanted.append(_fresh_copy(pdf, objs[i]))
        else:
            seen.add(i)
            wanted.append(objs[i])
    for _ in range(n):
        del pdf.pages[-1]
    for o in wanted:
        pdf.pages.append(pikepdf.Page(o))
    doc._edited()


def delete_pages(doc, *args, **kw):
    """delete_pages([2, 5]), delete_pages(from_page=2, to_page=5), delete_pages(2, 5) or delete_pages(2)."""
    n = len(_pages(doc))
    if args and isinstance(args[0], (list, tuple, set, range)):
        gone = {_norm(doc, i) for i in args[0]}
    else:
        a = kw.get("from_page", args[0] if args else -1)
        b = kw.get("to_page", args[1] if len(args) > 1 else (a if args or "from_page" in kw else -1))
        a, b = (n - 1 if a == -1 else a), (n - 1 if b == -1 else b)
        a, b = min(a, b), max(a, b)
        gone = {_norm(doc, i) for i in range(a, b + 1)}
    pdf = doc._editable().pdf
    for i in sorted(gone, reverse=True):                 # in place: much quicker than rebuilding a long book
        del pdf.pages[i]
    doc._edited()


def copy_page(doc, pno: int, to: int = -1, full: bool = True):
    """A copy of page `pno` put before page `to` (-1: at the end). PyMuPDF's fullcopy_page."""
    pdf = doc._editable().pdf
    src = pdf.pages[_norm(doc, pno)].obj
    ref = _fresh_copy(pdf, src)
    page = pikepdf.Page(ref)
    if to == -1 or to >= len(pdf.pages):
        pdf.pages.append(page)
    else:
        pdf.pages.insert(to, page)
    doc._edited()


def move_page(doc, pno: int, to: int = -1):
    pdf = doc._editable().pdf
    n = len(pdf.pages)
    pno = _norm(doc, pno)
    at = n - 1 if to == -1 or to >= n else (to if to <= pno else to - 1)
    if at == pno:
        return
    obj = pdf.pages[pno].obj
    del pdf.pages[pno]
    if at >= len(pdf.pages):
        pdf.pages.append(pikepdf.Page(obj))
    else:
        pdf.pages.insert(at, pikepdf.Page(obj))
    doc._edited()


def new_page(doc, pno: int = -1, width: float = 595, height: float = 842):
    pdf = doc._editable().pdf
    obj = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, width, height]),
                                       Resources=Dictionary(), Contents=pdf.make_stream(b"")))
    page = pikepdf.Page(obj)
    n = len(pdf.pages)
    if pno == -1 or pno >= n:
        pdf.pages.append(page)
        at = n
    else:
        pdf.pages.insert(pno, page)
        at = pno
    doc._edited()
    return at


def insert_pdf(doc, src, from_page: int = -1, to_page: int = -1, start_at: int = -1, rotate: int = -1, **_ignored):
    """Copy pages from_page..to_page (backwards if from_page > to_page) of `src` (a Document) before start_at."""
    pdf = doc._editable().pdf
    other = src._ed.pdf if (src._ed is not None and src is not doc) else pikepdf.open(
        io.BytesIO(src._ed.tobytes() if src._ed is not None else src.tobytes()), password=src._keep_pw or "")
    n = len(other.pages)
    a = 0 if from_page == -1 else from_page
    b = n - 1 if to_page == -1 else to_page
    a, b = max(0, min(a, n - 1)), max(0, min(b, n - 1))
    idx = list(range(a, b + 1)) if a <= b else list(range(a, b - 1, -1))
    at = len(pdf.pages) if start_at == -1 or start_at >= len(pdf.pages) else start_at
    for k, i in enumerate(idx):
        pdf.pages.insert(at + k, other.pages[i])
        if rotate in (0, 90, 180, 270):
            pdf.pages[at + k].obj.Rotate = rotate
        _adopt_form(pdf, other, pdf.pages[at + k].obj)
    doc._edited()


def set_rotation(page, r: int):
    r = int(r) % 360
    if r % 90:
        raise ValueError("rotation must be a multiple of 90")
    page._edit_obj().Rotate = r
    page.parent._edited()


# ------------------------------------------------------------------ drawing onto pages
def _wrapped(page):
    """Protect what's added from the page's own drawing state: its content goes inside q ... Q (once)."""
    ed = page.parent._editable()
    obj = page._edit_obj()
    done = getattr(ed, "_wrapped", None)
    if done is None:
        done = ed._wrapped = set()
    if obj.objgen in done:
        return obj
    p = pikepdf.Page(obj)
    if obj.get("/Contents") is not None:
        p.contents_add(ed.pdf.make_stream(b"q\n"), prepend=True)
        p.contents_add(ed.pdf.make_stream(b"\nQ\n"), prepend=False)
    done.add(obj.objgen)
    return obj


def _resource(obj, kind: str, prefix: str, value) -> str:
    """Put `value` in the page's resources under a free name; returns the name (without /)."""
    res = obj.get("/Resources")
    if res is None:
        res = obj.Resources = Dictionary()
    elif res.is_indirect:                                # shared with other pages: give this page its own
        res = obj.Resources = Dictionary({k: res[k] for k in res.keys()})
    sub = res.get("/" + kind)
    if sub is None:
        sub = res["/" + kind] = Dictionary()
    elif sub.is_indirect:
        sub = res["/" + kind] = Dictionary({k: sub[k] for k in sub.keys()})
    for k in sub.keys():                                 # the same thing already there: reuse its name
        v = sub[k]
        if kind == "Font" and isinstance(value, Dictionary) and isinstance(v, Dictionary) and \
                str(v.get("/BaseFont")) == str(value.get("/BaseFont")) and str(v.get("/Subtype")) == "/Type1" \
                and k[1:].startswith(prefix):
            return k[1:]
    name, n = prefix, 0
    while ("/" + name) in sub:
        n += 1
        name = f"{prefix}{n}"
    sub["/" + name] = value
    return name


def _font_ref(page, fontname: str) -> tuple[str, str]:
    short, font = font_of(fontname)
    pdf = page.parent._editable().pdf
    fdict = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name("/" + font), Encoding=Name.WinAnsiEncoding)
    obj = page._edit_obj()
    return _resource(obj, "Font", short, pdf.make_indirect(fdict)), font


def _gs_name(page, fill_opacity: float, stroke_opacity: float) -> str | None:
    if fill_opacity >= 1 and stroke_opacity >= 1:
        return None
    gs = Dictionary(Type=Name.ExtGState, ca=max(0.0, float(fill_opacity)), CA=max(0.0, float(stroke_opacity)))
    return _resource(page._edit_obj(), "ExtGState", "fitzca", gs)


def _add(page, content: str, overlay: bool = True):
    obj = _wrapped(page)
    pdf = page.parent._editable().pdf
    pikepdf.Page(obj).contents_add(pdf.make_stream(("\nq\n" + content + "\nQ\n").encode("latin-1")),
                                   prepend=not overlay)
    page.parent._edited()


def _rot_matrix(deg: float) -> tuple:
    t = math.radians(deg)
    c, s = round(math.cos(t), 12), round(math.sin(t), 12)
    return c, s, -s, c


def insert_text(page, point, text, fontsize: float = 11, fontname: str = "helv", color=None, rotate: int = 0,
                fill_opacity: float = 1, stroke_opacity: float = 1, overlay: bool = True, fontfile=None,
                lineheight=None, render_mode: int = 0, **_ignored) -> int:
    """Write `text` with its first baseline starting at `point` (PyMuPDF coordinates), turned `rotate` degrees
    anticlockwise; more lines follow below it. A standard font by name, or `fontfile` (a .ttf / .otf / .ttc,
    embedded once per document; `fontname` is its name on the page). Returns the number of lines."""
    g = Geometry(page._edit_obj())
    fontfile = fontfile or _fallback(text, fontname)
    if fontfile:
        from .fonts import embedded
        e = embedded(page.parent, fontfile)
        name = _file_font_name(page, e, fontname)
        asc, desc = e.ff.ascent / e.ff.upm, e.ff.descent / e.ff.upm
        show = lambda t: e.show(t, fontsize)                     # noqa: E731
    else:
        name, font = _font_ref(page, fontname)
        asc, desc = METRICS[font]
        show = lambda t: _pdf_text(t) + " Tj"                    # noqa: E731
    step = fontsize * (lineheight if lineheight else (asc - desc))
    x, y = g.pdf(*point)
    a, b, c, d = _rot_matrix(rotate)
    gs = _gs_name(page, fill_opacity, stroke_opacity)
    ops = [f"/{gs} gs" if gs else "", "BT", f"{int(render_mode)} Tr" if render_mode else "",
           f"/{name} {_f(fontsize)} Tf", _rgb_ops(color or (0, 0, 0), False)]
    lines = text.split("\n")
    for k, line in enumerate(lines):
        # each next line moves along the text's own "down" (perpendicular to its direction)
        lx, ly = x + k * step * b, y - k * step * a
        ops.append(f"{_f(a)} {_f(b)} {_f(c)} {_f(d)} {_f(lx)} {_f(ly)} Tm {show(line)}")
    ops.append("ET")
    _add(page, "\n".join(o for o in ops if o), overlay)
    return len(lines)


def _fallback(text: str, fontname: str) -> str | None:
    """An installed font for text the standard fonts can't write (other scripts), or None."""
    from .sysfonts import find_covering, standard_ok
    if standard_ok(text):
        return None
    return find_covering(text, bold="Bold" in font_of(fontname)[1])


def _file_font_name(page, e, wanted: str | None) -> str:
    """The page's name for an embedded font: the one it already has, else `wanted` (or a free one)."""
    obj = page._edit_obj()
    res = obj.get("/Resources")
    fonts = res.get("/Font") if res is not None else None
    for k in (fonts.keys() if fonts is not None else []):
        v = fonts[k]
        if v.is_indirect and v.objgen == e.font.objgen:
            return k[1:]
    prefix = "".join(ch for ch in (wanted or "") if ch.isalnum()) or "F"
    return _resource(obj, "Font", prefix, e.font)


def _box_frame(rect_pdf, rotate: int):
    """(width, height as the text sees it, matrix from the box's own frame (top left as read, y down) to PDF)."""
    x0, y0, x1, y1 = rect_pdf
    rot = int(rotate) % 360
    if rot in (90, 270):
        bw, bh = y1 - y0, x1 - x0
    else:
        bw, bh = x1 - x0, y1 - y0
    m = {0: (1, 0, 0, -1, x0, y1), 90: (0, 1, 1, 0, x0, y0), 180: (-1, 0, 0, 1, x1, y0),
         270: (0, -1, -1, 0, x1, y1)}[rot]
    return bw, bh, m


def insert_textbox(page, rect, text, fontsize: float = 11, fontname: str = "helv", color=None, align: int = 0,
                   rotate: int = 0, fill_opacity: float = 1, stroke_opacity: float = 1, overlay: bool = True,
                   lineheight=None, fontfile=None, **_ignored) -> float:
    """Write `text` wrapped into `rect` (PyMuPDF coordinates) like PyMuPDF: first baseline at the top plus the font's
    ascender, lines (ascender - descender) apart. Returns the height left over; if it's negative the text didn't fit
    and nothing was written (PyMuPDF's rule)."""
    from . import Rect
    fontfile = fontfile or _fallback(text, fontname)
    if int(rotate) % 90:
        raise ValueError("rotate must be a multiple of 90")
    g = Geometry(page._edit_obj())
    r = g.rect_pdf(Rect(rect))
    rect_pdf = (min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3]))
    _, font = font_of(fontname)
    emb = None
    if fontfile:
        from .fonts import embedded
        emb = embedded(page.parent, fontfile)
        asc, desc = emb.ff.ascent / emb.ff.upm, emb.ff.descent / emb.ff.upm
        measure = emb.measure
    else:
        asc, desc = METRICS[font]
        measure = lambda t, sz: text_width(t, font, sz)          # noqa: E731
    step = fontsize * (lineheight if lineheight else (asc - desc))
    bw, bh, m = _box_frame(rect_pdf, rotate)
    lines = wrap(text, font, fontsize, bw, measure)
    used = len(lines) * step - desc * fontsize
    spare = bh - used
    if spare < -1e-3:
        return spare
    name = _file_font_name(page, emb, fontname) if emb is not None else _font_ref(page, fontname)[0]
    show = (lambda t: emb.show(t, fontsize)) if emb is not None else (lambda t: _pdf_text(t) + " Tj")
    gs = _gs_name(page, fill_opacity, stroke_opacity)
    ops = [f"/{gs} gs" if gs else "", " ".join(_f(v) for v in m) + " cm", "BT", f"/{name} {_f(fontsize)} Tf",
           _rgb_ops(color or (0, 0, 0), False)]
    for k, line in enumerate(lines):
        w = measure(line, fontsize)
        x = {1: (bw - w) / 2, 2: bw - w}.get(int(align), 0)
        y = asc * fontsize + k * step
        ops.append(f"1 0 0 -1 {_f(x)} {_f(y)} Tm {show(line)}")
    ops.append("ET")
    _add(page, "\n".join(o for o in ops if o), overlay)
    return spare


def draw_rect(page, rect, color=None, fill=None, width: float = 1, overlay: bool = True, fill_opacity: float = 1,
              stroke_opacity: float = 1, dashes=None, **_ignored):
    from . import Rect
    g = Geometry(page._edit_obj())
    r = g.rect_pdf(Rect(rect))
    x0, y0, x1, y1 = min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])
    if color is None and fill is None:
        return
    gs = _gs_name(page, fill_opacity, stroke_opacity)
    ops = [f"/{gs} gs" if gs else ""]
    if fill is not None:
        ops.append(_rgb_ops(fill, False))
    if color is not None:
        ops.append(_rgb_ops(color, True) + f"\n{_f(width)} w")
        if dashes:
            ops.append(str(dashes) + " d")
    ops.append(f"{_f(x0)} {_f(y0)} {_f(x1 - x0)} {_f(y1 - y0)} re")
    ops.append("B" if fill is not None and color is not None else "f" if fill is not None else "S")
    _add(page, "\n".join(o for o in ops if o), overlay)


def insert_image(page, rect, filename=None, pixmap=None, stream=None, keep_proportion: bool = True,
                 overlay: bool = True, rotate: int = 0, **_ignored) -> int:
    """A picture (a file, its bytes as `stream`, or a Pixmap) drawn in `rect` (PyMuPDF coordinates), turned
    `rotate` degrees anticlockwise (a multiple of 90). With keep_proportion it fits inside rect, centred, as in
    PyMuPDF. PNG and JPEG go in as they are; other picture formats through Pillow. Returns the image's xref."""
    from . import Rect
    from .edit import _jpeg_size, _png, image_xobject
    if pixmap is not None:
        data = pixmap.tobytes("png")
    elif stream is not None:
        data = bytes(stream)
    elif filename is not None:
        with open(filename, "rb") as f:
            data = f.read()
    else:
        raise ValueError("insert_image needs a filename, a stream or a pixmap")
    if rotate % 90:
        raise ValueError("rotate must be a multiple of 90")
    data = picture_frames(data)[0]
    iw, ih = (_jpeg_size(data)[:2] if data[:2] == b"\xff\xd8" else _png(data)[:2])
    pdf = page.parent._editable().pdf
    obj = page._edit_obj()
    ed = page.parent._editable()
    cache = ed.__dict__.setdefault("_images", {})          # the same picture again: one copy in the file
    key = hashlib.md5(data).hexdigest()
    img, raw = cache.get(key, (None, None))
    if img is None or hashlib.md5(img.read_raw_bytes()).digest() != raw:     # new, or changed since (rewritten)
        img = image_xobject(pdf, data)
        cache[key] = (img, hashlib.md5(img.read_raw_bytes()).digest())
    res = obj.get("/Resources")
    xo = res.get("/XObject") if res is not None else None
    name = next((k[1:] for k in (xo.keys() if xo is not None else ())
                 if getattr(xo[k], "objgen", None) == img.objgen), None) \
        or _resource(obj, "XObject", "fzImg", img)

    x0, y0, x1, y1 = Geometry(obj).rect_pdf(Rect(rect))
    bw, bh = x1 - x0, y1 - y0
    turn = (rotate // 90) % 4
    if turn % 2:                                          # on its side: the picture's width runs up the page
        iw, ih = ih, iw
    w, h = bw, bh
    if keep_proportion and iw and ih:
        s = min(bw / iw, bh / ih)
        w, h = iw * s, ih * s
    cx, cy = x0 + bw / 2, y0 + bh / 2
    if turn % 2:                                          # the unit square's sides before turning
        w, h = h, w
    a, b, c, d = _rot_matrix(90 * turn)
    # centre <- rotate <- scale (w, h) <- unit square moved to its centre
    m = (a * w, b * w, c * h, d * h, cx - (a * w + c * h) / 2, cy - (b * w + d * h) / 2)
    _add(page, f"{' '.join(_f(v) for v in m)} cm /{name} Do", overlay)
    return img.objgen[0]


class OutlineSource:
    """An outline entry as the file had it (get_toc(simple=False)'s "source"): its /Dest or /A, copied out of the
    PDF as plain values (pages by number, so the copy outlives the file it came from and survives undo), and what
    get_toc reported for it. set_toc writes the original back, unchanged, while the row still says the same page
    and target; a row whose page or target was changed gets a new destination instead."""
    __slots__ = ("dest", "action", "seen")

    def __init__(self, dest, action, page: int, info: dict):
        self.dest, self.action = dest, action
        self.seen = _target(page, info)

    def same(self, page: int, info: dict) -> bool:
        return self.seen == _target(page, info)


def _target(page: int, info: dict) -> tuple:
    """Where a row goes, as comparable values: page number (1-based, -1 none), kind, spot, zoom, uri, file, name."""
    to = info.get("to")
    if to is not None:
        to = (round(float(to[0]), 2), round(float(to[1]), 2))
    page = max(int(page), 1) if int(page) >= 0 else -1
    return (page, info.get("kind"), to, round(float(info.get("zoom") or 0), 3), info.get("uri"), info.get("file"),
            info.get("name"))


def _freeze(obj, pages: dict, seen=frozenset(), depth=0):
    """A pikepdf object as plain Python values: ("N", name), ("S", bytes), ("A", [...]), ("D", {...}),
    ("St", {...}, raw bytes), ("P", page index) for a page; numbers and booleans as they are, None for null."""
    if depth > 40:
        return None
    if isinstance(obj, Name):
        return ("N", str(obj))
    if isinstance(obj, pikepdf.String):
        return ("S", bytes(obj))
    if isinstance(obj, Array):
        return ("A", [_freeze(x, pages, seen, depth + 1) for x in obj])
    if isinstance(obj, (Dictionary, pikepdf.Stream)):
        og = obj.objgen
        if og != (0, 0):
            if og in pages:
                return ("P", pages[og])
            if og in seen:
                return None
            seen = seen | {og}
        d = {k: _freeze(obj[k], pages, seen, depth + 1) for k in obj.keys() if k not in ("/Length", "/Parent")}
        if isinstance(obj, pikepdf.Stream):
            return ("St", d, bytes(obj.read_raw_bytes()))
        return ("D", d)
    if isinstance(obj, (bool, int, float)) or obj is None:
        return obj
    try:
        import decimal
        if isinstance(obj, decimal.Decimal):
            return obj
    except ImportError:  # pragma: no cover
        pass
    return None                                   # a null or an operator: nothing


def _thaw(v, pdf):
    """_freeze's value as a pikepdf object of `pdf` (a page past the end becomes null)."""
    if not isinstance(v, tuple):
        return v
    tag = v[0]
    if tag == "N":
        return Name(v[1])
    if tag == "S":
        return pikepdf.String(v[1])
    if tag == "A":
        return Array([_thaw(x, pdf) for x in v[1]])
    if tag == "P":
        return pdf.pages[v[1]].obj if 0 <= v[1] < len(pdf.pages) else None
    d = {k: _thaw(x, pdf) for k, x in v[1].items()}
    d = {k: x for k, x in d.items() if x is not None}
    if tag == "St":
        s = pikepdf.Stream(pdf, v[2])           # raw bytes: its /Filter (kept in d) still says how to read them
        for k, x in d.items():
            s[k] = x
        return s
    return Dictionary(d)


def outline_sources(doc):
    """Per outline entry, in PDFium's order (depth-first, at most 15 levels, each entry once): (level from 0,
    {"xref", "color", "bold", "italic", what its action says in PyMuPDF's keys, "dest", "action"}) with the
    entry's own /Dest and /A frozen (see _freeze). None if the file can't be read here."""
    from ._constants import LINK_GOTOR, LINK_LAUNCH, LINK_NAMED, LINK_URI
    own = doc._ed is None
    try:
        if own:
            src = doc._src
            if not isinstance(src, bytes):
                with open(src, "rb") as f:
                    src = f.read()
            pdf = pikepdf.open(io.BytesIO(src), password=doc._password or "")
        else:
            pdf = doc._ed.pdf
    except Exception:  # noqa: BLE001 - the outline still reads through PDFium
        return None
    try:
        pages = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        out = []
        seen = set()

        def text(v):
            if isinstance(v, Dictionary):           # a file specification
                v = v.get("/UF", v.get("/F", v.get("/Unix", v.get("/DOS", ""))))
            return str(v) if v is not None else ""

        def walk(item, level):
            while isinstance(item, Dictionary):
                og = item.objgen
                if og in seen:
                    break
                seen.add(og)
                info = {"xref": og[0], "dest": None, "action": None}
                c = item.get("/C")
                if isinstance(c, Array) and len(c) == 3:
                    info["color"] = tuple(float(x) for x in c)
                f = item.get("/F")
                if isinstance(f, int) and not isinstance(f, bool) and f & 3:
                    if f & 2:
                        info["bold"] = True
                    if f & 1:
                        info["italic"] = True
                if "/Dest" in item:
                    info["dest"] = _freeze(item.Dest, pages)
                elif isinstance(item.get("/A"), Dictionary):
                    a = item.A
                    info["action"] = _freeze(a, pages)
                    s = str(a.get("/S", ""))
                    if s == "/URI":
                        info.update(kind=LINK_URI, uri=text(a.get("/URI")))
                    elif s == "/Launch":
                        fs = a.get("/F")
                        if fs is None and isinstance(a.get("/Win"), Dictionary):
                            fs = a.Win.get("/F")
                        info.update(kind=LINK_LAUNCH, file=text(fs))
                    elif s == "/Named":
                        info.update(kind=LINK_NAMED, name=str(a.get("/N", ""))[1:])
                    elif s == "/GoToR":
                        d = a.get("/D")
                        page = int(d[0]) if isinstance(d, Array) and len(d) and isinstance(d[0], int) else 0
                        info.update(kind=LINK_GOTOR, file=text(a.get("/F")), page=page)
                out.append((level, info))
                first = item.get("/First")
                if level < 14:
                    walk(first, level + 1)
                item = item.get("/Next")

        root = pdf.Root.get("/Outlines")
        if isinstance(root, Dictionary):
            walk(root.get("/First"), 0)
        return out
    except Exception:  # noqa: BLE001
        return None
    finally:
        if own:
            pdf.close()


def set_toc(doc, toc: list, collapse: int = 1) -> int:
    """The document's outline (bookmarks), replaced by `toc`: rows [level, title, page number, dest] as PyMuPDF
    takes them. Page numbers count from 1; 0 means page 1 and a negative number no page. The optional dest dict's
    "to" (a point, default (72, 36)) and "zoom" set where the page opens, its "collapse" starts that entry closed,
    "color" (r, g, b), "bold" and "italic" style it, and with no page, "kind" LINK_URI / LINK_LAUNCH / LINK_NAMED
    and "uri" / "file" / "name" give it that action (as PyMuPDF). get_toc(simple=False) gives rows in this shape,
    each with its "source": an entry whose page and target are as read is written back exactly as the file had it
    (named destination, Fit / FitH / FitR view, any action), so an outline read, edited and written back changes
    only what was edited. Levels follow PyMuPDF's rule: the first
    is 1, and each is at most one deeper than the one before. Entries at `collapse` or deeper start closed (0 or
    None: all open). An empty list removes the outline."""
    from pikepdf import OutlineItem, OutlineItemFlag
    from ._constants import LINK_LAUNCH, LINK_NAMED, LINK_URI
    pdf = doc._editable().pdf
    count = len(pdf.pages)
    prev = 0
    for i, row in enumerate(toc):
        lvl = int(row[0])
        if lvl < 1 or lvl > prev + 1:
            raise ValueError(f"bad hierarchy level in row {i}")
        if int(row[2]) > count:
            raise ValueError(f"row {i}: page number out of range")
        prev = lvl
    with pdf.open_outline() as outline:
        outline.root.clear()
        stack = [(0, outline.root)]
        for row in toc:
            lvl, title, pno = int(row[0]), str(row[1]), int(row[2])
            while stack[-1][0] >= lvl:
                stack.pop()
            dest = row[3] if len(row) > 3 and isinstance(row[3], dict) else {}
            style = {}
            if dest.get("color") is not None:
                style["color"] = tuple(float(c) for c in dest["color"])[:3]
            flags = (OutlineItemFlag.Bold if dest.get("bold") else 0) | (OutlineItemFlag.Italic if dest.get("italic")
                                                                          else 0)
            if flags:
                style["flags"] = OutlineItemFlag(flags)
            src = dest.get("source")
            kind = dest.get("kind")
            if isinstance(src, OutlineSource) and src.same(pno, dest) and (src.dest or src.action):
                if src.dest is not None:
                    item = OutlineItem(title, _thaw(src.dest, pdf), **style)
                else:
                    item = OutlineItem(title, action=_thaw(src.action, pdf), **style)
            elif pno < 0:
                action = None
                if kind == LINK_URI and dest.get("uri"):
                    action = Dictionary(S=Name.URI, URI=pikepdf.String(str(dest["uri"])))
                elif kind == LINK_LAUNCH and dest.get("file"):
                    action = Dictionary(S=Name.Launch, F=_filespec(str(dest["file"])))
                elif kind == LINK_NAMED and dest.get("name"):
                    action = Dictionary(S=Name.Named, N=Name("/" + str(dest["name"]).lstrip("/")))
                item = OutlineItem(title, action=action, **style)
            else:
                target = pdf.pages[max(pno, 1) - 1].obj
                to = dest.get("to") or (72, 36)
                x, y = Geometry(target).pdf(to[0], to[1])
                item = OutlineItem(title, Array([target, Name.XYZ, x, y, float(dest.get("zoom") or 0)]), **style)
            item.is_closed = bool(dest.get("collapse")) or (bool(collapse) and lvl >= collapse)
            stack[-1][1].append(item)
            stack.append((lvl, item.children))
    if not toc and "/Outlines" in pdf.Root:
        del pdf.Root.Outlines
    doc._edited()
    return len(toc)


def _filespec(name: str):
    return Dictionary(Type=Name.Filespec, F=pikepdf.String(name), UF=pikepdf.String(name))


def insert_link(page, link: dict, mark: bool = True):
    """A link like PyMuPDF's page.insert_link: {"kind": LINK_GOTO, "from": Rect, "page": n, "to": Point,
    "zoom": z} (to a page of this document), LINK_URI ("uri"), LINK_NAMED ("name": a named destination),
    LINK_GOTOR ("file", "page", "to") or LINK_LAUNCH ("file")."""
    from . import LINK_GOTO, LINK_GOTOR, LINK_LAUNCH, LINK_NAMED, LINK_URI, Rect
    pdf = page.parent._editable().pdf
    obj = page._edit_obj()
    kind = link.get("kind")
    annot = Dictionary(Type=Name.Annot, Subtype=Name.Link, Border=Array([0, 0, 0]),
                       Rect=Array(list(Geometry(obj).rect_pdf(Rect(link["from"])))))
    to = link.get("to") or (0, 0)
    zoom = float(link.get("zoom") or 0)
    if kind == LINK_GOTO:
        target = pdf.pages[_norm(page.parent, int(link["page"]))].obj
        x, y = Geometry(target).pdf(to[0], to[1])
        annot.Dest = Array([target, Name.XYZ, x, y, zoom])
    elif kind == LINK_URI:
        annot.A = Dictionary(S=Name.URI, URI=pikepdf.String(link["uri"]))
    elif kind == LINK_NAMED:
        annot.A = Dictionary(S=Name.GoTo, D=pikepdf.String(link.get("nameddest") or link["name"]))
    elif kind == LINK_GOTOR:
        if isinstance(to, str):                          # a named destination in the other file
            dest = pikepdf.String(to)
        else:
            dest = Array([max(int(link.get("page", 0)), 0), Name.XYZ, float(to[0]), float(to[1]), zoom])
        annot.A = Dictionary(S=Name.GoToR, F=_filespec(link["file"]), D=dest)
    elif kind == LINK_LAUNCH:
        annot.A = Dictionary(S=Name.Launch, F=_filespec(link["file"]))
    else:
        raise ValueError(f"unsupported link kind {kind!r}")
    annot.P = obj
    from .edit import annots_array
    annots_array(pdf, obj, make=True).append(pdf.make_indirect(annot))
    page.parent._edited()


# ------------------------------------------------------------------ document info, flattening, saving
_INFO = {"title": "/Title", "author": "/Author", "subject": "/Subject", "keywords": "/Keywords",
         "creator": "/Creator", "producer": "/Producer", "creationDate": "/CreationDate", "modDate": "/ModDate"}


def set_metadata(doc, meta: dict):
    pdf = doc._editable().pdf
    info = pdf.trailer.get("/Info")
    if info is None:
        info = pdf.trailer.Info = pdf.make_indirect(Dictionary())
    for k, key in _INFO.items():
        if k not in meta:
            continue
        v = meta[k]
        if v:
            info[key] = pikepdf.String(str(v))
        elif key in info:
            del info[key]
    doc._edited()


def bake(doc, annots: bool = True, widgets: bool = True):
    """Make annotations (and form fields) part of the page: they can no longer be changed."""
    pdf = doc._editable().pdf
    if widgets and "/AcroForm" in pdf.Root:
        try:
            pdf.generate_appearance_streams()
        except Exception:                                # noqa: BLE001 - keep the appearances there are
            pass
    mode = "all" if annots and widgets else "screen" if annots else "all"
    if annots and not widgets:
        # flatten everything but form fields: hide widgets from qpdf, put them back afterwards
        kept = {}
        for i, p in enumerate(pdf.pages):
            arr = p.obj.get("/Annots")
            if arr is None:
                continue
            kept[i] = [a for a in arr if str(a.get("/Subtype", "")) == "/Widget"]
            p.obj.Annots = Array([a for a in arr if str(a.get("/Subtype", "")) != "/Widget"])
        pdf.flatten_annotations("all")
        for i, ws in kept.items():
            if ws:
                pdf.pages[i].obj.Annots = Array(ws)
    elif annots or widgets:
        pdf.flatten_annotations(mode)
        if widgets and "/AcroForm" in pdf.Root:
            del pdf.Root["/AcroForm"]
    for p in pdf.pages:                                  # pop-ups belonged to annotations that are gone
        arr = p.obj.get("/Annots")
        if arr is not None:
            left = [a for a in arr if str(a.get("/Subtype", "")) != "/Popup"]
            if left:
                p.obj.Annots = Array(left)
            else:
                del p.obj["/Annots"]
    doc._edited()


ENCRYPT_KEEP, ENCRYPT_NONE, ENCRYPT_RC4_40, ENCRYPT_RC4_128, ENCRYPT_AES_128, ENCRYPT_AES_256 = 0, 1, 2, 3, 4, 5


def _permissions(bits: int) -> pikepdf.Permissions:
    if bits is None or bits == -1:
        return pikepdf.Permissions()
    on = lambda b: bool(bits & b)                         # noqa: E731
    return pikepdf.Permissions(
        accessibility=on(512), extract=on(16), modify_annotation=on(32), modify_assembly=on(1024),
        modify_form=on(256), modify_other=on(8), print_lowres=on(4), print_highres=on(2048))


def to_bytes(doc, encryption: int = ENCRYPT_KEEP, user_pw: str = "", owner_pw: str = "", permissions: int = -1,
             garbage: int = 0, use_objstms: int = 0, **_ignored) -> bytes:
    """The document as PDF bytes, optionally with a password (AES-256 by default for any encryption asked for)."""
    pdf = doc._editable().pdf
    kw = {"compress_streams": True}
    kw["object_stream_mode"] = (pikepdf.ObjectStreamMode.generate if use_objstms
                                else pikepdf.ObjectStreamMode.preserve)
    # (qpdf writes only what the document still uses: removed text and pictures don't stay in the file)
    if encryption == ENCRYPT_NONE:
        kw["encryption"] = False
    elif encryption and encryption != ENCRYPT_KEEP:
        r, aes = {ENCRYPT_RC4_40: (2, False), ENCRYPT_RC4_128: (3, False), ENCRYPT_AES_128: (4, True)}.get(
            encryption, (6, True))
        kw["encryption"] = pikepdf.Encryption(user=user_pw or "", owner=owner_pw or user_pw or "", R=r, aes=aes,
                                              allow=_permissions(permissions))
    elif doc._keep_pw:                                   # keep the password it was opened with
        kw["encryption"] = pikepdf.Encryption(user=doc._keep_pw, owner=doc._keep_pw, R=6)
    else:
        kw["encryption"] = False
    buf = io.BytesIO()
    pdf.save(buf, **kw)
    return buf.getvalue()


# ------------------------------------------------------------------ pictures as documents
def _natural(name: str) -> list:
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def zip_pdf(data: bytes) -> bytes:
    """A comic book (CBZ: a zip of pictures, a page each, in name order) or an EPUB book (laid out by
    dahon.epub) as a PDF. XPS documents are converted by PyMuPDF when it's installed (an optional add-on:
    pip install pymupdf)."""
    import zipfile
    from . import FileDataError
    from ._limits import SafeZip, check_picture
    try:
        z = SafeZip(data)                                # refuses zip bombs (see _limits)
    except zipfile.BadZipFile as e:
        raise FileDataError(f"not a document Dahon can read: {e}") from e
    names = z.namelist()
    pics = sorted((n for n in names if n.lower().endswith((".png", ".jpg", ".jpeg")) and not n.startswith("__MACOSX/")),
                  key=_natural)
    from .epub import is_epub
    book = is_epub(data)
    if book:
        from .epub import to_pdf
        try:
            return to_pdf(data)
        except (ValueError, KeyError, RecursionError) as e:
            raise FileDataError(f"this EPUB can't be read: {e}") from e
    xps = any(n.lower().endswith((".fdoc", ".fpage")) for n in names)
    if pics and not xps:
        out = pikepdf.new()
        for n in pics:
            pic = z.read(n)
            check_picture(pic, n)
            one = pikepdf.open(io.BytesIO(image_pdf(pic)))
            out.pages.extend(one.pages)
        buf = io.BytesIO()
        out.save(buf)
        return buf.getvalue()
    try:
        import pymupdf
    except ImportError:
        kind = "XPS" if xps else "These"
        raise FileDataError(f"{kind} files need the optional converter: pip install pymupdf") from None
    with pymupdf.open(stream=data, filetype="xps" if xps else "cbz") as d:
        return d.convert_to_pdf()


PICTURE_MAGIC = (b"\x89PNG", b"\xff\xd8", b"II*\x00", b"MM\x00*", b"BM", b"GIF8", b"RIFF")


def is_picture(head: bytes) -> bool:
    """PNG, JPEG, TIFF, BMP, GIF or WebP (by their first bytes)."""
    return any(head.startswith(m) for m in PICTURE_MAGIC) and (not head.startswith(b"RIFF") or b"WEBP" in head[:16])


def picture_frames(data: bytes) -> list:
    """A picture as PNG / JPEG bytes Dahon can place, one per frame (a multi-page TIFF gives several). PNG and JPEG
    pass through; anything else goes through Pillow, keeping its resolution."""
    from .edit import _png
    if data[:2] == b"\xff\xd8":
        return [data]
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        try:
            _png(data)
            return [data]
        except (ValueError, KeyError):
            pass                                       # 16-bit or interlaced: Pillow rewrites it
    from PIL import Image, ImageSequence
    im = Image.open(io.BytesIO(data))
    dpi = im.info.get("dpi")
    out = []
    for frame in ImageSequence.Iterator(im):
        f = frame.copy()
        if f.mode not in ("RGB", "RGBA", "L"):
            alpha = "A" in f.mode or "transparency" in f.info
            f = f.convert("RGBA" if alpha else "L" if f.mode in ("1", "I", "I;16", "F") else "RGB")
        buf = io.BytesIO()
        f.save(buf, "PNG", **({"dpi": tuple(int(round(float(v))) for v in dpi)} if dpi else {}))
        out.append(buf.getvalue())
    return out


def image_pdf(data: bytes) -> bytes:
    """A PDF showing a picture, a page per frame, at its resolution or else 96 dpi (as MuPDF converts pictures)."""
    frames = picture_frames(data)
    if len(frames) > 1:
        out = pikepdf.new()
        for fr in frames:
            out.pages.extend(pikepdf.open(io.BytesIO(image_pdf(fr))).pages)
        buf = io.BytesIO()
        out.save(buf)
        return buf.getvalue()
    data = frames[0]
    from .edit import _jpeg_size, _png, image_xobject
    pdf = pikepdf.new()
    if data[:2] == b"\xff\xd8":
        w, h, _ = _jpeg_size(data)
    else:
        w, h = _png(data)[:2]
    dpi = _png_dpi(data) or _jpeg_dpi(data) or 96
    pw, ph = w * 72 / dpi[0] if isinstance(dpi, tuple) else w * 72 / dpi, \
        h * 72 / dpi[1] if isinstance(dpi, tuple) else h * 72 / dpi
    img = image_xobject(pdf, data)
    content = pdf.make_stream(f"q {_f(pw)} 0 0 {_f(ph)} 0 0 cm /Im0 Do Q".encode())
    page = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, pw, ph]), Contents=content,
                                        Resources=Dictionary(XObject=Dictionary(Im0=img))))
    pdf.pages.append(pikepdf.Page(page))
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _png_dpi(data: bytes):
    import struct
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    while pos + 8 <= len(data):
        n, tag = struct.unpack(">I4s", data[pos:pos + 8])
        if tag == b"pHYs" and n == 9:
            x, y, unit = struct.unpack(">IIB", data[pos + 8:pos + 17])
            if unit == 1 and x and y:
                return (round(x * 0.0254), round(y * 0.0254))
        if tag in (b"IDAT", b"IEND"):
            return None
        pos += 12 + n
    return None


def _jpeg_dpi(data: bytes):
    if data[:2] != b"\xff\xd8" or data[6:11] != b"JFIF\x00":
        return None
    unit, x, y = data[13], int.from_bytes(data[14:16], "big"), int.from_bytes(data[16:18], "big")
    if unit == 1 and x and y:
        return (x, y)
    if unit == 2 and x and y:
        return (round(x * 2.54), round(y * 2.54))
    return None
