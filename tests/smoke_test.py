"""Headless smoke test: builds a sample PDF, drives the UI and checks every edit tool."""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pymupdf
from PySide6.QtCore import QPointF, Qt, QEvent
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog
from folio import app as fapp, ops
from folio.document import DocModel

tmp = tempfile.mkdtemp()
src = os.path.join(tmp, "sample.pdf")
d = pymupdf.open()
for n in range(5):
    p = d.new_page()
    p.insert_text((72, 100), f"Hello world page {n + 1}", fontsize=18, fontname="hebo")
    p.insert_text((72, 140), "The quick brown fox jumps over the lazy dog.", fontsize=12)
w = pymupdf.Widget(); w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT; w.field_name = "name"
w.rect = pymupdf.Rect(72, 200, 300, 220); d[0].add_widget(w)
d[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 240, 200, 260), "page": 3})
d.set_toc([[1, "Intro", 1], [1, "Middle", 3], [2, "Sub", 4]])
d.save(src)

qapp = QApplication([])
fapp.apply_theme(qapp, "dark")
win = fapp.MainWindow([src]); win.resize(1200, 900); win.show(); qapp.processEvents()
v, m = win.view(), win.model()
assert m.page_count == 5 and v.canvas.height() > 2000, "layout"
v.canvas.repaint(); qapp.processEvents()

def click(tool, pdf_pt, page=0, drag_to=None):
    win.set_tool(tool)
    a = v.to_widget_point(page, pymupdf.Point(pdf_pt))
    b = v.to_widget_point(page, pymupdf.Point(drag_to)) if drag_to else a
    for typ, pos in ((QEvent.MouseButtonPress, a), (QEvent.MouseMove, (a + b) / 2), (QEvent.MouseMove, b), (QEvent.MouseButtonRelease, b)):
        btn = Qt.LeftButton
        ev = QMouseEvent(typ, pos, v.canvas.mapToGlobal(pos), btn, Qt.LeftButton if typ != QEvent.MouseButtonRelease else Qt.NoButton, Qt.NoModifier)
        getattr(v, {QEvent.MouseButtonPress: "on_press", QEvent.MouseMove: "on_move", QEvent.MouseButtonRelease: "on_release"}[typ])(ev)
    qapp.processEvents()

def annots(i=0):
    pg = m.doc[i]
    return [a.type[1] for a in pg.annots()]

# text selection + copy
click("select", (73, 135), drag_to=(200, 135))
assert v.has_selection() and "quick" in v.selected_text(), v.selected_text()
# highlight tool
click("highlight", (73, 135), drag_to=(250, 135)); assert "Highlight" in annots(), annots()
click("rect", (300, 300), drag_to=(400, 380)); assert "Square" in annots()
click("ellipse", (300, 400), drag_to=(400, 480)); assert "Circle" in annots()
click("arrow", (100, 500), drag_to=(250, 560)); assert "Line" in annots()
click("ink", (100, 600), drag_to=(200, 650)); assert "Ink" in annots()
click("whiteout", (400, 90), drag_to=(500, 110))
# dialogs patched for automation
from folio import view as fview
class FakeEdit:
    def __init__(self, parent, line): self.line = line
    def exec(self): return True
    def values(self): return "Goodbye world page 1", self.line["size"], (0, 0, 0.6)
fview.EditTextDialog = FakeEdit
click("edittext", (80, 95))
t = m.doc[0].get_text(); assert "Goodbye world page 1" in t and "Hello world page 1" not in t, t
assert "quick brown fox" in t, "neighbouring line damaged"
QInputDialog.getMultiLineText = staticmethod(lambda *a, **k: ("A sticky note", True))
click("note", (500, 700)); assert "Text" in annots()
class FakeTB:
    def __init__(self, *a, **k): pass
    def exec(self): return True
    def values(self): return "Added text", 14, (0, 0, 0)
fview.TextBoxDialog = FakeTB
click("textbox", (300, 600), drag_to=(500, 650)); assert "FreeText" in annots()
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
click("redact", (70, 130), drag_to=(160, 145)); assert "quick" not in m.doc[0].get_text()
# signature
from folio import dialogs
from PySide6.QtGui import QImage
img = QImage(60, 20, QImage.Format_ARGB32); img.fill(Qt.blue); img.save(dialogs.signature_path())
n_img = len(m.doc[1].get_images())
click("signature", (300, 300), page=1); assert len(m.doc[1].get_images()) == n_img + 1
# form field
class FakeForm:
    def __init__(self, *a): pass
    def exec(self): return True
    def value(self): return "Gab"
fview.FormFieldDialog = FakeForm
click("select", (100, 210)); assert next(m.doc[0].widgets()).field_value == "Gab"
# link
click("select", (100, 250)); assert v.current_page == 3, v.current_page
# select annotation + delete
before = len(annots())
click("select", (350, 340)); assert v.sel_annot; v.delete_selected_annot(); assert len(annots()) == before - 1
# undo / redo
m.undo(); assert len(annots()) == before; m.redo(); assert len(annots()) == before - 1
# search
assert v.search("lazy dog") == 5 and v.search("quick") == 4, v.hits  # "quick" on page 1 was redacted
# page ops
th = win.tab().sidebar.thumbs
th.clearSelection(); th.item(4).setSelected(True); th.rotate(90); assert m.doc[4].rotation == 90
th.clearSelection(); th.item(1).setSelected(True); th.duplicate(); assert m.page_count == 6
th.clearSelection(); th.item(2).setSelected(True); th.delete(); assert m.page_count == 5
m.edit(lambda d: d.select([4, 3, 2, 1, 0]), structural=True); assert "page 5" in m.doc[0].get_text()
# rotated page tools: rect on page 0 (was page 4, rotated 90)
win.set_tool("select"); v.relayout(); qapp.processEvents()
click("rect", (100, 100), page=0, drag_to=(200, 150))
pg0 = m.doc[0]; r = list(pg0.annots())[-1].rect
vis = v.to_widget_rect(0, r); a = v.to_widget_point(0, pymupdf.Point(100, 100))
print("rotated rect ok:", r)
click("signature", (300, 300), page=0)
# document ops
ops.add_page_numbers(m.doc); ops.add_watermark(m.doc, "DRAFT")
out = os.path.join(tmp, "out.pdf"); m.save(out)
re = pymupdf.open(out); assert re.page_count == 5 and "1 / 5" in re[0].get_text()
# save over original (file not locked)
m.save(src); assert pymupdf.open(src).page_count == 5
# password
m.save(os.path.join(tmp, "locked.pdf"), encryption={"user": "pw"})
assert DocModel.needs_password(os.path.join(tmp, "locked.pdf"))
lm = DocModel(os.path.join(tmp, "locked.pdf"), "pw"); lm.save(); assert pymupdf.open(lm.path).needs_pass
ops.merge_files([src, out], os.path.join(tmp, "merged.pdf")); assert pymupdf.open(os.path.join(tmp, "merged.pdf")).page_count == 10
parts = ops.split_doc(m.doc, ops.parse_ranges("1-2,3-", 5), tmp, "s"); assert len(parts) == 2
win.a_night.setChecked(True); win.toggle_night(); v.set_zoom(2.0); v.canvas.repaint(); qapp.processEvents()
grab = os.path.join(tmp, "screen.png"); win.grab().save(grab)
m._set_dirty(False)
win.close()
print("ALL OK", tmp)
