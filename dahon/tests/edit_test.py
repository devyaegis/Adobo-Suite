"""Dahon's annotation editing against PyMuPDF's: the same annotations, read back the same, looking the same, and
an annotation drawn on its own composes into exactly the page drawing (what Kulo's edit previews rely on).
PyMuPDF is only used here, to make reference annotations and to read Dahon's files independently.
Run from the suite folder:  python dahon/tests/edit_test.py
"""
import os
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "dahon", "src"))
import pymupdf  # noqa: E402

import dahon  # noqa: E402

TMP = tempfile.mkdtemp()
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def arr(pix):
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * pix.n]
    return a.reshape(pix.height, pix.width, pix.n).astype(np.float64)


def blocks_diff(a, b):
    h, w = (a.shape[0] // 8) * 8, (a.shape[1] // 8) * 8
    def bl(x):
        x = x[:h, :w]
        return x.reshape(h // 8, 8, w // 8, 8, x.shape[2]).mean(axis=(1, 3))
    d = np.abs(bl(a) - bl(b))
    return float(d.mean()), float((d.max(axis=2) > 24).mean())


def base_pdf(path, rotation=0):
    d = pymupdf.open()
    p = d.new_page(width=420, height=560)
    p.insert_text((50, 70), "highlight underline strike squiggle words here", fontsize=12)
    if rotation:
        p.set_rotation(rotation)
    d.save(path)


# the same annotations, made by both libraries: (label, how)
QUADS = {}


def make_all(page, lib):
    # text markups get the very same boxes in both libraries (from PyMuPDF's search), so the annotations are
    # compared, not the two searches
    found = lambda w: [lib.Rect(tuple(r)) for r in QUADS[w]]   # noqa: E731
    out = []
    a = page.add_highlight_annot(found("highlight"))
    out.append(("highlight", a))
    a = page.add_underline_annot(found("underline"))
    out.append(("underline", a))
    a = page.add_strikeout_annot(found("strike"))
    out.append(("strikeout", a))
    a = page.add_squiggly_annot(found("squiggle"))
    out.append(("squiggly", a))
    a = page.add_rect_annot((50, 110, 160, 170))
    a.set_colors(stroke=(1, 0, 0), fill=(0.6, 1, 0.6))
    a.set_border(width=3)
    a.set_opacity(0.6)
    a.update()
    out.append(("rect, fill, w3, 60%", a))
    a = page.add_circle_annot((200, 110, 330, 170))
    a.set_colors(stroke=(0, 0, 1))
    a.set_border(width=2)
    a.update()
    out.append(("circle w2", a))
    a = page.add_line_annot((50, 220), (200, 280))
    a.set_colors(stroke=(0.8, 0, 0))
    a.set_border(width=2)
    a.set_line_ends(lib.PDF_ANNOT_LE_NONE if lib is pymupdf else 0,
                    lib.PDF_ANNOT_LE_CLOSED_ARROW if lib is pymupdf else 5)
    a.update()
    out.append(("line + closed arrow", a))
    a = page.add_ink_annot([[(60, 320), (90, 340), (120, 325), (150, 345)], [(70, 360), (110, 370)]])
    a.set_colors(stroke=(0, 0, 1))
    a.set_border(width=3)
    a.update()
    out.append(("ink w3", a))
    a = page.add_polyline_annot([(230, 230), (270, 270), (310, 240)])
    a.set_colors(stroke=(0, 0.5, 0))
    a.update()
    out.append(("polyline", a))
    a = page.add_polygon_annot([(230, 330), (320, 330), (275, 390)])
    a.set_colors(stroke=(0, 0, 0), fill=(1, 1, 0))
    a.update()
    out.append(("polygon, fill", a))
    a = page.add_text_annot((340, 60), "A note")
    out.append(("sticky note", a))
    for _, x in out:
        x.set_info(content=f"comment for {x.type[1]}")
        x.update()
    return out


# ---- 1. made by Dahon, read by PyMuPDF: the same as PyMuPDF's own
src = os.path.join(TMP, "base.pdf")
base_pdf(src)
_s = pymupdf.open(src)
_sp = _s[0]
QUADS.update({w: [tuple(r) for r in _sp.search_for(w)] for w in ("highlight", "underline", "strike", "squiggle")})
ref_doc = pymupdf.open(src)
ref_page = ref_doc[0]
ref = make_all(ref_page, pymupdf)
ref_path = os.path.join(TMP, "pymupdf.pdf")
ref_doc.save(ref_path)
dd = dahon.open(src)
dp = dd[0]
mine = make_all(dp, dahon)
mine_path = os.path.join(TMP, "dahon.pdf")
dd.save(mine_path)

check(dd.is_dirty, "the document knows it was edited")
rd = pymupdf.open(mine_path)
rp = rd[0]
theirs = {a.info["content"]: a for a in rp.annots()}
want = {a.info["content"]: a for a in ref_page.annots()}
check(set(theirs) == set(want), f"PyMuPDF finds all {len(want)} annotations in Dahon's file")
for label, a in ref:
    key = a.info["content"]
    m, r = theirs.get(key), want[key]
    if m is None:
        check(False, f"{label}: missing")
        continue
    same_type = m.type == r.type
    cs, rs = m.colors.get("stroke") or [], r.colors.get("stroke") or []
    cf, rf = m.colors.get("fill") or [], r.colors.get("fill") or []
    colors = np.allclose(cs, rs, atol=0.01) if cs and rs else cs == rs
    fills = np.allclose(cf, rf, atol=0.01) if cf and rf else cf == rf
    bw = abs((m.border or {}).get("width", -1) - (r.border or {}).get("width", -1)) < 0.01
    op = abs(m.opacity - r.opacity) < 0.01
    # where it is: the drawn area should be about the same (the outer rect may include different margins)
    mr, rr = m.rect, r.rect
    near = max(abs(mr.x0 - rr.x0), abs(mr.y0 - rr.y0), abs(mr.x1 - rr.x1), abs(mr.y1 - rr.y1)) < 6
    v_ok = True
    if r.vertices:
        mv, rv = m.vertices, r.vertices
        flat = lambda v: [c for p in (v if not v or not isinstance(v[0], list) else sum(v, [])) for c in p]  # noqa
        v_ok = mv is not None and np.allclose(flat(mv), flat(rv), atol=0.05)
    le_ok = True
    if r.type[0] == pymupdf.PDF_ANNOT_LINE:
        le_ok = tuple(m.line_ends) == tuple(r.line_ends)
    check(same_type and colors and fills and bw and op and near and v_ok and le_ok,
          f"{label}: PyMuPDF reads it as {m.type[1]}, colours {cs}/{cf}, border {(m.border or {}).get('width')}, "
          f"opacity {m.opacity:.2f}, rect within 6 pt ({mr} vs {rr}), points {'ok' if v_ok else 'DIFFER'}, "
          f"line ends {'ok' if le_ok else m.line_ends}")

# ---- 2. it looks the same as PyMuPDF's (both drawn by the same engine)
look_m = arr(dahon.open(mine_path)[0].get_pixmap(dpi=144))
look_r = arr(dahon.open(ref_path)[0].get_pixmap(dpi=144))
mean, off = blocks_diff(look_m, look_r)
check(mean < 2.0 and off < 0.01, f"looks like PyMuPDF's annotations: block mean diff {mean:.2f}, {off:.2%} blocks off")
for label, a in mine:
    r = a.rect
    s = 2.0
    y0, y1, x0, x1 = int(r.y0 * s), int(r.y1 * s) + 1, int(r.x0 * s), int(r.x1 * s) + 1
    cm, co = look_m[y0:y1, x0:x1], look_r[y0:y1, x0:x1]
    if cm.size and cm.shape == co.shape and cm.shape[0] >= 8 and cm.shape[1] >= 8:
        mm, oo = blocks_diff(cm, co)
        check(mm < 6.0, f"{label}: looks the same (block mean diff {mm:.2f})")

# ---- 3. drawn alone, composed onto the page without annotations = the page drawing (Kulo's previews)
full = arr(dp.get_pixmap(matrix=dahon.Matrix(2, 2)))
comp = arr(dp.get_pixmap(matrix=dahon.Matrix(2, 2), annots=False))
for label, a in mine:
    ov = a.get_pixmap(matrix=dahon.Matrix(2, 2))
    o = arr(ov)
    rgb, al = o[..., :3], o[..., 3:4] / 255.0
    y, x = ov.y, ov.x
    region = comp[y:y + ov.height, x:x + ov.width]
    if a.type[1] == "Highlight":                          # drawn with "multiply"
        region[:] = region * (1 - al) + (region * rgb / 255.0) * al
    else:
        region[:] = rgb * al + region * (1 - al)
diff = np.abs(full - comp)
check(diff.max() <= 3, f"each annotation drawn alone and composed = the page drawing (largest difference "
                       f"{diff.max():.0f}/255, mean {diff.mean():.4f})")

# ---- 4. editing: move, restyle, delete; numbers stay; PyMuPDF and PDFium both see it
sq = next(a for _, a in mine if a.type[1] == "Square")
xref = sq.xref
sq.set_rect((60, 400, 170, 460))
sq.update()
sq.set_colors(stroke=(0, 0, 1), fill=(1, 0.8, 0.8))
sq.update()
check(dp.load_annot(xref) is not None and dp.load_annot(xref).rect == dahon.Rect(58.5, 398.5, 171.5, 461.5),
      "moved: same xref, new place (the outline runs along the given rect, as in PyMuPDF)")
pix = arr(dp.get_pixmap(matrix=dahon.Matrix(1, 1)))
check(pix[430, 115].tolist() != [255, 255, 255] and pix[140, 105].tolist() == [255.0, 255.0, 255.0],
      "PDFium draws it at the new place (and not the old one)")
note = next(a for _, a in mine if a.type[1] == "Text")
dp.delete_annot(note)
check(all(a.type[1] != "Text" for a in dp.annots()), "deleted (its pop-up too)")
p2 = os.path.join(TMP, "edited.pdf")
dd.save(p2)
e = pymupdf.open(p2)
ep = e[0]
kinds = [a.type[1] for a in ep.annots()]
check("Text" not in kinds and len(kinds) == len(mine) - 1, f"PyMuPDF sees the edits: {kinds}")
popups = [x for x in range(1, e.xref_length()) if "/Popup" in (e.xref_object(x) or "") and "/Subtype/Popup"
          in e.xref_object(x, compressed=True)]
check(not any(ep.annots(types=[pymupdf.PDF_ANNOT_POPUP])), "no stray pop-up left on the page")
moved = next(a for a in ep.annots() if a.type[1] == "Square")
# older PyMuPDF versions grow a square's rect by half its border; PyMuPDF 2.x reports the /Rect as stored
check(any(abs(moved.rect.x0 - x) < 0.01 and abs(moved.rect.y0 - y) < 0.01 for x, y in ((58.5, 398.5), (60, 400))),
      f"PyMuPDF reads the moved rect {moved.rect}")

# ---- 5. a file made elsewhere: Dahon's xrefs are the file's object numbers, like PyMuPDF's
od = dahon.open(ref_path)
op_ = od[0]
op_.add_rect_annot((300, 400, 380, 450))              # becomes editable
xrefs = sorted(a.xref for a in op_.annots())
check(set(a.xref for a in ref_page.annots()) <= set(xrefs), "xrefs match PyMuPDF's for existing annotations")
hl = op_.load_annot(next(a.xref for a in ref_page.annots() if a.type[1] == "Highlight"))
check(hl is not None and hl.type[1] == "Highlight", "load_annot by PyMuPDF's xref")

# ---- 6. rotated page: made, placed and drawn alone correctly
rsrc = os.path.join(TMP, "rot.pdf")
base_pdf(rsrc, rotation=90)
rdd = dahon.open(rsrc)
rp_ = rdd[0]
a = rp_.add_rect_annot((50, 110, 160, 170))
a.set_colors(stroke=(1, 0, 0), fill=(0.2, 0.4, 1))
a.update()
h = rp_.add_highlight_annot(rp_.search_for("words"))
full = arr(rp_.get_pixmap(matrix=dahon.Matrix(1.5, 1.5)))
comp = arr(rp_.get_pixmap(matrix=dahon.Matrix(1.5, 1.5), annots=False))
for x in (a, h):
    ov = x.get_pixmap(matrix=dahon.Matrix(1.5, 1.5))
    o = arr(ov)
    rgb, al = o[..., :3], o[..., 3:4] / 255.0
    region = comp[ov.y:ov.y + ov.height, ov.x:ov.x + ov.width]
    if x.type[1] == "Highlight":
        region[:] = region * (1 - al) + (region * rgb / 255.0) * al
    else:
        region[:] = rgb * al + region * (1 - al)
d = np.abs(full - comp)
check(d.max() <= 3, f"rotated page: drawn alone and composed = the page drawing (largest difference {d.max():.0f})")
rp2 = os.path.join(TMP, "rot_out.pdf")
rdd.save(rp2)
q = pymupdf.open(rp2)
qp = q[0]
qa = next(x for x in qp.annots() if x.type[1] == "Square")
check(any(abs(qa.rect.x0 - x) < 0.01 and abs(qa.rect.y1 - y) < 0.01 for x, y in ((49, 171), (50, 170))),   # older PyMuPDF: + 1 pt
      f"rotated page: PyMuPDF reads the rect {qa.rect}")

# ---- 7. text boxes and image stamps, made the way Kulo makes them (annots.add_text_box / restyle_text)
def png_bytes():
    pm = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 30), True)
    pm.set_rect(pm.irect, (30, 90, 200, 255))
    pm.set_rect(pymupdf.IRect(0, 0, 20, 30), (220, 40, 40, 128))      # left half half see-through
    return pm.tobytes("png")


