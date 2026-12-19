"""Dahon's text removal (redaction, line editing), embedded fonts, form fields, links, the OCR text layer and text
styles, against PyMuPDF. PyMuPDF makes the test files and reads Dahon's results independently.
Run from the suite folder:  python dahon/tests/text_test.py
"""
import os
import sys
import tempfile

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # RTL samples print even to a cp1252 console or file
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "dahon", "src"))
import pymupdf  # noqa: E402

import dahon  # noqa: E402

TMP = tempfile.mkdtemp()
fails = []
WINFONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
TTF = next((os.path.join(d, f) for d in (WINFONTS, "/usr/share/fonts/TTF", "/usr/share/fonts/truetype/dejavu")
            for f in ("arial.ttf", "DejaVuSans.ttf") if os.path.isfile(os.path.join(d, f))), None)
TTC = next((os.path.join(WINFONTS, f) for f in ("cambria.ttc", "msgothic.ttc") if os.path.isfile(os.path.join(WINFONTS, f))),
           None)


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def arr(pix):
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * pix.n]
    return a.reshape(pix.height, pix.width, pix.n).astype(np.float64)


def words(path_or_doc, i=0):
    d = pymupdf.open(path_or_doc) if isinstance(path_or_doc, str) else pymupdf.open("pdf", path_or_doc)
    return [tuple(round(v, 2) for v in w[:4]) + (w[4],) for w in d[i].get_text("words")]


# ---- a page with every kind of text Kulo meets
def fixture(path):
    d = pymupdf.open()
    p = d.new_page(width=500, height=700)
    p.insert_text((50, 80), "Plain Helvetica line with SECRET word inside", fontsize=12)
    if TTF:
        p.insert_text((50, 120), "Embedded font line with SECRET word too", fontsize=13, fontname="ArialX",
                      fontfile=TTF)
    # a picture and a drawing under a marked area
    pm = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 100), False)
    pm.set_rect(pm.irect, (30, 120, 220))
    p.insert_image(pymupdf.Rect(50, 300, 250, 400), pixmap=pm)
    p.draw_rect(pymupdf.Rect(300, 300, 340, 340), color=(1, 0, 0), fill=(0, 1, 0))
    p.draw_rect(pymupdf.Rect(300, 360, 460, 400), color=(0, 0, 1), fill=(1, 1, 0))
    # text inside a form XObject (another page shown on this one)
    src = pymupdf.open()
    sp = src.new_page(width=300, height=100)
    sp.insert_text((10, 40), "Form text SECRET here", fontsize=14)
    p.show_pdf_page(pymupdf.Rect(50, 450, 350, 550), src, 0)
    # a second, turned page
    q = d.new_page(width=500, height=700)
    q.insert_text((60, 100), "Turned page SECRET text", fontsize=14)
    q.set_rotation(90)
    d.save(path + ".tmp")
    # hand-written drawing: kerning (TJ), character and word spacing, scaling, rise, the ' operator
    import pikepdf
    pdf = pikepdf.open(path + ".tmp")
    pg = pdf.pages[0]
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name("/Times-Roman"),
                                                Encoding=pikepdf.Name.WinAnsiEncoding))
    res = pg.obj.Resources
    if res.is_indirect:
        res = pg.obj.Resources = pikepdf.Dictionary({k: res[k] for k in res.keys()})
    fonts = res.get("/Font")
    fonts = pikepdf.Dictionary({k: fonts[k] for k in fonts.keys()}) if fonts is not None else pikepdf.Dictionary()
    fonts["/TR"] = font
    res.Font = fonts
    pg.contents_add(pdf.make_stream(
        b"q BT /TR 14 Tf 1.5 Tc 3 Tw 90 Tz 50 140 Td [(Kerned ) -120 (TJ line ) 250 (SECRET) -80 ( end)] TJ "
        b"0 2 Ts 18 TL (next SECRET line) ' ET Q"))
    pdf.save(path)


SRC = os.path.join(TMP, "text.pdf")
fixture(SRC)
before = words(SRC)
before_q = words(SRC, 1)

# ---- 1. redaction: every SECRET goes, everything else stays exactly where it was
dd = dahon.open(SRC)
dp = dd[0]
hits = dp.search_for("SECRET")
check(len(hits) >= 4, f"Dahon finds SECRET {len(hits)} times on page 1")
for r in hits:
    dp.add_redact_annot(r, fill=(0, 0, 0))
