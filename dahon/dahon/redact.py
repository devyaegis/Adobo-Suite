"""Redaction: take text, pictures and drawings out of a page for good, not just cover them.

page.add_redact_annot(rect) marks an area; page.apply_redactions() then rewrites the page's drawing instructions:

- text: every character whose middle lies in a marked area is removed from the file. The characters around it keep
  their exact places (the removed ones become spacing), so the rest of the line looks and reads the same;
- pictures: the pixels under the area are blanked in a copy of the picture (or the picture is removed);
- drawings: lines and shapes covered by (or touching) the area are dropped;
- then the area is filled (black by default; fill=False for none: Kulo's line editing) and the marks removed.

Text inside form XObjects is handled too (a changed form is copied, so other pages using it keep it). This is also
how a line is "edited": its characters are removed, then new text is written in its place.

Limits: text in composite fonts is read as two-byte codes (Identity and the usual CJK encodings); vertical text is
treated as horizontal; pictures Dahon can't decode (JBIG2) are removed whole if any part is marked.
"""
from __future__ import annotations

import io
import re
import zlib

import pikepdf
from pikepdf import Array, Dictionary, Name, Operator

IMAGE_NONE, IMAGE_REMOVE, IMAGE_PIXELS, IMAGE_REMOVE_UNLESS_INVISIBLE = 0, 1, 2, 3
LINE_ART_NONE, LINE_ART_REMOVE_IF_COVERED, LINE_ART_REMOVE_IF_TOUCHED = 0, 1, 2
TEXT_REMOVE, TEXT_NONE, TEXT_REMOVE_INVISIBLE = 0, 1, 2