STYLE = "font-family:Helvetica; font-weight:bold; font-style:normal; font-size:14pt; color:#cc0000"
STYLE2 = "font-family:Times; font-weight:normal; font-style:italic; font-size:16pt; color:#1040a0"
TEXT = "Kulo text box\nsecond line"


def make_boxes(page, lib, rot=0):
    out = []
    a = page.add_freetext_annot((50, 120, 200, 170), TEXT, richtext=True, style=STYLE,
                                fill_color=(1, 1, 0.8), rotate=rot)
    a.set_info(content=TEXT)
    a.update()
    out.append(("text box, bold, filled", a))
    b = page.add_freetext_annot((220, 120, 380, 170), "plain box", richtext=True, style=STYLE2, rotate=rot)
    b.set_info(content="plain box")
    b.set_opacity(0.7)
    b.update()
    out.append(("text box, italic, 70%", b))
    s = page.add_stamp_annot((60, 260, 180, 350), stamp=png_bytes())
    out.append(("image stamp", s))
    return out


bsrc = os.path.join(TMP, "boxes.pdf")
base_pdf(bsrc)
rdoc = pymupdf.open(bsrc)
rdocp = rdoc[0]
rbox = make_boxes(rdocp, pymupdf)
rb_path = os.path.join(TMP, "boxes_pymupdf.pdf")
rdoc.save(rb_path)
bd = dahon.open(bsrc)
bp = bd[0]
mbox = make_boxes(bp, dahon)
mb_path = os.path.join(TMP, "boxes_dahon.pdf")
bd.save(mb_path)