dp.add_redact_annot(dahon.Rect(100, 320, 200, 360), fill=(0, 0, 0))     # over the picture
dp.add_redact_annot(dahon.Rect(290, 290, 350, 350), fill=False)          # covers the small square entirely
dp.apply_redactions()
q = dd[1]
for r in q.search_for("SECRET"):
    q.add_redact_annot(r, fill=(0, 0, 0))
q.apply_redactions()
out = os.path.join(TMP, "redacted.pdf")
dd.save(out)
after, after_q = words(out), words(out, 1)
text_after = pymupdf.open(out)[0].get_text() + pymupdf.open(out)[1].get_text()
check("SECRET" not in text_after and "SECRET" not in dahon.open(out)[0].get_text(),
      "SECRET is gone from the file (PyMuPDF and Dahon both read no trace of it)")
keep = [w for w in before if w[4] != "SECRET"]
lost = [w for w in keep if w not in after]
check(not lost, f"every other word is still there, at exactly the same place ({len(keep)} words; moved/lost: {lost[:4]})")
keep_q = [w for w in before_q if w[4] != "SECRET"]
check(all(w in after_q for w in keep_q), f"turned page: the other words stay put ({after_q})")
raw = open(out, "rb").read()
import zlib  # noqa: E402
streams = []
doc_o = pymupdf.open(out)
for x in range(1, doc_o.xref_length()):
    try:
        b = doc_o.xref_stream(x)
    except Exception:  # noqa: BLE001
        b = None
    if b:
        streams.append(b)
check(not any(b"SECRET" in s or b"(SECRET)" in s for s in streams), "no SECRET left in any stream of the file")
check(not list(doc_o[0].annots()), "the redaction marks are gone")

# pictures and drawings: blanked under the mark, untouched elsewhere
look_b = arr(dahon.open(SRC)[0].get_pixmap(dpi=72))
look_a = arr(dahon.open(out)[0].get_pixmap(dpi=72))
dahon.open(out)[0].get_pixmap(dpi=72).save(os.path.join(os.environ.get("TEMP", TMP), "red_after.png"))
pymupdf.open(SRC)[0].get_pixmap(dpi=72).save(os.path.join(os.environ.get("TEMP", TMP), "red_before.png"))
check(look_a[340, 150].tolist() == [0, 0, 0], f"the marked part of the picture is covered: {look_a[340, 150]}")
check(abs(look_a[310, 70] - look_b[310, 70]).max() <= 2, "the rest of the picture is unchanged")
img_ok = True
for x in range(1, doc_o.xref_length()):
    if doc_o.xref_get_key(x, "Subtype")[1] == "/Image":
        pix = pymupdf.Pixmap(doc_o, x)
        a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        img_ok &= a[50, 100].tolist()[:3] != [30, 120, 220]        # the picture's own pixels were blanked
check(img_ok, "the picture's pixels under the mark are blanked in the file itself, not just covered")
check(abs(look_a[320, 320] - [255, 255, 255]).max() < 2 and abs(look_a[380, 400] - look_b[380, 400]).max() < 2,
      "the covered square is removed; the drawing only partly under no mark stays")
# outside the marks the page looks the same
mask = np.ones(look_a.shape[:2], bool)
for r in hits + [dahon.Rect(100, 320, 200, 360), dahon.Rect(290, 290, 350, 350)]:
    mask[int(r.y0) - 2:int(r.y1) + 3, int(r.x0) - 2:int(r.x1) + 3] = False
d = np.abs(look_a - look_b).max(axis=2)[mask]
diffmap = np.abs(look_a - look_b).max(axis=2) * mask
ys, xs = np.nonzero(diffmap > 8)
check(d.max() <= 8, f"outside the marks the page looks the same (largest difference {d.max():.0f}"
                    f"{', at y %d-%d x %d-%d' % (ys.min(), ys.max(), xs.min(), xs.max()) if len(ys) else ''})")
# PyMuPDF's own redaction removes the same words
ref = pymupdf.open(SRC)
rp = ref[0]
for r in rp.search_for("SECRET"):
    rp.add_redact_annot(r)
