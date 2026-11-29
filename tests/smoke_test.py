"""Headless smoke test: builds a sample PDF, drives the UI like a user and checks every tool."""
import os
os.environ["ISIP_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-isip")   # never record test runs
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pymupdf  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pagbabasa import annots as A, app as fapp, dialogs, ops, view as fview  # noqa: E402
from pagbabasa.document import DocModel  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["PAGBABASA_SETTINGS"] = os.path.join(tmp, "settings.ini")   # leave your own settings alone
src = os.path.join(tmp, "sample.pdf")
d = pymupdf.open()
for n in range(5):
    p = d.new_page()
    p.insert_text((72, 100), f"Hello world page {n + 1}", fontsize=18, fontname="hebo")
    p.insert_text((72, 140), "The quick brown fox jumps over the lazy dog.", fontsize=12)
w = pymupdf.Widget()
w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
w.field_name = "name"
w.rect = pymupdf.Rect(72, 200, 300, 220)
d[0].add_widget(w)
d[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 240, 200, 260), "page": 3})
d.set_toc([[1, "Intro", 1], [1, "Middle", 3], [2, "Sub", 4]])
d.save(src)

qapp = QApplication([])
fapp.apply_theme(qapp, "dark")
win = fapp.MainWindow([src])
win.resize(1300, 950)
win.show()
qapp.processEvents()
v, m = win.view(), win.model()
assert m.page_count == 5 and v.canvas.height() > 2000, "layout"
v.canvas.repaint()
qapp.processEvents()
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)

HANDLERS = {QEvent.MouseButtonPress: "on_press", QEvent.MouseMove: "on_move",
            QEvent.MouseButtonRelease: "on_release", QEvent.MouseButtonDblClick: "on_double_click"}


def mouse(typ, pos, mods=Qt.NoModifier):
    buttons = Qt.NoButton if typ == QEvent.MouseButtonRelease else Qt.LeftButton
    ev = QMouseEvent(typ, pos, v.canvas.mapToGlobal(pos), Qt.LeftButton, buttons, mods)
    getattr(v, HANDLERS[typ])(ev)


def wpt(pt, page=0):
    return v.to_widget_point(page, pymupdf.Point(pt))


def drag(a, b, mods=Qt.NoModifier):
    mouse(QEvent.MouseButtonPress, a)
    for k in range(1, 6):
        mouse(QEvent.MouseMove, a + (b - a) * (k / 5), mods)
    mouse(QEvent.MouseButtonRelease, b)
    qapp.processEvents()


def tool_drag(tool, p0, p1=None, page=0, mods=Qt.NoModifier):
    win.set_tool(tool)
    a = wpt(p0, page)
    drag(a, wpt(p1, page) if p1 else a, mods)


def click(pt, page=0):
    a = wpt(pt, page)
    mouse(QEvent.MouseButtonPress, a)
    mouse(QEvent.MouseButtonRelease, a)
    qapp.processEvents()


def dblclick(pt, page=0):
    a = wpt(pt, page)
    mouse(QEvent.MouseButtonPress, a)
    mouse(QEvent.MouseButtonRelease, a)
    mouse(QEvent.MouseButtonDblClick, a)
    mouse(QEvent.MouseButtonRelease, a)
    qapp.processEvents()


def type_and_finish(text):
    assert v.editor is not None, "inline editor should be open"
    v.editor.setPlainText(text)
    v.editor.finish()
    qapp.processEvents()


def annots(i=0):
    pg = m.doc[i]
    return [a.type[1] for a in pg.annots()]


def ctr(r):
    return pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)


def sel_info():
    return A.info(m.doc[v.sel["page"]], v.sel["xref"])


# ---- reading: selection & markup
tool_drag("select", (73, 135), (200, 135))
assert v.has_selection() and "quick" in v.selected_text(), v.selected_text()
tool_drag("highlight", (73, 135), (250, 135))
assert "Highlight" in annots()

# ---- shapes become selected objects and the tool returns to Select
tool_drag("rect", (300, 300), (400, 380))
assert "Square" in annots() and v.sel and win._current_tool() == "select", "rect selected, back to select"
rect_xref = v.sel["xref"]
assert win.c_fill.isEnabled() and not win.c_text.isEnabled(), "style bar reflects rectangle"

