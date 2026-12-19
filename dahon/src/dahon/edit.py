"""Dahon's editing side: annotations that can be created, changed and removed, with their appearance drawn here.

The editable document is held by pikepdf (qpdf; MPL-2.0), which gives every object its number ("xref", as Kulo
uses them). PDFium keeps reading and drawing: after an edit, Dahon reopens it from the new state when something
is next read or drawn. The interface is PyMuPDF's (page.add_highlight_annot, annot.set_colors, annot.update(), ...).

Appearances follow the PDF spec and draw like MuPDF's (checked by tests/edit_test.py against PyMuPDF's own).
Coordinates are PyMuPDF's: the top left of the unrotated page (its crop box), y down.
"""
from __future__ import annotations

import datetime
import math
import re
import uuid

import pikepdf
from pikepdf import Array, Dictionary, Name, String

# PyMuPDF's numbers for annotation types and line ends, so existing code keeps working
TYPES = ["Text", "Link", "FreeText", "Line", "Square", "Circle", "Polygon", "PolyLine", "Highlight", "Underline",
         "Squiggly", "StrikeOut", "Redact", "Stamp", "Caret", "Ink", "Popup", "FileAttachment", "Sound", "Movie",
         "RichMedia", "Widget", "Screen", "PrinterMark", "TrapNet", "Watermark", "3D", "Projection"]
LINE_ENDS = ["None", "Square", "Circle", "Diamond", "OpenArrow", "ClosedArrow", "Butt", "ROpenArrow",
             "RClosedArrow", "Slash"]
SKIPPED = ("Link", "Widget", "Popup")                # page.annots() leaves these out, like PyMuPDF
F_HIDDEN, F_PRINT, F_NOZOOM, F_NOROTATE, F_NOVIEW = 2, 4, 8, 16, 32
KAPPA = 0.5522847498                                 # Bezier circle constant
DEFAULT_COLORS = {"Highlight": (1, 1, 0), "Underline": (0, 1, 0), "StrikeOut": (1, 0, 0), "Squiggly": (1, 0, 1),
                  "Text": (1, 1, 0)}


def _f(v) -> str:
    """A number for a content stream: short, no exponent."""
    s = f"{float(v):.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _now() -> String:
    t = datetime.datetime.now().astimezone()
    off = t.strftime("%z")
    return String(t.strftime("D:%Y%m%d%H%M%S") + (f"{off[:3]}'{off[3:]}'" if off else ""))


def _rgb_ops(color, stroke: bool) -> str:
    """'r g b RG' (or g/G, k/K) for a colour given as 1, 3 or 4 numbers."""
    c = [float(x) for x in color]
    op = {1: "g", 3: "rg", 4: "k"}.get(len(c))
    if op is None:
        return ""
    return " ".join(_f(x) for x in c) + " " + (op.upper() if stroke else op)


class Geometry:
    """PyMuPDF coordinates <-> PDF user space for one page (its crop box)."""

    def __init__(self, page_obj):
        box = page_obj.get("/CropBox") or page_obj.get("/MediaBox")
        node = page_obj
        while box is None and node.get("/Parent") is not None:          # inherited from the page tree
            node = node.Parent
            box = node.get("/CropBox") or node.get("/MediaBox")
        v = [float(x) for x in (box or [0, 0, 612, 792])]
        self.x0, self.y0, self.x1, self.y1 = min(v[0], v[2]), min(v[1], v[3]), max(v[0], v[2]), max(v[1], v[3])

    def pdf(self, x, y):
        return float(x) + self.x0, self.y1 - float(y)

    def mu(self, x, y):
        return float(x) - self.x0, self.y1 - float(y)

    def rect_pdf(self, r):
        (ax, ay), (bx, by) = self.pdf(r[0], r[1]), self.pdf(r[2], r[3])
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)

    def rect_mu(self, r):
        (ax, ay), (bx, by) = self.mu(r[0], r[1]), self.mu(r[2], r[3])
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


# ------------------------------------------------------------------ the editable document
class Editable:
    """The pikepdf side of a dahon Document, made on the first edit."""

    def __init__(self, doc):
        import io
        self.doc = doc
        src = doc._src
        if not isinstance(src, bytes):
            with open(src, "rb") as f:                 # read into memory: never keeps the file open
                src = f.read()
        self.pdf = pikepdf.open(io.BytesIO(src), password=doc._password or "")

    def page(self, i: int):
        return self.pdf.pages[i].obj

    def tobytes(self) -> bytes:
        """The edited document as PDF bytes, every object keeping its number (so xrefs held by an app, e.g. Kulo's
        selection, still mean the same objects after an undo snapshot is reopened; qpdf's writer renumbers).
        Written without a password (PDFium reopens it; saving can encrypt again) and without object streams."""
        return write_numbered(self.pdf)


_LENGTH = re.compile(rb"/Length(?=[\s/\[<(])\s*(?:\d+\s+\d+\s+R|\d+)")