# read back by PyMuPDF the way Kulo reads a text box
rd2 = pymupdf.open(mb_path)
rd2p = rd2[0]
got = {a.type[1] + ":" + a.info.get("content", ""): a for a in rd2p.annots()}
for label, a in rbox:
    key = a.type[1] + ":" + a.info.get("content", "")
    m = got.get(key)
    if m is None:
        check(False, f"{label}: PyMuPDF doesn't find it ({key})")
        continue
    ok = abs(m.opacity - a.opacity) < 0.01 and max(abs(u - v) for u, v in zip(m.rect, a.rect)) < 0.5
    if a.type[1] == "FreeText":
        ds_m, ds_r = rd2.xref_get_key(m.xref, "DS"), rdoc.xref_get_key(a.xref, "DS")
        fill_m, fill_r = m.colors.get("fill") or [], a.colors.get("fill") or []
        ok = ok and ds_m == ds_r and np.allclose(fill_m or [0], fill_r or [0], atol=0.01) and \
            rd2.xref_get_key(m.xref, "RC")[0] == "string"
    check(ok, f"{label}: PyMuPDF reads the same rect {m.rect}, opacity {m.opacity:.2f} (and style, fill, rich text)")

# looks the same (the text is drawn by each library's own copy of the font: allow a little more)
lm = arr(dahon.open(mb_path)[0].get_pixmap(dpi=144))
lr = arr(dahon.open(rb_path)[0].get_pixmap(dpi=144))
for label, a in mbox:
    r = a.rect
    y0, y1, x0, x1 = int(r.y0 * 2), int(r.y1 * 2) + 1, int(r.x0 * 2), int(r.x1 * 2) + 1
    mm, oo = blocks_diff(lm[y0:y1, x0:x1], lr[y0:y1, x0:x1])
    check(mm < 8.0 and oo < 0.08, f"{label}: looks like PyMuPDF's (block mean diff {mm:.2f}, {oo:.1%} blocks off)")

