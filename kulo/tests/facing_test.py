"""Two-page layouts: Single page / Two pages (facing) / Two pages with cover. Checks the layout, fit width and fit
page, page navigation by spread, hit-testing, search, text selection, markup and shapes on the right-hand page,
thumbnails, the View menu and status-bar control, and that the choice is remembered. Plain script (no pytest)."""
import os
os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dahon as pymupdf  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kulo import app as fapp, view as fview  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["KULO_SETTINGS"] = os.path.join(tmp, "settings.ini")
src = os.path.join(tmp, "book.pdf")
d = pymupdf.open()
for n in range(7):
    p = d.new_page()
    p.insert_text((72, 100), f"Heading {n + 1}", fontsize=18, fontname="hebo")
    p.insert_text((72, 140), f"Alpha bravo{n + 1} charlie delta echo.", fontsize=12)
d.save(src)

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
v, m = win.view(), win.model()
GAP = fview.GAP


def settle():
    for _ in range(4):
        qapp.processEvents()


def rect(i) -> QRectF:
    return v._pages[i]["rect"]


HANDLERS = {QEvent.MouseButtonPress: "on_press", QEvent.MouseMove: "on_move",
            QEvent.MouseButtonRelease: "on_release"}


def mouse(typ, pos):
    buttons = Qt.NoButton if typ == QEvent.MouseButtonRelease else Qt.LeftButton
    getattr(v, HANDLERS[typ])(QMouseEvent(typ, pos, v.canvas.mapToGlobal(pos), Qt.LeftButton, buttons, Qt.NoModifier))


def tool_drag(tool, p0, p1, page):
    win.set_tool(tool)
    a, b = v.to_widget_point(page, pymupdf.Point(p0)), v.to_widget_point(page, pymupdf.Point(p1))
    mouse(QEvent.MouseButtonPress, a)
    for k in range(1, 6):
        mouse(QEvent.MouseMove, a + (b - a) * (k / 5))
    mouse(QEvent.MouseButtonRelease, b)
    settle()


# ---- single page is the default and lays out as before (one column, centred)
check(v.page_layout == "single" and win.a_layouts["single"].isChecked(), "single page by default")
single = [QRectF(rect(i)) for i in range(m.page_count)]
check(all(abs(r.center().x() - single[0].center().x()) < 0.01 for r in single), "single: one centred column")
check(all(single[i + 1].top() > single[i].bottom() for i in range(len(single) - 1)), "single: stacked")
z_single = v.zoom

# ---- two pages (facing): 1|2, 3|4, ...; fit width fits the spread
win.set_page_layout("facing")
settle()
check(v.page_layout == "facing" and win.a_layouts["facing"].isChecked(), "facing: chosen, menu shows it")
check("Two Pages" in win.layout_button.toolTip(), f"status-bar control shows it: {win.layout_button.toolTip()}")
check(v._rows[:2] == [[0, 1], [2, 3]] and v._rows[-1] == [6], f"facing rows {v._rows}")
check(rect(0).top() == rect(1).top() and rect(0).right() < rect(1).left(), "facing: 1 left of 2, same row")
check(abs((rect(1).left() - rect(0).right()) - GAP) < 0.6, "facing: a gap at the spine")
check(rect(2).top() > rect(0).bottom(), "facing: next spread below")
check(abs(rect(6).left() - rect(0).left()) < 0.01, "facing: a lone last page sits on the left")
check(v.zoom < z_single * 0.6, f"fit width fits the spread ({v.zoom:.3f} vs {z_single:.3f})")
check(v.canvas.width() <= v.viewport().width() and not v.horizontalScrollBar().isVisible(),
      "fit width: no horizontal scrolling")
check(rect(0).left() >= GAP - 1 and rect(1).right() <= v.canvas.width() - GAP + 1, "fit width: the spread fits")

# fit page: the whole spread in view
v.set_zoom(0, "page")
settle()
check(rect(0).height() <= v.viewport().height() - 2 * GAP + 1 and rect(1).right() <= v.viewport().width(),
      "fit page fits the spread")
v.set_zoom(0, "width")
settle()

# ---- navigation goes by spread
v.go_to_page(0)
settle()
v.next_page()
settle()
check(v.current_page == 2, f"next page goes to the next spread: {v.current_page}")
v.next_page()
v.prev_page()
settle()
check(v.current_page == 2, f"previous spread: {v.current_page}")
seen = []
v.page_changed.connect(seen.append)
v.go_to_page(3)                     # the right page of a spread stays current
settle()
check(v.current_page == 3 and win.page_spin.value() == 4, f"go to page 4: {v.current_page}, spin {win.page_spin.value()}")
check(v.verticalScrollBar().value() <= rect(3).top(), "page 4's spread is in view")
v.verticalScrollBar().setValue(v.verticalScrollBar().value() + 3)
settle()
check(v.current_page == 3, "scrolling within the spread keeps page 4 current")


# zoomed in, a right page past the viewport's edge is scrolled to, sideways too, and a left page back again
def across(i):
    x, vw = v.horizontalScrollBar().value(), v.viewport().width()
    return rect(i).left() >= x and rect(i).right() <= x + vw


v.set_zoom(1.2)                     # a page fits across the view, the spread doesn't
settle()
v.go_to_page(2)
settle()
check(v.horizontalScrollBar().maximum() > 0 and across(2) and not across(3),
      "zoomed in: the left page is in view, the right one off to the side")