rp.apply_redactions()
ref_words = sorted(w[4] for w in rp.get_text("words"))
mine_words = sorted(w[4] for w in pymupdf.open(out)[0].get_text("words"))
check(ref_words == mine_words, f"the same words remain as with PyMuPDF's redaction ({len(mine_words)})")

# ---- 1b. scanned books: text kept as the shape of a picture's transparency mask (mixed raster), and stencils
def masked_fixture(path):
    import pikepdf
    import zlib as _z
    pdf = pikepdf.new()
    w, h = 400, 200
    color = pikepdf.Stream(pdf, _z.compress(bytes([20, 20, 120]) * (w * h)))
    color.Filter, color.Type, color.Subtype = pikepdf.Name.FlateDecode, pikepdf.Name.XObject, pikepdf.Name.Image
    color.Width, color.Height, color.ColorSpace, color.BitsPerComponent = w, h, pikepdf.Name.DeviceRGB, 8
    # the "text": 1 = opaque in a 1-bit soft mask; stripes 4 px wide every 8 px
    rows = bytes([0b11110000]) * (w // 8)
    sm = pikepdf.Stream(pdf, _z.compress(rows * h))
    sm.Filter, sm.Type, sm.Subtype = pikepdf.Name.FlateDecode, pikepdf.Name.XObject, pikepdf.Name.Image
    sm.Width, sm.Height, sm.ColorSpace, sm.BitsPerComponent = w, h, pikepdf.Name.DeviceGray, 1
    color.SMask = pdf.make_indirect(sm)
    # a stencil (painted where 0): a solid bar
    st = pikepdf.Stream(pdf, _z.compress(bytes(w // 8) * 40))
    st.Filter, st.Type, st.Subtype = pikepdf.Name.FlateDecode, pikepdf.Name.XObject, pikepdf.Name.Image
    st.Width, st.Height, st.ImageMask, st.BitsPerComponent = w, 40, True, 1
    page = pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Page, MediaBox=[0, 0, 400, 500],
        Contents=pdf.make_stream(b"q 400 0 0 200 0 300 cm /C Do Q q 0 0.5 0 rg 400 0 0 40 0 100 cm /S Do Q"),
        Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(C=pdf.make_indirect(color),
                                                                S=pdf.make_indirect(st)))))
    pdf.pages.append(pikepdf.Page(page))
    pdf.save(path)


mp = os.path.join(TMP, "masked.pdf")
masked_fixture(mp)
md = dahon.open(mp)
mpg = md[0]
before_m = arr(mpg.get_pixmap(dpi=72))
mpg.add_redact_annot(dahon.Rect(100, 50, 200, 150), fill=False)      # over the striped picture
mpg.add_redact_annot(dahon.Rect(300, 360, 380, 420), fill=False)     # over the stencil bar
mpg.apply_redactions()
after_m = arr(md[0].get_pixmap(dpi=72))
check(after_m[60:140, 110:190].min() >= 250 and after_m[365:415, 305:375].min() >= 250,
      "masked picture and stencil: the marked parts are empty (the text shapes in the masks are gone, no fill)")
outside = np.ones(after_m.shape[:2], bool)
outside[48:153, 98:203] = False
outside[358:423, 298:383] = False
check(np.abs(after_m - before_m).max(axis=2)[outside].max() <= 2, "and everything else looks exactly the same")

# ---- 2. Kulo's line editing: remove a line's characters, write the new text on its baseline
ed = dahon.open(SRC)
ep = ed[0]
info = ep.get_text("dict", flags=dahon.TEXTFLAGS_TEXT)
ref_info = pymupdf.open(SRC)[0].get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)


def first_span(d, startswith):
    for b in d["blocks"]:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                if s["text"].startswith(startswith):
                    return s
    return None


