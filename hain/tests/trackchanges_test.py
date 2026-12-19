"""Tracked changes and footnotes/endnotes: QT_QPA_PLATFORM=offscreen python tests/trackchanges_test.py

A .docx with w:ins / w:del (two authors), a footnote and an endnote, built with python-docx plus raw XML: opening keeps
the changes as marks, saving writes them back with their author and date, accept/reject give the right text, .md gets
the text as changed. Footnotes stay footnotes, endnotes stay endnotes; in print/PDF each footnote sits at the foot of
the page its mark is on, under the page's text.
"""
import os
os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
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
from docx.oxml.ns import nsdecls  # noqa: E402
from PySide6.QtGui import QTextCursor, QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication(sys.argv[:1])
from hain.desktop import docio, layout, notes  # noqa: E402
from hain.desktop import docx_xml as X  # noqa: E402
from hain.desktop import trackchanges as tc  # noqa: E402

tmp = tempfile.mkdtemp()
REYES, ANA = "Dr. Reyes", "Ana Cruz"
D1, D2 = "2026-03-01T10:00:00Z", "2026-03-02T09:30:00Z"


def run(text, rpr=""):
    return f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>' if rpr else \
        f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def ins(rid, author, date, text, rpr=""):
    return parse_xml(f'<w:ins {nsdecls("w")} w:id="{rid}" w:author="{author}" w:date="{date}">{run(text, rpr)}</w:ins>')


def dele(rid, author, date, text, rpr=""):
    r = f'<w:r>{"<w:rPr>" + rpr + "</w:rPr>" if rpr else ""}<w:delText xml:space="preserve">{text}</w:delText></w:r>'
    return parse_xml(f'<w:del {nsdecls("w")} w:id="{rid}" w:author="{author}" w:date="{date}">{r}</w:del>')


def make_source(path):
    d = docx.Document()
    p = d.add_paragraph("The results ")
    p._p.append(ins(1, REYES, D1, "clearly "))
    p.add_run("show ")
    p._p.append(dele(2, REYES, D1, "some "))
    p.add_run("a trend.")
    p2 = d.add_paragraph("Sample size was ")
    p2._p.append(dele(3, ANA, D2, "12", "<w:u w:val=\"single\"/>"))
    p2._p.append(ins(4, ANA, D2, "24", "<w:b/>"))
    p2.add_run(" participants")
    # a footnote and an endnote, written as Word writes them
    froot = X.add_notes_part(d, "foot")
    X.note_reference_run(p2, 1, "foot")
    X.new_note(froot, 1, "foot").append(parse_xml(f'<w:r {nsdecls("w")}><w:t>Recruited in 2025.</w:t></w:r>'))
    p2.add_run(".")
    p3 = d.add_paragraph("See the appendix")
    eroot = X.add_notes_part(d, "end")
    X.note_reference_run(p3, 1, "end")
    X.new_note(eroot, 1, "end").append(parse_xml(f'<w:r {nsdecls("w")}><w:t>Appendix B, table 2.</w:t></w:r>'))
    p3.add_run(".")
    d.save(path)


def body_text(doc):
    """The main text, without the notes frames."""
    out = []
    for kind, obj in docio._root_items(doc):
        if kind == "block":
            out.append(obj.text())
    return "\n".join(x for x in out if x)


def part(path, name):
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8") if name in z.namelist() else ""


src = os.path.join(tmp, "supervisor.docx")
make_source(src)

# ---------------------------------------------------------------- open: changes are kept as marks
doc = QTextDocument()
warn = docio.load(src, doc)
assert "endnotes" not in " ".join(warn), warn
assert body_text(doc) == "The results clearly show some a trend.\nSample size was 1224 participants1.\n" \
    "See the appendixi.", body_text(doc)
chs = tc.changes(doc)
txt = doc.toPlainText()
assert [(c.kind, c.author, c.date, txt[c.start:c.end]) for c in chs] == [
    ("ins", REYES, D1, "clearly "), ("del", REYES, D1, "some "), ("del", ANA, D2, "12"), ("ins", ANA, D2, "24")], chs


