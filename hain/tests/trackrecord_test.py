"""Recording tracked changes, paragraph-mark / formatting / picture / footnote changes, word count, footnotes that
run on to the next page and heading colours from the file's styles:
QT_QPA_PLATFORM=offscreen python tests/trackrecord_test.py
"""
import os
os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
import io
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["HAIN_DATA"] = tempfile.mkdtemp()
os.environ["OLLAMA_HOST"] = "http://127.0.0.1:9"

import docx  # noqa: E402
import dahon as pymupdf  # noqa: E402
from docx.oxml import parse_xml  # noqa: E402
from docx.oxml.ns import nsdecls, qn  # noqa: E402
from docx.shared import RGBColor  # noqa: E402
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QTextCursor, QTextDocument  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication(sys.argv[:1])
from PySide6.QtCore import QSettings  # noqa: E402
QSettings.setDefaultFormat(QSettings.IniFormat)          # never the user's own settings
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from hain.desktop import docio, layout, notes  # noqa: E402
from hain.desktop import trackchanges as tc  # noqa: E402
from hain.desktop.editor import PageEditor  # noqa: E402
from hain.desktop.word import doc_words  # noqa: E402

tmp = tempfile.mkdtemp()
ME, REYES = "Maria Santos", "Dr. Reyes"
D1 = "2026-03-01T10:00:00Z"


def part(path, name):
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8") if name in z.namelist() else ""


def body_text(doc):
    return "\n".join(o.text() for k, o in docio._root_items(doc) if k == "block" and o.text())


def summary(doc):
    t = doc.toPlainText()
    return [(c.kind, c.author, t[c.start:c.end].replace("\n", "¶")) for c in tc.changes(doc)]


# ---------------------------------------------------------------- recording in the editor
ed = PageEditor()
ed.resize(900, 700)
ed.show()
doc = ed.document()
docio.setup_document(doc)
QTextCursor(doc).insertText("The quick fox jumps.")
doc.setModified(False)
doc.clearUndoRedoStacks()
ed.track_author = ME
ed.set_tracking(True)
assert ed.tracking()


def put(pos, anchor=None):
    c = QTextCursor(doc)
    c.setPosition(pos if anchor is None else anchor)
    if anchor is not None:
        c.setPosition(pos, QTextCursor.KeepAnchor)
    ed.setTextCursor(c)


# typing: an insertion by me, one change however many keys
put(doc.toPlainText().index("fox"))
QTest.keyClicks(ed, "brown ")
assert doc.toPlainText() == "The quick brown fox jumps.", doc.toPlainText()
assert summary(doc) == [("ins", ME, "brown ")], summary(doc)
c = QTextCursor(doc)
c.setPosition(doc.toPlainText().index("brown") + 1)
assert c.charFormat().fontUnderline() and c.charFormat().foreground().color() == tc.author_color(ME)
# Backspace in my own insertion really removes it
QTest.keyClick(ed, Qt.Key_Backspace)
assert doc.toPlainText() == "The quick brown fox jumps.".replace("brown ", "brown"), doc.toPlainText()
QTest.keyClick(ed, Qt.Key_Space)
assert summary(doc) == [("ins", ME, "brown ")], summary(doc)
# Backspace over original text: marked deleted, stays in the document; the cursor steps over deleted text
put(doc.toPlainText().index(" brown"))
QTest.keyClick(ed, Qt.Key_Backspace)
QTest.keyClick(ed, Qt.Key_Backspace)
assert doc.toPlainText() == "The quick brown fox jumps.", doc.toPlainText()
assert ("del", ME, "ck") in summary(doc), summary(doc)
assert ed.textCursor().position() == doc.toPlainText().index("ck")
c = QTextCursor(doc)
c.setPosition(doc.toPlainText().index("ck") + 1)
assert c.charFormat().fontStrikeOut()
# Delete key: forward, cursor ends after the struck text
put(doc.toPlainText().index("jumps"))
QTest.keyClick(ed, Qt.Key_Delete)
assert ("del", ME, "j") in summary(doc) and ed.textCursor().position() == doc.toPlainText().index("umps")
# undo: one step per action
before = doc.toPlainText(), summary(doc)
put(doc.toPlainText().index("fox"), doc.toPlainText().index("fox") + 3)
QTest.keyClicks(ed, "cat")         # typing over a selection: "fox" deleted, "cat" inserted after it
assert doc.toPlainText() == "The quick brown foxcat jumps.", doc.toPlainText()
assert ("del", ME, "fox") in summary(doc) and ("ins", ME, "cat") in summary(doc), summary(doc)
doc.undo()                         # replacing a selection by typing is one undo step
assert (doc.toPlainText(), summary(doc)) == before, (doc.toPlainText(), summary(doc))
doc.undo()                         # … and so is the Delete before it
assert ("del", ME, "j") not in summary(doc) and ("del", ME, "ck") in summary(doc), summary(doc)
doc.redo()
print("typing / backspace / delete / replace / undo ok")

