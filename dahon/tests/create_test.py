"""Dahon's PyMuPDF-style page making: insert_image, insert_link, set_toc and insert_page, checked against
PyMuPDF (which makes the reference files and reads Dahon's back). Run from the suite folder:
    python dahon/tests/create_test.py
"""
import io
import os
import sys
import tempfile

import numpy as np
import pymupdf
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "dahon", "src"))
import dahon  # noqa: E402

T = tempfile.mkdtemp()
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


# a test picture: left half red, right half blue, top strip green (shows orientation)
im = Image.new("RGB", (200, 100), (255, 0, 0))
im.paste((0, 0, 255), (100, 0, 200, 100))
im.paste((0, 255, 0), (0, 0, 200, 20))
buf = io.BytesIO()
im.save(buf, "PNG")
png = buf.getvalue()


def render(lib, path):
    p = lib.open(path)[0].get_pixmap(dpi=72)
    return np.frombuffer(p.samples, np.uint8).reshape(p.height, p.width, p.n)[:, :, :3].astype(int)


for rot in (0, 90, 180, 270):
    for keep in (True, False):
        out = {}
        for name, lib in (("mu", pymupdf), ("da", dahon)):
            d = lib.open()
            pg = d.new_page(width=400, height=400)
            pg.insert_image((50, 80, 350, 300), stream=png, rotate=rot, keep_proportion=keep)
            path = os.path.join(T, f"img_{name}_{rot}_{keep}.pdf")
            d.save(path)
            out[name] = render(pymupdf, path)          # both drawn by the same engine: only placement differs
        diff = np.abs(out["mu"] - out["da"]).max(axis=2)
        check((diff > 60).mean() < 0.002, f"insert_image rotate={rot} keep={keep}: {(diff > 60).mean():.4%} pixels differ")

# pixmap source + returned xref
d = dahon.open()
pg = d.new_page()
pg2 = dahon.open(os.path.join(T, "img_mu_0_True.pdf"))[0]
x = pg.insert_image((0, 0, 200, 200), pixmap=pg2.get_pixmap(dpi=50))
d.save(os.path.join(T, "pix.pdf"))
check(len(pymupdf.open(os.path.join(T, "pix.pdf"))[0].get_images()) == 1 and x > 0, f"insert_image from a Pixmap, xref {x}")

# links
d = dahon.open()
for _ in range(4):
    d.new_page()
d[0].insert_link({"kind": dahon.LINK_GOTO, "from": dahon.Rect(72, 240, 200, 260), "page": 3, "to": dahon.Point(10, 100)})
d[0].insert_link({"kind": dahon.LINK_URI, "from": dahon.Rect(72, 300, 200, 320), "uri": "https://example.org/a?b=1"})
d[1].insert_link({"kind": dahon.LINK_GOTOR, "from": dahon.Rect(10, 10, 50, 50), "file": "other.pdf", "page": 2})
d[1].insert_link({"kind": dahon.LINK_LAUNCH, "from": dahon.Rect(60, 10, 90, 50), "file": "notes.txt"})
d.save(os.path.join(T, "links.pdf"))
m = pymupdf.open(os.path.join(T, "links.pdf"))
l0, l1 = m[0].get_links(), m[1].get_links()
check(len(l0) == 2 and l0[0]["kind"] == pymupdf.LINK_GOTO and l0[0]["page"] == 3
      and abs(l0[0]["to"].y - 100) < 0.5 and abs(l0[0]["from"].x0 - 72) < 0.5, f"GOTO link: {l0[:1]}")
check(l0[1]["kind"] == pymupdf.LINK_URI and l0[1]["uri"] == "https://example.org/a?b=1", "URI link")
check([k["kind"] for k in l1] == [pymupdf.LINK_GOTOR] * 2 and l1[1]["file"] == "notes.txt" and l1[0]["file"] == "other.pdf", f"GOTOR/LAUNCH: {l1}")
dl = dahon.open(os.path.join(T, "links.pdf"))[0].get_links()
check(len(dl) == 2 and dl[0]["page"] == 3, "Dahon reads its own links back")
check(m[0].annots() is not None and not list(m[0].annots()), "links aren't listed as annotations")

# outline
d = dahon.open()
for _ in range(5):
    d.new_page()
toc = [[1, "Intro", 1], [1, "Middle", 3], [2, "Sub", 4], [3, "Deeper", 5], [1, "No page", -1]]
d.set_toc(toc)
check(d.get_toc() == toc, f"set_toc, Dahon reads it back: {d.get_toc()}")
d.save(os.path.join(T, "toc.pdf"))
check(pymupdf.open(os.path.join(T, "toc.pdf")).get_toc() == toc, f"PyMuPDF reads it: {pymupdf.open(os.path.join(T, 'toc.pdf')).get_toc()}")
for bad in ([[2, "x", 1]], [[1, "a", 1], [3, "b", 1]]):
    try:
        d.set_toc(bad)
        check(False, f"rejects {bad}")
    except ValueError:
        check(True, f"rejects {bad}")
d.set_toc([])
check(d.get_toc() == [], "set_toc([]) removes the outline")


def outline_rows(path):
    """(title, /Count or None, destination) per outline entry, in order, as PyMuPDF reads the file."""
    m = pymupdf.open(path)
    rows = []
    for lvl, title, pno, dest in m.get_toc(simple=False):
        cnt = m.xref_get_key(dest["xref"], "Count")
        to = dest.get("to")
        # open / closed / no children: /Count's sign (PyMuPDF counts only children where the spec, and pikepdf,
        # count every visible descendant; pikepdf also writes /Count 0 on leaves)
        n = int(cnt[1]) if cnt[0] != "null" else 0
        rows.append((title, "open" if n > 0 else "closed" if n < 0 else None, dest.get("page"),
                     (round(to.x, 1), round(to.y, 1)) if to is not None else None, dest.get("zoom")))
    return rows


