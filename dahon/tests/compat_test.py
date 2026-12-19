"""Dahon against PyMuPDF: the same PDFs through the suite's own functions must give the same answers.
PyMuPDF is only needed here, to make the test PDFs and to compare with.
Run from the suite folder:  python dahon/tests/compat_test.py
"""
import difflib
import glob
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(ROOT, "dahon", "src"), os.path.join(ROOT, "sarsa"), os.path.join(ROOT, "gisa"),
                os.path.join(ROOT, "hain")]

import pymupdf  # noqa: E402

import dahon  # noqa: E402

TMP = tempfile.mkdtemp()
BODY = ("Urban heat islands raise night-time temperatures in dense cities. The effect is strongest where "
        "vegetation is scarce and surfaces store heat during the day. Public health agencies increasingly "
        "track heat admissions alongside temperature records, and planners respond with shade, trees and "
        "reflective roofs. ") * 3


def make_pdfs() -> dict[str, str]:
    out = {}
    # 1. an article: title, two columns, a hyphenated line end, footer page numbers, metadata, highlights + a note
    doc = pymupdf.open()
    for n in range(3):
        page = doc.new_page()
        if n == 0:
            page.insert_text((72, 90), "Urban Heat Islands and Public Health", fontsize=20)
            page.insert_text((72, 120), "doi:10.1234/jaus.8.3   (c) 2020 Example Press", fontsize=9)
        page.insert_textbox(pymupdf.Rect(72, 150, 290, 700), BODY, fontsize=10)
        page.insert_textbox(pymupdf.Rect(310, 150, 530, 700), BODY[::-1][:400][::-1], fontsize=10)
        page.insert_text((72, 300 + 0), "", fontsize=10)
        page.insert_text((300, 780), str(201 + n), fontsize=9)
    p0 = doc[0]
    hits = p0.search_for("night-time temperatures")
    h = p0.add_highlight_annot(hits)
    h.set_info(content="key claim")
    h.set_colors(stroke=(1, 0.8, 0.2))
    h.update()
    u = p0.add_underline_annot(p0.search_for("vegetation is scarce")[:1])
    u.update()
    t = p0.add_text_annot((500, 100), "Compare with Lee 2019")
    t.update()
    doc.set_metadata({"title": "Urban Heat Islands and Public Health in Southeast Asian Cities",
                      "author": "Alan Smith; Maria Jones", "creationDate": "D:20200301120000"})
    out["article"] = os.path.join(TMP, "article.pdf")
    doc.save(out["article"])
    # 2. page labels + a rotated page + a hyphen at a line end
    doc = pymupdf.open()
    for n in range(4):
        page = doc.new_page()
        page.insert_text((72, 100), f"Chapter text on page {n + 1}. The infra-", fontsize=11)
        page.insert_text((72, 115), "structure argument continues here.", fontsize=11)
        if n == 2:
            page.set_rotation(90)
    doc.set_page_labels([{"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1},
                         {"startpage": 2, "prefix": "", "style": "D", "firstpagenum": 1}])
    out["labels"] = os.path.join(TMP, "labels.pdf")
    doc.save(out["labels"])
    # 3. a scan: pages that are only an image
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 80), False)
    pix.clear_with(200)
    for _ in range(2):
        doc.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pix)
    out["scan"] = os.path.join(TMP, "scan.pdf")
    doc.save(out["scan"])
    return out


def both(fn, *a, **k):
    """fn run with PyMuPDF, then with Dahon standing in for it."""
    sys.modules["pymupdf"] = pymupdf
    a1 = fn(*a, **k)
    sys.modules["pymupdf"] = dahon
    try:
        a2 = fn(*a, **k)
    finally:
        sys.modules["pymupdf"] = pymupdf
    return a1, a2


def similar(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, " ".join(a.split()), " ".join(b.split())).ratio()


pdfs = make_pdfs()
samples = sorted(glob.glob(os.path.join(ROOT, "hain", "samples", "references", "*.pdf")))
samples += [p for p in [os.path.join(ROOT, "kulo", "tests", "demo.pdf")] if os.path.isfile(p)]
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


