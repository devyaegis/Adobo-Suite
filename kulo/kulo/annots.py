"""Annotation objects: inspect, move/resize, restyle, duplicate (Preview-style direct editing).

Never keep Annot objects beyond the life of their Page — PyMuPDF crashes. Functions here take a page
and an xref and look the annotation up each time.
"""
from __future__ import annotations

import html
import logging
import re

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names

from . import fonts

log = logging.getLogger(__name__)

T = pymupdf
RECT_TYPES = {T.PDF_ANNOT_SQUARE, T.PDF_ANNOT_CIRCLE, T.PDF_ANNOT_FREE_TEXT, T.PDF_ANNOT_TEXT,
              T.PDF_ANNOT_STAMP}
VERTEX_TYPES = {T.PDF_ANNOT_LINE, T.PDF_ANNOT_INK, T.PDF_ANNOT_POLY_LINE, T.PDF_ANNOT_POLYGON}
TEXT_MARKUP = {T.PDF_ANNOT_HIGHLIGHT, T.PDF_ANNOT_UNDERLINE, T.PDF_ANNOT_STRIKE_OUT, T.PDF_ANNOT_SQUIGGLY}
FILLABLE = {T.PDF_ANNOT_SQUARE, T.PDF_ANNOT_CIRCLE, T.PDF_ANNOT_POLYGON, T.PDF_ANNOT_FREE_TEXT}
SKIP = {T.PDF_ANNOT_LINK, T.PDF_ANNOT_WIDGET, T.PDF_ANNOT_POPUP}


def get(page, xref):
    for a in page.annots():
        if a.xref == xref:
            return a
    return None


def at(page, point):
    """xref of the top-most (smallest) editable annotation under point, or None."""
    p = pymupdf.Point(point)
    hits = [(a.rect.width * a.rect.height, a.xref) for a in page.annots()
            if a.type[0] not in SKIP and pymupdf.Rect(a.rect).contains(p)]
    return min(hits)[1] if hits else None


def can_transform(atype) -> bool:
    return atype in RECT_TYPES or atype in VERTEX_TYPES


def parse_da(doc, xref):
    """FreeText default appearance -> (fontsize, (r,g,b))."""
    try:
        kind, da = doc.xref_get_key(xref, "DA")
    except Exception:
        log.debug("can't read /DA of annotation %s", xref, exc_info=True)
        return 12.0, (0, 0, 0)
    size = 12.0
    color = (0, 0, 0)
    m = re.search(r"([\d.]+)\s+Tf", da or "")
    if m:
        size = float(m.group(1))
    m = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+rg", da or "")
    if m:
        color = tuple(float(x) for x in m.groups())
    else:
        m = re.search(r"([\d.]+)\s+g\b", da or "")
        if m:
            g = float(m.group(1))
            color = (g, g, g)
    return size, color


def info(page, xref) -> dict | None:
    a = get(page, xref)
    if a is None:
        return None
    t = a.type[0]
    colors = a.colors or {}
    d = {
        "xref": xref,
        "type": t,
        "name": a.type[1],
        "rect": pymupdf.Rect(a.rect),
        "stroke": tuple(colors.get("stroke") or ()) or None,
        "fill": tuple(colors.get("fill") or ()) or None,
        "width": (a.border or {}).get("width", 1.0) if a.border else 1.0,
        "opacity": a.opacity if a.opacity is not None and a.opacity >= 0 else 1.0,
        "content": a.info.get("content", ""),
        "movable": can_transform(t),
        "fillable": t in FILLABLE,
        "is_text": t == T.PDF_ANNOT_FREE_TEXT,
    }
    if t == T.PDF_ANNOT_FREE_TEXT:
        spec = text_spec(page.parent, xref, a)
        d.update(spec=spec, fontsize=spec["size"], text_color=spec["color"], font=spec["font"],
                 bold=spec["bold"], italic=spec["italic"], content=spec["text"])
    if d["width"] is None or d["width"] < 0:
        d["width"] = 1.0
    return d


def _rd(doc, xref):
    """Border margin (/RD) MuPDF adds around the shape rect -> Rect of (l, t, r, b) insets."""
    try:
        kind, val = doc.xref_get_key(xref, "RD")
        if kind == "array":
            nums = [float(x) for x in val.strip("[]").split()]
            if len(nums) == 4:
                return nums
    except Exception:
        log.debug("can't read /RD of annotation %s", xref, exc_info=True)
    return [0, 0, 0, 0]