def write_numbered(pdf) -> bytes:
    """A PDF file of `pdf` with every object under its own number and generation (a classic xref table)."""
    parts = [b"%PDF-" + pdf.pdf_version.encode() + b"\n%\xe2\xe3\xcf\xd3\n"]
    pos = len(parts[0])
    offsets = {}
    known, plain = {}, 0
    for o in pdf.objects:
        og = getattr(o, "objgen", None)
        if og is None:
            plain += 1                                   # an indirect number: pikepdf gives just its value
        elif og[0]:
            known[og[0]] = og[1]
    top = (max(known) if known else 0) + plain
    null = pikepdf.ObjectType.null
    for num in range(1, top + 1):
        gen = known.get(num, 0)
        try:
            obj = pdf.get_object((num, gen))
        except (ValueError, pikepdf.PdfError):
            continue
        if obj is None:
            continue
        if not isinstance(obj, pikepdf.Object):
            txt = ("true" if obj else "false") if isinstance(obj, bool) else _f(obj) if not isinstance(obj, int) \
                else str(obj)
            chunk = b"%d %d obj\n%s\nendobj\n" % (num, gen, txt.encode())
        elif obj._type_code == null:
            continue
        elif isinstance(obj, pikepdf.Stream):
            t = obj.get("/Type")
            if t is not None and str(t) in ("/ObjStm", "/XRef"):     # their objects are written one by one
                continue
            raw = obj.read_raw_bytes()
            head, n = _LENGTH.subn(b"/Length %d" % len(raw), obj.stream_dict.unparse(resolved=True), count=1)
            if not n:
                head = head.rstrip()[:-2] + b" /Length %d >>" % len(raw)
            offsets[num] = (pos, gen)
            for c in (b"%d %d obj\n" % (num, gen), head, b"\nstream\n", raw, b"\nendstream\nendobj\n"):
                parts.append(c)
                pos += len(c)
            continue
        else:
            chunk = b"%d %d obj\n" % (num, gen) + obj.unparse(resolved=True) + b"\nendobj\n"
        offsets[num] = (pos, gen)
        parts.append(chunk)
        pos += len(chunk)
    size = (max(offsets) + 1) if offsets else 1
    rows = [b"xref\n0 %d\n0000000000 65535 f \n" % size]
    for k in range(1, size):
        o = offsets.get(k)
        rows.append(b"%010d %05d n \n" % o if o else b"0000000000 00001 f \n")
    tr = Dictionary(Size=size)
    for k in ("/Root", "/Info", "/ID"):
        if k in pdf.trailer:
            tr[k] = pdf.trailer[k]
    rows.append(b"trailer\n" + tr.unparse(resolved=True) + b"\nstartxref\n%d\n%%%%EOF\n" % pos)
    parts += rows
    return b"".join(parts)


def annots_array(pdf, page_obj, make: bool = False):
    arr = page_obj.get("/Annots")
    if arr is None:
        if not make:
            return None
        page_obj.Annots = pdf.make_indirect(Array())
        arr = page_obj.Annots
    return arr