# Kulo's restyle: xref_get_key / xref_set_key / get_pdf_str, then update
tb = mbox[0][1]
kind, ds = bd.xref_get_key(tb.xref, "DS")
check(kind == "string" and ds == STYLE, f"xref_get_key DS -> {kind}: {ds[:40]}...")
check(bd.xref_get_key(tb.xref, "Nope") == ("null", "null"), "xref_get_key on a missing key -> null")
check(bd.xref_get_key(tb.xref, "RD")[0] == "array", "xref_get_key RD -> array")
bd.xref_set_key(tb.xref, "DS", dahon.get_pdf_str(STYLE2))
tb.set_info(content="Restyled – naïve")
tb.update()
p3 = os.path.join(TMP, "restyled.pdf")
bd.save(p3)
rr = pymupdf.open(p3)
rrp = rr[0]
ra = next(a for a in rrp.annots() if a.xref == tb.xref)
check(rr.xref_get_key(ra.xref, "DS")[1] == STYLE2 and ra.info["content"] == "Restyled – naïve",
      "restyled box: PyMuPDF reads the new style and words")
words = " ".join(w[4] for w in pymupdf.open(p3)[0].get_text("words"))
src_obj = bd.xref_object(tb.xref)
check("/FreeText" in src_obj and "/DS" in src_obj, "xref_object gives the object's source")