# ---- move by dragging the body
before = sel_info()["rect"]
drag(wpt((350, 340)), wpt((400, 370)))
after = sel_info()["rect"]
assert abs((after.x0 - before.x0) - 50) < 2 and abs((after.y0 - before.y0) - 30) < 2, (before, after)

# ---- resize with the bottom-right handle, Shift keeps aspect
wr = v._sel_wrect()
h = v._handles(wr)[4].center()
drag(h, h + QPointF(60, 10), Qt.ShiftModifier)
r2 = sel_info()["rect"]
assert r2.width > after.width + 30, (after, r2)
assert abs(r2.width / r2.height - after.width / after.height) < 0.08, "aspect kept with Shift"

# ---- restyle from the style bar
win.c_fill._set((0, 0.6, 0))
assert sel_info()["fill"] and abs(sel_info()["fill"][1] - 0.6) < 0.01, sel_info()
win.s_width.setValue(5)
assert abs(sel_info()["width"] - 5) < 0.01
win.s_opacity.setValue(50)
assert abs(sel_info()["opacity"] - 0.5) < 0.01

# ---- duplicate + nudge + delete via keyboard
n0 = len(annots())
v.duplicate_selected()
assert len(annots()) == n0 + 1
dup_rect = sel_info()["rect"]
v.canvas.setFocus()
v.on_key(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.ShiftModifier))
assert abs(sel_info()["rect"].x0 - dup_rect.x0 - 10) < 1.5, "Shift+Right nudges 10pt"
v.on_key(QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier))
assert len(annots()) == n0 and v.sel is None

# ---- other shapes; ink can be moved (recreated with shifted points)
tool_drag("ellipse", (300, 420), (400, 480))
assert "Circle" in annots()
tool_drag("arrow", (100, 500), (250, 560))
assert "Line" in annots()
win.set_tool("ink")
drag(wpt((100, 600)), wpt((200, 650)))
assert "Ink" in annots() and win._current_tool() == "ink", "draw stays active"
win.set_tool("select")
ink_xref = [a.xref for a in m.doc[0].annots() if a.type[1] == "Ink"][0]
v.select_annot(0, ink_xref)
ink_before = sel_info()["rect"]
drag(wpt(ctr(ink_before)), wpt(ctr(ink_before) + (40, 0)))
assert v.sel and abs(sel_info()["rect"].x0 - ink_before.x0 - 40) < 3, "ink moved"

# ---- type straight onto the page
tool_drag("textbox", (300, 650))
type_and_finish("Typed on the page")
assert "FreeText" in annots() and v.sel and win._current_tool() == "select"
assert "Typed on the page" in sel_info()["content"]
win.s_size.setValue(24)
assert abs(sel_info()["fontsize"] - 24) < 0.1, sel_info()
win.c_text._set((0, 0, 1))
assert sel_info()["text_color"] == (0.0, 0.0, 1.0), sel_info()["text_color"]
# double-click to edit it again
tb_rect = sel_info()["rect"]
v.select_annot(None)
dblclick(ctr(tb_rect))
type_and_finish("Edited again")
assert sel_info()["content"] == "Edited again"


def pick_font(name):
    win.f_font.setCurrentIndex(win.f_font.findData(name))
    win._style_changed("font")
    qapp.processEvents()


# ---- fonts: change the selected text box
pick_font("Courier")
assert sel_info()["font"] == "Courier", sel_info()["font"]
win.b_bold.setChecked(True)
win.b_italic.setChecked(True)
assert sel_info()["bold"] and sel_info()["italic"]
pick_font("Arial")  # installed font -> text boxes fall back to nearest built-in
assert sel_info()["font"] == "Helvetica" and sel_info()["content"] == "Edited again"
# style bar keeps the editor open while you use it
assert fview.InlineEditor.keep_alive(win.f_font) and not fview.InlineEditor.keep_alive(win.search)
# fonts while typing a new box
v.select_annot(None)
tool_drag("textbox", (300, 760))
pick_font("Times")
win.b_bold.setChecked(False)
win.b_italic.setChecked(False)
win.s_size.setValue(20)
assert v.editor is not None and v.editor.spec["font"] == "Times" and v.editor.spec["size"] == 20
type_and_finish("Serif heading")
assert sel_info()["font"] == "Times" and sel_info()["fontsize"] == 20 and not sel_info()["bold"]