def fmt_at(doc, pos):
    c = QTextCursor(doc)
    c.setPosition(pos + 1)
    return c.charFormat()


ins_f, del_f = fmt_at(doc, chs[0].start), fmt_at(doc, chs[1].start)
assert ins_f.fontUnderline() and not ins_f.fontStrikeOut() and ins_f.foreground().color() == tc.author_color(REYES)
assert del_f.fontStrikeOut() and del_f.foreground().color() == tc.author_color(REYES)
assert tc.author_color(REYES) != tc.author_color(ANA)
assert fmt_at(doc, chs[3].start).fontWeight() >= 700               # the run's own bold stays
assert tc.plain(fmt_at(doc, chs[2].start)).fontUnderline()         # … and its own underline is remembered
assert not tc.plain(ins_f).fontUnderline() and not tc.plain(ins_f).hasProperty(tc.REV_PROP)
print("open: tracked changes kept ok")

# footnote stays a footnote, endnote an endnote
assert [doc.toPlainText()[s:e] for _, s, e in notes.refs(doc, "foot")] == ["1"]
assert [doc.toPlainText()[s:e] for _, s, e in notes.refs(doc, "end")] == ["i"]
assert notes.text_of(doc, notes.refs(doc, "foot")[0][0]) == "Recruited in 2025."
assert notes.text_of(doc, notes.refs(doc, "end")[0][0]) == "Appendix B, table 2."
print("open: footnote + endnote ok")

# ---------------------------------------------------------------- save: round trip
out = os.path.join(tmp, "roundtrip.docx")
docio.save(out, doc)
xml = part(out, "word/document.xml")
assert xml.count("<w:ins ") == 2 and xml.count("<w:del ") == 2, xml
for who, when in ((REYES, D1), (ANA, D2)):
    assert f'w:author="{who}"' in xml and f'w:date="{when}"' in xml
assert ">some </w:delText>" in xml and ">12</w:delText>" in xml and ">clearly </w:t>" in xml
assert "w:footnoteReference" in xml and "w:endnoteReference" in xml
assert "Recruited in 2025." in part(out, "word/footnotes.xml")
assert "Appendix B, table 2." in part(out, "word/endnotes.xml")
assert "Appendix" not in part(out, "word/footnotes.xml")
# python-docx sees the visible text of the accepted version where Word would
d2 = docx.Document(out)
assert d2.paragraphs[0].text in ("The results show a trend.", "The results clearly show a trend."), d2.paragraphs[0].text
# change marks are not saved as formatting
assert "w:strike" not in xml and xml.count("<w:u ") == 1, xml        # only the deleted "12" was underlined itself
doc2 = QTextDocument()
docio.load(out, doc2)
chs2 = tc.changes(doc2)
assert [(c.kind, c.author, c.date, doc2.toPlainText()[c.start:c.end]) for c in chs2] == \
    [(c.kind, c.author, c.date, txt[c.start:c.end]) for c in chs]
assert body_text(doc2) == body_text(doc)
assert notes.text_of(doc2, notes.refs(doc2, "end")[0][0]) == "Appendix B, table 2."
# twice: stable
out2 = os.path.join(tmp, "roundtrip2.docx")
docio.save(out2, doc2)
assert part(out2, "word/document.xml").count("<w:del ") == 2
print("save: round trip ok")

# ---------------------------------------------------------------- accept / reject
a = QTextDocument()
docio.load(out, a)
assert tc.accept_all(a) == 4 and not tc.changes(a)
assert body_text(a) == "The results clearly show a trend.\nSample size was 24 participants1.\nSee the appendixi.", \
    body_text(a)
