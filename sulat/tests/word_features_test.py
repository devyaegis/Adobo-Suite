"""Word-processor features: QT_QPA_PLATFORM=offscreen python tests/word_features_test.py

Covers .docx round trips (styles, spacing, tables, pictures, page breaks, links, page setup, header/footer, comments,
footnotes, table of contents, properties), PDF output, and the editor commands behind the ribbon.
"""
import os
os.environ["ISIP_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-isip")   # never record test runs
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["SULAT_DATA"] = tempfile.mkdtemp()
os.environ["OLLAMA_HOST"] = "http://127.0.0.1:9"

import docx  # noqa: E402
import pymupdf  # noqa: E402
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QTextCursor, QTextDocument, QTextFormat, QTextTable  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication(sys.argv[:1])
from sulat.desktop import app as dapp  # noqa: E402
from sulat.desktop import comments as cm  # noqa: E402
from sulat.desktop import docio, layout, notes, outline, recovery, spell, tables  # noqa: E402

dapp.apply_look(app)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
tmp = tempfile.mkdtemp()


def pump(n=20):
    for _ in range(n):
        app.processEvents()


def png(w=120, h=60, color="#2b579a") -> bytes:
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def tables_of(doc):
    return [f for f in doc.rootFrame().childFrames() if isinstance(f, QTextTable)]


w = dapp.MainWindow()
w.resize(1400, 900)
w.show()
pump()
e = w.editor
doc = e.document()


def type_para(text, style="Normal"):
    c = e.textCursor()
    c.movePosition(QTextCursor.End)
    if doc.toPlainText():
        c.insertBlock()
    e.setTextCursor(c)
    e.insertPlainText(text)
    w.apply_style(style)


# ---------------------------------------------------------------- Home: styles, spacing, fonts, case
type_para("Cities and Heat", "Title")
type_para("A literature review", "Subtitle")
type_para("Introduction", "Heading 1")
type_para("Background", "Heading 2")
type_para("Details", "Heading 3")
type_para("Minor point", "Heading 4")
type_para("To be or not to be.", "Quote")
type_para("plain body text that will be double spaced.")
w.set_line_spacing(2.0)
w.toggle_space("before")
assert docio.style_name(e.textCursor().blockFormat()) == "Normal"
assert e.textCursor().blockFormat().lineHeight() == 200 and e.textCursor().blockFormat().topMargin() > 0
c = e.textCursor()
c.movePosition(QTextCursor.StartOfBlock)
c.movePosition(QTextCursor.EndOfWord, QTextCursor.KeepAnchor)
e.setTextCursor(c)
w.step_font(1)
assert e.textCursor().charFormat().fontPointSize() == 12, e.textCursor().charFormat().fontPointSize()
w.step_font(-1)
w.step_font(-1)
assert e.textCursor().charFormat().fontPointSize() == 10.5
w.change_case("upper")
assert doc.toPlainText().split("\n")[-1].startswith("PLAIN body"), doc.toPlainText().split("\n")[-1]
w.change_case("cycle")      # UPPER -> Title
assert doc.toPlainText().split("\n")[-1].startswith("Plain body")
w.change_case("lower")
# Enter after a heading continues in Normal
c = e.textCursor()
c.setPosition(doc.findBlockByNumber(2).position() + len("Introduction"))
e.setTextCursor(c)
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtCore import QEvent  # noqa: E402
e.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, "\r"))
assert docio.style_name(e.textCursor().blockFormat()) == "Normal"
e.insertPlainText("Some introduction text with a link.")
print("styles, spacing, font size, case ok")

# format painter: copy bold, apply to a selection
c = e.textCursor()
c.movePosition(QTextCursor.StartOfBlock)
c.movePosition(QTextCursor.EndOfWord, QTextCursor.KeepAnchor)
e.setTextCursor(c)
e.merge_format(w._cf(weight=700))
w.start_painter(True)
c.movePosition(QTextCursor.NextWord)
c.movePosition(QTextCursor.EndOfWord, QTextCursor.KeepAnchor)
e.setTextCursor(c)
w._apply_painter()
assert e.textCursor().charFormat().fontWeight() == 700 and w._painter_fmt is None
print("format painter ok")