# ------------------------------------------------------------------ annotations that can be changed
class LiveAnnot:
    """An annotation in the editable document. Changes go straight into the PDF; update() redraws its look."""

    def __init__(self, page, obj):
        self.parent = page                             # the dahon Page
        self.obj = obj
        self._g = Geometry(page._edit_obj())

    def _touch(self):
        self.parent.parent._edited()

    # -- what it is
    @property
    def xref(self) -> int:
        return self.obj.objgen[0]

    @property
    def type(self) -> tuple:
        name = str(self.obj.get("/Subtype", "/Unknown"))[1:]
        return (TYPES.index(name) if name in TYPES else -1, name)

    @property
    def rect(self):
        from dahon import Rect
        r = self.obj.get("/Rect")
        return Rect(*self._g.rect_mu([float(x) for x in r])) if r is not None else Rect()

    @property
    def colors(self) -> dict:
        c, ic = self.obj.get("/C"), self.obj.get("/IC")
        return {"stroke": [float(x) for x in c] if c is not None else [],
                "fill": [float(x) for x in ic] if ic is not None else []}

    @property
    def opacity(self) -> float:
        ca = self.obj.get("/CA")
        return float(ca) if ca is not None else -1.0

    @property
    def border(self) -> dict:
        bs = self.obj.get("/BS")
        width, dashes, style = -1.0, (), "S"
        if bs is not None:
            if bs.get("/W") is not None:
                width = float(bs.W)
            if bs.get("/D") is not None:
                dashes = tuple(int(float(x)) for x in bs.D)
            if bs.get("/S") is not None:
                style = str(bs.S)[1:]
        elif self.obj.get("/Border") is not None and len(self.obj.Border) >= 3:
            width = float(self.obj.Border[2])
        return {"width": width, "dashes": dashes, "style": style, "clouds": -1}

    @property
    def flags(self) -> int:
        return int(self.obj.get("/F", 0))

    @property
    def info(self) -> dict:
        def s(k):
            v = self.obj.get(k)
            return str(v) if v is not None else ""
        return {"content": s("/Contents"), "title": s("/T"), "subject": s("/Subj"), "name": s("/Name")[1:]
                if s("/Name").startswith("/") else s("/Name"), "creationDate": s("/CreationDate"),
                "modDate": s("/M"), "id": s("/NM")}

    @property
    def line_ends(self) -> tuple:
        le = self.obj.get("/LE")
        if le is None:
            return (0, 0)
        names = [str(x)[1:] for x in le]
        return tuple(LINE_ENDS.index(n) if n in LINE_ENDS else 0 for n in (names + ["None", "None"])[:2])

    @property
    def vertices(self):
        """Points in PyMuPDF coordinates: quad points (4 per quad) for text markup, the two ends of a line,
        a list of strokes for ink, the corners of a polygon / polyline; None otherwise."""
        from dahon import Point
        name = self.type[1]

        def pts(arr):
            v = [float(x) for x in arr]
            return [Point(*self._g.mu(v[k], v[k + 1])) for k in range(0, len(v) - 1, 2)]
        if name in ("Highlight", "Underline", "StrikeOut", "Squiggly") and self.obj.get("/QuadPoints") is not None:
            return pts(self.obj.QuadPoints)
        if name == "Line" and self.obj.get("/L") is not None:
            return pts(self.obj.L)
        if name in ("Polygon", "PolyLine") and self.obj.get("/Vertices") is not None:
            return pts(self.obj.Vertices)
        if name == "Ink" and self.obj.get("/InkList") is not None:
            return [pts(stroke) for stroke in self.obj.InkList]
        return None

    @property
    def is_hidden(self) -> bool:
        return bool(self.flags & F_HIDDEN)

    # -- changing it (PyMuPDF's setters; call update() to redraw, as with PyMuPDF)
    def set_colors(self, colors=None, stroke=None, fill=None):
        if colors:
            stroke, fill = colors.get("stroke", stroke), colors.get("fill", fill)
        if stroke is not None:
            if len(stroke):
                self.obj.C = Array([float(x) for x in stroke])
            elif "/C" in self.obj:
                del self.obj["/C"]
        if fill is not None:
            if len(fill):
                self.obj.IC = Array([float(x) for x in fill])
            elif "/IC" in self.obj:
                del self.obj["/IC"]
        self._touch()

    def set_border(self, border=None, width=None, dashes=None, style=None, clouds=None):
        if border:
            width, dashes = border.get("width", width), border.get("dashes", dashes)
        bs = self.obj.get("/BS")
        if bs is None:
            bs = Dictionary(Type=Name.Border)
            self.obj.BS = bs
            bs = self.obj.BS
        if width is not None and width >= 0:
            bs.W = float(width)
        if dashes is not None:
            if dashes:
                bs.D = Array([float(x) for x in dashes])
                bs.S = Name.D
            else:
                if "/D" in bs:
                    del bs["/D"]
                bs.S = Name.S
        if "/Border" in self.obj:
            del self.obj["/Border"]
        self._touch()

    def set_opacity(self, opacity):
        if opacity is None or opacity < 0 or opacity >= 1:
            if "/CA" in self.obj:
                del self.obj["/CA"]
        else:
            self.obj.CA = float(opacity)
        self._touch()

    def set_info(self, info=None, content=None, title=None, subject=None, creationDate=None, modDate=None):
        if info:
            content, title, subject = info.get("content", content), info.get("title", title), info.get("subject", subject)
        for key, val in (("/Contents", content), ("/T", title), ("/Subj", subject),
                         ("/CreationDate", creationDate), ("/M", modDate)):
            if val is not None:
                self.obj[key] = String(val)
        self._touch()

    def set_flags(self, flags: int):
        self.obj.F = int(flags)
        self._touch()

    def set_line_ends(self, start: int, end: int):
        self.obj.LE = Array([Name("/" + LINE_ENDS[start]), Name("/" + LINE_ENDS[end])])
        self._touch()

    def set_rect(self, rect):
        """Move / resize. For rectangles, circles, notes, text boxes and stamps the rect is the visible box."""
        name = self.type[1]
        if name in ("Polygon", "PolyLine", "Ink", "Line"):      # (PyMuPDF: these are moved by their points)
            return
        x0, y0, x1, y1 = self._g.rect_pdf(rect)
        if name in ("Square", "Circle"):
            # PyMuPDF's rule: the given rect is where the outline runs; /Rect grows by the margin (/RD) around it
            rd = max(1.0, self._width() / 2)
            self.obj.RD = Array([rd] * 4)
            x0, y0, x1, y1 = min(x0, x1) - rd, min(y0, y1) - rd, max(x0, x1) + rd, max(y0, y1) + rd
        self.obj.Rect = Array([x0, y0, x1, y1])
        self._touch()

    def set_vertices(self, points):
        """New corners (polygon / polyline), ends (line) or strokes (ink), in PyMuPDF coordinates."""
        name = self.type[1]
        flat = lambda ps: Array([c for p in ps for c in self._g.pdf(p[0], p[1])])   # noqa: E731
        if name == "Ink":
            self.obj.InkList = Array([flat(s) for s in points])
        elif name == "Line":
            self.obj.L = flat(points[:2])
        else:
            self.obj.Vertices = flat(points)
        self._touch()

    # -- drawing its appearance
    def _width(self) -> float:
        w = self.border["width"]
        return 1.0 if w is None or w < 0 else w

    def update(self, fill_color=None, **_ignored):
        """Redraw the appearance from the annotation's properties (like PyMuPDF's update())."""
        name = self.type[1]
        draw = _DRAW.get(name)
        if draw is None:                               # stamps, files ...: keep the appearance they have
            return
        if fill_color is not None:
            self.set_colors(fill=fill_color)
        draw(self)
        self.obj.M = _now()
        self._touch()

    def _set_ap(self, bbox, content: str, gs: dict | None = None, extra_resources: dict | None = None):
        """Make /AP /N: a form XObject over bbox (PDF space) drawing `content`."""
        pdf = self.parent.parent._editable().pdf
        res = Dictionary()
        if gs:                                         # keys are PDF names ("/CA", "/BM"): passed as a mapping
            res.ExtGState = Dictionary({"/H": Dictionary(dict(gs))})
        for k, v in (extra_resources or {}).items():
            res[k] = v
        prefix = "q\n/H gs\n" if gs else "q\n"
        stream = pikepdf.Stream(pdf, (prefix + content + "\nQ\n").encode("latin-1"))
        stream.Type, stream.Subtype = Name.XObject, Name.Form
        stream.BBox = Array([float(v) for v in bbox])
        stream.Matrix = Array([1, 0, 0, 1, 0, 0])
        stream.Resources = res
        self.obj.AP = Dictionary(N=pdf.make_indirect(stream))
        self.obj.Rect = Array([float(v) for v in bbox])

    def _gs(self, multiply: bool = False) -> dict | None:
        gs = {}
        op = self.opacity
        if 0 <= op < 1:
            gs["/CA"], gs["/ca"] = op, op
        if multiply:
            gs["/BM"] = Name.Multiply
        return gs or None

    def _setAP(self, buffer, rect=0):                     # noqa: N802 - PyMuPDF's name
        """Replace the drawing of the annotation's look (PyMuPDF's _setAP), as another app might have made it."""
        ap = self.obj.get("/AP")
        n = ap.get("/N") if ap is not None else None
        if not isinstance(n, pikepdf.Stream):
            r = [float(x) for x in self.obj.Rect]
            self._set_ap((min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])), "")
            n = self.obj.AP.N
        n.write(bytes(buffer))
        self._touch()

    def get_pixmap(self, matrix=None, dpi=None, alpha=True, **_ignored):
        """This annotation drawn on its own (no page content), positioned like PyMuPDF's: x, y in page pixels."""
        return self.parent._annot_pixmap(self, matrix=matrix, dpi=dpi, alpha=alpha)


# ------------------------------------------------------------------ drawing, per type (PDF space)
def _quads(a) -> list:
    v = [float(x) for x in a.obj.get("/QuadPoints", [])]
    return [v[k:k + 8] for k in range(0, len(v) - 7, 8)]


def _quad_frame(q):
    """(ll, lr, ul, ur, h, ux, uy, bx, by): corners, height, unit 'up' vector, unit baseline vector."""
    ul, ur, ll, lr = (q[0], q[1]), (q[2], q[3]), (q[4], q[5]), (q[6], q[7])
    bx, by = lr[0] - ll[0], lr[1] - ll[1]
    blen = math.hypot(bx, by) or 1.0
    ux, uy = ul[0] - ll[0], ul[1] - ll[1]
    h = math.hypot(ux, uy) or 1.0
    return ll, lr, ul, ur, h, ux / h, uy / h, bx / blen, by / blen


