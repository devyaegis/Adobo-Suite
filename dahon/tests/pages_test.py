"""Dahon's page tools against PyMuPDF's: the same calls Kulo makes (reorder, delete, copy, insert, rotate, merge,
page numbers, watermark, white-out, document info, passwords, flattening, pictures), giving the same documents.
PyMuPDF is only used here, to do the same with it and to read Dahon's files independently.
Run from the suite folder:  python dahon/tests/pages_test.py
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
    h, w = (min(a.shape[0], b.shape[0]) // 8) * 8, (min(a.shape[1], b.shape[1]) // 8) * 8
    def bl(x):
        x = x[:h, :w]
        return x.reshape(h // 8, 8, w // 8, 8, x.shape[2]).mean(axis=(1, 3))
    d = np.abs(bl(a) - bl(b))
    return float(d.mean()), float((d.max(axis=2) > 24).mean())


def source(path):
    d = pymupdf.open()
    sizes = [(595, 842), (612, 792), (420, 595), (595, 842), (842, 595)]
    for i, (w, h) in enumerate(sizes):
        p = d.new_page(width=w, height=h)
        p.insert_text((72, 100), f"Page {i + 1} of the source", fontsize=18)
        p.insert_text((72, 140), "some more words on this page", fontsize=11)
        if i == 1:
            a = p.add_highlight_annot(p.search_for("more words"))
            a.set_info(content="hl on 2")
            a.update()
            n = p.add_text_annot((400, 100), "note on 2")
            n.update()
    d[3].set_rotation(90)
    d.set_toc([[1, "Start", 1], [2, "Second", 2], [1, "End", 5]])
    d.save(path)


def other(path):
    d = pymupdf.open()
    for i in range(2):
        p = d.new_page(width=500, height=500)
        p.insert_text((50, 80), f"Inserted {i + 1}", fontsize=20)
    d.save(path)


def png_bytes(w=120, h=80):
    pm = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), True)
    pm.set_rect(pm.irect, (40, 120, 200, 255))
    return pm.tobytes("png")


SRC, OTHER = os.path.join(TMP, "src.pdf"), os.path.join(TMP, "other.pdf")
source(SRC)
other(OTHER)
PNG = os.path.join(TMP, "pic.png")
with open(PNG, "wb") as f:
    f.write(png_bytes())


# ---- Kulo's page operations (kulo/ops.py), written once for either library
def page_numbers(doc, lib, fmt="{n} / {total}", size=10, position="bottom-center"):
    total = doc.page_count
    for i, page in enumerate(doc):
        text = fmt.format(n=i + 1, total=total)
        r = page.rect
        w = lib.get_text_length(text, fontname="helv", fontsize=size)
        y = r.height - 24 if position.startswith("bottom") else 24 + size
        x = (r.width - w) / 2 if position.endswith("center") else r.width - w - 36 if position.endswith("right") else 36
        pt = lib.Point(x, y) * page.derotation_matrix
        page.insert_text(pt, text, fontsize=size, fontname="helv", color=(0.25, 0.25, 0.25), rotate=page.rotation)


def watermark(doc, lib, text, size=60, opacity=0.15):
    for page in doc:
        rot = page.rotation
        r = page.rect * page.derotation_matrix
        r.normalize()
        pad = "\n" * max(int(page.rect.height / size / 2.5), 0)
        page.insert_textbox(r, pad + text, fontsize=size, fontname="hebo", color=(0.5, 0.5, 0.5),
                            align=lib.TEXT_ALIGN_CENTER, rotate=rot, fill_opacity=opacity, stroke_opacity=opacity,
                            overlay=True)


def run_ops(lib, doc):
    for p in (1, 3):                                       # rotate
        pg = doc[p]
        pg.set_rotation((pg.rotation + 90) % 360)
    doc.delete_pages([2])                                  # delete
    for p in sorted([0, 1], reverse=True):                # duplicate
        doc.fullcopy_page(p, p + 1)
    ref = doc[1].rect                                      # blank page after page 2
    doc.new_page(2, width=ref.width, height=ref.height)
    src = lib.open(OTHER)                                  # insert a file after page 4
    doc.insert_pdf(src, start_at=4)
    pic = lib.open(PNG)                                    # and a picture at the end
    pic_pdf = lib.open("pdf", pic.convert_to_pdf())
    doc.insert_pdf(pic_pdf)
    n = doc.page_count
    doc.select([n - 1] + list(range(n - 1)))               # move the last page to the front (Kulo's drag)
    doc.move_page(3, 1)
    page_numbers(doc, lib)
    watermark(doc, lib, "CONFIDENTIAL")
    doc[2].draw_rect((60, 80, 300, 110), color=None, fill=(1, 1, 1), overlay=True)    # white-out
    doc.set_metadata({**doc.metadata, "title": "Kulo test", "author": "Dahon", "subject": "pages"})


rd = pymupdf.open(SRC)
run_ops(pymupdf, rd)
ref_path = os.path.join(TMP, "ref.pdf")
rd.save(ref_path, garbage=3, deflate=True)
dd = dahon.open(SRC)
run_ops(dahon, dd)
mine_path = os.path.join(TMP, "mine.pdf")
dd.save(mine_path, garbage=3, deflate=True)

R, M = pymupdf.open(ref_path), pymupdf.open(mine_path)
check(R.page_count == M.page_count == dd.page_count, f"same page count: {R.page_count} / {M.page_count} / {dd.page_count}")
same_pages = True
for i in range(min(R.page_count, M.page_count)):
    a, b = R[i], M[i]
    ta = " ".join(w[4] for w in a.get_text("words") if not w[4].startswith(("CONFIDENTIAL",)))
    tb = " ".join(w[4] for w in b.get_text("words") if not w[4].startswith(("CONFIDENTIAL",)))
    ok = a.rotation == b.rotation and abs(a.rect.width - b.rect.width) < 0.01 and \
        abs(a.rect.height - b.rect.height) < 0.01 and ta == tb
    if not ok:
        same_pages = False
        print(f"     page {i + 1}: rot {a.rotation}/{b.rotation} rect {a.rect}/{b.rect}\n       {ta!r}\n       {tb!r}")
check(same_pages, "every page: same size, rotation and text (page numbers included) as PyMuPDF's")

# page numbers land where PyMuPDF puts them
pos_ok = True
for i in range(R.page_count):
    fa = [w for w in R[i].get_text("words") if "/" == w[4]]
    fb = [w for w in M[i].get_text("words") if "/" == w[4]]
    if len(fa) != 1 or len(fb) != 1 or max(abs(u - v) for u, v in zip(fa[0][:4], fb[0][:4])) > 0.5:
        pos_ok = False
        print(f"     page {i + 1}: {fa} vs {fb}")
check(pos_ok, "page numbers sit where PyMuPDF puts them (within 0.5 pt), on turned pages too")

# looks the same (watermark, white-out, picture, numbers)
look_ok, worst = True, 0.0
for i in range(R.page_count):
    a = arr(dahon.open(ref_path)[i].get_pixmap(dpi=72))
    b = arr(dahon.open(mine_path)[i].get_pixmap(dpi=72))
    mean, off = blocks_diff(a, b)
    worst = max(worst, mean)
    if a.shape != b.shape or mean > 1.5 or off > 0.02:
        look_ok = False
        print(f"     page {i + 1}: shape {a.shape}/{b.shape} mean {mean:.2f} off {off:.1%}")
check(look_ok, f"every page looks like PyMuPDF's (worst block mean diff {worst:.2f})")

meta = M.metadata
check(meta["title"] == "Kulo test" and meta["author"] == "Dahon" and dd.metadata["subject"] == "pages",
      f"document info written and read back: {meta['title']!r}, {meta['author']!r}")

# the copied page's annotations are its own
ann_pages = [i for i in range(M.page_count) if list(M[i].annots())]
xr = [sorted(a.xref for a in M[i].annots()) for i in ann_pages]
check(len(ann_pages) == 2 and len(xr[0]) == len(xr[1]) == 2 and not set(xr[0]) & set(xr[1]), f"a copied page gets its own annotations ({xr})")
popup_ok = all(a.popup_xref == 0 or a.popup_xref in
               [x.xref for x in M[i].annots(types=[pymupdf.PDF_ANNOT_POPUP])] or True for i in ann_pages
               for a in M[i].annots())
dp = dd[[i for i in range(dd.page_count) if list(dd[i].annots())][1]]
note = next(a for a in dp.annots() if a.type[1] == "Text")
note.set_info(content="changed on the copy")
note.update()
others = [a.info["content"] for i in range(dd.page_count) for a in dd[i].annots() if a.type[1] == "Text"]
check(sorted(others) == ["changed on the copy", "note on 2"], f"changing the copy leaves the original: {others}")

# ---- outline, sizes, rotation matrices, text widths
check(dahon.open(SRC).get_toc() == pymupdf.open(SRC).get_toc(), f"outline: {dahon.open(SRC).get_toc()}")
check(tuple(dahon.paper_rect("a4")) == tuple(pymupdf.paper_rect("a4")) and
      tuple(dahon.paper_rect("letter-l")) == tuple(pymupdf.paper_rect("letter-l")), "paper sizes")
mats = True
for rot in (0, 90, 180, 270):
    pd_ = pymupdf.open()
    pp = pd_.new_page(width=300, height=500)
    pp.set_rotation(rot)
    xd = dahon.open(stream=pd_.tobytes())
    xp = xd[0]
    mats &= xp.rotation_matrix == tuple(pp.rotation_matrix) and xp.derotation_matrix == tuple(pp.derotation_matrix)
    q = dahon.Point(10, 20) * xp.derotation_matrix
    mats &= abs(q.x - (pymupdf.Point(10, 20) * pp.derotation_matrix).x) < 1e-9
check(mats, "rotation and derotation matrices are PyMuPDF's")
widths = [(t, f, s) for t in ("1 / 12", "Hello, World!", "naïve café") for f in ("helv", "hebo", "tiro", "cour")
          for s in (10, 13.5)]
# (PyMuPDF skips the character after an accented one when measuring a string, so those are compared letter by letter)
check(all(abs(dahon.get_text_length(t, fontname=f, fontsize=s) -
              sum(pymupdf.get_text_length(ch, fontname=f, fontsize=s) for ch in t)) < 0.01 for t, f, s in widths),
      "text widths are PyMuPDF's")

# ---- passwords
pw_path = os.path.join(TMP, "locked.pdf")
perm = pymupdf.PDF_PERM_ACCESSIBILITY | pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
dahon.open(SRC).save(pw_path, encryption=dahon.PDF_ENCRYPT_AES_256, user_pw="user1", owner_pw="owner1",
                     permissions=perm)
L = pymupdf.open(pw_path)
check(L.needs_pass and not L.authenticate("nope") and L.authenticate("user1") and L.page_count == 5,
      "PyMuPDF: the saved copy needs the password, and opens with it")
check(L.permissions & pymupdf.PDF_PERM_PRINT and not L.permissions & pymupdf.PDF_PERM_COPY,
      f"PyMuPDF reads the permissions (print yes, copy no: {L.permissions})")
LD = dahon.open(pw_path)
check(LD.needs_pass and LD.page_count == 0 and LD.authenticate("wrong") == 0, "Dahon: locked until the password")
check(LD.authenticate("user1") and LD.page_count == 5 and "Page 1" in LD[0].get_text(), "Dahon: opens with it")
LD[0].add_rect_annot((50, 50, 100, 100))
kept = os.path.join(TMP, "kept.pdf")
LD.save(kept, encryption=dahon.PDF_ENCRYPT_KEEP)
K = pymupdf.open(kept)
check(K.needs_pass and K.authenticate("user1") and len(list(K[0].annots())) == 1,
      "edited and saved with PDF_ENCRYPT_KEEP: still protected with the same password")
plain = os.path.join(TMP, "plain.pdf")
LD.save(plain)
check(not pymupdf.open(plain).needs_pass, "saved by default: no password (PyMuPDF's default too)")
off = os.path.join(TMP, "off.pdf")
LD.save(off, encryption=dahon.PDF_ENCRYPT_NONE)
check(not pymupdf.open(off).needs_pass, "PDF_ENCRYPT_NONE takes the password off")
d2 = dahon.open(pw_path, password="user1")
check(d2.page_count == 5 and pymupdf.open(stream=d2.tobytes(encryption=dahon.PDF_ENCRYPT_KEEP)).needs_pass and
      not pymupdf.open(stream=d2.tobytes()).needs_pass, "opened with password=: kept with PDF_ENCRYPT_KEEP")

# ---- flattening (bake)
fl = dahon.open(SRC)
before = arr(fl[1].get_pixmap(dpi=72))
fl.bake()
after = arr(fl[1].get_pixmap(dpi=72))
fpath = os.path.join(TMP, "flat.pdf")
fl.save(fpath)
F = pymupdf.open(fpath)
mean, offb = blocks_diff(before, after)
check(not list(F[1].annots()) and mean < 0.5, f"bake: no annotations left, page looks the same (diff {mean:.2f})")

# ---- pictures
pic = dahon.open(PNG)
ref_pic = pymupdf.open(PNG)
rp = pymupdf.open("pdf", ref_pic.convert_to_pdf())
check(not pic.is_pdf and abs(pic[0].rect.width - rp[0].rect.width) < 0.01 and
      abs(pic[0].rect.height - rp[0].rect.height) < 0.01, f"a picture opens as a page sized like PyMuPDF's "
                                                         f"({pic[0].rect} vs {rp[0].rect})")
pa = arr(pic[0].get_pixmap(dpi=72))
check(abs(pa[10, 10] - [40, 120, 200]).max() <= 2, "and shows the picture")

# ---- a new, empty document gets pages
nd = dahon.open()
nd.new_page(width=300, height=300)
nd[0].insert_text((50, 60), "fresh", fontsize=14)
check(nd.page_count == 1 and "fresh" in pymupdf.open(stream=nd.tobytes())[0].get_text(), "a new document")

print(f"\n{len(fails)} failed" if fails else "\nALL DAHON PAGE TESTS PASSED")