# paste as plain text keeps the surrounding format, drops the clipboard's
m = QMimeData()
m.setText(" pasted")
m.setHtml("<b style='color:red'> pasted</b>")
QApplication.clipboard().setMimeData(m)
c = e.textCursor()
c.movePosition(QTextCursor.EndOfBlock)
e.setTextCursor(c)
e.paste_plain()
c = e.textCursor()
assert doc.toPlainText().count(" pasted") == 1 and c.charFormat().foreground().color() != QColor("red")
print("paste as plain text ok")

# hyperlink (as the dialog would insert it)
c = e.textCursor()
c.insertText(" Example", c.charFormat())
c.movePosition(QTextCursor.PreviousWord, QTextCursor.KeepAnchor)
e.setTextCursor(c)
lf = c.charFormat()
lf.setAnchor(True)
lf.setAnchorHref("https://example.org/heat")
lf.setForeground(QColor("#0563c1"))
lf.setFontUnderline(True)
c.mergeCharFormat(lf)
assert w._link_extent(c.selectionStart() + 1)[2] == "https://example.org/heat"
print("hyperlink ok")

# ---------------------------------------------------------------- Insert: table, picture, page break, symbols
c = e.textCursor()
c.movePosition(QTextCursor.End)
c.insertBlock()
e.setTextCursor(c)
t = tables.insert_table(e, 2, 3, header=True)
for r in range(2):
    for k in range(3):
        t.cellAt(r, k).firstCursorPosition().insertText(f"R{r}C{k}")
e.setTextCursor(t.cellAt(1, 1).firstCursorPosition())
tables.insert_rows(e.textCursor(), below=True)
tables.insert_cols(e.textCursor(), right=True)
assert (t.rows(), t.columns()) == (3, 4)
sel = t.cellAt(2, 0).firstCursorPosition()
sel.setPosition(t.cellAt(2, 1).firstCursorPosition().position(), QTextCursor.KeepAnchor)
e.setTextCursor(sel)
tables.merge(e.textCursor())
assert t.cellAt(2, 0).columnSpan() == 2
tables.split(e.textCursor())
assert t.cellAt(2, 0).columnSpan() == 1
e.setTextCursor(t.cellAt(2, 3).firstCursorPosition())
tables.delete_cols(e.textCursor())
assert t.columns() == 3
sel = t.cellAt(2, 0).firstCursorPosition()
sel.setPosition(t.cellAt(2, 1).firstCursorPosition().position(), QTextCursor.KeepAnchor)
e.setTextCursor(sel)
tables.merge(e.textCursor())
c = QTextCursor(doc)
c.setPosition(t.lastPosition() + 1)
e.setTextCursor(c)
e.insertPlainText("After the table. ")
assert w.insert_image_data(png(1600, 800))
w.insert_symbol("—")
w.insert_page_break()
e.insertPlainText("Second page text.")
assert e.textCursor().blockFormat().pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore
w.insert_hr()
e.insertPlainText("Closing words.")
print("table, picture, page break, symbol, line ok")

# image fits the text width
img_fmt = None
b = doc.begin()
while b.isValid():
    it = b.begin()
    while not it.atEnd():
        f = it.fragment().charFormat()
        if f.isImageFormat():
            img_fmt = f.toImageFormat()
        it += 1
    b = b.next()
assert img_fmt is not None and abs(img_fmt.width() - w._content_width_px()) < 1, img_fmt.width()

# ---------------------------------------------------------------- comments, footnotes
c = QTextCursor(doc)
c.setPosition(doc.toPlainText().index("introduction text"))
c.movePosition(QTextCursor.EndOfWord, QTextCursor.KeepAnchor)
cid = cm.add(doc, c, "Is this the right term?", "Tester")
assert e.comment_ranges() and e.comment_ranges()[0][0] == cid
c2 = QTextCursor(doc)
c2.setPosition(doc.toPlainText().index("Closing words") + len("Closing words"))
nc = notes.insert(doc, c2)
nc.insertText("First note.", notes.note_char_format())
c3 = QTextCursor(doc)
c3.setPosition(doc.toPlainText().index("Second page text") + 6)
nc = notes.insert(doc, c3)
nc.insertText("Earlier note.", notes.note_char_format())
order = [r[0] for r in notes.refs(doc)]
assert [doc.toPlainText()[s:e_] for _, s, e_ in notes.refs(doc)] == ["1", "2"], notes.refs(doc)
assert notes.text_of(doc, order[0]) == "Earlier note." and notes.text_of(doc, order[1]) == "First note."
print("comments, footnotes ok")