def _bbox(points, pad: float):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def _draw_markup(a):
    name = a.type[1]
    color = a.obj.get("/C")
    if color is None:
        a.obj.C = Array(list(DEFAULT_COLORS.get(name, (1, 1, 0))))
    col = [float(x) for x in a.obj.C]
    ops, pts = [], []
    for q in _quads(a):
        ll, lr, ul, ur, h, ux, uy, bx, by = _quad_frame(q)
        if name == "Highlight":
            k = 0.23571 * h                              # MuPDF's rounded ends
            c1 = (ll[0] - k * bx + k * ux, ll[1] - k * by + k * uy)
            c2 = (ul[0] - k * bx - k * ux, ul[1] - k * by - k * uy)
            c3 = (ur[0] + k * bx - k * ux, ur[1] + k * by - k * uy)
            c4 = (lr[0] + k * bx + k * ux, lr[1] + k * by + k * uy)
            ops.append(f"{_f(ll[0])} {_f(ll[1])} m {_f(c1[0])} {_f(c1[1])} {_f(c2[0])} {_f(c2[1])} "
                       f"{_f(ul[0])} {_f(ul[1])} c {_f(ur[0])} {_f(ur[1])} l {_f(c3[0])} {_f(c3[1])} "
                       f"{_f(c4[0])} {_f(c4[1])} {_f(lr[0])} {_f(lr[1])} c f")
            pts += [ll, lr, ul, ur, (ll[0] - k * bx, ll[1] - k * by), (lr[0] + k * bx, lr[1] + k * by)]
            continue
        lw = h / 16
        if name in ("Underline", "StrikeOut"):
            t = 1 / 7 if name == "Underline" else 3 / 7
            p0 = (ll[0] + ux * h * t, ll[1] + uy * h * t)
            p1 = (lr[0] + ux * h * t, lr[1] + uy * h * t)
            ops.append(f"{_f(lw)} w {_f(p0[0])} {_f(p0[1])} m {_f(p1[0])} {_f(p1[1])} l S")
        else:                                            # Squiggly: a zigzag along the bottom
            step = h / 7
            length = math.hypot(lr[0] - ll[0], lr[1] - ll[1])
            n = max(1, int(length / step))
            seg = [f"{_f(lw)} w {_f(ll[0])} {_f(ll[1])} m"]
            for k in range(1, n + 1):
                up = step if k % 2 else 0
                x = ll[0] + bx * k * step + ux * up
                y = ll[1] + by * k * step + uy * up
                seg.append(f"{_f(x)} {_f(y)} l")
            ops.append(" ".join(seg) + " S")
        pts += [ll, lr, ul, ur]
    if not pts:
        return
    pad = 1.0 + (max(_quad_frame(q)[4] for q in _quads(a)) / 16 if name != "Highlight" else 0)
    bbox = _bbox(pts, pad)
    stroke = name != "Highlight"
    a._set_ap(bbox, _rgb_ops(col, stroke) + "\n" + "\n".join(ops), a._gs(multiply=name == "Highlight"))
    if name == "Highlight":
        a.obj.BM = Name.Multiply


def _dash(a) -> str:
    d = a.border["dashes"]
    return f"[{' '.join(_f(x) for x in d)}] 0 d\n" if d else ""


def _shape_head(a, fillable: bool) -> tuple[str, bool]:
    w = a._width()
    head = f"{_f(w)} w\n" + _dash(a)
    c, ic = a.obj.get("/C"), a.obj.get("/IC")
    if c is not None and len(c):
        head += _rgb_ops(c, True) + "\n"
    filled = fillable and ic is not None and len(ic) > 0
    if filled:
        head += _rgb_ops(ic, False) + "\n"
    return head, filled


def _paint(a, filled: bool) -> str:
    c = a.obj.get("/C")
    stroked = c is not None and len(c) > 0 and a._width() > 0
    return "b" if filled and stroked else "f" if filled else "S" if stroked else "n"


def _draw_square_circle(a):
    # MuPDF's layout: the outline's centre line sits RD = max(1, width / 2) inside /Rect, so a thin outline
    # lands exactly on the rect it was drawn for (which /Rect exceeds by 1) and a thick one stays inside /Rect
    w = a._width()
    r = [float(x) for x in a.obj.Rect]
    x0, y0, x1, y1 = min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])
    inset = max(1.0, w / 2)
    a.obj.RD = Array([inset] * 4)
    ix0, iy0, ix1, iy1 = x0 + inset, y0 + inset, x1 - inset, y1 - inset
    head, filled = _shape_head(a, True)
    if a.type[1] == "Square":
        path = f"{_f(ix0)} {_f(iy0)} {_f(ix1 - ix0)} {_f(iy1 - iy0)} re"
    else:
        cx, cy, rx, ry = (ix0 + ix1) / 2, (iy0 + iy1) / 2, (ix1 - ix0) / 2, (iy1 - iy0) / 2
        kx, ky = rx * KAPPA, ry * KAPPA
        path = (f"{_f(cx)} {_f(iy1)} m {_f(cx + kx)} {_f(iy1)} {_f(ix1)} {_f(cy + ky)} {_f(ix1)} {_f(cy)} c "
                f"{_f(ix1)} {_f(cy - ky)} {_f(cx + kx)} {_f(iy0)} {_f(cx)} {_f(iy0)} c "
                f"{_f(cx - kx)} {_f(iy0)} {_f(ix0)} {_f(cy - ky)} {_f(ix0)} {_f(cy)} c "
                f"{_f(ix0)} {_f(cy + ky)} {_f(cx - kx)} {_f(iy1)} {_f(cx)} {_f(iy1)} c")
    a._set_ap((x0, y0, x1, y1), head + path + "\n" + _paint(a, filled), a._gs())


