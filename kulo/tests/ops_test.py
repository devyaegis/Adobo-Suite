"""Every page and document operation in kulo/ops.py, run on Dahon (the suite's PDF engine) and checked by reading the
results back with PyMuPDF (a separate engine, used here only to check)."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(ROOT), "dahon", "src"))
import pymupdf  # noqa: E402  (checks only)

import dahon  # noqa: E402
from kulo import fonts, ops  # noqa: E402

tmp = tempfile.mkdtemp()
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


src = os.path.join(tmp, "src.pdf")
d = pymupdf.open()
for n in range(4):
    p = d.new_page()
    p.insert_text((72, 100), f"Heading on page {n + 1}", fontsize=18, fontname="hebo")
    p.insert_text((72, 140), "The quick brown fox jumps over the lazy dog.", fontsize=12, fontname="tiro",
                  color=(0.2, 0.2, 0.6))
    pm = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1600, 1200), False)
    pm.set_rect(pm.irect, (200, 120, 40))
    for k in range(0, 1600, 7):                      # some detail, so the picture doesn't compress to nothing
        pm.set_rect(pymupdf.IRect(k, (k * 37) % 1100, k + 3, (k * 37) % 1100 + 90), ((k * 13) % 256, 80, 160))
    p.insert_image(pymupdf.Rect(72, 300, 272, 450), pixmap=pm)       # a big picture shown small (~576 dpi)
d.save(src)
png = os.path.join(tmp, "pic.png")
pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 200), False).save(png)

doc = dahon.open(src)
ops.rotate_pages(doc, [1], 90)
ops.delete_pages(doc, [3])
ops.duplicate_pages(doc, [0])
ops.insert_blank(doc, 0)
ops.insert_file(doc, png, doc.page_count - 1)
check(doc.page_count == 6 and doc[2].rect.width == 595 and doc[3].rotation == 90,
      f"rotate, delete, duplicate, blank page, insert a picture: {doc.page_count} pages")

# line editing: the old line's characters go, the new text sits on its baseline (built-in and installed fonts)
line = ops.line_at(doc[0], (100, 135))
check(line is not None and line["text"].startswith("The quick") and line["font"] == "Times-Roman"
      and abs(line["origin"][1] - 140) < 0.5, f"line_at finds the line, its font and baseline: {line and line['font']}")
ops.replace_line(doc[0], line, "Edited in place", size=None, color=None)
words = [w[4] for w in doc[0].get_text("words")]
check("Edited" in words and "quick" not in words, f"replace_line (same font): {words}")
installed = [f for f in fonts.families() if not fonts.is_builtin(f)]
fam = next((f for f in ("Arial", "Georgia", "Verdana", "DejaVu Sans") if f in installed), installed[0] if installed else None)
if fam:
    line2 = ops.line_at(doc[2], (100, 135))
    ops.replace_line(doc[2], line2, "Now in an installed font", font=fam)
    out = os.path.join(tmp, "edited.pdf")
    doc.save(out)
    P = pymupdf.open(out)
    check("Now in an installed font" in P[2].get_text() and any(f[2] == "Type0" for f in P[2].get_fonts()),
          f"replace_line in {fam}: embedded, and the text reads back")
ops.whiteout(doc[4], (60, 80, 300, 110))
ops.redact(doc[4], (60, 80, 300, 110))
check("Heading" not in doc[4].get_text(), "redact removes the heading's text")

# split, extract, merge (with a picture), export text and images
out = os.path.join(tmp, "work.pdf")
doc.save(out)
parts = ops.split_doc(doc, ops.parse_ranges("1-2, 3-", doc.page_count), tmp, "work")
check([pymupdf.open(p).page_count for p in parts] == [2, 4], f"split: {[os.path.basename(p) for p in parts]}")
ex = os.path.join(tmp, "extract.pdf")
ops.extract_pages(doc, [0, 2], ex)
check(pymupdf.open(ex).page_count == 2, "extract pages")
merged = os.path.join(tmp, "merged.pdf")
ops.merge_files([src, png, ex], merged)
check(pymupdf.open(merged).page_count == 4 + 1 + 2, "merge files, a picture among them")
txt = os.path.join(tmp, "all.txt")
ops.export_text(doc, txt)
check("Edited in place" in open(txt, encoding="utf-8").read(), "export text")
imgs = ops.export_images(doc, [0, 1], tmp, "work", dpi=72)
check(all(os.path.getsize(p) > 1000 for p in imgs) and pymupdf.Pixmap(imgs[0]).width == 595, "export pages as PNG")

# downsample pictures
big = dahon.open(src)
before = len(big.tobytes(garbage=3))
done = ops.compress_images(big, dpi=150, quality=70)
after = len(big.tobytes(garbage=3))
check(done and after < before * 0.6, f"downsample pictures: {before / 1e3:.0f} kB -> {after / 1e3:.0f} kB")
c = os.path.join(tmp, "small.pdf")
big.save(c)
pix = None
P = pymupdf.open(c)
for x in range(1, P.xref_length()):
    if P.xref_get_key(x, "Subtype")[1] == "/Image":
        pix = pymupdf.Pixmap(P, x)
check(pix is not None and 350 <= pix.width <= 480, f"the picture now has about 150 dpi where it's shown "
                                                   f"({pix and pix.width} px across 200 pt)")
look = dahon.open(c)[0].get_pixmap(dpi=36)
px = look.pixel(int(150 / 2), int(375 / 2))
check(max(abs(a - b) for a, b in zip(px, (200, 120, 40))) < 12, f"and it looks the same: {px}")

print(f"\n{len(fails)} failed" if fails else "\nALL OPS TESTS PASSED")