c = QTextCursor(a)
c.setPosition(a.toPlainText().index("24") + 1)
assert c.charFormat().fontWeight() >= 700 and not c.charFormat().fontUnderline()
r = QTextDocument()
docio.load(out, r)
assert tc.reject_all(r) == 4
assert body_text(r) == "The results show some a trend.\nSample size was 12 participants1.\nSee the appendixi.", body_text(r)
c = QTextCursor(r)
c.setPosition(r.toPlainText().index("12") + 1)
assert c.charFormat().fontUnderline() and not c.charFormat().fontStrikeOut()      # its own underline is back
# one change at a time
one = QTextDocument()
docio.load(out, one)
t = one.toPlainText()
ch = tc.change_at(one, t.index("some") + 2)
assert ch.kind == "del" and tc.accept(one, [ch]) == 1
ch = tc.change_at(one, one.toPlainText().index("clearly"))
assert tc.reject(one, [ch]) == 1
assert body_text(one).splitlines()[0] == "The results show a trend.", body_text(one)
assert len(tc.changes(one)) == 2
# saved after a partial review: the remaining changes are still tracked
part_out = os.path.join(tmp, "partial.docx")
docio.save(part_out, one)
x = part(part_out, "word/document.xml")
assert x.count("<w:ins ") == 1 and x.count("<w:del ") == 1 and REYES not in x and ANA in x
print("accept/reject ok")

# ---------------------------------------------------------------- Markdown: the text as changed
md = os.path.join(tmp, "paper.md")
docio.save(md, doc)
with open(md, encoding="utf-8") as f:
    m = f.read()
assert "clearly" in m and "24" in m and "some " not in m and "12" not in m, m
assert tc.changes(doc), "saving Markdown must not accept the changes in the open document"
txt_out = os.path.join(tmp, "paper.txt")
docio.save(txt_out, doc)
with open(txt_out, encoding="utf-8") as f:
    assert "some " not in f.read()
print("markdown export ok")

# ---------------------------------------------------------------- footnotes at the foot of their page (PDF)
long_doc = QTextDocument()
docio.setup_document(long_doc)
cur = QTextCursor(long_doc)
para = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et "
        "dolore magna aliqua. ") * 4
cur.insertText(para)
for i in range(1, 25):
    cur.insertBlock()
    cur.insertText(f"Paragraph {i}. " + para)
long_doc.setModified(False)
# a footnote on the second page
target = long_doc.toPlainText().index("Paragraph 16.") + len("Paragraph 16")
fc = QTextCursor(long_doc)
fc.setPosition(target)
nc = notes.insert(long_doc, fc)
nc.insertText("Second-page note: the trial ran for six weeks.", notes.note_char_format())
fc.setPosition(long_doc.toPlainText().index("Paragraph 1.") + len("Paragraph 1"))
nc = notes.insert(long_doc, fc)
nc.insertText("First-page note.", notes.note_char_format())
assert [notes.text_of(long_doc, n) for n, _, _ in notes.refs(long_doc)] == \
    ["First-page note.", "Second-page note: the trial ran for six weeks."]
pdf = os.path.join(tmp, "notes.pdf")
pages = docio.export_pdf(pdf, long_doc)
assert pages >= 2, pages
pd = pymupdf.open(pdf)
found = {}
for i, pg in enumerate(pd):
    for key, needle in (("first", "First-page note"), ("second", "Second-page note")):
        hits = pg.search_for(needle)
        if hits:
            found[key] = (i, hits[0].y0, pg.rect.height)
            # the note sits under all of the page's text
            body = [w for w in pg.get_text("words") if w[3] < hits[0].y0 - 1]
            assert body and max(w[3] for w in body) <= hits[0].y0, (i, needle)
            assert not [w for w in pg.get_text("words") if w[1] > hits[0].y1 + 30], (i, "text under the notes")
assert "first" in found and "second" in found, found
mark_page = next(i for i, pg in enumerate(pd) if "Paragraph 16" in pg.get_text())
assert found["first"][0] == 0 and found["second"][0] == mark_page == 1, (found, mark_page)
for _k, (i, y, h) in found.items():
    assert y > h * 0.75, (i, y, h)          # at the foot of the page, not at the end of the document
print("pdf footnotes per page ok")