# drawn alone and composed = the page drawing (Kulo's previews), straight and on a turned page
for rot in (0, 90):
    path = os.path.join(TMP, f"boxes_rot{rot}.pdf")
    base_pdf(path, rotation=rot)
    xd = dahon.open(path)
    xp = xd[0]
    made = make_boxes(xp, dahon, rot=rot)
    full = arr(xp.get_pixmap(matrix=dahon.Matrix(2, 2)))
    comp = arr(xp.get_pixmap(matrix=dahon.Matrix(2, 2), annots=False))
    for _, a in made:
        ov = a.get_pixmap(matrix=dahon.Matrix(2, 2))
        o = arr(ov)
        rgb, al = o[..., :3], o[..., 3:4] / 255.0
        region = comp[ov.y:ov.y + ov.height, ov.x:ov.x + ov.width]
        region[:] = rgb * al + region * (1 - al)
    d = np.abs(full - comp)
    check(d.max() <= 3, f"rotation {rot}: text boxes and stamp drawn alone and composed = the page drawing "
                        f"(largest difference {d.max():.0f})")
    if rot:
        ref90 = pymupdf.open(path)
        r90p = ref90[0]
        make_boxes(r90p, pymupdf, rot=rot)
        p90 = os.path.join(TMP, "boxes_rot90_ref.pdf")
        ref90.save(p90)
        a1 = arr(dahon.open(p90)[0].get_pixmap(dpi=144))
        mean, off = blocks_diff(full, a1)
        check(mean < 2.0 and off < 0.03, f"rotation 90: looks like PyMuPDF's (block mean diff {mean:.2f}, {off:.1%} off)")

print(f"\n{len(fails)} failed" if fails else "\nALL DAHON EDIT TESTS PASSED")
sys.exit(1 if fails else 0)