# ---- sticky note typed inline
tool_drag("note", (520, 720))
type_and_finish("A sticky note")
assert "Text" in annots()

# ---- edit the PDF's own text in place
tool_drag("edittext", (80, 95))
assert v.editor is not None and "Hello world page 1" in v.editor.toPlainText()
type_and_finish("Goodbye world page 1")
t = m.doc[0].get_text()
assert "Goodbye world page 1" in t and "Hello world page 1" not in t, t
assert "quick brown fox" in t, "neighbouring line damaged"
# edit page text in an installed font (embedded into the PDF)
from pagbabasa import fonts as F  # noqa: E402
sysfont = next((f for f in ("Georgia", "DejaVu Serif", "Liberation Serif") if f in F.system_fonts()), None)
if sysfont:
    tool_drag("edittext", (80, 95))
    pick_font(sysfont)
    win.b_bold.setChecked(True)
    assert v.editor.spec["font"] == sysfont and v.editor.spec["bold"]
    type_and_finish("Goodbye world page 1")
    used = [f[3] for f in m.doc[0].get_fonts()]
    assert any(sysfont.split()[0] in u for u in used), used
    assert "Goodbye world page 1" in m.doc[0].get_text()
# Esc cancels
tool_drag("edittext", (80, 95))
v.editor.finish(cancel=True)
assert "Goodbye world page 1" in m.doc[0].get_text()

# ---- whiteout & redact
tool_drag("whiteout", (400, 90), (500, 110))
tool_drag("redact", (70, 130), (160, 145))
assert "quick" not in m.doc[0].get_text()

# ---- signature is a movable, resizable object
img = QImage(60, 20, QImage.Format_ARGB32)
img.fill(Qt.blue)
img.save(dialogs.signature_path())
tool_drag("signature", (300, 300), page=1)
assert "Stamp" in annots(1) and v.sel and v.sel["page"] == 1
sig = sel_info()["rect"]
drag(wpt(ctr(sig), 1), wpt(ctr(sig) + (0, 100), 1))
assert abs(sel_info()["rect"].y0 - sig.y0 - 100) < 2, "signature moved"

# ---- form field typed inline
win.set_tool("select")
click((100, 210))
type_and_finish("Gab")
assert next(m.doc[0].widgets()).field_value == "Gab"

# ---- link
click((100, 250))
assert v.current_page == 3, v.current_page

# ---- undo / redo
cnt = len(annots(1))
m.undo()
m.undo()
m.undo()  # form fill, signature move, signature placement
assert len(annots(1)) == cnt - 1
m.redo()
assert len(annots(1)) == cnt

# ---- search
assert v.search("lazy dog") == 5 and v.search("quick") == 4, v.hits

# ---- page operations
th = win.tab().sidebar.thumbs
th.clearSelection(); th.item(4).setSelected(True); th.rotate(90)
assert m.doc[4].rotation == 90
th.clearSelection(); th.item(1).setSelected(True); th.duplicate()
assert m.page_count == 6
th.clearSelection(); th.item(2).setSelected(True); th.delete()
assert m.page_count == 5
m.edit(lambda dd: dd.select([4, 3, 2, 1, 0]), structural=True)
assert "page 5" in m.doc[0].get_text()

# ---- tools on a rotated page
v.relayout(); qapp.processEvents()
tool_drag("rect", (100, 100), (200, 150), page=0)
r = sel_info()["rect"]
drag(wpt(ctr(r)), wpt(ctr(r)) + QPointF(30, 0))
r_after = sel_info()["rect"]
assert abs(r_after.width - r.width) < 2, "move on rotated page keeps size"
tool_drag("signature", (300, 300), page=0)
tool_drag("textbox", (300, 400), page=0)
type_and_finish("rotated")