def _line_end(kind: str, tip, back, w: float) -> tuple[str, list]:
    """Drawing for one line end at `tip`, the line coming from `back` (PDF space). (ops, extra points)"""
    if kind in ("None", ""):
        return "", []
    dx, dy = tip[0] - back[0], tip[1] - back[1]
    d = math.hypot(dx, dy) or 1.0
    ux, uy = dx / d, dy / d                      # pointing out of the line at this end
    size = 9 * w + 2 if kind in ("OpenArrow", "ClosedArrow", "ROpenArrow", "RClosedArrow") else 3 * w + 3
    if kind in ("ROpenArrow", "RClosedArrow"):
        ux, uy = -ux, -uy
    ang = math.radians(30)
    ca, sa = math.cos(ang), math.sin(ang)
    w1 = (tip[0] - size * (ux * ca - uy * sa), tip[1] - size * (uy * ca + ux * sa))
    w2 = (tip[0] - size * (ux * ca + uy * sa), tip[1] - size * (uy * ca - ux * sa))
    if kind in ("OpenArrow", "ROpenArrow"):
        return (f"{_f(w1[0])} {_f(w1[1])} m {_f(tip[0])} {_f(tip[1])} l {_f(w2[0])} {_f(w2[1])} l S"), [w1, w2]
    if kind in ("ClosedArrow", "RClosedArrow"):
        return (f"{_f(w1[0])} {_f(w1[1])} m {_f(tip[0])} {_f(tip[1])} l {_f(w2[0])} {_f(w2[1])} l h S"), [w1, w2]
    s = size / 2
    px, py = -uy, ux                              # across the line
    if kind == "Butt":
        a = (tip[0] + px * s, tip[1] + py * s)
        b = (tip[0] - px * s, tip[1] - py * s)
        return f"{_f(a[0])} {_f(a[1])} m {_f(b[0])} {_f(b[1])} l S", [a, b]
    if kind == "Slash":
        a = (tip[0] + (px * ca + ux * sa) * s, tip[1] + (py * ca + uy * sa) * s)
        b = (tip[0] - (px * ca + ux * sa) * s, tip[1] - (py * ca + uy * sa) * s)
        return f"{_f(a[0])} {_f(a[1])} m {_f(b[0])} {_f(b[1])} l S", [a, b]
    if kind == "Square":
        return f"{_f(tip[0] - s)} {_f(tip[1] - s)} {_f(2 * s)} {_f(2 * s)} re S", [(tip[0] - s, tip[1] - s),
                                                                                (tip[0] + s, tip[1] + s)]
    if kind == "Diamond":
        pts = [(tip[0] + s, tip[1]), (tip[0], tip[1] + s), (tip[0] - s, tip[1]), (tip[0], tip[1] - s)]
        return (f"{_f(pts[0][0])} {_f(pts[0][1])} m " + " ".join(f"{_f(x)} {_f(y)} l" for x, y in pts[1:])
                + " h S"), pts
    if kind == "Circle":
        k = s * KAPPA
        x, y = tip
        return (f"{_f(x + s)} {_f(y)} m {_f(x + s)} {_f(y + k)} {_f(x + k)} {_f(y + s)} {_f(x)} {_f(y + s)} c "
                f"{_f(x - k)} {_f(y + s)} {_f(x - s)} {_f(y + k)} {_f(x - s)} {_f(y)} c "
                f"{_f(x - s)} {_f(y - k)} {_f(x - k)} {_f(y - s)} {_f(x)} {_f(y - s)} c "
                f"{_f(x + k)} {_f(y - s)} {_f(x + s)} {_f(y - k)} {_f(x + s)} {_f(y)} c S"), [(x - s, y - s),
                                                                                           (x + s, y + s)]
    return "", []


def _ends(a, first, second, last_prev, last):
    le = a.obj.get("/LE")
    names = [str(x)[1:] for x in le] if le is not None else ["None", "None"]
    names = (names + ["None", "None"])[:2]
    w = a._width()
    o1, p1 = _line_end(names[0], first, second, w)
    o2, p2 = _line_end(names[1], last, last_prev, w)
    return "\n".join(x for x in (o1, o2) if x), p1 + p2


def _draw_line(a):
    v = [float(x) for x in a.obj.L]
    p, q = (v[0], v[1]), (v[2], v[3])
    head, _ = _shape_head(a, False)
    ends, extra = _ends(a, p, q, p, q)
    w = a._width()
    body = f"{_f(p[0])} {_f(p[1])} m {_f(q[0])} {_f(q[1])} l S"
    a._set_ap(_bbox([p, q] + extra, 2 * w), head + body + ("\n" + ends if ends else ""), a._gs())


def _draw_poly(a):
    v = [float(x) for x in a.obj.Vertices]
    pts = [(v[k], v[k + 1]) for k in range(0, len(v) - 1, 2)]
    if len(pts) < 2:
        return
    polygon = a.type[1] == "Polygon"
    head, filled = _shape_head(a, polygon)
    path = f"{_f(pts[0][0])} {_f(pts[0][1])} m " + " ".join(f"{_f(x)} {_f(y)} l" for x, y in pts[1:])
    if polygon:
        body = path + " h " + _paint(a, filled)
        extra = []
    else:
        ends, extra = _ends(a, pts[0], pts[1], pts[-2], pts[-1])
        body = path + " S" + ("\n" + ends if ends else "")
    w = a._width()
    a.obj.RD = Array([w] * 4)
    a._set_ap(_bbox(pts + extra, w), head + body, a._gs())


def _draw_ink(a):
    strokes = [[float(x) for x in s] for s in a.obj.InkList]
    pts_all = []
    paths = []
    for s in strokes:
        pts = [(s[k], s[k + 1]) for k in range(0, len(s) - 1, 2)]
        if not pts:
            continue
        pts_all += pts
        if len(pts) == 1:                              # a dot
            paths.append(f"{_f(pts[0][0])} {_f(pts[0][1])} m {_f(pts[0][0])} {_f(pts[0][1])} l")
        else:
            paths.append(f"{_f(pts[0][0])} {_f(pts[0][1])} m " + " ".join(f"{_f(x)} {_f(y)} l" for x, y in pts[1:]))
    if not pts_all:
        return
    w = a._width()
    head, _ = _shape_head(a, False)
    a.obj.RD = Array([3 * w] * 4)
    a._set_ap(_bbox(pts_all, 3 * w), head + "1 J 1 j\n" + "\n".join(paths) + "\nS", a._gs())