# ---- raw API: words, text, geometry
for name, path in list(pdfs.items()) + [(os.path.basename(p), p) for p in samples]:
    with pymupdf.open(path) as m, dahon.open(path) as d:
        check(m.page_count == d.page_count, f"{name}: page count {d.page_count}")
        for i in range(m.page_count):
            pm, pd = m[i], d[i]
            check(tuple(round(v) for v in pm.rect) == tuple(round(v) for v in pd.rect), f"{name} p{i + 1}: page rect {pd.rect}")
            tm, td = pm.get_text(), pd.get_text()
            check(similar(tm, td) > 0.97, f"{name} p{i + 1}: text matches ({similar(tm, td):.3f})")
            wm = {w[4] for w in pm.get_text("words")}
            wd = {w[4] for w in pd.get_text("words")}
            check(len(wm ^ wd) <= max(2, len(wm) // 50), f"{name} p{i + 1}: same words (differ: {sorted(wm ^ wd)[:6]})")
            # word boxes line up (match words by text, in order)
            bm = {}
            for w in pm.get_text("words"):
                bm.setdefault(w[4], []).append(w[:4])
            off = []
            for w in pd.get_text("words"):
                if bm.get(w[4]):
                    a = bm[w[4]].pop(0)
                    off.append(max(abs(x - y) for x, y in zip(a, w[:4])))
            off.sort()
            check(not off or off[len(off) // 2] < 2.5, f"{name} p{i + 1}: word boxes within 2.5 pt (median {off[len(off) // 2] if off else 0:.2f})")
            check(pm.get_label() == pd.get_label(), f"{name} p{i + 1}: label {pd.get_label()!r}")

# ---- the suite's own functions
from sarsa import sourcenote as sn  # noqa: E402

art = pdfs["article"]
hm, hd = both(sn.pdf_annotations, art)
check([(h.text, h.page, h.comment, h.kind, h.color) for h in hm] == [(h.text, h.page, h.comment, h.kind, h.color) for h in hd],
      f"pdf_annotations: {[(h.kind, h.text, h.comment, h.color) for h in hd]}")
for path in [art] + samples:
    gm, gd = both(sn.guess_from_pdf, path)
    check((gm.title, gm.authors, gm.year, gm.doi, gm.item_type) == (gd.title, gd.authors, gd.year, gd.doi, gd.item_type),
          f"guess_from_pdf {os.path.basename(path)}: {gd.title!r} {gd.authors} {gd.year} {gd.doi}")
for path in pdfs.values():
    lm, ld = both(lambda p: sn.page_labels(sys.modules["pymupdf"].open(p)), path)
    check(lm == ld, f"page_labels {os.path.basename(path)}: {ld}")

import research_note as rn  # noqa: E402

for path in list(pdfs.values()) + samples:
    pm_, pd_ = both(rn.page_texts, path)
    check([l for l, _ in pm_] == [l for l, _ in pd_] and all(similar(a, b) > 0.97 for (_, a), (_, b) in zip(pm_, pd_)),
          f"gisa page_texts {os.path.basename(path)}")
    sm, sd = both(rn.is_scan, path)
    check(sm == sd, f"gisa is_scan {os.path.basename(path)}: {sd}")

from hain import text as htext  # noqa: E402

for path in [art] + samples:
    data = open(path, "rb").read()
    xm, xd = both(htext.extract_text, data, os.path.basename(path))
    check(similar(xm, xd) > 0.95, f"hain extract_text {os.path.basename(path)} ({similar(xm, xd):.3f})")

# ---- odds and ends
with dahon.open(stream=open(art, "rb").read()) as d:
    check(d.metadata["title"].startswith("Urban Heat") and d.metadata["author"] == "Alan Smith; Maria Jones", "metadata from bytes")
    check(len(d[0].search_for("heat islands")) >= 1, "search_for")
r = dahon.Rect(10, 10, 20, 20) + (-1, -1, 1, 1)
check(tuple(r) == (9, 9, 21, 21) and dahon.Quad([(0, 0), (5, 0), (0, 3), (5, 3)]).rect == (0, 0, 5, 3), "Rect / Quad")
try:
    dahon.open(stream=b"not a pdf")
    check(False, "bad data raises FileDataError")
except dahon.FileDataError:
    check(True, "bad data raises FileDataError")

print(f"\n{len(fails)} failed" if fails else "\nALL DAHON COMPAT TESTS PASSED")
sys.exit(1 if fails else 0)