def _inner(doc, xref, outer):
    """Rect to pass to set_rect so the annotation's visible rect becomes `outer`."""
    l, t, r, b = _rd(doc, xref)
    inner = pymupdf.Rect(outer.x0 + l, outer.y0 + t, outer.x1 - r, outer.y1 - b)
    if inner.is_empty:
        inner = pymupdf.Rect(outer)
    return inner


def _map(rect_from, rect_to):
    sx = rect_to.width / rect_from.width if rect_from.width else 1
    sy = rect_to.height / rect_from.height if rect_from.height else 1

    def f(p):
        return (rect_to.x0 + (p[0] - rect_from.x0) * sx, rect_to.y0 + (p[1] - rect_from.y0) * sy)
    return f


def _copy_style(src, dst, fill_ok=True):
    c = src.colors or {}
    dst.set_colors(stroke=c.get("stroke") or None, fill=(c.get("fill") or None) if fill_ok else None)
    b = src.border or {}
    if b.get("width") is not None and b.get("width", -1) >= 0:
        dst.set_border(width=b["width"], dashes=b.get("dashes") or None)
    if src.opacity is not None and 0 <= src.opacity < 1:
        dst.set_opacity(src.opacity)
    inf = src.info
    dst.set_info(content=inf.get("content", ""), title=inf.get("title", ""), subject=inf.get("subject", ""))
    try:
        le = src.line_ends
        if le and any(le):
            dst.set_line_ends(*le)
    except Exception:
        log.debug("line ends not copied", exc_info=True)


def _recreate_vertices(page, a, mapf):
    t = a.type[0]
    v = a.vertices
    if t == T.PDF_ANNOT_INK:
        new = page.add_ink_annot([[mapf(p) for p in stroke] for stroke in v])
    elif t == T.PDF_ANNOT_LINE:
        new = page.add_line_annot(mapf(v[0]), mapf(v[1]))
    elif t == T.PDF_ANNOT_POLYGON:
        new = page.add_polygon_annot([mapf(p) for p in v])
    else:
        new = page.add_polyline_annot([mapf(p) for p in v])
    _copy_style(a, new, fill_ok=t == T.PDF_ANNOT_POLYGON)
    new.update()
    return new


def transform(page, xref, new_rect) -> int:
    """Move/resize annotation to new_rect. Returns its (possibly new) xref."""
    a = get(page, xref)
    if a is None:
        return xref
    new_rect = pymupdf.Rect(new_rect)
    new_rect.normalize()
    t = a.type[0]
    if t in VERTEX_TYPES:
        new = _recreate_vertices(page, a, _map(pymupdf.Rect(a.rect), new_rect))
        nx = new.xref
        page.delete_annot(a)
        return nx
    if t == T.PDF_ANNOT_FREE_TEXT:
        if not _is_rich(page.parent, xref):
            xref = _upgrade(page, xref)
            a = get(page, xref)
        a.set_rect(new_rect)
        a.update()
        return xref
    a.set_rect(_inner(page.parent, xref, new_rect))
    if t != T.PDF_ANNOT_STAMP:  # stamps keep their (image) appearance, scaled to the rect
        a.update()
    return xref


def move(page, xref, dx, dy) -> int:
    a = get(page, xref)
    if a is None:
        return xref
    r = pymupdf.Rect(a.rect)
    return transform(page, xref, pymupdf.Rect(r.x0 + dx, r.y0 + dy, r.x1 + dx, r.y1 + dy))


def duplicate(page, xref, dx=12, dy=12) -> int | None:
    """Copy an annotation (offset). Returns new xref, or None if this type can't be copied."""
    a = get(page, xref)
    if a is None:
        return None
    t = a.type[0]
    r = pymupdf.Rect(a.rect) + (dx, dy, dx, dy)
    if t in VERTEX_TYPES:
        return _recreate_vertices(page, a, _map(pymupdf.Rect(a.rect), r)).xref
    if t == T.PDF_ANNOT_SQUARE:
        new = page.add_rect_annot(_inner(page.parent, xref, r))
    elif t == T.PDF_ANNOT_CIRCLE:
        new = page.add_circle_annot(_inner(page.parent, xref, r))
    elif t == T.PDF_ANNOT_TEXT:
        new = page.add_text_annot(r.tl, a.info.get("content", ""), icon="Note")
    elif t == T.PDF_ANNOT_FREE_TEXT:
        spec = text_spec(page.parent, xref, a)
        return add_text_box(page, r.tl, spec["text"], spec, opacity=a.opacity)
    else:
        return None
    _copy_style(a, new, fill_ok=t in FILLABLE)
    new.update()
    return new.xref