# page 0 = page 1, a dest dict's "to" and "zoom", collapse levels: as PyMuPDF writes them
rich = [[1, "a", 0], [2, "b", 2, {"kind": 1, "to": pymupdf.Point(100, 200), "zoom": 1.5}], [3, "c", 3],
        [1, "d", -1], [1, "e", 2]]
for collapse in (0, None, 1, 2):
    got = {}
    for name, lib in (("mu", pymupdf), ("da", dahon)):
        d = lib.open()
        for _ in range(3):
            d.new_page(width=500, height=700)
        d.set_toc([list(r) for r in rich], collapse=collapse)
        path = os.path.join(T, f"toc_{name}_{collapse}.pdf")
        d.save(path)
        got[name] = outline_rows(path)
    check(got["mu"] == got["da"], f"set_toc collapse={collapse} as PyMuPDF's: {got['da']} vs {got['mu']}")
try:
    d.set_toc([[1, "a", 9]])
    check(False, "a page past the end is refused (as PyMuPDF)")
except ValueError:
    check(True, "a page past the end is refused (as PyMuPDF)")

# the same picture twice: one copy in the file (PyMuPDF too keeps one)
d = dahon.open()
pa, pb = d.new_page(), d.new_page()
x1 = pa.insert_image((0, 0, 100, 100), stream=png)
x2 = pb.insert_image((0, 0, 100, 100), stream=png)
x3 = pa.insert_image((100, 100, 200, 200), stream=png)
d.save(os.path.join(T, "twice.pdf"))
m = pymupdf.open(os.path.join(T, "twice.pdf"))
check(x1 == x2 == x3 and len({i[0] for p in m for i in p.get_images()}) == 1 and len(m[0].get_images()) == 1,
      f"one picture stored once: xrefs {x1}, {x2}, {x3}")
d.rewrite_images(dpi_threshold=10, dpi_target=5, quality=50)     # changes the stored picture
x4 = pb.insert_image((100, 100, 200, 200), stream=png)
check(x4 != x1, "a picture changed since (rewritten) isn't reused")

# GOTOR to a named destination in the other file
d = dahon.open()
d.new_page().insert_link({"kind": dahon.LINK_GOTOR, "from": dahon.Rect(10, 10, 50, 50), "file": "o.pdf",
                          "page": -1, "to": "chapter2"})
d.save(os.path.join(T, "gotor.pdf"))
m = pymupdf.open(os.path.join(T, "gotor.pdf"))
check("chapter2" in m.xref_object(m[0].get_links()[0]["xref"]), "GOTOR to a named destination")

# insert_page
for name, lib in (("mu", pymupdf), ("da", dahon)):
    d = lib.open()
    n = d.insert_page(-1, text="Line one\nLine two", fontsize=12)
    d.save(os.path.join(T, f"ip_{name}.pdf"))
    print(name, n, [tuple(round(v) for v in w[:4]) + (w[4],) for w in pymupdf.open(os.path.join(T, f"ip_{name}.pdf"))[0].get_text("words")])
wm = [w[:5] for w in pymupdf.open(os.path.join(T, "ip_mu.pdf"))[0].get_text("words")]
wd = [w[:5] for w in pymupdf.open(os.path.join(T, "ip_da.pdf"))[0].get_text("words")]
check(len(wm) == len(wd) and all(a[4] == b[4] and max(abs(a[i] - b[i]) for i in range(4)) < 1.5 for a, b in zip(wm, wd)),
      "insert_page writes where PyMuPDF does")

# annot_xrefs: every annotation, links, fields and pop-ups included, as PyMuPDF lists them
d = pymupdf.open()
p = d.new_page()
p.add_highlight_annot(pymupdf.Rect(72, 72, 200, 90))
p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 100, 200, 120), "uri": "https://x.org"})
w = pymupdf.Widget()
w.field_type, w.field_name, w.rect = pymupdf.PDF_WIDGET_TYPE_TEXT, "f", pymupdf.Rect(72, 130, 200, 150)
p.add_widget(w)
p.add_text_annot((300, 300), "note")
ax = os.path.join(T, "ax.pdf")
d.save(ax)
check(dahon.open(ax)[0].annot_xrefs() == pymupdf.open(ax)[0].annot_xrefs(), "annot_xrefs as PyMuPDF's")

# a page with form fields copied in from another document (its /AcroForm /DR a direct dictionary) merges
src = dahon.open(ax)
src[0].insert_text((300, 500), "edited, so the copy comes from the source's own pikepdf document")
before = (len(src._editable().pdf.objects), src._editable().pdf.Root.AcroForm.unparse())
out = dahon.open()
out.new_page()
out.insert_pdf(src)
mg = os.path.join(T, "merged.pdf")
out.save(mg)
m = pymupdf.open(mg)
check(m.page_count == 2 and [x[1] for x in m[1].annot_xrefs()] == [8, 1, 21, 0, 16] and m.is_form_pdf,
      "insert_pdf: form fields join the merged document")
check((len(src._editable().pdf.objects), src._editable().pdf.Root.AcroForm.unparse()) == before,
      "the source document isn't changed")

if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL DAHON CREATE TESTS PASSED")
