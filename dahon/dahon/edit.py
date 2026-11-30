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
import uuid

import pikepdf
from pikepdf import Array, Dictionary, Name, String

# PyMuPDF's numbers for annotation types and line ends, so existing code keeps working
TYPES = ["Text", "Link", "FreeText", "Line", "Square", "Circle", "Polygon", "PolyLine", "Highlight", "Underline",
         "Squiggly", "StrikeOut", "Stamp", "Caret", "Ink", "Popup", "FileAttachment", "Sound", "Movie", "Widget",
         "Screen", "PrinterMark", "TrapNet", "Watermark", "3D", "Redact"]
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
        import io
        buf = io.BytesIO()
        self.pdf.save(buf, object_stream_mode=pikepdf.ObjectStreamMode.preserve, compress_streams=True)
        return buf.getvalue()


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
        x0, y0, x1, y1 = self._g.rect_pdf(rect)
        name = self.type[1]
        if name in ("Square", "Circle"):
            self.obj.RD = Array([max(1.0, self._width() / 2)] * 4)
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
