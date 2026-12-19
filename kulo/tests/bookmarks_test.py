"""Bookmark (outline) editing in the sidebar's Outline tab: add at the current page (named after the selected text
or the page label), rename, delete, reorder and nest (drag, indent / outdent, Alt+arrows), point a bookmark at the
current page; each one undoable edit written through Dahon's set_toc, keeping every other bookmark's target, and
saved so other readers (PyMuPDF) see it. Plain script (no pytest)."""
import os
os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dahon as pymupdf  # noqa: E402
import pikepdf  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication  # noqa: E402

from kulo import app as fapp  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["KULO_SETTINGS"] = os.path.join(tmp, "settings.ini")
src = os.path.join(tmp, "book.pdf")
d = pymupdf.open()
for n in range(6):
    p = d.new_page()
    p.insert_text((72, 100), f"Heading {n + 1}", fontsize=18, fontname="hebo")
    p.insert_text((72, 140), "Alpha bravo charlie delta echo.", fontsize=12)
d.set_toc([[1, "Intro", 1, {"kind": 1, "to": pymupdf.Point(72, 300), "zoom": 0}],
           [1, "Part one", 2], [2, "Chapter 1", 3], [2, "Chapter 2", 4], [1, "Appendix", 6]], collapse=0)
d.save(src)
with pikepdf.open(src, allow_overwriting_input=True) as pdf:      # page labels: i, ii, then 1, 2, ...
    pdf.Root.PageLabels = pikepdf.Dictionary(Nums=pikepdf.Array([
        0, pikepdf.Dictionary(S=pikepdf.Name.r), 2, pikepdf.Dictionary(S=pikepdf.Name.D)]))
    pdf.save(src)

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


qapp = QApplication([])
fapp.apply_theme(qapp, "light")
win = fapp.MainWindow([src])
win.resize(1300, 900)
win.show()
qapp.processEvents()
v, m, tab = win.view(), win.model(), win.tab()
o, panel = tab.sidebar.outline, tab.sidebar.outline_panel


def settle():
    for _ in range(3):
        qapp.processEvents()


def toc():
    return [r[:3] for r in m.doc.get_toc()]


def shown():
    return [r[:3] for r in o.rows()]


def item(title):
    return next(it for it in o._flat_items() if it.text(0) == title)


def key(widget, k, mods=Qt.NoModifier):
    widget.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, mods))
    settle()


START = [[1, "Intro", 1], [1, "Part one", 2], [2, "Chapter 1", 3], [2, "Chapter 2", 4], [1, "Appendix", 6]]
check(tab.sidebar.currentWidget() is panel, "a document with bookmarks opens on the Outline tab")
check(shown() == START and toc() == START, f"the outline is shown: {shown()}")
check(not m.dirty, "not modified by opening")
check(all(b.icon() is not None and not b.icon().isNull() for b in panel.buttons.values()), "bar buttons have icons")
check(not panel.buttons["delete"].isEnabled() and not panel.buttons["indent"].isEnabled(),
      "nothing selected: delete / indent are off")

# ---- add (Ctrl+B) at the current page, named after the selected text
v.go_to_page(4)
settle()
win.set_tool("select")
a, b = v.to_widget_point(4, pymupdf.Point(73, 135)), v.to_widget_point(4, pymupdf.Point(150, 135))
for typ, pos in ((QEvent.MouseButtonPress, a), (QEvent.MouseMove, b), (QEvent.MouseButtonRelease, b)):
    getattr(v, {QEvent.MouseButtonPress: "on_press", QEvent.MouseMove: "on_move",
                QEvent.MouseButtonRelease: "on_release"}[typ])(
        QMouseEvent(typ, pos, v.canvas.mapToGlobal(pos), Qt.LeftButton,
                    Qt.NoButton if typ == QEvent.MouseButtonRelease else Qt.LeftButton, Qt.NoModifier))
