"""Review fixes: a footnote in a list item printed once, nested insertion/deletion by two authors, tracked footnote
references, tracked paragraph marks before tables, untracked edit paths routed through tracking (context menu,
spelling, find & replace, IME, drag out), formatting-change marks not inherited, separator rules at the margin:
QT_QPA_PLATFORM=offscreen python tests/trackfix_test.py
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

import re  # noqa: E402

import dahon as pymupdf  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import (QInputMethodEvent, QTextCharFormat, QTextCursor, QTextDocument,  # noqa: E402
                           QTextListFormat)
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication(sys.argv[:1])
QSettings.setDefaultFormat(QSettings.IniFormat)          # never the user's own settings
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from hain.desktop import docio, notes  # noqa: E402
from hain.desktop import trackchanges as tc  # noqa: E402
from hain.desktop.editor import PageEditor  # noqa: E402

tmp = tempfile.mkdtemp()
ALICE, BOB = "Alice", "Bob"
D1, D2 = "2026-03-01T10:00:00Z", "2026-03-02T10:00:00Z"


def part(path, name):
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8") if name in z.namelist() else ""


def summary(doc):
    t = doc.toPlainText()
    return [(c.kind, c.author, t[c.start:c.end].replace("\n", "¶")) for c in tc.changes(doc)]


def load_back(path):
    d = QTextDocument()
    docio.load(path, d)
    return d


def new_doc(text=""):
    d = QTextDocument()
    docio.setup_document(d)
    if text:
        QTextCursor(d).insertText(text)
    return d


# ---------------------------------------------------------------- 1. a footnote in a list item is printed once
ld = new_doc()
cur = QTextCursor(ld)
para = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et "
        "dolore magna aliqua. ") * 4
lf = QTextListFormat()
lf.setStyle(QTextListFormat.ListDisc)
for i in range(1, 15):
    if i > 1:
        cur.insertBlock()
    cur.insertText(f"Item {i}. " + para)
    if i == 1:
        cur.createList(lf)
fc = QTextCursor(ld)
fc.setPosition(ld.toPlainText().index("Item 7.") + len("Item 7") + 60)
nc = notes.insert(ld, fc)
nc.insertText(" ".join(f"Noteword{i:03d}" for i in range(300)), notes.note_char_format())
pdf = os.path.join(tmp, "listnote.pdf")
docio.export_pdf(pdf, ld)
pdoc = pymupdf.open(pdf)
seen = [w[4] for pg in pdoc for w in pg.get_text("words") if w[4].startswith("Noteword")]
assert sorted(seen) == [f"Noteword{i:03d}" for i in range(300)], (len(seen), len(set(seen)))
body = [w[4] for pg in pdoc for w in pg.get_text("words") if w[4] == "Item"]
assert len(body) == 14, len(body)
# the rest of a split item goes on at the item's text, without a second bullet
for pg in pdoc:
    xs = {round(w[0]) for w in pg.get_text("words") if not w[4].startswith("Noteword") and not w[4].isdigit()
          and w[1] < pg.rect.height - 72 and w[0] < 110}
    assert len(xs) == 1, xs
print("footnote in a list item printed once ok")


# ---------------------------------------------------------------- 3. deleting another author's insertion
def bob_insertion(text="One two three four five."):
    d = new_doc("One five.")
    c = QTextCursor(d)
    c.setPosition(4)
    c.insertText("two three four ")
    tc.mark_inserted(d, 4, 4 + len("two three four "), BOB, D1)
    i = d.toPlainText().index("three")
    tc.delete_range(d, i, i + len("three"), ALICE, D2)
    return d


d = bob_insertion()
assert summary(d) == [("ins", BOB, "two three four "), ("del", ALICE, "three")], summary(d)
assert tc.visible_text(d) == "One two  four five."
tc.reject_all(d)
assert d.toPlainText() == "One five." and not tc.changes(d), d.toPlainText()
d = bob_insertion()
tc.accept_all(d)
assert d.toPlainText() == "One two  four five." and not tc.changes(d), d.toPlainText()
d = bob_insertion()          # reject only the deletion: Bob's insertion is whole again
tc.reject(d, [c for c in tc.changes(d) if c.kind == "del"])
assert summary(d) == [("ins", BOB, "two three four ")], summary(d)
d = bob_insertion()          # accept only the insertion: Alice's deletion stays
tc.accept(d, [c for c in tc.changes(d) if c.kind == "ins"])
assert summary(d) == [("del", ALICE, "three")], summary(d)
tc.reject_all(d)
assert d.toPlainText() == "One two three four five."
d = bob_insertion()          # reject only the insertion: the text goes, deletion included
tc.reject(d, [c for c in tc.changes(d) if c.kind == "ins"])
assert d.toPlainText() == "One five." and not tc.changes(d), d.toPlainText()

# another author's inserted paragraph mark, deleted
d = new_doc("First")
c = QTextCursor(d)
c.movePosition(QTextCursor.End)
c.insertText("\nSecond")
tc.mark_inserted(d, 5, 6, BOB, D1)
tc.delete_range(d, 5, 6, ALICE, D2)
assert [(k, a) for k, a, _t in summary(d)] == [("ins", BOB), ("del", ALICE)], summary(d)
assert tc.visible_text(d) == "FirstSecond"
d2 = d.clone()
tc.reject_all(d)
assert d.toPlainText() == "FirstSecond", d.toPlainText()
tc.reject(d2, [c for c in tc.changes(d2) if c.kind == "del"])
assert [(k, a) for k, a, _t in summary(d2)] == [("ins", BOB)], summary(d2)

# saved as Word does (<w:ins><w:del><w:r><w:delText>) and read back
d = bob_insertion()
out = os.path.join(tmp, "nested.docx")
docio.save(out, d)
xml = part(out, "word/document.xml")
assert '<w:ins w:id="' in xml and 'w:author="Bob"' in xml
m = re.search(r'<w:ins [^>]*w:author="Bob"[^>]*>(.*?)</w:ins>', xml, re.S)
assert m and re.search(r'<w:del [^>]*w:author="Alice"[^>]*><w:r>.*?<w:delText[^>]*>three</w:delText>', m.group(1),
                       re.S), xml
back = load_back(out)
assert summary(back) == [("ins", BOB, "two three four "), ("del", ALICE, "three")], summary(back)
tc.reject_all(back)
assert back.toPlainText().strip() == "One five.", back.toPlainText()
print("deleting another author's insertion ok")


# ---------------------------------------------------------------- 4. a tracked deletion of a footnote reference
def ref_doc():
    d = new_doc("Claim here. More text.")
    c = QTextCursor(d)
    c.setPosition(len("Claim here"))
    nc = notes.insert(d, c)
    nc.insertText("The source.", notes.note_char_format())
    return d


d = ref_doc()
ref = next(s for nid, s, e in notes.refs(d, "foot"))
tc.delete_range(d, ref, ref + 1, ALICE, D2)
assert [k for k, _a, _t in summary(d)] == ["del"], summary(d)
out = os.path.join(tmp, "delref.docx")
docio.save(out, d)
xml = part(out, "word/document.xml")
assert re.search(r'<w:del [^>]*w:author="Alice"[^>]*><w:r>(?:(?!</w:r>).)*<w:footnoteReference', xml, re.S), xml
back = load_back(out)
ref = next(s for nid, s, e in notes.refs(back, "foot"))
k = QTextCursor(back)
k.setPosition(ref + 1)
assert tc.info(k.charFormat()) == ("del", ALICE, D2), summary(back)
tc.accept_all(back)
assert not notes.refs(back, "foot"), "accepted deletion removes the reference"
# an inserted reference survives too
d = ref_doc()
ref = next(s for nid, s, e in notes.refs(d, "foot"))
tc.mark_inserted(d, ref, ref + 1, BOB, D1)
docio.save(out, d)
assert re.search(r'<w:ins [^>]*w:author="Bob"[^>]*><w:r>(?:(?!</w:r>).)*<w:footnoteReference',
                 part(out, "word/document.xml"), re.S)
back = load_back(out)
assert ("ins", BOB) in [(k, a) for k, a, _t in summary(back)], summary(back)
print("tracked footnote reference ok")

# ---------------------------------------------------------------- 6. a tracked paragraph mark right before a table
d = new_doc("Before the table.")
c = QTextCursor(d)
c.movePosition(QTextCursor.End)
c.insertTable(2, 2)
b = d.begin()
tc.set_para(d, b, ("del", ALICE, D2))
assert tc._has_mark(b) and [(k, a) for k, a, _t in summary(d)] == [("del", ALICE)], summary(d)
docio.save(out, d)
assert re.search(r'<w:pPr>.*?<w:rPr><w:del [^>]*w:author="Alice"', part(out, "word/document.xml"), re.S)
back = load_back(out)
assert [(k, a) for k, a, _t in summary(back)] == [("del", ALICE)], summary(back)
n_blocks = d.blockCount()
tc.accept_all(d)        # can't join a paragraph with a table: the mark just stops being a change
assert not tc.changes(d) and d.blockCount() == n_blocks and d.begin().text() == "Before the table."
print("paragraph mark before a table ok")

# ---------------------------------------------------------------- the editor: untracked paths now tracked
ed = PageEditor()
ed.resize(900, 700)
ed.show()
doc = ed.document()
docio.setup_document(doc)
QTextCursor(doc).insertText("The quick brown fox.")
ed.track_author = ALICE
ed.set_tracking(True)


def select(word):
    i = doc.toPlainText().index(word)
    c = QTextCursor(doc)
    c.setPosition(i)
    c.setPosition(i + len(word), QTextCursor.KeepAnchor)
    ed.setTextCursor(c)
    return c


# 2. right-click Cut and Delete
for name, word in (("edit-cut", "quick"), ("edit-delete", "brown")):
    select(word)
    menu = ed.build_context_menu(ed.cursorRect().center())
    act = next(a for a in menu.actions() if a.objectName() == name)
    assert act.isEnabled()
    act.trigger()
    assert word in doc.toPlainText(), (name, doc.toPlainText())
    assert ("del", ALICE, word) in summary(doc), (name, summary(doc))
    menu.deleteLater()
assert QApplication.clipboard().text() == "quick"
print("context menu cut/delete tracked ok")

# 5. spelling suggestion / find & replace / IME / drag out
from hain.desktop.finddialog import FindDialog  # noqa: E402
c = select("fox")
ed.replace_text(c, "cat", c.charFormat())
assert ("del", ALICE, "fox") in summary(doc) and ("ins", ALICE, "cat") in summary(doc), summary(doc)
dlg = FindDialog(ed, None)
QTextCursor(doc).insertText("The dog and the dog. ")
tc.accept_all(doc)
dlg.find.setText("dog")
dlg.repl.setText("wolf")
dlg.replace_all()
assert dlg.msg.text() == "Replaced 2.", dlg.msg.text()
assert doc.toPlainText().count("dog") == 2 and tc.visible_text(doc).count("wolf") == 2
assert [t for k, _a, t in summary(doc) if k == "del"] == ["dog", "dog"], summary(doc)
dlg.replace_all()           # deleted matches aren't replaced again
assert dlg.msg.text() == "Replaced 0.", dlg.msg.text()
tc.accept_all(doc)
select("wolf")
dlg.find.setText("wolf")
dlg.repl.setText("fox")
dlg.replace()
assert summary(doc)[:2] == [("del", ALICE, "wolf"), ("ins", ALICE, "fox")], summary(doc)
tc.accept_all(doc)
# IME correction replacing the two characters before the cursor
t0 = doc.toPlainText()
c = QTextCursor(doc)
c.setPosition(t0.index("cat") + 3)
ed.setTextCursor(c)
ev = QInputMethodEvent("", [])
ev.setCommitString("ow", -2, 2)
ed.inputMethodEvent(ev)
assert ("del", ALICE, "at") in summary(doc) and ("ins", ALICE, "ow") in summary(doc), summary(doc)
assert "cat" in doc.toPlainText() and "cow" in tc.visible_text(doc)
tc.accept_all(doc)
# drag out to another widget as a move: the text stays, marked deleted
from PySide6.QtGui import QDrag  # noqa: E402
QDrag.exec = lambda self, *a, **k: Qt.MoveAction
QDrag.target = lambda self: None
select("cow")
ed._tracked_drag()
assert ("del", ALICE, "cow") in summary(doc) and "cow" in doc.toPlainText(), summary(doc)
print("spelling, find & replace, IME and drag tracked ok")

# ---------------------------------------------------------------- 8. separator rules at the left margin
d = new_doc("Text with an endnote. " * 3)
c = QTextCursor(d)
c.setPosition(10)
nc = notes.insert(d, c, "end")
nc.insertText("An endnote.", notes.note_char_format())
pdf = os.path.join(tmp, "endnote.pdf")
docio.export_pdf(pdf, d)
pg = pymupdf.open(pdf)[0]
note_top = min(w[1] for w in pg.get_text("words") if w[4] == "endnote." and w[1] > 100)
pix = pg.get_pixmap(dpi=72)
best = None
for yy in range(int(note_top) - 40, int(note_top)):
    row = pix.samples[yy * pix.stride:(yy + 1) * pix.stride]
    dark = [x for x in range(pix.width) if row[x * pix.n] < 200]
    if len(dark) > 40:
        best = (dark[0], dark[-1])
assert best is not None and abs(best[0] - 72) <= 3 and best[1] - best[0] <= 2 * 72 + 3, best
print("separator rule at the margin ok")

# ---------------------------------------------------------------- 7. a formatting change isn't inherited by typing
from PySide6.QtTest import QTest  # noqa: E402
from hain.desktop import app as dapp  # noqa: E402
dapp.apply_look(app)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = dapp.MainWindow()
w.show()
e = w.editor
wd = e.document()
QTextCursor(wd).insertText("Bold words")
c = QTextCursor(wd)
c.setPosition(0)
c.setPosition(4, QTextCursor.KeepAnchor)
f = QTextCharFormat()
f.setProperty(tc.REV_FMT_PROP, '{"a": "Bob", "d": "%s", "x": ""}' % D1)
c.mergeCharFormat(f)
assert not e.tracking()
c = QTextCursor(wd)
c.setPosition(4)
e.setTextCursor(c)
QTest.keyClicks(e, "XY")
k = QTextCursor(wd)
k.setPosition(6)
assert wd.toPlainText().startswith("BoldXY") and not k.charFormat().hasProperty(tc.REV_FMT_PROP)
assert [(ch.kind, ch.start, ch.end) for ch in tc.changes(wd)] == [("fmt", 0, 4)], tc.changes(wd)
wd.setModified(False)
w.close()
print("formatting change not inherited ok")
print("ALL TRACK FIX TESTS PASSED")