def restyle(page, xref, stroke=None, fill="keep", width=None, opacity=None, fontsize=None, text_color=None):
    """Change look of an annotation. fill: 'keep', None (no fill) or rgb tuple."""
    a = get(page, xref)
    if a is None:
        return
    t = a.type[0]
    if t == T.PDF_ANNOT_FREE_TEXT:
        changes = {}
        if fontsize is not None:
            changes["size"] = fontsize
        if text_color is not None:
            changes["color"] = text_color
        if fill != "keep":
            changes["fill"] = fill
        if opacity is not None:
            changes["opacity"] = opacity
        return restyle_text(page, xref, **changes)
    c = a.colors or {}
    s = stroke if stroke is not None else (c.get("stroke") or None)
    f = (c.get("fill") or None) if fill == "keep" else fill
    if t not in FILLABLE:
        f = None
    a.set_colors(stroke=s, fill=f)
    if width is not None and t not in TEXT_MARKUP and t != T.PDF_ANNOT_STAMP:
        a.set_border(width=width)
    if opacity is not None:
        a.set_opacity(opacity)
    if t == T.PDF_ANNOT_STAMP:
        return xref  # keep image appearance
    a.update()
    return xref


def set_text(page, xref, text):
    """Change the words of a text box or the comment of any other object. Returns the xref."""
    a = get(page, xref)
    if a is None:
        return xref
    if a.type[0] == T.PDF_ANNOT_FREE_TEXT:
        return restyle_text(page, xref, text=text)
    a.set_info(content=text)
    a.update()
    return xref


# ---------------- text boxes (rich text FreeText with real fonts) ----------------
def _hex(rgb):
    r, g, b = (max(0, min(255, round(c * 255))) for c in (rgb or (0, 0, 0)))
    return f"#{r:02x}{g:02x}{b:02x}"


def _css(spec):
    fam = fonts.BUILTIN[fonts.nearest_builtin(spec.get("font"))][0]
    return (f"font-family:{fam}; font-weight:{'bold' if spec.get('bold') else 'normal'}; "
            f"font-style:{'italic' if spec.get('italic') else 'normal'}; "
            f"font-size:{float(spec.get('size', 12)):g}pt; color:{_hex(spec.get('color'))}")


def _html(text):
    return "<br/>".join(html.escape(line) for line in text.split("\n"))


def _rc(text):
    return ('<?xml version="1.0"?><body xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/" xfa:contentType="text/html" '
            'xfa:APIVersion="Acrobat:8.0.0" xfa:spec="2.4"><p>' + _html(text) + "</p></body>")


def _is_rich(doc, xref):
    return doc.xref_get_key(xref, "DS")[0] == "string"


def text_spec(doc, xref, a=None) -> dict:
    """Font, bold, italic, size, colour, fill and plain text of a text box."""
    spec = {"font": "Helvetica", "bold": False, "italic": False, "size": 12.0, "color": (0, 0, 0), "fill": None}
    kind, ds = doc.xref_get_key(xref, "DS")
    if kind == "string":
        m = re.search(r"font-family:\s*([^;]+)", ds)
        if m:
            fam = m.group(1).strip().strip("'\"")
            spec["font"] = next((k for k, v in fonts.BUILTIN.items() if v[0].lower() == fam.lower()),
                                fonts.nearest_builtin(fam))
        spec["bold"] = bool(re.search(r"font-weight:\s*(bold|[6-9]00)", ds))
        spec["italic"] = bool(re.search(r"font-style:\s*(italic|oblique)", ds))
        m = re.search(r"font-size:\s*([\d.]+)", ds)
        if m:
            spec["size"] = float(m.group(1))
        m = re.search(r"color:\s*#([0-9a-fA-F]{6})", ds)
        if m:
            h = m.group(1)
            spec["color"] = tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    else:
        spec["size"], spec["color"] = parse_da(doc, xref)
        da = doc.xref_get_key(xref, "DA")[1] or ""
        spec["font"] = "Times" if "TiRo" in da else "Courier" if "Cour" in da else "Helvetica"
    text = ""
    if a is not None:
        text = a.info.get("content", "") or ""
        fill = (a.colors or {}).get("fill")
        spec["fill"] = tuple(fill) if fill else None
    if not text:
        kind, rc = doc.xref_get_key(xref, "RC")
        if kind == "string":
            body = re.sub(r"<br\s*/?>", "\n", rc.split("<body", 1)[-1].split(">", 1)[-1])
            text = html.unescape(re.sub(r"<[^>]+>", "", body)).strip()
    spec["text"] = text
    return spec