# selection delete: my insertion inside it goes, the rest is struck through
d2 = QTextDocument()
ed.setDocument(d2)
doc = d2
docio.setup_document(doc)
QTextCursor(doc).insertText("Alpha beta gamma.")
ed.set_tracking(True)
put(doc.toPlainText().index("beta"))
QTest.keyClicks(ed, "new ")
s0 = doc.toPlainText().index("Alpha") + 6
put(s0, doc.toPlainText().index("gamma"))     # "new beta " selected
QTest.keyClick(ed, Qt.Key_Delete)
assert doc.toPlainText() == "Alpha beta gamma.", doc.toPlainText()
assert summary(doc) == [("del", ME, "beta ")], summary(doc)
# Enter: an inserted paragraph mark; Backspace right after removes it again (it is mine)
put(doc.toPlainText().index("gamma"))
QTest.keyClick(ed, Qt.Key_Return)
assert doc.blockCount() == 2 and ("ins", ME, "¶") in summary(doc), summary(doc)
QTest.keyClick(ed, Qt.Key_Backspace)
assert doc.blockCount() == 1 and doc.toPlainText() == "Alpha beta gamma.", doc.toPlainText()
doc.undo()                          # one step brings it back
assert doc.blockCount() == 2 and ("ins", ME, "¶") in summary(doc), summary(doc)
doc.redo()
assert doc.blockCount() == 1
# deleting an original paragraph mark: it stays, marked deleted
d3 = QTextDocument()
ed.setDocument(d3)
doc = d3
docio.setup_document(doc)
cur = QTextCursor(doc)
cur.insertText("First para.")
cur.insertBlock()
cur.insertText("Second para.")
ed.set_tracking(True)
put(doc.toPlainText().index("Second"))
QTest.keyClick(ed, Qt.Key_Backspace)
assert doc.blockCount() == 2 and summary(doc) == [("del", ME, "¶")], summary(doc)
assert tc.visible_text(doc) == "First para.Second para."
# paste: plain and rich text are insertions; cut marks the selection deleted and copies it
md = QMimeData()
md.setText("pasted ")
put(doc.toPlainText().index("para."))
ed.insertFromMimeData(md)
md = QMimeData()
md.setHtml("<b>bold</b> ")
ed.insertFromMimeData(md)
assert "pasted bold para." in doc.toPlainText(), doc.toPlainText()
assert ("ins", ME, "pasted bold ") in summary(doc), summary(doc)
c = QTextCursor(doc)
c.setPosition(doc.toPlainText().index("bold") + 1)
assert c.charFormat().fontWeight() >= 700 and c.charFormat().fontUnderline()
put(doc.toPlainText().index("Second"), doc.toPlainText().index("Second") + 6)
ed.cut()
assert QApplication.clipboard().text() == "Second" and "Second" in doc.toPlainText()
assert ("del", ME, "¶Second") in summary(doc), summary(doc)      # joins the deleted mark
# recorded changes are saved as w:ins / w:del by me; the flag is saved and read back
out = os.path.join(tmp, "recorded.docx")
docio.save(out, doc)
xml = part(out, "word/document.xml")
assert xml.count(f'w:author="{ME}"') >= 3 and "<w:del " in xml and "<w:ins " in xml, xml
assert ">Second</w:delText>" in xml and "pasted " in xml
assert "<w:trackRevisions/>" in part(out, "word/settings.xml")
back = QTextDocument()
docio.load(out, back)
assert summary(back) == summary(doc), (summary(back), summary(doc))
assert layout.get_meta(back, "track") is True
# word count leaves the deleted text out
assert tc.visible_text(doc) == "First pasted bold para. para.", tc.visible_text(doc)
assert doc_words(doc) == 5, doc_words(doc)
ed.set_tracking(False)
assert not ed.tracking()
put(doc.toPlainText().index("First"))
QTest.keyClicks(ed, "X")
c = QTextCursor(doc)
c.setPosition(1)
assert doc.toPlainText().startswith("XFirst") and tc.info(c.charFormat()) is None
print("enter / paragraph marks / paste / cut / save ok")