settle()
check(v.selected_text().startswith("Alpha bravo"), f"text selected: {v.selected_text()!r}")
o.setCurrentItem(item("Chapter 2"))
check("Ctrl+B" in win.a_bookmark.shortcut().toString(), "Add Bookmark is Ctrl+B")
win.a_bookmark.trigger()
settle()
new = o.currentItem()
check(new is not None and new.text(0) == v.selected_text().strip() and new.data(0, Qt.UserRole) == 4,
      f"added after the selected bookmark, named after the selection: {new.text(0)!r}")
check(o.state() == QAbstractItemView.EditingState, "and opened for renaming")
check(toc() == START[:4] + [[2, v.selected_text().strip(), 5]] + START[4:], f"written into the PDF: {toc()}")
check(m.dirty and m.can_undo(), "the document is modified, and it can be undone")
o.closePersistentEditor(new)
o.setState(QAbstractItemView.NoState)
m.undo()
settle()
check(toc() == START and shown() == START, f"undo removes it, and the tree follows: {shown()}")
m.redo()
settle()
check(len(toc()) == 6 and shown() == toc(), "redo brings it back")
m.undo()
settle()

# no selection: named after the page label
v.clear_selection()
o.setCurrentItem(None)
v.go_to_page(0)
settle()
it = o.add_bookmark(edit=False)
check(it.text(0) == "Page i", f"no selection: the page label names it: {it.text(0)!r}")
check(toc()[:3] == [[1, "Intro", 1], [1, "Page i", 1], [1, "Part one", 2]],
      f"nothing selected: placed among the top level in page order: {toc()}")

# ---- rename (F2 opens the editor; the edit commits)
o.setCurrentItem(it)
o.setFocus()
key(o, Qt.Key_F2)
check(o.state() == QAbstractItemView.EditingState, "F2 renames")
o.closePersistentEditor(it)
o.setState(QAbstractItemView.NoState)
it.setText(0, "  Preface   notes ")
settle()
check(toc()[1] == [1, "Preface notes", 1] and it.text(0) == "Preface notes", f"renamed (spaces tidied): {toc()[1]}")
it.setText(0, "   ")
settle()
check(it.text(0) == "Preface notes" and toc()[1][1] == "Preface notes", "an empty name puts the old one back")

# ---- indent / outdent / move (buttons, Alt+arrows)
o.setCurrentItem(item("Part one"))
check(panel.buttons["indent"].isEnabled() and not panel.buttons["outdent"].isEnabled(), "buttons follow the selection")
panel.buttons["indent"].click()
settle()
check(toc()[1:5] == [[1, "Preface notes", 1], [2, "Part one", 2], [3, "Chapter 1", 3], [3, "Chapter 2", 4]],
      f"indent nests it (with its children) under the one above: {toc()}")
key(o, Qt.Key_Left, Qt.AltModifier)
check(toc()[2] == [1, "Part one", 2] and toc()[3] == [2, "Chapter 1", 3], f"Alt+Left outdents: {toc()}")
o.setCurrentItem(item("Chapter 2"))
key(o, Qt.Key_Up, Qt.AltModifier)
check([r[1] for r in toc()[3:5]] == ["Chapter 2", "Chapter 1"], f"Alt+Up moves it up: {toc()}")
key(o, Qt.Key_Down, Qt.AltModifier)
check([r[1] for r in toc()[3:5]] == ["Chapter 1", "Chapter 2"], "Alt+Down moves it back")
o.setCurrentItem(item("Chapter 1"))
key(o, Qt.Key_Left, Qt.AltModifier)
check(toc()[2:5] == [[1, "Part one", 2], [2, "Chapter 2", 4], [1, "Chapter 1", 3]],
      f"outdent puts it after its parent: {toc()}")