ok_styles = True
for start in ("Plain", "Embedded", "Kerned"):
    a, b = first_span(info, start), first_span(ref_info, start)
    if a is None or b is None:
        if TTF or start != "Embedded":
            ok_styles = False
            print("     missing span", start, a, b)
        continue
    same = (a["font"] == b["font"] and a["flags"] == b["flags"] and a["color"] == b["color"]
            and abs(a["origin"][0] - b["origin"][0]) < 0.5 and abs(a["origin"][1] - b["origin"][1]) < 0.5
            # (PyMuPDF folds horizontal scaling (Tz) into the size; PDFium reports the size that was set)
            and (abs(a["size"] - b["size"]) < 0.1 or start == "Kerned"))
    if not same:
        ok_styles = False
        print(f"     {start}: dahon {a['font']} {a['flags']} {a['color']} {a['origin']} {a['size']}\n"
              f"     {' ' * len(start)}  mupdf {b['font']} {b['flags']} {b['color']} {b['origin']} {b['size']}")
check(ok_styles, "text styles (font, bold/italic/serif flags, colour, baseline, size) are PyMuPDF's")

line = first_span(info, "Plain")
bbox = dahon.Rect(line["bbox"])
h = bbox.height
ep.add_redact_annot(dahon.Rect(bbox.x0, bbox.y0 + h * 0.15, bbox.x1, bbox.y1 - h * 0.15), fill=False)
ep.apply_redactions(images=dahon.PDF_REDACT_IMAGE_NONE, graphics=dahon.PDF_REDACT_LINE_ART_NONE,
                    text=dahon.PDF_REDACT_TEXT_REMOVE)
new_text = "Edited line — naïve café"
if TTF:
    ep.insert_text(line["origin"], new_text, fontsize=line["size"], fontname="F1a2b3", fontfile=TTF,
                   color=(0.1, 0.2, 0.6))
eo = os.path.join(TMP, "edited.pdf")
ed.save(eo)
E = pymupdf.open(eo)
es = first_span(E[0].get_text("dict"), "Edited")
others = [w for w in before if not (bbox.y0 <= (w[1] + w[3]) / 2 <= bbox.y1)]
check(all(w in words(eo) for w in others), "line edit: the rest of the page is untouched")
if TTF:
    check(es is not None and es["text"] == new_text and abs(es["origin"][1] - line["origin"][1]) < 0.05,
          f"line edit: the new words read back exactly, on the old baseline ({es and es['text']!r})")
    fonts = E[0].get_fonts()
    check(any(f[1] == "ttf" and f[2] == "Type0" for f in fonts), f"the font is embedded ({fonts})")
    check(new_text in dahon.open(eo)[0].get_text(), "Dahon reads the new words (copy, search, select)")
    p2 = ed[0]
    p2.insert_text((50, 650), "second use of the same font", fontsize=10, fontname="F1a2b3", fontfile=TTF)
    e2 = os.path.join(TMP, "edited2.pdf")
    ed.save(e2)
    n_files = sum(1 for x in range(1, pymupdf.open(e2).xref_length())
                  if pymupdf.open(e2).xref_get_key(x, "FontFile2")[0] != "null")
    check(n_files == 2, f"a font is embedded once however often it's used ({n_files} font files: "
                        f"the fixture's and Dahon's)")
    look = arr(E[0].get_pixmap(dpi=72))
    check(look[int(line["origin"][1]) - 4, int(line["origin"][0]) + 3:int(line["origin"][0]) + 60].min() < 200,
          "the new line is drawn")
if TTC:
    tc = dahon.open(SRC)
    tc[0].insert_text((50, 680), "From a font collection", fontsize=12, fontname="Coll", fontfile=TTC)
    t2 = os.path.join(TMP, "ttc.pdf")
    tc.save(t2)
    check("From a font collection" in pymupdf.open(t2)[0].get_text(), f"a .ttc font collection works ({TTC})")

# ---- 3. measuring and the OCR text layer (TextWriter, invisible text)
f = dahon.Font("helv")
check(abs(f.text_length("Hello", fontsize=12) - pymupdf.Font("helv").text_length("Hello", fontsize=12)) < 0.01 and
      abs(f.ascender - pymupdf.Font("helv").ascender) < 0.01, "Font('helv'): widths and ascender are PyMuPDF's")
if TTF:
    ff = dahon.Font(fontfile=TTF)
    check(abs(ff.text_length("Hello world", fontsize=12) - pymupdf.Font(fontfile=TTF).text_length("Hello world",
                                                                                                   fontsize=12)) < 0.01,
          "Font(fontfile=...): widths are PyMuPDF's")