# ---------------------------------------------------------------- page setup, header/footer, properties
s = e.setup
s.set_size("A4")
s.top = s.bottom = 1.0
s.left = s.right = 0.75
s.header, s.header_align = "Urban Heat Review", "left"     # no ligatures, so PDF text matches
s.numbers, s.number_format = "footer-right", "page_of"
w._set_setup(s)
layout.set_meta(doc, "props", {"title": "Cities and Heat", "author": "Tester", "subject": "Heat", "keywords": ""})
assert abs(e.page_size()[0] - 8.27 * 96 * e.zoom) < 1
print("page setup ok")

# ---------------------------------------------------------------- table of contents
c = QTextCursor(doc)
c.setPosition(doc.findBlockByNumber(2).position())
e.setTextCursor(c)
assert outline.insert_or_update_toc(e) == 3      # Introduction, Background, Details (H1–H3; H4 is left out)
toc = outline.toc_frame(doc)
assert toc is not None
entries = [b for b in docio._frame_blocks(toc) if b.blockFormat().hasProperty(docio.TOC_PROP)]
assert entries[0].text().startswith("Introduction\t"), entries[0].text()
href = entries[0].begin().fragment().charFormat().anchorHref()
assert href.startswith("#_Toc") and e.follow_link(href)
assert e.textCursor().block().text().startswith("Introduction")
assert outline.insert_or_update_toc(e) == 3 and len(docio.frames(doc, "toc")) == 1     # update, not a 2nd table
print("table of contents ok")

# ---------------------------------------------------------------- word count
c = e.textCursor()
c.clearSelection()
e.setTextCursor(c)
st, selected = w.stats()
assert not selected and st["words"] == dapp.count_words(doc.toPlainText().replace("\ufffc", ""))
assert st["paragraphs"] > 10 and st["pages"] >= 2 and st["chars_spaces"] > st["chars"] > 0 and st["lines"] >= 10
c.setPosition(doc.toPlainText().index("page text"))      # "Second¹ page text." (with its footnote mark)
c.movePosition(QTextCursor.StartOfBlock)
c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
e.setTextCursor(c)
st2, selected = w.stats()
assert selected and st2["words"] == 3 and st2["paragraphs"] == 1, st2
print("word count ok:", st)

# ---------------------------------------------------------------- print layout / zoom
pump()
assert e.paged and e.page_count() >= 2
z = e.zoom
e.set_zoom(1.5)
assert e.zoom == 1.5 and e.page_count() >= 2 and abs(e.page_size()[0] - 8.27 * 96 * 1.5) < 1
w.set_view(False)
assert not e.paged and doc.pageSize().height() < 0
w.set_view(True)
e.set_zoom(1.0)
assert doc.pageSize().height() > 0
print("print layout and zoom ok")

# ---------------------------------------------------------------- save .docx and check it as Word sees it
out = os.path.join(tmp, "features.docx")
assert w._write(out)
d = docx.Document(out)
styles_used = {p.style.name for p in d.paragraphs}
assert {"Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3", "Heading 4", "Quote"} <= styles_used, styles_used
dbl = next(p for p in d.paragraphs if p.text.lower().startswith("plain"))
assert dbl.paragraph_format.line_spacing == 2.0 and dbl.paragraph_format.space_before.pt > 0
assert len(d.tables) == 1 and len(d.tables[0].rows) == 3
assert d.tables[0].rows[0]._tr.trPr.find(docio.qn("w:tblHeader")) is not None
assert d.tables[0].cell(2, 0)._tc is d.tables[0].cell(2, 1)._tc or d.tables[0].cell(2, 0).text == \
    d.tables[0].cell(2, 1).text