# ---- drag to reorder and nest (the drop's move)
o.move_to(item("Appendix"), item("Intro"), "before")
settle()
check(toc()[0] == [1, "Appendix", 6], f"dropped before the first: {toc()}")
o.move_to(item("Chapter 1"), item("Part one"), "into")
settle()
check(toc()[3:6] == [[1, "Part one", 2], [2, "Chapter 2", 4], [2, "Chapter 1", 3]],
      f"dropped onto a bookmark: becomes its last child: {toc()}")
check(not o.move_to(item("Part one"), item("Chapter 2"), "into"), "can't drop a bookmark into its own child")
o.move_to(item("Chapter 1"), item("Chapter 2"), "before")
settle()
check([r[1] for r in toc()[4:6]] == ["Chapter 1", "Chapter 2"], f"dropped between siblings: {toc()}")

# ---- set a bookmark's target to the current page
v.go_to_page(5)
settle()
o.setCurrentItem(item("Chapter 2"))
panel.buttons["target"].click()
settle()
check(next(r for r in toc() if r[1] == "Chapter 2")[2] == 6, f"set to current page: {toc()}")

# ---- delete (Del), undo
o.setCurrentItem(item("Part one"))
before = toc()
key(o, Qt.Key_Delete)
check(all(r[1] not in ("Part one", "Chapter 1", "Chapter 2") for r in toc()), f"Del removes it and its children: {toc()}")
m.undo()
settle()
check(toc() == before and shown() == before, "undo brings them back")

# ---- the other bookmarks keep their targets; it all saves
intro = next(r for r in m.doc.get_toc(simple=False) if r[1] == "Intro")
check(round(intro[3]["to"].y) == 300, f"an untouched bookmark keeps its spot on the page: {intro[3]}")
final = toc()
out = os.path.join(tmp, "saved.pdf")
m.save(out)
check(not m.dirty, "saved")
check([r[:3] for r in pymupdf.open(out).get_toc()] == final, "Dahon reads the saved outline")
try:
    import pymupdf as mupdf
    check(mupdf.open(out).get_toc() == final, f"PyMuPDF reads it too: {mupdf.open(out).get_toc()}")
except ImportError:
    print("skip PyMuPDF check (not installed)")

# ---- page edits: deleting a page updates the outline
tab.sidebar.thumbs.setCurrentRow(5)
tab.sidebar.thumbs.delete()
settle()
check(shown() == [r[:3] for r in m.doc.get_toc()], f"after deleting a page the tree shows the document's outline: {shown()}")

# ---- a document without bookmarks: the first one makes the outline
plain = os.path.join(tmp, "plain.pdf")
d2 = pymupdf.open()
for _ in range(3):
    d2.new_page()
d2.save(plain)
win.open_file(plain)
settle()
o2, m2 = win.tab().sidebar.outline, win.model()
check(o2.is_empty() and m2.doc.get_toc() == [], "no outline")
win.view().go_to_page(2)
settle()
win.add_bookmark()
settle()
check(m2.doc.get_toc() == [[1, "Page 3", 3]] and win.tab().sidebar.currentWidget() is win.tab().sidebar.outline_panel,
      f"Ctrl+B makes the first bookmark and shows the Outline tab: {m2.doc.get_toc()}")
o2.closePersistentEditor(o2.currentItem())

# ---- bookmarks other writers make (a web link, a named destination, a FitH view, a red bold one): renaming one
# leaves every other exactly as the file had it
odd = os.path.join(tmp, "odd.pdf")
d3 = pymupdf.open()
for _ in range(3):
    d3.new_page()
