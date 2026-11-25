"""Annotation objects: inspect, move/resize, restyle, duplicate (Preview-style direct editing).

Never keep Annot objects beyond the life of their Page — PyMuPDF crashes. Functions here take a page
and an xref and look the annotation up each time.
"""
from __future__ import annotations

import re

import pymupdf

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
        d["fontsize"], d["text_color"] = parse_da(page.parent, xref)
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
        pass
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
        pass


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
        size, color = parse_da(page.parent, xref)
        a.set_rect(new_rect)
        a.update(fontsize=size, text_color=color)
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
        size, color = parse_da(page.parent, xref)
        fill = (a.colors or {}).get("fill") or None
        new = page.add_freetext_annot(r, a.info.get("content", ""), fontsize=size, text_color=color,
                                      fill_color=fill, rotate=page.rotation)
        new.update()
        return new.xref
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
        size, color = parse_da(page.parent, xref)
        cur_fill = (a.colors or {}).get("fill") or None
        if opacity is not None:
            a.set_opacity(opacity)
        kwargs = dict(fontsize=fontsize or size, text_color=text_color or color)
        newfill = cur_fill if fill == "keep" else fill
        if newfill:
            kwargs["fill_color"] = newfill
        elif fill is None:
            a.set_colors(fill=None)
        a.update(**kwargs)
        return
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
        return  # keep image appearance
    a.update()


def set_text(page, xref, text):
    a = get(page, xref)
    if a is None:
        return
    if a.type[0] == T.PDF_ANNOT_FREE_TEXT:
        size, color = parse_da(page.parent, xref)
        a.set_info(content=text)
        a.update(fontsize=size, text_color=color)
    else:
        a.set_info(content=text)
        a.update()


def fit_freetext(page, xref, width_hint=None):
    """Grow/shrink a FreeText box so all its text is visible."""
    a = get(page, xref)
    if a is None:
        return
    size, color = parse_da(page.parent, xref)
    text = a.info.get("content", "")
    r = pymupdf.Rect(a.rect)
    lines = text.split("\n") or [""]
    w = max(pymupdf.get_text_length(ln, fontname="helv", fontsize=size) for ln in lines) + size
    w = max(w, size * 3)
    if width_hint:
        w = max(w, width_hint)
    h = len(lines) * size * 1.25 + size * 0.6
    a.set_rect(pymupdf.Rect(r.x0, r.y0, r.x0 + w, r.y0 + h))
    a.update(fontsize=size, text_color=color)


def add_image_stamp(page, rect, png: bytes) -> int:
    a = page.add_stamp_annot(rect, stamp=png)
    return a.xref