def _draw_note(a):
    """A sticky note: MuPDF's 'Note' icon, 16 x 16 at the top left of its rect."""
    r = [float(x) for x in a.obj.Rect]
    x0, y1 = min(r[0], r[2]), max(r[1], r[3])
    bbox = (x0, y1 - 16, x0 + 16, y1)
    if a.obj.get("/C") is None:
        a.obj.C = Array([1, 1, 0])
    col = _rgb_ops(a.obj.C, False)
    content = (f"1 0 0 1 {_f(x0)} {_f(y1 - 16)} cm\n{col}\n1 w\n0 G\n0.5 0.5 15 15 re\nb\n"
               "1 0 0 -1 4 12 cm\n0 g\n0 0 8 1 re\n0 2 8 1 re\n0 4 8 1 re\n0 6 8 1 re\nf")
    a._set_ap(bbox, content, a._gs())


_DRAW = {"Highlight": _draw_markup, "Underline": _draw_markup, "StrikeOut": _draw_markup,
         "Squiggly": _draw_markup, "Square": _draw_square_circle, "Circle": _draw_square_circle,
         "Line": _draw_line, "PolyLine": _draw_poly, "Polygon": _draw_poly, "Ink": _draw_ink, "Text": _draw_note}


# ------------------------------------------------------------------ making new ones (called by dahon.Page)
def new_annot(page, subtype: str, rect_pdf, **keys) -> LiveAnnot:
    ed = page.parent._editable()
    pdf = ed.pdf
    obj = page._edit_obj()
    d = Dictionary(Type=Name.Annot, Subtype=Name("/" + subtype), Rect=Array([float(v) for v in rect_pdf]),
                   F=F_PRINT, P=obj, NM=String("dahon-" + uuid.uuid4().hex[:12]), CreationDate=_now(), M=_now())
    for k, v in keys.items():
        d[k if k.startswith("/") else "/" + k] = v
    ref = pdf.make_indirect(d)
    annots_array(pdf, obj, make=True).append(ref)
    page.parent._edited()
    return LiveAnnot(page, ref)


def live_annots(page):
    arr = annots_array(page.parent._editable().pdf, page._edit_obj())
    out = []
    for ref in (arr or []):
        try:
            if str(ref.get("/Subtype", ""))[1:] in SKIPPED:
                continue
        except (AttributeError, TypeError):
            continue
        out.append(LiveAnnot(page, ref))
    return out


def delete_annot(page, annot: LiveAnnot):
    pdf = page.parent._editable().pdf
    arr = annots_array(pdf, page._edit_obj())
    if arr is None:
        return
    target = annot.obj.objgen
    popup = annot.obj.get("/Popup")
    popup_gen = popup.objgen if popup is not None else None
    keep = [r for r in arr if r.objgen not in (target, popup_gen)]
    page._edit_obj().Annots = pdf.make_indirect(Array(keep))
    page.parent._edited()


# ------------------------------------------------------------------ text boxes (FreeText), in the standard fonts
FAMILIES = {"helvetica": "Helvetica", "helv": "Helvetica", "arial": "Helvetica", "sans-serif": "Helvetica",
            "times": "Times", "times-roman": "Times", "tiro": "Times", "times new roman": "Times", "serif": "Times",
            "charis": "Times", "charis sil": "Times",            # not a standard PDF font: drawn in Times
            "courier": "Courier", "cour": "Courier", "courier new": "Courier", "monospace": "Courier"}
_DA_NAMES = {"Helvetica": "Helv", "Helvetica-Bold": "HeBo", "Helvetica-Oblique": "HeIt",
             "Helvetica-BoldOblique": "HeBI", "Times-Roman": "TiRo", "Times-Bold": "TiBo", "Times-Italic": "TiIt",
             "Times-BoldItalic": "TiBI", "Courier": "Cour", "Courier-Bold": "CoBo", "Courier-Oblique": "CoOb",
             "Courier-BoldOblique": "CoBO"}


def base14(family: str, bold: bool = False, italic: bool = False) -> str:
    """The standard PDF font for a family name and weight/style ("Times", True, False -> "Times-Bold")."""
    fam = FAMILIES.get((family or "Helvetica").strip().strip("'\"").lower(), "Helvetica")
    key = (bool(bold), bool(italic))
    if fam == "Times":
        return {(False, False): "Times-Roman", (True, False): "Times-Bold", (False, True): "Times-Italic",
                (True, True): "Times-BoldItalic"}[key]
    return fam + {(False, False): "", (True, False): "-Bold", (False, True): "-Oblique",
                  (True, True): "-BoldOblique"}[key]


def text_width(text: str, font: str, size: float) -> float:
    """Width in points of one line of `text` in a standard font."""
    from ._base14 import WIDTHS
    w = WIDTHS[font]
    return sum(w[b - 32] for b in text.encode("cp1252", errors="replace") if b >= 32) * size / 1000.0


def parse_style(ds: str) -> dict:
    """A FreeText /DS style ("font-family:Helvetica; font-weight:bold; font-size:14pt; color:#cc0000")."""
    import re
    ds = ds or ""
    s = {"family": "Helvetica", "bold": False, "italic": False, "size": 12.0, "color": (0.0, 0.0, 0.0)}
    m = re.search(r"font-family:\s*([^;]+)", ds)
    if m:
        s["family"] = m.group(1).split(",")[0].strip().strip("'\"")
    s["bold"] = bool(re.search(r"font-weight:\s*(bold|[6-9]00)", ds))
    s["italic"] = bool(re.search(r"font-style:\s*(italic|oblique)", ds))
    m = re.search(r"font-size:\s*([\d.]+)", ds)
    if m:
        s["size"] = float(m.group(1))
    m = re.search(r"(?<![-\w])color:\s*#([0-9a-fA-F]{6})", ds)
    if m:
        h = m.group(1)
        s["color"] = tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return s