_ID = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mul(m, n):
    """m then n (points are rows: p * m * n)."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)


def _apply(m, x, y):
    return x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]


def _inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if not det:
        return None
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(e * ia + f * ic), -(e * ib + f * id_))


def _num(v) -> float:
    return float(v)


# ------------------------------------------------------------------ fonts: how wide each character is
_STD_ALIASES = (("arial", "Helvetica"), ("helvetica", "Helvetica"), ("times", "Times-Roman"),
                ("courier", "Courier"))


class _FontInfo:
    def __init__(self, f):
        self.two_byte = False
        self.type3 = False
        self.widths: dict[int, float] = {}
        self.default = 0.0
        self.scale = 0.001                               # glyph units -> text space
        self.ascent, self.descent = 0.8, -0.2
        if f is None or not isinstance(f, Dictionary):
            self.default = 0.5
            return
        sub = str(f.get("/Subtype", ""))
        desc = f.get("/FontDescriptor")
        if sub == "/Type0":
            self.two_byte = True
            kids = f.get("/DescendantFonts")
            cid = kids[0] if kids is not None and len(kids) else Dictionary()
            desc = cid.get("/FontDescriptor")
            self.default = _num(cid.get("/DW", 1000)) * 0.001
            w = cid.get("/W")
            if w is not None:
                items = list(w)
                i = 0
                while i < len(items):
                    first = int(items[i])
                    nxt = items[i + 1] if i + 1 < len(items) else None
                    if isinstance(nxt, Array):
                        for k, v in enumerate(nxt):
                            self.widths[first + k] = _num(v) * 0.001
                        i += 2
                    elif i + 2 < len(items):
                        last, v = int(items[i + 1]), _num(items[i + 2]) * 0.001
                        if last - first < 70000:
                            for c in range(first, last + 1):
                                self.widths[c] = v
                        i += 3
                    else:
                        break
        else:
            if sub == "/Type3":
                self.type3 = True
                fm = f.get("/FontMatrix")
                self.scale = _num(fm[0]) if fm is not None else 0.001
            first = int(f.get("/FirstChar", 0))
            ws = f.get("/Widths")
            if ws is not None:
                for k, v in enumerate(ws):
                    self.widths[first + k] = _num(v) * self.scale
                if desc is not None and "/MissingWidth" in desc:
                    self.default = _num(desc.MissingWidth) * self.scale
            else:                                        # a standard font without widths: the standard ones
                from ._base14 import WIDTHS
                base = str(f.get("/BaseFont", "/Helvetica"))[1:].split("+")[-1]
                name = base if base in WIDTHS else None
                if name is None:
                    low = base.lower()
                    fam = next((v for k, v in _STD_ALIASES if k in low), "Helvetica")
                    bold, ital = "bold" in low, ("italic" in low or "oblique" in low)
                    from .edit import base14
                    name = base14(fam.split("-")[0], bold, ital)
                table = WIDTHS.get(name, WIDTHS["Helvetica"])
                for code in range(32, 256):
                    self.widths[code] = table[code - 32] * 0.001
                self.default = 0.5
        if desc is not None:
            try:
                asc, dsc = _num(desc.get("/Ascent", 800)), _num(desc.get("/Descent", -200))
                if asc > 0 and asc - dsc > 100:
                    self.ascent, self.descent = asc / 1000, dsc / 1000
            except (TypeError, ValueError):
                pass

    def codes(self, data: bytes) -> list[tuple[int, bytes]]:
        if self.two_byte:
            if len(data) % 2:
                data += b"\0"
            return [((data[i] << 8) | data[i + 1], data[i:i + 2]) for i in range(0, len(data), 2)]
        return [(b, bytes((b,))) for b in data]

    def width(self, code: int) -> float:
        return self.widths.get(code, self.default)


# ------------------------------------------------------------------ the page's drawing, read and rewritten
class _State:
    __slots__ = ("ctm", "font", "fi", "size", "tc", "tw", "tz", "tl", "rise", "lw")

    def __init__(self):
        self.ctm, self.font, self.fi, self.size = _ID, None, _FontInfo(None), 0.0
        self.tc = self.tw = 0.0
        self.tz, self.tl, self.rise, self.lw = 1.0, 0.0, 0.0, 1.0

    def copy(self):
        s = _State()
        for k in self.__slots__:
            setattr(s, k, getattr(self, k))
        return s


def _covered(rects, x, y) -> bool:
    for x0, y0, x1, y1 in rects:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return True
    return False


def _bbox_of(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _inside(a, b) -> bool:
    return b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3]


class _Rewriter:
    def __init__(self, pdf, rects, fills, images, graphics, text):
        self.pdf, self.rects, self.fills = pdf, rects, fills
        self.images, self.graphics, self.text = images, graphics, text
        self.fonts: dict = {}
        self.changed_images: dict = {}                   # image objgen + region key -> new image
        self.removed_chars = 0

    def font_info(self, f):
        key = f.objgen if f is not None and f.is_indirect else id(f)
        fi = self.fonts.get(key)
        if fi is None:
            fi = self.fonts[key] = _FontInfo(f)
        return fi

    # -- one content stream (a page's, or a form's) with its resources; returns new instructions or None
    def run(self, instructions, resources, ctm):
        st = _State()
        st.ctm = ctm
        stack = []
        tm = tlm = _ID
        out, changed = [], False
        path_pts, path_start = [], None
        fonts = resources.get("/Font") if resources is not None else None
        xobjs = resources.get("/XObject") if resources is not None else None
        new_xobjs = {}
        for ins in instructions:
            if isinstance(ins, pikepdf.ContentStreamInlineImage):
                if self.images != IMAGE_NONE and self._inline_hit(st.ctm):
                    changed = True                       # a small picture inside the page's drawing: dropped
                    continue
                out.append(ins)
                continue
            ops, op = ins.operands, str(ins.operator)
            if op == "q":
                stack.append(st.copy())
            elif op == "Q":
                if stack:
                    st = stack.pop()
            elif op == "cm" and len(ops) == 6:
                st.ctm = _mul(tuple(_num(v) for v in ops), st.ctm)
            elif op == "w" and ops:
                st.lw = _num(ops[0])
            elif op == "BT":
                tm = tlm = _ID
            elif op == "Tf" and len(ops) == 2:
                st.font = fonts.get(str(ops[0])) if fonts is not None else None
                st.fi = self.font_info(st.font)
                st.size = _num(ops[1])
            elif op == "Tc" and ops:
                st.tc = _num(ops[0])
            elif op == "Tw" and ops:
                st.tw = _num(ops[0])
            elif op == "Tz" and ops:
                st.tz = _num(ops[0]) / 100.0
            elif op == "TL" and ops:
                st.tl = _num(ops[0])
            elif op == "Ts" and ops:
                st.rise = _num(ops[0])
            elif op in ("Td", "TD") and len(ops) == 2:
                tx, ty = _num(ops[0]), _num(ops[1])
                if op == "TD":
                    st.tl = -ty
                tlm = _mul((1, 0, 0, 1, tx, ty), tlm)
                tm = tlm
            elif op == "Tm" and len(ops) == 6:
                tlm = tm = tuple(_num(v) for v in ops)
            elif op == "T*":
                tlm = _mul((1, 0, 0, 1, 0, -st.tl), tlm)
                tm = tlm
            elif op in ("Tj", "TJ", "'", '"'):
                prefix = []
                if op == "'":
                    tlm = _mul((1, 0, 0, 1, 0, -st.tl), tlm)
                    tm = tlm
                    prefix = [pikepdf.ContentStreamInstruction([], Operator("T*"))]
                    items = [ops[0]]
                elif op == '"':
                    st.tw, st.tc = _num(ops[0]), _num(ops[1])
                    tlm = _mul((1, 0, 0, 1, 0, -st.tl), tlm)
                    tm = tlm
                    prefix = [pikepdf.ContentStreamInstruction([ops[0]], Operator("Tw")),
                              pikepdf.ContentStreamInstruction([ops[1]], Operator("Tc")),
                              pikepdf.ContentStreamInstruction([], Operator("T*"))]
                    items = [ops[2]]
                elif op == "Tj":
                    items = [ops[0]]
                else:
                    items = list(ops[0]) if ops else []
                tm, new_items = self._show(st, tm, items)
                if new_items is not None:
                    changed = True
                    out += prefix
                    out.append(pikepdf.ContentStreamInstruction([Array(new_items)], Operator("TJ")))
                    continue
            elif op == "Do" and ops and xobjs is not None:
                name = str(ops[0])
                x = xobjs.get(name)
                if x is not None and isinstance(x, pikepdf.Stream):
                    kind = str(x.get("/Subtype", ""))
                    if kind == "/Image" and self.images != IMAGE_NONE:
                        res = self._image(x, st.ctm)
                        if res == "drop":
                            changed = True
                            continue
                        if res is not None:
                            new_xobjs[name] = res
                            changed = True
                    elif kind == "/Form":
                        fm = tuple(_num(v) for v in x.get("/Matrix", Array(list(_ID))))
                        sub = self._form(x, _mul(fm, st.ctm), resources)
                        if sub is not None:
                            new_xobjs[name] = sub
                            changed = True
            elif self.graphics != LINE_ART_NONE and op in ("m", "l", "c", "v", "y", "re", "h"):
                if op == "m" and not path_pts:
                    path_start = len(out)
                if op == "re" and len(ops) == 4:
                    x, y, w, h = (_num(v) for v in ops)
                    for px, py in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
                        path_pts.append(_apply(st.ctm, px, py))
                    if path_start is None:
                        path_start = len(out)
                else:
                    nums = [_num(v) for v in ops]
                    for k in range(0, len(nums) - 1, 2):
                        path_pts.append(_apply(st.ctm, nums[k], nums[k + 1]))
            elif self.graphics != LINE_ART_NONE and op in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"):
                if path_pts and op != "n":
                    bb = _bbox_of(path_pts)
                    half = st.lw / 2 if op in ("S", "s", "B", "B*", "b", "b*") else 0
                    bb = (bb[0] - half, bb[1] - half, bb[2] + half, bb[3] + half)
                    hit = any(_inside(bb, r) for r in self.rects) if self.graphics == LINE_ART_REMOVE_IF_COVERED \
                        else any(_overlaps(bb, r) for r in self.rects)
                    if hit:
                        out.append(pikepdf.ContentStreamInstruction([], Operator("n")))
                        path_pts, path_start = [], None
                        changed = True
                        continue
                path_pts, path_start = [], None
            out.append(ins)
        if new_xobjs:
            self._pending_xobjs = new_xobjs
        else:
            self._pending_xobjs = {}
        return out if changed else None

    def _show(self, st, tm, items):
        """Walk one text-showing operation; returns the new text matrix and, if characters were removed, the
        replacement TJ array."""
        fi, fs, th = st.fi, st.size, st.tz
        trm_base = (fs * th, 0, 0, fs, 0, st.rise)
        out, run, removed = [], bytearray(), False
        mid_y = (fi.ascent + fi.descent) / 2
        for it in items:
            if isinstance(it, (int, float)) or not isinstance(it, (pikepdf.String, bytes, str)) and \
                    not hasattr(it, "__bytes__"):
                try:
                    n = _num(it)
                except (TypeError, ValueError):
                    continue
                tm = _mul((1, 0, 0, 1, -n / 1000.0 * fs * th, 0), tm)
                if run:
                    out.append(pikepdf.String(bytes(run)))
                    run = bytearray()
                out.append(n)
                continue
            data = bytes(it)
            for code, raw in fi.codes(data):
                w = fi.width(code)
                ws = st.tw if (len(raw) == 1 and code == 32) else 0.0
                adv = (w * fs + st.tc + ws) * th
                kill = False
                if self.text != TEXT_NONE and fs:
                    trm = _mul(_mul(trm_base, tm), st.ctm)
                    cx, cy = _apply(trm, w / 2, mid_y)          # the character's middle, on the page
                    kill = _covered(self.rects, cx, cy)
                if kill:
                    removed = True
                    self.removed_chars += 1
                    if run:
                        out.append(pikepdf.String(bytes(run)))
                        run = bytearray()
                    out.append(-(w * fs + st.tc + ws) * 1000.0 / fs)
                else:
                    run += raw
                tm = _mul((1, 0, 0, 1, adv, 0), tm)
        if run:
            out.append(pikepdf.String(bytes(run)))
        if not removed:
            return tm, None
        merged = []                                      # neighbouring numbers become one
        for v in out:
            if isinstance(v, float) and merged and isinstance(merged[-1], float):
                merged[-1] += v
            else:
                merged.append(v)
        merged = [round(v, 3) if isinstance(v, float) else v for v in merged]
        return tm, merged

    # -- pictures
    def _image_box(self, ctm):
        pts = [_apply(ctm, x, y) for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
        return _bbox_of(pts)

    def _inline_hit(self, ctm) -> bool:
        bb = self._image_box(ctm)
        return any(_overlaps(bb, r) for r in self.rects)

    def _image(self, img, ctm):
        bb = self._image_box(ctm)
        hits = [r for r in self.rects if _overlaps(bb, r)]
        if not hits:
            return None
        if self.images in (IMAGE_REMOVE, IMAGE_REMOVE_UNLESS_INVISIBLE):
            return "drop"
        inv = _inv(ctm)
        if inv is None:
            return None
        try:
            from PIL import ImageDraw
            pim = pikepdf.PdfImage(img).as_pil_image()
        except Exception:                                # noqa: BLE001 - a picture Dahon can't decode: removed
            return "drop"
        w, h = pim.size
        if pim.mode not in ("RGB", "L", "CMYK", "1"):
            pim = pim.convert("RGB")
        if pim.mode == "1":
            pim = pim.convert("L")
        draw = ImageDraw.Draw(pim)
        for r in hits:
            corners = [_apply(inv, x, y) for x, y in ((r[0], r[1]), (r[2], r[1]), (r[0], r[3]), (r[2], r[3]))]
            u0, v0, u1, v1 = _bbox_of(corners)
            px0, px1 = max(0, int(u0 * w)), min(w, int(u1 * w + 0.999))
            py0, py1 = max(0, int((1 - v1) * h)), min(h, int((1 - v0) * h + 0.999))
            if px0 < px1 and py0 < py1:
                fill = {"L": 255, "CMYK": (0, 0, 0, 0)}.get(pim.mode, (255, 255, 255))
                draw.rectangle([px0, py0, px1 - 1, py1 - 1], fill=fill)
        cs = {"RGB": Name.DeviceRGB, "L": Name.DeviceGray, "CMYK": Name.DeviceCMYK}[pim.mode]
        jpeg = "/DCTDecode" in str(img.get("/Filter", ""))
        if jpeg:
            buf = io.BytesIO()
            pim.save(buf, "JPEG", quality=92)
            new = pikepdf.Stream(self.pdf, buf.getvalue())
            new.Filter = Name.DCTDecode
        else:
            new = pikepdf.Stream(self.pdf, zlib.compress(pim.tobytes(), 6))
            new.Filter = Name.FlateDecode
        new.Type, new.Subtype, new.Width, new.Height = Name.XObject, Name.Image, w, h
        new.ColorSpace, new.BitsPerComponent = cs, 8
        for k in ("/SMask", "/Interpolate", "/Intent"):
            if k in img:
                new[k] = img[k]
        return self.pdf.make_indirect(new)

    # -- forms: their own drawing, rewritten into a copy
    def _form(self, form, ctm, outer_res):
        res = form.get("/Resources") or outer_res
        try:
            instructions = pikepdf.parse_content_stream(form)
        except pikepdf.PdfError:
            return None
        saved = getattr(self, "_pending_xobjs", {})
        new = self.run(instructions, res, ctm)
        sub_xobjs = self._pending_xobjs
        self._pending_xobjs = saved
        if new is None:
            return None
        data = pikepdf.unparse_content_stream(new)
        copy = pikepdf.Stream(self.pdf, data)
        for k in form.keys():
            if k not in ("/Length", "/Filter", "/DecodeParms"):
                copy[k] = form[k]
        copy.Filter = Name.FlateDecode
        copy.write(zlib.compress(data, 6), filter=Name.FlateDecode)
        if sub_xobjs:
            r = Dictionary({k: res[k] for k in res.keys()}) if res is not None else Dictionary()
            xo = r.get("/XObject")
            xo = Dictionary({k: xo[k] for k in xo.keys()}) if xo is not None else Dictionary()
            for k, v in sub_xobjs.items():
                xo[k] = v
            r.XObject = xo
            copy.Resources = r
        return self.pdf.make_indirect(copy)


# ------------------------------------------------------------------ the page-level calls
def _page_resources(obj):
    """The page's own resources dictionary (inherited ones copied onto it)."""
    res = obj.get("/Resources")
    node = obj
    while res is None and node.get("/Parent") is not None:
        node = node.Parent
        res = node.get("/Resources")
    if res is None:
        res = Dictionary()
    if res.is_indirect or obj.get("/Resources") is None:
        res = Dictionary({k: res[k] for k in res.keys()})
        obj.Resources = res
    return res


