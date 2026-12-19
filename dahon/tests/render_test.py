"""Dahon's page drawing against PyMuPDF's: same sizes, same picture (within anti-aliasing), and how fast.
PyMuPDF is only needed here, to make test PDFs and to compare with.
Run from the suite folder:
    python dahon/tests/render_test.py                  strict: the built-in samples must match
    python dahon/tests/render_test.py more.pdf ...     survey too: draws these and lists the most different pages to
                                                       look at. (The engines differ on purpose in places: PDFium
                                                       draws zero-width "hairlines" one pixel wide, as the PDF spec
                                                       asks; MuPDF draws them fainter. Tables full of them differ.)
"""
import glob
import os
import sys
import tempfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "dahon", "src"))
import pymupdf  # noqa: E402

import dahon  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def arr(pix):
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * pix.n]
    return a.reshape(pix.height, pix.width, pix.n).astype(np.int32)


def compare(a, b):
    """How different two drawings of the same page are, ignoring how each engine smooths edges (anti-aliasing):
    both are averaged over 8 x 8 pixel blocks. (mean difference of the blocks, share of blocks off by more than 24
    out of 255: missing, extra or misplaced content shows up there; smoother or sharper letter edges don't.)"""
    h, w = (a.shape[0] // 8) * 8, (a.shape[1] // 8) * 8
    if h == 0 or w == 0:
        d = np.abs(a - b)
        return float(d.mean()), float((d.max(axis=2) > 64).mean())
    def blocks(x):
        x = x[:h, :w].astype(np.float32)
        return x.reshape(h // 8, 8, w // 8, 8, x.shape[2]).mean(axis=(1, 3))
    d = np.abs(blocks(a) - blocks(b))
    return float(d.mean()), float((d.max(axis=2) > 24).mean())


def make_pdfs():
    tmp = tempfile.mkdtemp()
    doc = pymupdf.open()
    for rot in (0, 90, 180, 270):
        page = doc.new_page(width=500, height=700)
        page.insert_text((60, 100), f"Rotated {rot}: the quick brown fox jumps over the lazy dog", fontsize=14)
        page.draw_rect(pymupdf.Rect(60, 150, 300, 300), color=(0.2, 0.3, 0.8), fill=(0.9, 0.9, 0.3))
        page.set_rotation(rot)
    page = doc.new_page()
    page.insert_text((72, 100), "Annotated page with a highlight and a note", fontsize=14)
    h = page.add_highlight_annot(page.search_for("highlight"))
    h.update()
    r = page.add_rect_annot(pymupdf.Rect(80, 200, 300, 320))
    r.set_colors(stroke=(1, 0, 0), fill=(0.8, 1, 0.8))
    r.update()
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.field_name = "name"
    w.rect = pymupdf.Rect(80, 400, 320, 430)
    w.field_value = "Form value"
    page.add_widget(w)
    page = doc.new_page(width=600, height=800)
    page.insert_text((100, 120), "Cropped page", fontsize=20)
    page.set_cropbox(pymupdf.Rect(50, 60, 450, 700))
    path = os.path.join(tmp, "render.pdf")
    doc.save(path)
    return path


made = make_pdfs()
survey = sys.argv[1:]
worst = []
real = sorted(glob.glob(os.path.join(ROOT, "hain", "samples", "references", "*.pdf")))
real += [os.path.join(ROOT, "kulo", "tests", "demo.pdf")]
t_m = t_d = 0.0
for path in [made] + real + survey:
    strict = path not in survey
    name = os.path.basename(path)[:28]
    m, d = pymupdf.open(path), dahon.open(path)
    for i in range(min(m.page_count, 12)):
        for s in (1.0, 1.37, 2.0):
            t = time.perf_counter()
            pm = m[i].get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False)
            t_m += time.perf_counter() - t
            t = time.perf_counter()
            pd = d[i].get_pixmap(matrix=dahon.Matrix(s, s), alpha=False)
            t_d += time.perf_counter() - t
            same = (pm.width, pm.height) == (pd.width, pd.height)
            if not same:
                check(False, f"{name} p{i + 1} x{s}: size {pd.width}x{pd.height} vs {pm.width}x{pm.height}")
                continue
            mean, off = compare(arr(pm), arr(pd))
            if strict:
                check(mean < 3.0 and off < 0.02, f"{name} p{i + 1} x{s}: size ok, mean diff {mean:.2f}, {off:.2%} blocks off")
            else:
                worst.append((off, mean, f"{name} p{i + 1} x{s}"))
    # without annotations, a clip, transparency
    for i in range(min(m.page_count, 6) if strict else 0):
        a = arr(m[i].get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), annots=False))
        b = arr(d[i].get_pixmap(matrix=dahon.Matrix(1.5, 1.5), annots=False))
        mean, off = compare(a, b) if a.shape == b.shape else (99, 1)
        check(mean < 3.0 and off < 0.02, f"{name} p{i + 1}: without annotations, mean diff {mean:.2f}")
        rect = m[i].rect
        clip = pymupdf.Rect(rect.x0 + rect.width * 0.2, rect.y0 + rect.height * 0.3, rect.x1 - 13.3, rect.y1 * 0.8)
        a = m[i].get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=clip)
        b = d[i].get_pixmap(matrix=dahon.Matrix(2, 2), clip=tuple(clip))
        ok = (a.x, a.y, a.width, a.height) == (b.x, b.y, b.width, b.height)
        mean, off = compare(arr(a), arr(b)) if ok else (99, 1)
        check(ok and mean < 3.0, f"{name} p{i + 1}: clip at ({b.x},{b.y}) {b.width}x{b.height}, mean diff {mean:.2f}")
        a = arr(m[i].get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=True))
        b = arr(d[i].get_pixmap(matrix=dahon.Matrix(1, 1), alpha=True))
        b[..., :3] = b[..., :3] * b[..., 3:4] // 255             # Dahon's alpha is straight; PyMuPDF premultiplies
        mean, off = compare(a, b) if a.shape == b.shape else (99, 1)
        check(mean < 3.0, f"{name} p{i + 1}: transparent background (premultiplied RGBA), mean diff {mean:.2f}")

# the form field and the annotations are actually drawn (not just the page content)
d = dahon.open(made)
with_a = arr(d[4].get_pixmap(matrix=dahon.Matrix(1, 1)))
without = arr(d[4].get_pixmap(matrix=dahon.Matrix(1, 1), annots=False))
check(np.abs(with_a[400:430, 80:320] - without[400:430, 80:320]).max() > 64, "form field drawn")
check(np.abs(with_a[200:320, 80:300] - without[200:320, 80:300]).max() > 64, "rectangle annotation drawn")
png = d[0].get_pixmap(dpi=36).tobytes("png")
check(png[:8] == b"\x89PNG\r\n\x1a\n", "PNG output")
if survey:
    worst.sort(reverse=True)
    print(f"\nsurvey: {len(worst)} page drawings, every size matched; the most different, to look at:")
    for off, mean, what in worst[:8]:
        print(f"   {off:6.2%} blocks off, mean {mean:.2f}  {what}")
print(f"\ndrawing time: PyMuPDF {t_m:.2f}s, Dahon {t_d:.2f}s")
print(f"\n{len(fails)} failed" if fails else "ALL DAHON RENDER TESTS PASSED")
sys.exit(1 if fails else 0)