def _style_of(a) -> dict:
    """Font, size and colour of a text box: from its rich-text style (/DS) or its plain one (/DA)."""
    import re
    ds = a.obj.get("/DS")
    if ds is not None:
        return parse_style(str(ds))
    da = str(a.obj.get("/DA", ""))
    s = {"family": "Helvetica", "bold": False, "italic": False, "size": 12.0, "color": (0.0, 0.0, 0.0)}
    m = re.search(r"/([\w-]+)\s+([\d.]+)\s+Tf", da)
    if m:
        s["size"] = float(m.group(2))
        name = m.group(1)
        font = next((f for f, n in _DA_NAMES.items() if n == name), None)
        if font is None:
            low = name.lower()
            font = "Times-Roman" if low.startswith("ti") else "Courier" if low.startswith("co") else "Helvetica"
        s["family"] = font.split("-")[0]
        s["bold"] = "Bold" in font
        s["italic"] = "Italic" in font or "Oblique" in font
    m = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+rg", da)
    if m:
        s["color"] = tuple(float(x) for x in m.groups())
    else:
        m = re.search(r"([\d.]+)\s+g\b", da)
        if m:
            s["color"] = (float(m.group(1)),) * 3
    return s


def wrap(text: str, font: str, size: float, width: float, measure=None) -> list:
    """Lines of `text` (its own line breaks kept) wrapped at spaces to fit `width` points. `measure(text, size)`
    for an embedded font; else the standard font `font`."""
    if measure is None:
        measure = lambda t, sz: text_width(t, font, sz)          # noqa: E731
    out = []
    for para in text.split("\n"):
        line = ""
        for w in para.split(" "):
            trial = w if not line else line + " " + w
            if line and measure(trial, size) > width + 0.01:
                out.append(line)
                line = w
            else:
                line = trial
        out.append(line)
    return out


def _pdf_text(text: str) -> str:
    """A content-stream string in WinAnsi (cp1252) for a standard font."""
    b = text.encode("cp1252", errors="replace").decode("latin-1")
    return "(" + b.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("\r", "\\r") + ")"


def _box_frame(rect, rot: int):
    """(width, height as the text sees it; matrix from the box's own frame (top left as read, y down) to PDF)."""
    x0, y0, x1, y1 = rect
    if rot in (90, 270):
        bw, bh = y1 - y0, x1 - x0
    else:
        bw, bh = x1 - x0, y1 - y0
    m = {0: (1, 0, 0, -1, x0, y1), 90: (0, 1, 1, 0, x0, y0), 180: (-1, 0, 0, 1, x1, y0),
         270: (0, -1, -1, 0, x1, y1)}[rot]
    return bw, bh, m


def _draw_freetext(a):
    """A text box: its fill, then its text wrapped to its width (first baseline 0.9 x size, lines 1.2 x size
    apart, like MuPDF), in a standard font; turned with the page when /Rotate is set."""
    st = _style_of(a)
    font = base14(st["family"], st["bold"], st["italic"])
    size = st["size"]
    text = str(a.obj.get("/Contents", ""))
    emb = _box_font(a, st, text)                    # an installed font (Charis SIL, or one for other scripts)
    r = [float(x) for x in a.obj.Rect]
    rect = (min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3]))
    x0, y0, x1, y1 = rect
    rot = int(a.obj.get("/Rotate", 0)) % 360
    bw, bh, m = _box_frame(rect, rot if rot in (0, 90, 180, 270) else 0)
    ops = []
    fill = a.obj.get("/C")
    box = f"{_f(x0)} {_f(y0)} {_f(x1 - x0)} {_f(y1 - y0)} re"
    if fill is not None and len(fill):
        ops.append(_rgb_ops(fill, False) + "\n" + box + " f")
    ops.append(box + " W n")
    ops.append(" ".join(_f(v) for v in m) + " cm")
    ops.append("BT\n/F0 " + _f(size) + " Tf\n" + _rgb_ops(st["color"], False))
    measure = emb.measure if emb is not None else None
    show = (lambda t: emb.show(t, size)) if emb is not None else (lambda t: _pdf_text(t) + " Tj")
    for k, line in enumerate(wrap(text, font, size, bw, measure)):
        y = 0.9 * size + k * 1.2 * size
        if k and y - 0.9 * size > bh:                 # past the bottom of the box
            break
        if line:
            ops.append(f"1 0 0 -1 0 {_f(y)} Tm {show(line)}")
    ops.append("ET")
    pdf = a.parent.parent._editable().pdf
    if emb is not None:
        fdict = emb.font
    else:
        fdict = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name("/" + font),
                                             Encoding=Name.WinAnsiEncoding))
    a.obj.DA = String(f"{_rgb_ops(st['color'], False)} /{_DA_NAMES[font]} {_f(size)} Tf")
    a.obj.RD = Array([0, 0, 0, 0])
    if a.obj.get("/BS") is None:
        a.obj.BS = Dictionary(W=0)
    a._set_ap(rect, "\n".join(ops), a._gs(), {"/Font": Dictionary({"/F0": fdict})})


def _box_font(a, st, text):
    """The embedded font a text box needs, or None for a standard one: its own family when it's installed and not
    one of the standard three (Charis SIL ...), else an installed font with all its characters when the standard
    fonts can't write them."""
    from .sysfonts import find_covering, find_family, needed_chars, standard_ok
    from .fonts import embedded, font_file
    doc = a.parent.parent
    fam = (st["family"] or "").strip()
    if FAMILIES.get(fam.lower()) is None or fam.lower().startswith("charis"):
        path = find_family(fam, st["bold"], st["italic"])
        if path:
            try:
                ff = font_file(path)
                if all(c in ff.cmap for c in needed_chars(text)):
                    return embedded(doc, path)
            except Exception:                            # noqa: BLE001 - an unreadable font: the fallbacks
                pass
    if standard_ok(text):
        return None
    path = find_covering(text, st["bold"])
    return embedded(doc, path) if path else None


_DRAW["FreeText"] = _draw_freetext


def css(family="Helvetica", bold=False, italic=False, size=12.0, color=(0, 0, 0)) -> str:
    """A /DS style string, as PyMuPDF writes it."""
    hexc = "".join(f"{round(max(0.0, min(1.0, float(c))) * 255):02x}" for c in color)
    return (f"font-family:{family}; font-weight:{'bold' if bold else 'normal'}; "
            f"font-style:{'italic' if italic else 'normal'}; font-size:{_f(size)}pt; color:#{hexc}")