# word count with deleted text
wc = QTextDocument()
docio.setup_document(wc)
k = QTextCursor(wc)
k.insertText("one two three four")
tc.delete_range(wc, 4, 14, REYES)       # "two three " deleted
assert wc.toPlainText() == "one two three four" and doc_words(wc) == 2, doc_words(wc)
print("word count ok")

# ---------------------------------------------------------------- Word file: marks, formatting, pictures, notes
img = QImage(30, 20, QImage.Format_RGB32)
img.fill(QColor("#3a7"))
ba = QByteArray()
buf = QBuffer(ba)
buf.open(QIODevice.WriteOnly)
img.save(buf, "PNG")
png = bytes(ba)


def wrap(run_el, tag, rid, author=REYES):
    w = parse_xml(f'<w:{tag} {nsdecls("w")} w:id="{rid}" w:author="{author}" w:date="{D1}"/>')
    run_el.addprevious(w)
    w.append(run_el)
    if tag == "del":
        for t in run_el.iter(qn("w:t")):
            t.tag = qn("w:delText")


src = os.path.join(tmp, "review.docx")
d = docx.Document()
d.styles["Heading 1"].font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
d.add_heading("Results", 1)
p1 = d.add_paragraph("Inserted break here")
p1._p.get_or_add_pPr().append(parse_xml(
    f'<w:rPr {nsdecls("w")}><w:ins w:id="11" w:author="{REYES}" w:date="{D1}"/></w:rPr>'))
d.add_paragraph("next paragraph.")
p3 = d.add_paragraph("Plain then ")
r = p3.add_run("now bold")
r.bold = True
r._r.get_or_add_rPr().append(parse_xml(
    f'<w:rPrChange {nsdecls("w")} w:id="12" w:author="{REYES}" w:date="{D1}"><w:rPr/></w:rPrChange>'))
p4 = d.add_paragraph("Centred now.")
p4.alignment = 1
p4._p.get_or_add_pPr().append(parse_xml(
    f'<w:pPrChange {nsdecls("w")} w:id="13" w:author="{REYES}" w:date="{D1}"><w:pPr/></w:pPrChange>'))
p5 = d.add_paragraph("Pictures: ")
ri = p5.add_run()
ri.add_picture(io.BytesIO(png))
wrap(ri._r, "ins", 14)
p5.add_run(" and ")
rd = p5.add_run()
rd.add_picture(io.BytesIO(png))
wrap(rd._r, "del", 15)
p6 = d.add_paragraph("A noted claim")
from hain.desktop import docx_xml as X  # noqa: E402
froot = X.add_notes_part(d, "foot")
X.note_reference_run(p6, 1, "foot")
fn = X.new_note(froot, 1, "foot")
fn.append(parse_xml(f'<w:r {nsdecls("w")}><w:t xml:space="preserve">See </w:t></w:r>'))
fr = parse_xml(f'<w:r {nsdecls("w")}><w:t xml:space="preserve">the old </w:t></w:r>')
fn.append(fr)
wrap(fr, "del", 16)
fi = parse_xml(f'<w:r {nsdecls("w")}><w:t xml:space="preserve">the new </w:t></w:r>')
fn.append(fi)
wrap(fi, "ins", 17)
fn.append(parse_xml(f'<w:r {nsdecls("w")}><w:t>appendix.</w:t></w:r>'))
p6.add_run(".")
d.save(src)

rv = QTextDocument()
warn = docio.load(src, rv)
assert not [w for w in warn if "picture" in w], warn
kinds = [(c.kind, c.para) for c in tc.changes(rv)]
assert ("ins", True) in kinds and ("fmt", False) in kinds and ("pfmt", False) in kinds, kinds
pics = [c for c in tc.changes(rv) if rv.toPlainText()[c.start:c.end] == "\ufffc"]
assert [c.kind for c in pics] == ["ins", "del"], pics
assert tc.Change("ins", REYES, D1, 0, 1, para=True).describe().startswith("Paragraph break inserted")
# the footnote's changes stay tracked
nid = notes.refs(rv, "foot")[0][0]
nb = notes.note_block(rv, nid)
assert "the old the new" in nb.text(), nb.text()
in_note = [c for c in tc.changes(rv) if nb.position() <= c.start < nb.position() + nb.length()]
assert [(c.kind, rv.toPlainText()[c.start:c.end]) for c in in_note] == [("del", "the old "), ("ins", "the new ")]
# heading colour from the file's style, not Hain's navy
hb = rv.begin()
c = QTextCursor(hb)
c.movePosition(QTextCursor.EndOfBlock)
assert c.charFormat().foreground().color().name() == "#c00000", c.charFormat().foreground().color().name()
print("open: paragraph mark / formatting / picture / footnote changes ok")