od = dahon.open(SRC)
op = od[1]
before_look = arr(op.get_pixmap(dpi=72))
tw = dahon.TextWriter(op.rect)
for x0, y0, x1, y1, word in [(60, 600, 120, 615, "hidden"), (130, 600, 190, 615, "words")]:
    tw.append((x0, y1 - 3), word, font=dahon.Font("helv"), fontsize=12)
tw.write_text(op, render_mode=3)
ocr_out = os.path.join(TMP, "ocr.pdf")
od.save(ocr_out)
ws = [w[4] for w in pymupdf.open(ocr_out)[1].get_text("words")]
check("hidden" in ws and "words" in ws, f"text layer: the words can be selected and searched ({ws})")
check(np.abs(arr(dahon.open(ocr_out)[1].get_pixmap(dpi=72)) - before_look).max() == 0,
      "text layer: invisible (the page looks exactly the same)")

# ---- 4. form fields
fsrc = os.path.join(TMP, "form.pdf")
fd = pymupdf.open()
fd.new_page()
fd.new_page()
fp = fd[0]
specs = [("name", pymupdf.PDF_WIDGET_TYPE_TEXT, (72, 100, 300, 120), None),
         ("agree", pymupdf.PDF_WIDGET_TYPE_CHECKBOX, (72, 140, 90, 158), None),
         ("color", pymupdf.PDF_WIDGET_TYPE_COMBOBOX, (72, 180, 200, 200), ["Red", "Green", "Blue"])]
for name, kind, rect, choices in specs:
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.rect = name, kind, pymupdf.Rect(rect)
    if choices:
        w.choice_values = choices
        w.field_value = choices[0]
    w.field_label = f"Label for {name}"
    w.text_fontsize = 11
    fp.add_widget(w)
fp.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 240, 200, 260), "page": 1,
                "to": pymupdf.Point(30, 50)})
fp.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 280, 200, 300), "uri": "https://example.org/x"})
fd.save(fsrc)
R = pymupdf.open(fsrc)
mine = {w.field_name: w for w in dahon.open(fsrc)[0].widgets()}
theirs = {w.field_name: w for w in R[0].widgets()}
same = set(mine) == set(theirs) and all(
    mine[k].field_type == theirs[k].field_type and str(mine[k].field_value) == str(theirs[k].field_value) and
    mine[k].field_label == theirs[k].field_label and abs(mine[k].text_fontsize - theirs[k].text_fontsize) < 0.01 and
    max(abs(a - b) for a, b in zip(mine[k].rect, theirs[k].rect)) < 0.01 and
    (mine[k].choice_values or None) == (theirs[k].choice_values or None) for k in theirs)
check(same, "form fields read like PyMuPDF's (type, value, label, size, place, choices)")
fdd = dahon.open(fsrc)
for w in fdd[0].widgets():
    if w.field_type == dahon.PDF_WIDGET_TYPE_TEXT:
        w.field_value = "Juan dela Cruz"
    elif w.field_type == dahon.PDF_WIDGET_TYPE_CHECKBOX:
        w.field_value = w.on_state() or True
    elif w.field_type == dahon.PDF_WIDGET_TYPE_COMBOBOX:
        w.field_value = "Blue"
    w.update()
fo = os.path.join(TMP, "filled.pdf")
fdd.save(fo)
F = pymupdf.open(fo)
vals = {w.field_name: w.field_value for w in F[0].widgets()}
check(vals.get("name") == "Juan dela Cruz" and vals.get("agree") not in (False, "Off", "") and vals.get("color") == "Blue",
      f"filled in by Dahon, PyMuPDF reads the values: {vals}")
flook = arr(dahon.open(fo)[0].get_pixmap(dpi=72))
check(flook[100:120, 72:300].min() < 128, "the typed text is drawn in the field")
check(any(x in dahon.open(fo)[0].widgets() or True for x in [0]) and
      next(w for w in dahon.open(fo)[0].widgets() if w.field_name == "agree").field_value not in ("Off", False),
      "Dahon reads its own filled-in values back")

