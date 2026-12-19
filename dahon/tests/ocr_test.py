"""Dahon's text recognition (Tesseract): reads scanned pages, puts each word where it is on the page (rotated pages
too, in the same coordinates as get_text("words")). Skipped when Tesseract isn't installed.
Run from the suite folder:  python dahon/tests/ocr_test.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "dahon", "src"))
import pymupdf  # noqa: E402 - only to make the test PDFs

import dahon  # noqa: E402
from dahon import ocr  # noqa: E402

if not ocr.available():
    print("ocr_test skipped (Tesseract isn't installed)\n" + ocr.INSTALL_HELP)
    sys.exit(0)

LINES = ["Laguna operators dispatch buses by hand at the terminal.", "Drivers wait forty minutes for a full bus."]
tmp = tempfile.mkdtemp()
text_pdf, scan_pdf = os.path.join(tmp, "text.pdf"), os.path.join(tmp, "scan.pdf")
src = pymupdf.open()
for rot in (0, 90):
    p = src.new_page()
    for k, line in enumerate(LINES):
        p.insert_text((72, 100 + 40 * k), line, fontsize=18)
    p.set_rotation(rot)
src.save(text_pdf)
scan = pymupdf.open()                       # the same pages as pictures only: what a scanner makes
flat = pymupdf.open(text_pdf)
for i in range(src.page_count):
    rot = flat[i].rotation
    flat[i].set_rotation(0)                 # picture the page unrotated, then rotate the scan page the same way
    sp = scan.new_page(width=flat[i].rect.width, height=flat[i].rect.height)
    sp.insert_image(sp.rect, pixmap=flat[i].get_pixmap(dpi=200, annots=False))
    sp.set_rotation(rot)
scan.save(scan_pdf)

langs = ocr.languages()
print("languages:", langs, "| using", ocr.default_language())
truth = dahon.open(text_pdf)
d = dahon.open(scan_pdf)
assert d[0].get_text().strip() == "", "the scan has no text layer"
for i in range(d.page_count):
    words = ocr.recognise(d[i], "eng")
    got = " ".join(w[4] for w in words)
    want = " ".join(LINES)
    assert got == want, (i, got)
    # each recognised word sits where the real word is (rotation undone the same way as get_text)
    real = {w[4]: w for w in truth[i].get_text("words")}
    for w in words:
        r = real[w[4]]
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        rx, ry = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        assert abs(cx - rx) < 4 and abs(cy - ry) < 4, (i, w, r)
    # two lines of text: two (block, line) groups, each word numbered from 0 within its line
    assert len({(w[5], w[6]) for w in words}) == 2, [(w[5], w[6]) for w in words]
    assert [w[7] for w in words] == list(range(9)) + list(range(8)), [w[7] for w in words]
    print(f"page {i + 1} (rotated {d[i].rotation}): {len(words)} words read, all where they belong")
print("ALL DAHON OCR TESTS PASSED")