# round trip: everything still tracked
rt = os.path.join(tmp, "review-rt.docx")
docio.save(rt, rv)
x = part(rt, "word/document.xml")
assert "<w:rPrChange " in x and "<w:pPrChange " in x, x
assert x.count("<w:drawing>") == 2 and x.count("<w:ins ") >= 2 and x.count("<w:del ") >= 1
import re  # noqa: E402
assert re.search(r"<w:pPr>.*?<w:rPr><w:ins [^>]*/>", x), "paragraph mark change lost"
assert re.search(r"<w:ins [^>]*><w:r>.*?<w:drawing>", x) and re.search(r"<w:del [^>]*><w:r>.*?<w:drawing>", x)
fx = part(rt, "word/footnotes.xml")
assert "<w:del " in fx and "<w:ins " in fx and ">the old </w:delText>" in fx, fx
assert 'w:val="C00000"' in part(rt, "word/styles.xml")
rv2 = QTextDocument()
docio.load(rt, rv2)
assert summary(rv2) == summary(rv), (summary(rv2), summary(rv))
print("round trip ok")

# reject everything: paragraphs join, bold goes, centring goes, the inserted picture goes, the deleted stays
rj = QTextDocument()
docio.load(rt, rj)
assert tc.reject_all(rj) and not tc.changes(rj)
t = body_text(rj)
assert "Inserted break herenext paragraph." in t, t
c = QTextCursor(rj)
c.setPosition(rj.toPlainText().index("now bold") + 2)
assert c.charFormat().fontWeight() < 700
cb = rj.findBlock(rj.toPlainText().index("Centred"))
assert not cb.blockFormat().alignment() & Qt.AlignHCenter
pic_line = rj.findBlock(rj.toPlainText().index("Pictures")).text()
assert pic_line.count("\ufffc") == 1 and pic_line.endswith("and \ufffc"), repr(pic_line)
assert notes.text_of(rj, notes.refs(rj, "foot")[0][0]) == "See the old appendix."
# accept everything: the paragraph mark stays, bold and centring stay, the deleted picture goes
ac = QTextDocument()
docio.load(rt, ac)
assert tc.accept_all(ac) and not tc.changes(ac)
assert "Inserted break here\nnext paragraph." in body_text(ac)
c = QTextCursor(ac)
c.setPosition(ac.toPlainText().index("now bold") + 2)
assert c.charFormat().fontWeight() >= 700
assert ac.findBlock(ac.toPlainText().index("Centred")).blockFormat().alignment() & Qt.AlignHCenter
pic_line = ac.findBlock(ac.toPlainText().index("Pictures")).text()
assert pic_line.count("\ufffc") == 1 and pic_line.startswith("Pictures: \ufffc"), repr(pic_line)
assert notes.text_of(ac, notes.refs(ac, "foot")[0][0]) == "See the new appendix."
# deleted paragraph mark accepted: the paragraphs join
dm = QTextDocument()
docio.setup_document(dm)
k = QTextCursor(dm)
k.insertText("One.")
k.insertBlock()
k.insertText("Two.")
tc.delete_range(dm, 4, 5, REYES)
assert tc.accept_all(dm) == 1 and dm.toPlainText() == "One.Two."
print("accept / reject of marks, formatting, pictures, notes ok")

# a document with no heading colour in its styles: headings in the default text colour
plain_src = os.path.join(tmp, "plain.docx")
pd_ = docx.Document()
st = pd_.styles["Heading 1"].element
for col in st.iter(qn("w:color")):
    col.getparent().remove(col)
pd_.add_heading("Black heading", 1)
pd_.save(plain_src)
pl = QTextDocument()
docio.load(plain_src, pl)
c = QTextCursor(pl.begin())
c.movePosition(QTextCursor.EndOfBlock)
assert c.charFormat().foreground().style() == Qt.NoBrush or \
    c.charFormat().foreground().color().name() == "#000000", c.charFormat().foreground().color().name()