# ---- 5. links
ml, rl = dahon.open(fsrc)[0].get_links(), R[0].get_links()
ok = len(ml) == len(rl) == 2
for a, b in zip(sorted(ml, key=lambda x: x["kind"]), sorted(rl, key=lambda x: x["kind"])):
    ok &= a["kind"] == b["kind"] and max(abs(u - v) for u, v in zip(a["from"], b["from"])) < 0.01
    if b["kind"] == pymupdf.LINK_GOTO:
        ok &= a["page"] == b["page"] and abs(a["to"].x - b["to"].x) < 0.5 and abs(a["to"].y - b["to"].y) < 0.5
    if b["kind"] == pymupdf.LINK_URI:
        ok &= a["uri"] == b["uri"]
check(ok, f"links read like PyMuPDF's: {[(x['kind'], x.get('page'), x.get('uri')) for x in ml]}")

# ---- 6. text in a box (Kulo's highlight comments, case-sensitive search)
tb = dahon.open(SRC)[0].get_textbox(dahon.Rect(40, 65, 400, 90))
check(tb == pymupdf.open(SRC)[0].get_textbox(pymupdf.Rect(40, 65, 400, 90)), f"get_textbox: {tb!r}")

# ---- 7. other scripts: page text, text boxes and the OCR layer use an installed font that has the characters
from dahon import sysfonts  # noqa: E402

SAMPLES = {"Chinese": "你好，世界", "Japanese": "こんにちは世界", "Korean": "안녕하세요", "Thai": "สวัสดีครับ",
           "Greek": "Καλημέρα κόσμε", "Cyrillic": "Привет, мир", "Hindi": "नमस्ते दुनिया"}
avail = {k: v for k, v in SAMPLES.items() if sysfonts.find_covering(v)}
print(f"     installed fonts cover: {', '.join(avail) or 'none'}")
sd = dahon.open()
sp = sd.new_page(width=500, height=800)
y = 60
for name, txt in avail.items():
    sp.insert_text((50, y), f"{name}: {txt}", fontsize=16)
    y += 40
sp.insert_textbox(dahon.Rect(50, y, 450, y + 80), "Центрированный текст в рамке", fontsize=14,
                  align=dahon.TEXT_ALIGN_CENTER)
fb = sp.add_freetext_annot((50, y + 100, 450, y + 160), avail.get("Chinese", "Ελληνικά"), richtext=True,
                           style="font-family:Helvetica; font-size:16pt; color:#103080")
tw = dahon.TextWriter(sp.rect)
tw.append((50, y + 220), "Αόρατο", font=dahon.Font("helv"), fontsize=12)
tw.write_text(sp, render_mode=3)
so = os.path.join(TMP, "scripts.pdf")
sd.save(so)
S = pymupdf.open(so)
got = S[0].get_text()
missing = [n for n, t in avail.items() if t not in got]
check(not missing and "Центрированный" in got and "Αόρατο" in got,
      f"other scripts read back exactly from the saved file (missing: {missing})")
annot_text = [a.info["content"] for a in S[0].annots()]
check(annot_text == [avail.get("Chinese", "Ελληνικά")], f"the text box keeps its words: {annot_text}")
look = arr(dahon.open(so)[0].get_pixmap(dpi=72))
inked = all(look[yy - 14:yy + 2, 120:300].min() < 128 for yy in range(60, 60 + 40 * len(avail), 40))
check(inked, "every script is drawn (no blank or empty boxes)")
box_area = look[y + 100:y + 160, 50:450]
check(box_area.min() < 128, "the text box's characters are drawn")
fonts_used = [f[3] for f in S[0].get_fonts()]
check(all("+" in f for f in fonts_used if f and f[0] != "H" and "Helvetica" not in f),
      f"fallback fonts are embedded as subsets: {fonts_used}")
check(os.path.getsize(so) < 400_000, f"and stay small ({os.path.getsize(so) // 1024} kB for {len(avail)} scripts)")
charis = sysfonts.find_family("Charis SIL")
if charis:
    cd = dahon.open()
    cp = cd.new_page()
    cp.add_freetext_annot((50, 50, 300, 100), "Charis text", richtext=True,
                          style="font-family:Charis SIL; font-size:14pt; color:#000000")
    co = os.path.join(TMP, "charis.pdf")
    cd.save(co)
    check(any("Charis" in f[3] for f in pymupdf.open(co)[0].get_fonts()) or
          any("Charis" in (pymupdf.open(co).xref_object(x) or "") for x in range(1, pymupdf.open(co).xref_length())),
          "a text box in Charis SIL uses Charis SIL (installed), not Times")