def measure(spec, text):
    """Size (w, h) in points that a text box needs for text."""
    font = pymupdf.Font(fonts.base14(spec.get("font"), spec.get("bold"), spec.get("italic")))
    size = float(spec.get("size", 12))
    lines = text.split("\n") or [""]
    w = max(font.text_length(ln, fontsize=size) for ln in lines)
    pad = size * 0.5 + 4
    return max(w + pad * 1.6, size * 2), len(lines) * size * 1.25 + pad


def _fit(page, a, spec, text, anchor=None):
    w, h = measure(spec, text)
    r = pymupdf.Rect(a.rect)
    x0, y0 = (anchor.x, anchor.y) if anchor is not None else (r.x0, r.y0)
    if page.rotation in (90, 270):
        w, h = h, w
    a.set_rect(pymupdf.Rect(x0, y0, x0 + w, y0 + h))


def add_text_box(page, top_left, text, spec, opacity=None) -> int:
    """Create a text box at top_left (unrotated coords). Returns its xref."""
    tl = pymupdf.Point(top_left)
    w, h = measure(spec, text)
    if page.rotation in (90, 270):
        w, h = h, w
    rect = pymupdf.Rect(tl.x, tl.y, tl.x + w, tl.y + h)
    a = page.add_freetext_annot(rect, _html(text), richtext=True, style=_css(spec),
                                fill_color=spec.get("fill") or None, rotate=page.rotation)
    a.set_info(content=text)
    if opacity is not None and 0 <= opacity < 1:
        a.set_opacity(opacity)
    a.update()
    return a.xref


def _upgrade(page, xref) -> int:
    """Replace a plain (old-style) text box with a rich one so fonts can be changed."""
    a = get(page, xref)
    spec = text_spec(page.parent, xref, a)
    tl = pymupdf.Rect(a.rect).tl
    op = a.opacity
    page.delete_annot(a)
    return add_text_box(page, tl, spec["text"], spec, opacity=op)


def restyle_text(page, xref, text=None, **changes) -> int:
    """Change a text box's words and/or font, bold, italic, size, color, fill, opacity. Returns xref."""
    doc = page.parent
    if not _is_rich(doc, xref):
        xref = _upgrade(page, xref)
    a = get(page, xref)
    spec = text_spec(doc, xref, a)
    opacity = changes.pop("opacity", None)
    spec.update({k: v for k, v in changes.items() if k in ("font", "bold", "italic", "size", "color", "fill")})
    if text is not None:
        spec["text"] = text
    doc.xref_set_key(xref, "DS", pymupdf.get_pdf_str(_css(spec)))
    doc.xref_set_key(xref, "RC", pymupdf.get_pdf_str(_rc(spec["text"])))
    a.set_info(content=spec["text"])
    if "fill" in changes:
        a.set_colors(fill=spec["fill"] or None)
    if opacity is not None:
        a.set_opacity(opacity)
    _fit(page, a, spec, spec["text"])
    a.update(fill_color=spec["fill"]) if spec.get("fill") else a.update()
    return xref


def fit_freetext(page, xref, width_hint=None):
    a = get(page, xref)
    if a is None:
        return
    spec = text_spec(page.parent, xref, a)
    _fit(page, a, spec, spec["text"])
    a.update()


def add_image_stamp(page, rect, png: bytes) -> int:
    a = page.add_stamp_annot(rect, stamp=png)
    return a.xref