v.go_to_page(3)
settle()
check(v.current_page == 3 and across(3), f"go to the right page scrolls across to it ({v.horizontalScrollBar().value()})")
v.go_to_page(4)
settle()
check(across(4), "and to the next left page, back across")
v.set_zoom(0, "width")
settle()

# ---- hit-testing: the right page is found by x
mid_y = rect(2).center().y()
check(v.page_at(QPointF(rect(3).center().x(), mid_y)) == 3, "page_at: right page")
check(v.page_at(QPointF(rect(2).center().x(), mid_y)) == 2, "page_at: left page")
check(v.page_at(QPointF(rect(3).right() + 5, rect(3).bottom() + GAP / 2), nearest=True) == 3,
      "page_at nearest: below the right page is the right page")
check(v._visible_pages(QRectF(0, rect(2).top() + 10, v.canvas.width(), 50)) == [2, 3],
      "visible pages: both pages of a spread")

# ---- painting: both pages drawn, the spine shows the desk
v.go_to_page(2)
settle()
img = QImage(v.canvas.size(), QImage.Format_RGB32)
v.canvas.render(img)
for i in (2, 3):
    c = QColor(img.pixel(int(rect(i).left() + 20), int(rect(i).top() + 20)))
    check(c.lightness() > 240, f"page {i + 1} is drawn ({c.name()})")
spine = QColor(img.pixel(int((rect(2).right() + rect(3).left()) / 2), int(rect(2).center().y())))
check(spine.lightness() < 240, f"the spine is the desk colour ({spine.name()})")

# ---- search: a hit on a right page is shown and highlighted there
v.search("bravo4")
for _ in range(50):
    qapp.processEvents()
check(len(v.hits) == 1 and v.hits[0][0] == 3, f"search found it on page 4: {[h[0] for h in v.hits]}")
v.go_to_page(0)
settle()
v.go_to_hit(0)
settle()
hr = v.to_widget_rect(3, v.hits[0][1])
view_rect = QRectF(v.horizontalScrollBar().value(), v.verticalScrollBar().value(), v.viewport().width(),
                   v.viewport().height())
check(view_rect.contains(hr), "search hit on the right page is in view")
v.clear_search()

# ---- selection, markup and shapes on a right page land on that page
tool_drag("select", (73, 135), (200, 135), 3)
check(v.has_selection() and v.sel_page == 3 and "bravo4" in v.selected_text(), f"select on page 4: {v.selected_text()!r}")
tool_drag("highlight", (73, 135), (250, 135), 3)
check([a.type[1] for a in m.doc[3].annots()] == ["Highlight"] and not list(m.doc[2].annots()), "highlight on page 4")
check("bravo4" in m.doc[3].get_textbox(next(iter(m.doc[3].annots())).rect), "highlight covers the selected words")
tool_drag("rect", (300, 300), (400, 380), 3)
sq = [a for a in m.doc[3].annots() if a.type[1] == "Square"]
check(len(sq) == 1 and abs(sq[0].rect.x0 - 300) < 4 and abs(sq[0].rect.y1 - 380) < 4, "rectangle on page 4, in place")
tool_drag("rect", (100, 300), (200, 380), 2)
check(any(a.type[1] == "Square" for a in m.doc[2].annots()), "rectangle on the left page (3)")
win.set_tool("select")

# ---- thumbnails follow and lead
th = win.tab().sidebar.thumbs
v.go_to_page(5)
settle()
check(th.currentRow() == 5, f"thumbnails follow: {th.currentRow()}")
th.page_clicked.emit(4)
settle()
check(v.current_page == 4 and v.verticalScrollBar().value() <= rect(4).top(), "a thumbnail click goes to its spread")

# ---- with cover: page 1 alone on the right, then 2|3, 4|5, ...
win.a_layouts["cover"].trigger()
settle()
check(v.page_layout == "cover", "cover: chosen from the View menu action")
check(v._rows[:3] == [[0], [1, 2], [3, 4]], f"cover rows {v._rows}")
check(rect(0).left() > rect(1).right() - 1 and abs(rect(0).left() - rect(2).left()) < 0.01,
      "cover: the first page sits on the right, like a book")
check(rect(1).top() == rect(2).top(), "cover: 2|3 share a row")
check(v.current_page == 4, f"switching layouts keeps the page: {v.current_page}")
v.go_to_page(0)
v.next_page()
settle()
check(v.current_page == 1, "cover: next after the cover is the 2|3 spread")
v.go_to_page(6)                                           # the right page of the last spread (6|7)
settle()
y0 = v.verticalScrollBar().value()
v.next_page()
settle()
check(v.current_page == 6 and v.verticalScrollBar().value() == y0,
      f"next page on the last spread's right page stays there: {v.current_page}")
win.layout_button.menu().actions()[0].trigger()           # back to single page from the status bar
settle()
check(v.page_layout == "single", "single again, from the status-bar menu")
check(all(abs(rect(i).left() - single[i].left()) < 0.01 and abs(rect(i).width() - single[i].width()) < 0.01
          for i in range(m.page_count)), "single page lays out exactly as before")

# ---- remembered (globally: Kulo keeps no per-document state) and used by new windows
win.set_page_layout("cover")
settle()
m._set_dirty(False)
win.close()
win2 = fapp.MainWindow([src])
win2.resize(1300, 900)
win2.show()
qapp.processEvents()
check(win2.view().page_layout == "cover" and win2.a_layouts["cover"].isChecked(), "the layout is remembered")
win2.model()._set_dirty(False)
win2.close()

if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL FACING TESTS PASSED")