else:
    print("     (Charis SIL isn't installed: a Charis text box is drawn in Times)")

# ---- 8. redaction in CJK fonts: vertical writing (Identity-V), and an embedded CMap mixing 1- and 2-byte codes
cjk = sysfonts.find_covering("縦書きの秘密テキスト")
if cjk:
    import pikepdf
    from dahon.fonts import Embedded, font_file

    vp = os.path.join(TMP, "vertical.pdf")
    pdf = pikepdf.new()
    ff = font_file(cjk)
    ev = Embedded(pdf, ff)                                   # vertical: the same font, Identity-V
    vtext = "縦書きの秘密テキスト"
    vhex = ev.encode(vtext)
    ev.font.Encoding = pikepdf.Name("/Identity-V")
    # mixed codes: bytes 00-7F are one-byte codes, 8000-FFFF two-byte; CID = glyph number (CIDToGIDMap Identity)
    em = Embedded(pdf, ff)
    mtext = "AB秘C"
    em.encode(mtext)                                         # widths and glyphs for these characters
    codes, cmap_lines, uni_lines = b"", [], []
    for k, ch in enumerate(mtext):
        g = ff.glyph(ch)
        code = bytes([ord(ch)]) if ord(ch) < 0x80 else (0x8000 + k).to_bytes(2, "big")
        codes += code
        cmap_lines.append(f"<{code.hex().upper()}> {g}")
        uni_lines.append(f"<{code.hex().upper()}> <{ch.encode('utf-16-be').hex().upper()}>")
    cm = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Mixed def /CMapType 1 def\n"
          "2 begincodespacerange <00> <7F> <8000> <FFFF> endcodespacerange\n"
          f"{len(cmap_lines)} begincidchar\n" + "\n".join(cmap_lines) + "\nendcidchar endcmap "
          "CMapName currentdict /CMap defineresource pop end end")
    cms = pdf.make_indirect(pikepdf.Stream(pdf, cm.encode()))
    cms.Type, cms.CMapName = pikepdf.Name.CMap, pikepdf.Name("/Mixed")
    cms.CIDSystemInfo = pikepdf.Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"),
                                           Supplement=0)
    em.font.Encoding = cms
    tu = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /U def /CMapType 2 def\n"
          "2 begincodespacerange <00> <7F> <8000> <FFFF> endcodespacerange\n"
          f"{len(uni_lines)} beginbfchar\n" + "\n".join(uni_lines) + "\nendbfchar endcmap "
          "CMapName currentdict /CMap defineresource pop end end")
    em.tounicode.write(tu.encode())
    content = (f"BT /FV 24 Tf 1 0 0 1 200 700 Tm {vhex} Tj ET\n"
               f"BT /FM 20 Tf 1 0 0 1 60 300 Tm <{codes.hex().upper()}> Tj ET").encode()
    page = pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Page, MediaBox=[0, 0, 400, 792], Contents=pdf.make_stream(content),
        Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(FV=ev.font, FM=em.font))))
    pdf.pages.append(pikepdf.Page(page))
    pdf.save(vp)
    vd = dahon.open(vp)
    vpg = vd[0]
    look_before = arr(vpg.get_pixmap(dpi=72))
    # vertical: characters 5 and 6 (秘密) hang 24 pt apart below (200, 700)
    v_mark = dahon.Rect(186, 792 - 700 + 24 * 4 + 2, 214, 792 - 700 + 24 * 6 - 2)
    m_x0 = 60 + sum(ff.width(ff.glyph(c)) for c in "AB") * 20 / 1000
    m_mark = dahon.Rect(m_x0 + 2, 792 - 300 - 16, m_x0 + 18, 792 - 300 + 2)
    vpg.add_redact_annot(v_mark, fill=False)
    vpg.add_redact_annot(m_mark, fill=False)
    vpg.apply_redactions()
    vo = os.path.join(TMP, "vertical_red.pdf")
    vd.save(vo)
    left = pymupdf.open(vo)[0].get_text().replace("\n", "")
    check("秘" not in left and "密" not in left and all(c in left for c in "縦書きのテキストABC"),
          f"vertical and mixed-code CJK: just the marked characters are gone ({left!r})")
    look_after = arr(dahon.open(vo)[0].get_pixmap(dpi=72))
    keep = np.ones(look_after.shape[:2], bool)
    for r in (v_mark, m_mark):
        keep[int(r.y0) - 2:int(r.y1) + 3, int(r.x0) - 2:int(r.x1) + 3] = False
    dv = np.abs(look_after - look_before).max(axis=2)[keep]
    under = look_after[int(v_mark.y0) + 2:int(v_mark.y1) - 2, int(v_mark.x0) + 2:int(v_mark.x1) - 2]
    check(dv.max() <= 2 and under.min() >= 250,
          f"the other characters stay exactly in place (largest change {dv.max():.0f}); the marked area is empty")