body_xml = d.element.body.xml
assert 'w:hyperlink' in body_xml and "example.org/heat" in str([r.target_ref for r in d.part.rels.values()])
assert "<w:drawing>" in body_xml or "w:drawing" in body_xml
assert any(p.paragraph_format.page_break_before for p in d.paragraphs)
assert "w:footnoteReference" in body_xml and "TOC \\o" in body_xml and "w:bookmarkStart" in body_xml
assert [(c.text, c.author) for c in d.comments] == [("Is this the right term?", "Tester")]
sec = d.sections[0]
assert abs(sec.page_width.inches - 8.27) < 0.02 and abs(sec.left_margin.inches - 0.75) < 0.01
assert "Urban Heat Review" in sec.header.paragraphs[0].text
assert "NUMPAGES" in sec.footer._element.xml and "PAGE" in sec.footer._element.xml
assert d.core_properties.title == "Cities and Heat" and d.core_properties.author == "Tester"
print("docx save ok")

# ---------------------------------------------------------------- reopen: everything comes back
before_text = doc.toPlainText()
doc.setModified(False)
w.open_path(out)
pump()
doc = e.document()
assert w.load_warnings == [], w.load_warnings
assert doc.toPlainText() == before_text, (doc.toPlainText(), before_text)
tb = tables_of(doc)
assert len(tb) == 1 and (tb[0].rows(), tb[0].columns()) == (3, 3) and tb[0].format().headerRowCount() == 1
assert tb[0].cellAt(2, 0).columnSpan() == 2
names = [docio.style_name(b.blockFormat()) for b in docio._frame_blocks(doc.rootFrame())]
for nm in ("Title", "Subtitle", "Heading 1", "Heading 4", "Quote"):
    assert nm in names, (nm, names)
b = doc.begin()
found = {"img": False, "link": False, "pb": False, "dbl": False, "hr": False}
while b.isValid():
    bf = b.blockFormat()
    if bf.pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore:
        found["pb"] = True
    if bf.hasProperty(QTextFormat.BlockTrailingHorizontalRulerWidth):
        found["hr"] = True
    if b.text().lower().startswith("plain") and bf.lineHeight() == 200:
        found["dbl"] = True
    it = b.begin()
    while not it.atEnd():
        f = it.fragment().charFormat()
        if f.isImageFormat():
            found["img"] = docio.image_bytes(doc, f.toImageFormat().name()) is not None
        if f.anchorHref() == "https://example.org/heat":
            found["link"] = True
        it += 1
    b = b.next()
assert all(found.values()), found
s2 = layout.get_setup(doc)
assert (s2.size, s2.left, s2.header, s2.header_align, s2.numbers, s2.number_format) == \
    ("A4", 0.75, "Urban Heat Review", "left", "footer-right", "page_of"), s2
cms = cm.all_comments(doc)
assert [v["text"] for v in cms.values()] == ["Is this the right term?"] and e.comment_ranges()
assert [notes.text_of(doc, r[0]) for r in notes.refs(doc)] == ["Earlier note.", "First note."]
assert outline.toc_frame(doc) is not None
assert layout.get_meta(doc, "props")["title"] == "Cities and Heat"
print("docx reopen ok")

# a second round trip is stable
out2 = os.path.join(tmp, "features2.docx")
docio.save(out2, doc)
d3 = QTextDocument()
docio.load(out2, d3)
assert d3.toPlainText() == doc.toPlainText()
print("round trip stable")

# updating a reopened table of contents keeps one title, and indented entries stay on one line at any zoom
w2 = dapp.MainWindow()
w2.resize(1366, 768)
w2.show()
pump()
w2.open_path(out2)
pump()
assert outline.insert_or_update_toc(w2.editor) == 3
pump()
assert w2.editor.document().toPlainText().lower().count("contents") == 1, w2.editor.document().toPlainText()[:200]
for z in (0.3, 0.58, 0.8, 1.0, 1.5, 2.5):
    w2.editor.set_zoom(z)
    pump(3)
    toc_blocks = [b for b in docio._frame_blocks(outline.toc_frame(w2.editor.document()))
                  if b.blockFormat().hasProperty(docio.TOC_PROP)]
    assert toc_blocks and all(b.layout().lineCount() == 1 for b in toc_blocks), (z, [b.text() for b in toc_blocks])