assert docio.style_char_format("Heading 1").foreground().color().name() == docio.STYLE_COLORS["Heading 1"]
print("heading colours from styles ok")

# ---------------------------------------------------------------- a long footnote runs on to the next page
ld = QTextDocument()
docio.setup_document(ld)
cur = QTextCursor(ld)
para = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et "
        "dolore magna aliqua. ") * 4
cur.insertText(para)
for i in range(1, 14):
    cur.insertBlock()
    cur.insertText(f"Paragraph {i}. " + para)
fc = QTextCursor(ld)
fc.setPosition(ld.toPlainText().index("Paragraph 6.") + len("Paragraph 6"))
nc = notes.insert(ld, fc)
long_note = " ".join(f"Notetext{i:03d}" for i in range(400)) + " FINALWORD"
nc.insertText(long_note, notes.note_char_format())
pdf = os.path.join(tmp, "runon.pdf")
pages = docio.export_pdf(pdf, ld)
pdoc = pymupdf.open(pdf)
assert pages >= 2, pages
mark_page = next(i for i, pg in enumerate(pdoc) if "Paragraph 6" in pg.get_text())
first = next(i for i, pg in enumerate(pdoc) if "Notetext000" in pg.get_text())
last = next(i for i, pg in enumerate(pdoc) if "FINALWORD" in pg.get_text())
assert first == mark_page and last > first, (mark_page, first, last)
for i in range(first, last + 1):
    pg = pdoc[i]
    words = pg.get_text("words")
    note_words = [w for w in words if w[4].startswith("Notetext") or w[4] == "FINALWORD"]
    body = [w for w in words if not (w[4].startswith("Notetext") or w[4] == "FINALWORD" or w[4].isdigit())]
    assert note_words, i
    top_note = min(w[1] for w in note_words)
    assert not [w for w in body if w[3] > top_note + 1], (i, "text under the notes")
    assert max(w[3] for w in note_words) <= pg.rect.height - 0.5 * 72, (i, "notes in the bottom margin")
# all of the note is printed, each word once
seen = [w[4] for pg in pdoc for w in pg.get_text("words") if w[4].startswith("Notetext")]
assert len(seen) == 400 and len(set(seen)) == 400, len(seen)
# a full-width continuation rule on the page the note continues on, a short one where it starts
content_w = (layout.get_setup(ld).page_inches()[0] - 2) * 72


def rule_width(pg) -> float:
    """The widest dark horizontal line in the 30 pt above the page's first note line (pt)."""
    words = [w for w in pg.get_text("words") if w[4].startswith("Notetext") or w[4] == "FINALWORD"]
    top = min(w[1] for w in words)
    pix = pg.get_pixmap(dpi=72)
    n, best = pix.n, 0
    for yy in range(max(0, int(top) - 30), int(top) - 1):
        row = pix.samples[yy * pix.stride:(yy + 1) * pix.stride]
        dark = [x for x in range(pix.width) if row[x * n] < 160]
        if dark:
            best = max(best, dark[-1] - dark[0] if len(dark) > 0.9 * (dark[-1] - dark[0] + 1) else 0)
    return best


assert 0 < rule_width(pdoc[first]) < content_w * 0.5, rule_width(pdoc[first])
assert rule_width(pdoc[first + 1]) > content_w * 0.95, (rule_width(pdoc[first + 1]), content_w)
print("footnote continuation ok")

# ---------------------------------------------------------------- the window: Track changes toggle
from hain.desktop import app as dapp  # noqa: E402
dapp.apply_look(app)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = dapp.MainWindow()
w.show()
w.editor.track_author = ""
assert w.a_track.shortcut().toString() == "Ctrl+Shift+E"
assert not w.a_pdf.shortcut().toString() == "Ctrl+Shift+E"
w.open_path(out)                      # saved with Track changes on: the toggle follows the file
for _ in range(5):
    app.processEvents()
assert w.a_track.isChecked() and w.editor.tracking()
w.a_track.trigger()
assert not w.editor.tracking()
w.a_track.trigger()
assert w.editor.tracking()
e = w.editor
c = QTextCursor(e.document())
c.movePosition(QTextCursor.End)
e.setTextCursor(c)
n0 = doc_words(e.document())
QTest.keyClicks(e, " extra words")
assert doc_words(e.document()) == n0 + 2
assert tc.change_at(e.document(), e.textCursor().position()).kind == "ins"
w._words()
e.document().setModified(False)
w.close()
print("window toggle ok")
print("ALL TRACK RECORDING TESTS PASSED")