# ---- document ops
ops.add_page_numbers(m.doc)
ops.add_watermark(m.doc, "DRAFT")
out = os.path.join(tmp, "out.pdf")
m.save(out)
re = pymupdf.open(out)
assert re.page_count == 5 and "1 / 5" in re[0].get_text()
m.save(src)
assert pymupdf.open(src).page_count == 5
m.save(os.path.join(tmp, "locked.pdf"), encryption={"user": "pw"})
assert DocModel.needs_password(os.path.join(tmp, "locked.pdf"))
lm = DocModel(os.path.join(tmp, "locked.pdf"), "pw")
lm.save()
assert pymupdf.open(lm.path).needs_pass
ops.merge_files([src, out], os.path.join(tmp, "merged.pdf"))
assert pymupdf.open(os.path.join(tmp, "merged.pdf")).page_count == 10
assert len(ops.split_doc(m.doc, ops.parse_ranges("1-2,3-", 5), tmp, "s")) == 2

# ---- saving never renumbers the open document (the selection's xref must stay valid)
g = pymupdf.open()
gp = g.new_page()
ga = [gp.add_rect_annot(pymupdf.Rect(10 + 40 * k, 10, 40 + 40 * k, 40)) for k in range(3)]
gp.delete_annot(ga[1])                      # leaves a gap that garbage collection would close
gpath = os.path.join(tmp, "gap.pdf")
g.save(gpath)
gm = DocModel(gpath)
xrefs = [a.xref for a in gm.doc[0].annots()]
gm.edit(lambda doc: A.move(doc[0], xrefs[-1], 5, 5), pages=[0])
gm.save()
assert [a.xref for a in gm.doc[0].annots()] == xrefs, "save renumbered the open document"
gm.save(os.path.join(tmp, "gap2.pdf"))
assert [a.xref for a in gm.doc[0].annots()] == xrefs and pymupdf.open(gpath)[0].annot_xrefs()

# ---- a failed save while closing keeps the window open (changes aren't lost)
from PySide6.QtWidgets import QFileDialog, QInputDialog  # noqa: E402
errors = []
real_question, real_critical = QMessageBox.question, QMessageBox.critical
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Save)
QMessageBox.critical = staticmethod(lambda *a, **k: errors.append(a[2]))
m._set_dirty(True)
m.save = lambda path=None, **k: (_ for _ in ()).throw(PermissionError("file is open in another app"))
assert not win.close() and win.isVisible() and win.tabs.count() >= 1 and errors, "close lost unsaved changes"
del m.save
QMessageBox.critical = real_critical

# ---- converted documents (images, EPUB…) ask where to save instead of writing <name>.pdf silently
png = os.path.join(tmp, "scan.png")
QImage(200, 280, QImage.Format_RGB32).save(png)
win.open_file(png)
assert win.model().converted and win.model().dirty
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))   # user cancels the dialog
assert win.save() is False and not os.path.exists(os.path.join(tmp, "scan.pdf"))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Discard)
win.close_tab(win.tabs.currentIndex())

# ---- hidden sidebar stays hidden for documents opened later
win.a_sidebar.setChecked(False)
win.toggle_sidebar()
asked = []
answers = iter([("wrong", True), ("pw", True)])
QInputDialog.getText = staticmethod(lambda *a, **k: (asked.append(a[2]), next(answers))[1])
gm.save(os.path.join(tmp, "locked2.pdf"), encryption={"user": "pw"})
win.open_file(os.path.join(tmp, "locked2.pdf"))   # ---- a wrong password asks again
assert len(asked) == 2 and "Wrong password" in asked[1] and win.model().password == "pw"
assert win.tab().sidebar.isHidden()
win.close_tab(win.tabs.currentIndex())
win.a_sidebar.setChecked(True)
win.toggle_sidebar()
QMessageBox.question = real_question
assert dialogs._legacy_config_dir().replace("\\", "/").rstrip("/").endswith("Folio/Folio")
assert win.tabs.currentWidget().model is m

v.set_zoom(1.3)
v.go_to_page(1)
win.set_tool("select")
v.canvas.repaint()
qapp.processEvents()
win.grab().save(os.path.join(tmp, "screen.png"))
m._set_dirty(False)
win.close()
print("ALL OK", tmp)