w2.editor.document().setModified(False)
w2.close()
print("toc update after reopen ok")

# ---------------------------------------------------------------- PDF: pages, header, footer
pdf_path = os.path.join(tmp, "features.pdf")
n = layout.export_pdf(pdf_path, doc)
pdf = pymupdf.open(pdf_path)
assert len(pdf) == n >= 2
assert abs(pdf[0].rect.width / 72 - 8.27) < 0.02
p1, p2 = pdf[0].get_text(), pdf[1].get_text()
assert "Urban Heat Review" in p1 and f"Page 1 of {n}" in p1 and f"Page 2 of {n}" in p2
second = next(i for i, pg in enumerate(pdf) if "page text" in pg.get_text())
assert "Closing" in pdf[second].get_text() and "R1C1" not in pdf[second].get_text()
assert sum(len(pg.get_images()) for pg in pdf) == 1
print("pdf ok:", n, "pages")

# ---------------------------------------------------------------- deleting things
cid2 = next(iter(cms))
cm.remove(doc, cid2)
assert not e.comment_ranges() and not cm.all_comments(doc)
ref = notes.refs(doc)[0]
c = QTextCursor(doc)
c.setPosition(ref[1])
c.setPosition(ref[2], QTextCursor.KeepAnchor)
c.removeSelectedText()
notes.renumber(doc)
assert [doc.toPlainText()[s:e_] for _, s, e_ in notes.refs(doc)] == ["1"]
assert [notes.text_of(doc, r[0]) for r in notes.refs(doc)] == ["First note."]
assert outline.remove_toc(e) and outline.toc_frame(doc) is None
e.setTextCursor(QTextCursor(tables_of(doc)[0].cellAt(0, 0).firstCursorPosition()))
tables.delete_table(e.textCursor())
assert not tables_of(doc)
print("delete comment, footnote, contents, table ok")

# ---------------------------------------------------------------- Markdown mode: rich-only commands are off
md = os.path.join(tmp, "notes.md")
with open(md, "w", encoding="utf-8") as f:
    f.write("# Notes\n\nSome text.\n")
doc.setModified(False)
w.open_path(md)
assert w.md_mode
for a in (w.a_picture, w.a_page_break, w.a_footnote, w.a_comment, w.a_toc, w.a_painter, w.a_grow, w.style_box):
    assert not a.isEnabled(), a
before = e.document().toPlainText()
w.insert_page_break()
w.insert_table(2, 2)
assert e.document().toPlainText() == before
e.moveCursor(QTextCursor.Start)
w.apply_style("Heading 2")
assert e.document().toPlainText().startswith("## Notes"), e.document().toPlainText()
w.set_md_mode(False)
assert w.a_picture.isEnabled()
print("markdown mode ok")

# ---------------------------------------------------------------- autosave and recovery
e.document().setModified(True)
w.autosave()
files = os.listdir(recovery.recovery_dir())
assert any(f.endswith(".json") for f in files) and any(f.endswith(".docx") for f in files), files
assert recovery.Recovery.pending() == []                         # our own, live session
assert len(recovery.Recovery.pending(stale_after=-1)) == 1       # as a later launch would see it after a crash
w.recovery.clear()
assert not os.listdir(recovery.recovery_dir())
print("autosave ok")

# ---------------------------------------------------------------- spelling (optional dependency)
if spell.AVAILABLE:
    sp = spell.Speller()
    assert sp.bad("recieve") and not sp.bad("receive") and "receive" in sp.suggestions("recieve")
    sp.add("Pagbabasa")
    assert not sp.bad("Pagbabasa") and "pagbabasa" in open(spell.dictionary_path(), encoding="utf-8").read()
    print("spelling ok")
else:
    assert not w.a_spell.isEnabled()
    print("spelling skipped (pyspellchecker not installed)")

e.document().setModified(False)
w.close()
print("ALL WORD FEATURE TESTS PASSED")