# editor print layout: the notes frame is hidden and the notes are painted per page
from PySide6.QtCore import QSizeF  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
img = QImage(4, 4, QImage.Format_RGB32)
img.setDotsPerMeterX(round(layout.PPI / 0.0254))
img.setDotsPerMeterY(round(layout.PPI / 0.0254))
long_doc.documentLayout().setPaintDevice(img)
s = layout.get_setup(long_doc)
layout.apply_margins(long_doc, s)
long_doc.setPageSize(QSizeF(*s.page_px()))
assert layout.editor_footnotes(long_doc, s.page_px()[1], layout.PPI, img) == {}     # frame shown: nothing painted
mod = long_doc.isModified()
undo = long_doc.availableUndoSteps()
assert notes.set_paged(long_doc, True)
assert long_doc.isModified() == mod and long_doc.availableUndoSteps() == undo    # hiding isn't an edit
feet = layout.editor_footnotes(long_doc, s.page_px()[1], layout.PPI, img)
assert sorted(feet) == [0, 1] and all(len(v) == 1 for v in feet.values()), feet
assert "Second-page" in feet[1][0].toPlainText()
notes.set_paged(long_doc, False)
assert layout.editor_footnotes(long_doc, s.page_px()[1], layout.PPI, img) == {}
# the footnote text can be replaced (Print layout edits it in a dialog)
nid = notes.refs(long_doc)[0][0]
assert notes.set_text(long_doc, nid, "Edited\nnote.") and notes.text_of(long_doc, nid) == "Edited note."
print("editor footnotes ok")

# endnotes: insert, renumber i, ii; saved as endnotes
e = QTextDocument()
docio.setup_document(e)
QTextCursor(e).insertText("Alpha beta gamma.")
for word in ("gamma", "Alpha"):
    k = QTextCursor(e)
    k.setPosition(e.toPlainText().index(word) + len(word))
    notes.insert(e, k, "end").insertText(f"About {word}.", notes.note_char_format())
assert [e.toPlainText()[s_:e_] for _, s_, e_ in notes.refs(e, "end")] == ["i", "ii"]
assert [notes.text_of(e, n) for n, _, _ in notes.refs(e, "end")] == ["About Alpha.", "About gamma."]
assert not notes.refs(e, "foot")
eo = os.path.join(tmp, "endnotes.docx")
docio.save(eo, e)
assert part(eo, "word/document.xml").count("w:endnoteReference") == 2 and not part(eo, "word/footnotes.xml")
e2 = QTextDocument()
docio.load(eo, e2)
assert [notes.text_of(e2, n) for n, _, _ in notes.refs(e2, "end")] == ["About Alpha.", "About gamma."]
print("endnotes ok")

# ---------------------------------------------------------------- the window: Review commands
from hain.desktop import app as dapp  # noqa: E402
dapp.apply_look(app)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = dapp.MainWindow()
w.open_path(out)
for _ in range(10):
    app.processEvents()
ed = w.editor
d = ed.document()
assert len(tc.changes(d)) == 4
c = QTextCursor(d)
c.setPosition(0)
ed.setTextCursor(c)
assert w.step_change(1)
assert ed.textCursor().selectedText() == "clearly "
w.a_accept.trigger()                       # accepts "clearly " and selects the next change
assert ed.textCursor().selectedText() == "some ", ed.textCursor().selectedText()
w.a_reject.trigger()                       # keeps "some "
assert body_text(d).splitlines()[0] == "The results clearly show some a trend.", body_text(d)
assert len(tc.changes(d)) == 2
# typing right after a change isn't part of it
c = QTextCursor(d)
c.setPosition(d.toPlainText().index("24") + 2)
ed.setTextCursor(c)
app.processEvents()
ed.insertPlainText("0")
assert len(tc.changes(d)) == 2 and d.toPlainText()[tc.changes(d)[1].start:tc.changes(d)[1].end] == "24"
w.a_reject_all.trigger()
assert not tc.changes(d) and "Sample size was 120" in body_text(d), body_text(d)
w._renumber_notes()
assert notes.notes_frame(d, "foot").firstCursorPosition().block().isVisible() is False      # Print layout
w.set_view(False)
assert notes.notes_frame(d, "foot").firstCursorPosition().block().isVisible() is True
w.set_view(True)
d.setModified(False)
w.close()
print("review commands ok")
print("ALL TRACKED CHANGES / FOOTNOTE TESTS PASSED")
