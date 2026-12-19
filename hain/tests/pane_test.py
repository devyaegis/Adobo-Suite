"""Hain's reference pane on Dahon: pages show, passages are highlighted where the words are (rotated pages
too), selecting text by dragging gives the words, and page changes are reported.
Run from the hain folder (QT_QPA_PLATFORM=offscreen works):  python tests/pane_test.py [screenshot.png]
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "dahon", "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import dahon as pymupdf  # noqa: E402 - only to make the test PDF and check the rotation maths
from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from hain.desktop.pdfview import PdfView  # noqa: E402
from hain.desktop.viewer import SourcePane  # noqa: E402

app = QApplication.instance() or QApplication([])
tmp = tempfile.mkdtemp()
path = os.path.join(tmp, "ref.pdf")
doc = pymupdf.open()
for n, rot in enumerate((0, 90, 180, 270, 0)):
    page = doc.new_page(width=420, height=600)
    page.insert_text((50, 100), f"Page {n + 1}: urban heat islands raise night-time temperatures", fontsize=10)
    page.insert_text((50, 130), "and public health agencies track heat admissions", fontsize=10)
    page.set_rotation(rot)
doc.save(path)

# 1. word rectangles land where PyMuPDF says they are on the page as shown
m = pymupdf.open(path)
v = PdfView(path)
for i in range(m.page_count):
    for w in v.model.words(i)[:5]:
        want = pymupdf.Rect(w[:4]) * m[i].rotation_matrix
        got = v.model.shown_rect(i, w)
        err = max(abs(want.x0 - got.left()), abs(want.y0 - got.top()), abs(want.x1 - got.right()),
                  abs(want.y1 - got.bottom()))
        assert err < 0.01, (i, m[i].rotation, w[4], want, got)
print("rotated pages: highlight positions match PyMuPDF's")


class Target:                                  # what Hain's research code hands the pane
    def __init__(self, pdf, page, rects):
        self.pdf, self.page, self.rects, self.title, self.score = pdf, page, rects, "Ref", 1.0

    def describe(self):
        return f"p. {self.page + 1}"


# 2. Hain's flow: open at a passage, it's highlighted, select some words, quote them
pane = SourcePane()
pane.resize(520, 800)
pane.show()
app.processEvents()
words = v.model.words(2)
hit = [w for w in words if w[4] == "heat"][0]
pane.show_target(Target(path, 2, [(2, hit[:4])]))
app.processEvents()
view = pane.view()
assert view.current_page == 2 and view.hits and view.hits[0][0] == 2, (view.current_page, view.hits)
assert "p." in pane.page_lbl.text() and "of 5" in pane.page_lbl.text(), pane.page_lbl.text()
quotes = []
pane.insert_quote.connect(lambda t, p, i: quotes.append((t, i)))
# drag from the first to the fourth word of page 1 (unrotated)
view.go_to_page(0)
app.processEvents()
w0, w3 = view.model.words(0)[0], view.model.words(0)[3]
r, s = view._rects[0], view._scale()
pt = lambda w: QPointF(r.left() + (w[0] + w[2]) / 2 * s, r.top() + (w[1] + w[3]) / 2 * s)
view._press(pt(w0))
view._drag(pt(w3))
view._release()
assert view.has_selection() and view.sel_page == 0
assert view.selected_text() == " ".join(w[4] for w in view.model.words(0)[:4]), view.selected_text()
assert pane.b_quote.isEnabled()
pane._quote()
assert quotes and quotes[0] == (view.selected_text(), 0), quotes
print("quote from a selection:", quotes[0][0])

# 3. scrolling reports the page; the pane draws without errors
view.go_to_page(4)
app.processEvents()
assert view.current_page == 4
img = pane.grab()
assert not img.isNull()
view.go_to_page(2, hit[:4])
app.processEvents()
# the highlighted passage is in the visible part of the pane, not just "page 3" in the numbers
r, s = view._rects[2], view._scale()
hit_y = r.top() + view.model.shown_rect(2, hit[:4]).center().y() * s
top = -view.canvas.y()
assert top <= hit_y <= top + view.viewport().height(), (top, hit_y, view.viewport().height())
if len(sys.argv) > 1:
    pane.grab().save(sys.argv[1])
print("ALL PANE TESTS PASSED")