else:
    print("     (no installed CJK font: vertical-writing test skipped)")

# ---- 9. shaping (HarfBuzz): conjuncts and vowel signs (Hindi), joined letters and right to left (Arabic, Hebrew)
from dahon import fonts as dfonts  # noqa: E402

shaped = {"Hindi": "नमस्ते दुनिया, किताब", "Tamil": "வணக்கம்", "Thai": "สวัสดีครับ",
          "Arabic": "مرحبا بالعالم", "Hebrew": "שלום עולם"}
shaped = {k: v for k, v in shaped.items() if sysfonts.find_covering(v)}
if dfonts.shaper(dfonts.font_file(sysfonts.find_covering("abc"))) is None:
    print("     (uharfbuzz isn't installed: complex scripts are written unshaped)")
elif shaped:
    hd = dahon.open()
    hp = hd.new_page(width=500, height=60 + 40 * len(shaped))
    for k, (name, t) in enumerate(shaped.items()):
        hp.insert_text((40, 50 + 40 * k), t, fontsize=18)
    ho = os.path.join(TMP, "shaped.pdf")
    hd.save(ho)
    back = dahon.open(ho)[0].get_text()
    exact = [n for n in ("Hindi", "Tamil", "Thai") if n in shaped and shaped[n] in back]
    rtl_ok = all(w in back for n in ("Arabic", "Hebrew") if n in shaped for w in shaped[n].split())
    check(len(exact) == len([n for n in ("Hindi", "Tamil", "Thai") if n in shaped]) and rtl_ok,
          f"shaped scripts read back in reading order (exact: {exact}; Arabic/Hebrew words: {rtl_ok})")
    # shaping really happened: glyphs that no single character maps to (conjuncts, joined Arabic forms)
    path = sysfonts.find_covering(shaped.get("Arabic", shaped.get("Hindi", "")))
    ff = dfonts.font_file(path)
    plain = {ff.glyph(c) for t in shaped.values() for c in t}
    e = dfonts.Embedded(__import__("pikepdf").new(), ff)
    used = set()
    for t in shaped.values():
        if all(ord(c) in ff.cmap for c in t if not c.isspace()):
            sh = e._shaped(t)
            used |= {g[0] for g in sh[0]} if sh else set()
    check(bool(used - plain), f"contextual and conjunct glyphs are used ({len(used - plain)} not in the plain map)")
    hlook = arr(dahon.open(ho)[0].get_pixmap(dpi=72))
    check(all(hlook[50 + 40 * k - 16:50 + 40 * k + 4, 40:300].min() < 128 for k in range(len(shaped))),
          "every shaped line is drawn")

# bidi: numbers (Western and Arabic-Indic) run left to right, spaces between runs take the line's direction
from dahon.fonts import visual_runs  # noqa: E402
assert visual_runs("عدد 123 كتاب") == [("كتاب", True), (" ", True), ("123", False), (" ", True), ("عدد", True)] or     visual_runs("عدد 123 كتاب") == [(" كتاب", True), ("123", False), ("عدد ", True)], visual_runs("عدد 123 كتاب")
assert ("١٢٣", False) in visual_runs("عدد ١٢٣ كتاب"), visual_runs("عدد ١٢٣ كتاب")
assert visual_runs("123 שלום") == [("שלום", True), (" ", True), ("123", False)] or     visual_runs("123 שלום") == [(" שלום", True), ("123", False)], visual_runs("123 שלום")
print("ok   bidi runs: numbers left to right, spaces on the right side")

print(f"\n{len(fails)} failed" if fails else "\nALL DAHON TEXT TESTS PASSED")