def add_redact_annot(page, quad, text=None, fontname=None, fontsize=11, align=0, fill=None, text_color=None,
                     cross_out=True, **_ignored):
    from . import Quad, Rect
    from .edit import new_annot
    q = quad if isinstance(quad, Quad) else Quad(Rect(quad))
    qp = page._quad_points([q])
    xs, ys = qp[0::2], qp[1::2]
    keys = {"QuadPoints": Array(qp)}
    if fill is False:
        keys["IC"] = Array([])                             # nothing painted over the area
    elif fill is not None:
        keys["IC"] = Array([float(c) for c in fill])
    if text:
        keys["OverlayText"] = pikepdf.String(text)
        keys["DA"] = pikepdf.String(f"0 0 0 rg /{fontname or 'Helv'} {float(fontsize):g} Tf")
    a = new_annot(page, "Redact", (min(xs), min(ys), max(xs), max(ys)), **keys)
    if text_color is not None:
        a.obj.DA = pikepdf.String(" ".join(f"{float(c):g}" for c in text_color) + " rg " +
                                  f"/{fontname or 'Helv'} {float(fontsize):g} Tf")
    a.obj.C = Array([1, 0, 0])
    return a


def apply_redactions(page, images: int = IMAGE_PIXELS, graphics: int = LINE_ART_REMOVE_IF_COVERED,
                     text: int = TEXT_REMOVE) -> bool:
    from .edit import annots_array, _f, _rgb_ops
    doc = page.parent
    pdf = doc._editable().pdf
    obj = page._edit_obj()
    arr = annots_array(pdf, obj)
    marks = [a for a in (arr or []) if isinstance(a, Dictionary) and str(a.get("/Subtype", "")) == "/Redact"]
    if not marks:
        return False
    rects, fills = [], []
    for a in marks:
        qp = [_num(v) for v in a.get("/QuadPoints", [])]
        if len(qp) >= 8:
            for k in range(0, len(qp) - 7, 8):
                xs, ys = qp[k:k + 8:2], qp[k + 1:k + 8:2]
                rects.append((min(xs), min(ys), max(xs), max(ys)))
        else:
            r = [_num(v) for v in a.Rect]
            rects.append((min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])))
        ic = a.get("/IC")
        fill = None if ic is not None and len(ic) == 0 else ([_num(c) for c in ic] if ic is not None else [0, 0, 0])
        text_over = str(a.get("/OverlayText", "")) if "/OverlayText" in a else ""
        fills.append((rects[-1], fill, text_over, str(a.get("/DA", ""))))
    rw = _Rewriter(pdf, rects, fills, images, graphics, text)
    res = _page_resources(obj)
    try:
        instructions = pikepdf.parse_content_stream(pikepdf.Page(obj))
    except pikepdf.PdfError:
        instructions = []
    new = rw.run(instructions, res, _ID)
    if new is not None:
        if rw._pending_xobjs:
            xo = res.get("/XObject")
            xo = Dictionary({k: xo[k] for k in xo.keys()}) if xo is not None else Dictionary()
            for k, v in rw._pending_xobjs.items():
                xo[k] = v
            res.XObject = xo
        data = pikepdf.unparse_content_stream(new)
        stream = pikepdf.Stream(pdf, b"")
        stream.write(zlib.compress(data, 6), filter=Name.FlateDecode)
        obj.Contents = pdf.make_indirect(stream)
        ed = doc._editable()
        if getattr(ed, "_wrapped", None):
            ed._wrapped.discard(obj.objgen)
    # the marks go; what they paint stays
    gone = {a.objgen for a in marks}
    gone |= {a.Popup.objgen for a in marks if a.get("/Popup") is not None}
    left = [a for a in arr if not (isinstance(a, Dictionary) and a.objgen in gone)]
    if left:
        obj.Annots = pdf.make_indirect(Array(left))
    elif "/Annots" in obj:
        del obj["/Annots"]
    doc._edited()
    from .pages import _add, insert_textbox
    for (x0, y0, x1, y1), fill, overlay, da in fills:
        if fill is not None:
            _add(page, f"{_rgb_ops(fill, False)}\n{_f(x0)} {_f(y0)} {_f(x1 - x0)} {_f(y1 - y0)} re f")
        if overlay:
            from . import Rect
            from .edit import Geometry
            g = Geometry(page._edit_obj())
            m = re.search(r"([\d.]+)\s+Tf", da)
            col = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+rg", da)
            insert_textbox(page, g.rect_mu((x0, y0, x1, y1)), overlay, fontsize=float(m.group(1)) if m else 11,
                           color=tuple(float(v) for v in col.groups()) if col else (0, 0, 0))
    return True