d3.save(odd)
with pikepdf.open(odd, allow_overwriting_input=True) as pdf:
    P = [pg.obj for pg in pdf.pages]
    pdf.Root.Names = pikepdf.Dictionary(Dests=pikepdf.Dictionary(Names=pikepdf.Array(
        [pikepdf.String("end"), pikepdf.Array([P[2], pikepdf.Name.Fit])])))
    ents = [pdf.make_indirect(pikepdf.Dictionary(Title=pikepdf.String(t), **kw)) for t, kw in (
        ("Plain", dict(Dest=pikepdf.Array([P[0], pikepdf.Name.XYZ, 72, 700, 0]))),
        ("Web", dict(A=pikepdf.Dictionary(S=pikepdf.Name.URI, URI=pikepdf.String("https://example.com/")))),
        ("Named", dict(Dest=pikepdf.String("end"))),
        ("Wide", dict(Dest=pikepdf.Array([P[1], pikepdf.Name.FitH, 400]))),
        ("Red", dict(Dest=pikepdf.Array([P[1], pikepdf.Name.XYZ, 0, 500, 0]), C=pikepdf.Array([1, 0, 0]), F=2)))]
    root = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Outlines, First=ents[0], Last=ents[-1], Count=5))
    for i, e in enumerate(ents):
        e.Parent = root
        if i:
            e.Prev = ents[i - 1]
        if i < len(ents) - 1:
            e.Next = ents[i + 1]
    pdf.Root.Outlines = root
    pdf.save(odd)


def entries(data):
    """Per bookmark: title and its own keys (target, action, colour, flags), pages as numbers."""
    import io
    with pikepdf.open(io.BytesIO(data) if isinstance(data, bytes) else data) as pdf:
        pages = {pg.obj.objgen: i for i, pg in enumerate(pdf.pages)}

        def plain(x):
            if isinstance(x, pikepdf.Dictionary):
                if x.objgen in pages:
                    return ("page", pages[x.objgen])
                return {k: plain(x[k]) for k in x.keys() if k not in ("/Parent", "/Prev", "/Next", "/First", "/Last", "/Count", "/Title")}
            if isinstance(x, pikepdf.Array):
                return [plain(y) for y in x]
            return str(x) if isinstance(x, (pikepdf.Name, pikepdf.String)) else float(x)
        out, e = [], pdf.Root.Outlines.get("/First")
        while e is not None:
            out.append((str(e.Title), plain(e)))
            e = e.get("/Next")
        return out


before = entries(odd)
win.open_file(odd)
settle()
o3, m3 = win.tab().sidebar.outline, win.model()
o3.findItems("Plain", Qt.MatchExactly)[0].setText(0, "Start")
settle()
after = entries(m3.doc.tobytes())
check([t for t, _ in after] == ["Start", "Web", "Named", "Wide", "Red"], f"renamed: {[t for t, _ in after]}")
check(after[1:] == before[1:], "the other bookmarks keep their web link, named destination, FitH view, colour and "
      "bold: " + str([(a, b) for a, b in zip(before[1:], after[1:]) if a != b]))
check(after[0][1] == before[0][1], "and the renamed one its target")
o3.setCurrentItem(o3.findItems("Web", Qt.MatchExactly)[0])
o3.move_selected(1)                                   # moved below "Named": still the same web link
settle()
after = dict(entries(m3.doc.tobytes()))
check([t for t, _ in entries(m3.doc.tobytes())] == ["Start", "Named", "Web", "Wide", "Red"] and
      after["Web"] == dict(before)["Web"], f"a moved bookmark keeps its action: {after['Web']}")
o3.setCurrentItem(o3.findItems("Red", Qt.MatchExactly)[0])
o3.reader_state = lambda: (2, "")
o3.target_current_page()                              # re-pointed: a new target, the same colour and bold
settle()
after = dict(entries(m3.doc.tobytes()))
check(after["Red"].get("/Dest", [None])[0] == ("page", 2) and after["Red"].get("/C") == [1.0, 0.0, 0.0]
      and after["Red"].get("/F") == 2.0, f"re-pointed, still red and bold: {after['Red']}")
check(after["Wide"] == dict(before)["Wide"] and after["Named"] == dict(before)["Named"], "the others untouched")

for i in range(win.tabs.count()):
    win.tabs.widget(i).model._set_dirty(False)
win.close()

if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL BOOKMARK TESTS PASSED")