# ------------------------------------------------------------------ image stamps
def _png(data: bytes) -> tuple:
    """(width, height, RGB bytes, alpha bytes or None) of an 8-bit, non-interlaced PNG."""
    import struct
    import zlib
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, plte, trns = 8, bytearray(), None, None
    w = h = ctype = depth = interlace = None
    while pos + 8 <= len(data):
        n, tag = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if tag == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif tag == b"PLTE":
            plte = body
        elif tag == b"tRNS":
            trns = body
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
    if depth != 8 or interlace:
        raise ValueError("only 8-bit, non-interlaced PNGs are supported")
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(bytes(idat))
    stride = w * bpp
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        ft = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif ft == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif ft == 4:
            for i in range(stride):
                la = line[i - bpp] if i >= bpp else 0
                up = prev[i]
                ul = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(up - ul), abs(la - ul), abs(la + up - 2 * ul)
                line[i] = (line[i] + (la if pa <= pb and pa <= pc else up if pb <= pc else ul)) & 255
        out[y * stride:(y + 1) * stride] = line
        prev = line
    n = w * h
    rgb = bytearray(n * 3)
    alpha = None
    if ctype == 6:
        rgb[0::3], rgb[1::3], rgb[2::3] = out[0::4], out[1::4], out[2::4]
        alpha = bytes(out[3::4])
    elif ctype == 2:
        rgb = out
    elif ctype in (0, 4):
        g = out[0::bpp]
        rgb[0::3] = rgb[1::3] = rgb[2::3] = g
        if ctype == 4:
            alpha = bytes(out[1::2])
    else:                                              # palette
        pal = [bytes(plte[k * 3:k * 3 + 3]) for k in range(len(plte) // 3)]
        rgb = bytearray(b"".join(pal[k] for k in out))
        if trns:
            alpha = bytes(trns[k] if k < len(trns) else 255 for k in out)
    return w, h, bytes(rgb), alpha


def _jpeg_size(data: bytes) -> tuple:
    """(width, height, components) from a JPEG's frame header."""
    import struct
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        if marker in (0xD8, 0x01, 0xFF) or 0xD0 <= marker <= 0xD7:
            pos += 1 if marker == 0xFF else 2
            continue
        n = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w, comps = struct.unpack(">HHB", data[pos + 5:pos + 10])
            return w, h, comps
        pos += 2 + n
    raise ValueError("not a JPEG with a frame header")


def image_xobject(pdf, data: bytes):
    """An image XObject (with a soft mask if it has transparency) from picture bytes: PNG and JPEG directly; TIFF,
    BMP, GIF, WebP and unusual PNGs through Pillow (the first frame)."""
    import zlib
    from .pages import picture_frames
    data = picture_frames(data)[0]
    if data[:2] == b"\xff\xd8":
        w, h, comps = _jpeg_size(data)
        img = pikepdf.Stream(pdf, data)
        img.Filter = Name.DCTDecode
        cs = {1: Name.DeviceGray, 3: Name.DeviceRGB, 4: Name.DeviceCMYK}[comps]
    else:
        w, h, rgb, alpha = _png(data)
        img = pikepdf.Stream(pdf, zlib.compress(rgb, 6))
        img.Filter = Name.FlateDecode
        cs = Name.DeviceRGB
        if alpha is not None and alpha.count(255) != len(alpha):
            sm = pikepdf.Stream(pdf, zlib.compress(alpha, 6))
            sm.Type, sm.Subtype, sm.Width, sm.Height = Name.XObject, Name.Image, w, h
            sm.ColorSpace, sm.BitsPerComponent, sm.Filter = Name.DeviceGray, 8, Name.FlateDecode
            img.SMask = pdf.make_indirect(sm)
    img.Type, img.Subtype, img.Width, img.Height = Name.XObject, Name.Image, w, h
    img.ColorSpace, img.BitsPerComponent = cs, 8
    return pdf.make_indirect(img)


def draw_stamp(a, image_ref):
    """An image stamp's look: the image filling its rect (BBox is the unit square, as PyMuPDF makes it)."""
    r = [float(x) for x in a.obj.Rect]
    rect = (min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3]))
    pdf = a.parent.parent._editable().pdf
    res = Dictionary(XObject=Dictionary({"/I": image_ref}))
    gs = a._gs()
    if gs:
        res.ExtGState = Dictionary({"/H": Dictionary(dict(gs))})
    stream = pikepdf.Stream(pdf, (("q\n/H gs\n" if gs else "q\n") + "/I Do\nQ\n").encode())
    stream.Type, stream.Subtype = Name.XObject, Name.Form
    stream.BBox = Array([0, 0, 1, 1])
    stream.Matrix = Array([1, 0, 0, 1, 0, 0])
    stream.Resources = res
    a.obj.AP = Dictionary(N=pdf.make_indirect(stream))
    a.obj.Rect = Array([float(v) for v in rect])


def _draw_image_stamp(a):
    """Redraw after a move or opacity change: the same image, the new rect."""
    ap = a.obj.get("/AP")
    try:
        image_ref = ap.N.Resources.XObject["/I"]
    except (AttributeError, KeyError, TypeError):
        return                                         # some other stamp: its own look is kept
    draw_stamp(a, image_ref)


_DRAW["Stamp"] = _draw_image_stamp


# ------------------------------------------------------------------ objects by number (PyMuPDF's xref_* calls)
def obj_kind(v) -> tuple:
    """PyMuPDF's (kind, value) for a dictionary value: ("string", text), ("name", "/X"), ("array", "[...]"), ..."""
    import decimal
    if v is None:
        return "null", "null"
    if isinstance(v, bool):
        return "bool", "true" if v else "false"
    if isinstance(v, int):
        return "int", str(v)
    if isinstance(v, (float, decimal.Decimal)):
        return "float", _f(v)
    if v.is_indirect:
        return "xref", f"{v.objgen[0]} 0 R"
    if isinstance(v, String):
        return "string", str(v)
    if isinstance(v, Name):
        return "name", str(v)
    src = v.unparse().decode("latin-1")
    if isinstance(v, Array):
        import re
        if all(isinstance(x, (int, float)) or type(x).__name__ == "Decimal" for x in v):
            return "array", "[" + " ".join(_f(x) for x in v) + "]"     # PyMuPDF's way of writing it
        return "array", re.sub(r"\s+\]", "]", re.sub(r"\[\s+", "[", src))
    if isinstance(v, Dictionary):
        return "dict", src
    return "unknown", src
