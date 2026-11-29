"""Background rendering + per-page invalidation + snapshot undo, end to end (headless).

Forces background rendering on a small generated PDF (PAGBABASA_SLOW_MS=0), then checks that pages
rendered by worker processes are pixel-identical to in-process renders, that edits/undo/redo redraw
only the touched page, that zoom/night/rotation stay correct, that a crashed worker is survived,
that closing the document stops the workers, that nothing is written to disk, and that
password-protected PDFs work.
"""
import os
os.environ["ISIP_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-isip")   # never record test runs
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["PAGBABASA_SLOW_MS"] = "0"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pymupdf  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from PySide6.QtCore import QSettings  # noqa: E402

from pagbabasa import app as fapp  # noqa: E402
from pagbabasa import render  # noqa: E402
from pagbabasa.document import DocModel  # noqa: E402
from pagbabasa.view import DocView  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["PAGBABASA_SETTINGS"] = os.path.join(tmp, "settings.ini")   # leave your own settings alone
TEMP_BEFORE = {f for f in os.listdir(tempfile.gettempdir()) if f.startswith("folio-render-")}
src = os.path.join(tmp, "doc.pdf")
d = pymupdf.open()
for n in range(30):
    p = d.new_page(width=420, height=595)
    p.insert_text((50, 80), f"Page {n + 1}", fontsize=28)
    p.insert_textbox(pymupdf.Rect(50, 110, 370, 540),
                     ("Frequency is freedom. Transit networks connect people to places. " * 12), fontsize=11)
    p.draw_rect(pymupdf.Rect(300, 40, 380, 70), color=(0.2, 0.4, 0.9), fill=(0.8, 0.9, 1))
d.save(src)

qapp = QApplication([])
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
win = fapp.MainWindow([src])
win.resize(1100, 900)
win.show()
v, m = win.view(), win.model()
r = m.renderer


def spin(cond, secs=30):
    t = time.time()
    while not cond():
        qapp.processEvents()
        time.sleep(0.01)
        if time.time() - t > secs:
            raise AssertionError("timeout")
    for _ in range(5):
        qapp.processEvents()


def fresh(i):
    hit = v._cache.get(i)
    return bool(hit and hit[0] == v._key(i))


def as_rgb(img: QImage) -> bytes:
    img = img.convertToFormat(QImage.Format_RGB888)
    return bytes(img.constBits())[: img.sizeInBytes()]


def direct(i, rotate_doc=None):
    """Reference: page rendered in-process exactly like DocView does."""
    s = v.scale * v.devicePixelRatioF()
    pix = (rotate_doc or m.doc)[i].get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False, annots=True)
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
    if v.night:
        img.invertPixels()
    return img


def same(i):
    a = v._cache[i][1].toImage()
    b = direct(i)
    return a.size() == b.size() and as_rgb(a) == as_rgb(b)


# 1) background rendering switches on and delivers pixel-identical pages
spin(lambda: r.active)
spin(lambda: fresh(0) and fresh(1))
assert r.workers and all(not w.dead for w in r.workers), "workers running"
assert same(1), "worker render differs from in-process render"
print("async render ok, workers:", len(r.workers))

# 2) scrolling: pages arrive; the UI never blocks long
gaps, last = [], [time.perf_counter()]
hb = QTimer()
hb.timeout.connect(lambda: (gaps.append(time.perf_counter() - last[0]), last.__setitem__(0, time.perf_counter())))
hb.start(15)
for i in range(0, 25, 2):
    v.go_to_page(i)
    spin(lambda: True, 1)
    time.sleep(0.03)
spin(lambda: fresh(24))
hb.stop()
print(f"scroll: worst UI gap {max(gaps) * 1000:.0f} ms")
assert max(gaps) < 0.5, max(gaps)

# 3) an edit redraws only its page (workers get the new state); neighbours keep their cached render
v.go_to_page(10)
spin(lambda: fresh(10) and fresh(11))
before_11 = v._cache[11]
ver = r.version
m.edit(lambda doc: doc[10].add_highlight_annot(doc[10].search_for("Frequency is freedom")[:1]), pages=[10])
# page edit: no serialising now; the page is held until the user pauses, and never rendered from old data
assert m.last_pages == frozenset({10}) and r.version == ver and r.is_held(10) and not r.is_clean(10)
v.canvas.repaint()
spin(lambda: fresh(10))
assert r.version == ver + 1 and not r.held
assert v._cache[11] is before_11, "neighbour page was re-rendered"
assert same(10), "edited page doesn't show the edit"
with_hl = as_rgb(v._cache[10][1].toImage())
print("edit ok: only the edited page re-rendered")

# 4) undo / redo restore the page (doc object is replaced; nothing else re-renders)
m.undo()
assert not m.last_structural and m.last_pages == frozenset({10})
v.canvas.repaint()
spin(lambda: fresh(10))
assert same(10) and as_rgb(v._cache[10][1].toImage()) != with_hl
assert len(list(m.doc[10].annots())) == 0
m.redo()
v.canvas.repaint()
spin(lambda: fresh(10))
assert same(10) and len(list(m.doc[10].annots())) == 1
assert v._cache[11] is before_11
print("undo/redo ok")

# 3b) pages queued when an unrelated edit happens must still arrive (requests dropped -> asked again)
v.set_zoom(v.zoom * 1.1)          # every page needs a new render now
v.go_to_page(20)
v.canvas.repaint()
assert any(i in v._requested for i in (19, 20, 21, 22, 23)), "expected queued renders"
m.edit(lambda doc: doc[0].add_highlight_annot(doc[0].search_for("Frequency is freedom")[:1]), pages=[0])
for _ in range(3):
    v.canvas.repaint()
    spin(lambda: True, 0.2)
spin(lambda: fresh(20) and fresh(21), 20)
print("queued pages survive an unrelated edit")

# 3c) thumbnails in view after an edit still get drawn
tl = win.tab().sidebar.thumbs
tl.scrollToBottom()
tl._render_some()
m.edit(lambda doc: doc[1].add_highlight_annot(doc[1].search_for("Frequency is freedom")[:1]), pages=[1])
tl._timer.start(0)
spin(lambda: all(not tl.item(i).icon().isNull() for i in tl._visible_rows()), 20)
print("thumbnails survive an edit")
v.go_to_page(10)

# 4b) direct manipulation on a heavy document: every edit shows at once (a preview made from a worker's
#     base image + the changed objects drawn by MuPDF), and the preview matches the exact page
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from pagbabasa import annots as A  # noqa: E402
from pagbabasa import ops as O  # noqa: E402
P = 15
v.go_to_page(P)
v.canvas.repaint()
spin(lambda: fresh(P))
box = m.edit(lambda d: d[P].add_rect_annot(pymupdf.Rect(80, 300, 200, 380)).xref, pages=[P])
tb = m.edit(lambda d: A.add_text_box(d[P], pymupdf.Point(80, 450), "Margin note", dict(v.style, fontsize=12.0)),
            pages=[P])
v.canvas.repaint()
spin(lambda: fresh(P) and not r.held)
HANDLERS = {QEvent.MouseButtonPress: "on_press", QEvent.MouseMove: "on_move",
            QEvent.MouseButtonRelease: "on_release"}


def mouse(typ, pos):
    buttons = Qt.NoButton if typ == QEvent.MouseButtonRelease else Qt.LeftButton
    getattr(v, HANDLERS[typ])(QMouseEvent(typ, pos, v.canvas.mapToGlobal(pos), Qt.LeftButton, buttons,
                                          Qt.NoModifier))


def shown_now():
    """The edit's result must be on screen immediately: a preview for the current page version."""
    c = v._preview.get(P)
    assert c is not None and c["pv"] == m.page_version(P), "no preview right after the edit"
    return c["pm"].toImage()


def matches_exact(img, label, tol=0.003):
    """After the exact page arrives, the preview that was shown must look the same."""
    v.canvas.repaint()
    spin(lambda: fresh(P), 20)
    assert same(P), f"{label}: exact page differs from in-process render"
    ex = v._cache[P][1].toImage().convertToFormat(QImage.Format_RGB888)
    pv = img.convertToFormat(QImage.Format_RGB888)
    if pv.size() != ex.size():
        pv = pv.scaled(ex.size())
    a_, b_ = bytes(pv.constBits()), bytes(ex.constBits())
    bad = sum(1 for k in range(0, len(a_), 3) if max(abs(a_[k] - b_[k]), abs(a_[k + 1] - b_[k + 1]),
                                                     abs(a_[k + 2] - b_[k + 2])) > 48)
    frac = bad / (len(a_) // 3)
    assert frac < tol, f"{label}: preview differs from exact page ({frac:.2%} of pixels)"
    print(f"  {label}: preview shown at once, {frac:.3%} of pixels differ from the exact page")


def drag(xref, dx, dy, wait_bg=True):
    rr = v._annot_rect(P, xref)
    pt = v.to_widget_point(P, pymupdf.Point((rr.x0 + rr.x1) / 2, (rr.y0 + rr.y1) / 2))
    win.set_tool("select")
    mouse(QEvent.MouseButtonPress, pt)
    if wait_bg:
        spin(lambda: v._cached_without(P, xref) is not None)
    for k in range(1, 11):
        mouse(QEvent.MouseMove, pt + QPointF(dx * k / 10, dy * k / 10))
    if wait_bg:
        assert P in v._bg and P not in v._bg_wait, "drag should use the worker's background"
    t0 = time.perf_counter()
    mouse(QEvent.MouseButtonRelease, pt + QPointF(dx, dy))
    return time.perf_counter() - t0


print("direct manipulation (heavy document):")
took = drag(box, 90, 40)
img = shown_now()
matches_exact(img, f"move a box (release {took * 1000:.0f} ms)")

# move it, then immediately move it again (its page is still held): still shown at once
cur = v.sel["xref"]
drag(cur, 40, 0)
img1 = shown_now()
assert r.is_held(P)
drag(v.sel["xref"], 0, 50, wait_bg=False)   # already drawn on top of the base: no new background needed
img2 = shown_now()
matches_exact(img2, "move the same box twice quickly")

# a highlight
def add_hl(d):
    page = d[P]
    O.add_markup(page, "highlight", page.search_for("Transit networks")[:1], (1.0, 0.85, 0.1))
v._edit_page(P, add_hl)
matches_exact(shown_now(), "add a highlight")

# night mode: previews are inverted like the page (highlights blend with "screen" instead of "multiply")
v.set_night(True)
v.canvas.repaint()
spin(lambda: fresh(P) and not r.held, 20)
def add_hl2(d):
    page = d[P]
    O.add_markup(page, "highlight", page.search_for("Frequency is freedom")[1:2], (1.0, 0.85, 0.1))
v._edit_page(P, add_hl2)
matches_exact(shown_now(), "add a highlight in night mode")
drag(v.sel["xref"], -20, 20)
matches_exact(shown_now(), "move a box in night mode")
v.set_night(False)
v.canvas.repaint()
spin(lambda: fresh(P) and not r.held, 20)

# change colour of the selected box
v.select_annot(P, v.sel["xref"])
spin(lambda: v._cached_without(P, v.sel["xref"]) is not None)
v.restyle_selected(stroke=(0.1, 0.6, 0.2))
matches_exact(shown_now(), "recolour a box")

# undo straight after a drop: the post-move preview must not be shown for the pre-move page
drag(v.sel["xref"], 30, 30)
assert P in v._preview
m.undo()
assert v._valid_preview(P, False) is None
spin(lambda: fresh(P), 20)
assert same(P)
print("  undo right after a drop: ok")

# a failing edit leaves no preview behind
real = A.transform
A.transform = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    drag(v.sel["xref"] if v.sel else box, 20, 0, wait_bg=False)
finally:
    A.transform = real
assert P not in v._preview, "preview left after a failed edit"
print("  failed edit leaves no preview: ok")

# overlapping objects: recolouring the lower one keeps the upper one on top in the preview
v.canvas.repaint()
spin(lambda: fresh(P) and not r.held, 20)
def two_boxes(d):
    page = d[P]
    lo = page.add_rect_annot(pymupdf.Rect(220, 120, 320, 220))
    lo.set_colors(stroke=(0, 0, 1), fill=(0.6, 0.8, 1.0))
    lo.update()
    hi = page.add_rect_annot(pymupdf.Rect(260, 160, 360, 260))
    hi.set_colors(stroke=(1, 0, 0), fill=(1.0, 0.8, 0.6))
    hi.update()
    return lo.xref
lower = m.edit(two_boxes, pages=[P])
v.canvas.repaint()
spin(lambda: fresh(P) and not r.held, 20)
v.select_annot(P, lower)
spin(lambda: v._cached_without(P, lower) is not None)
v.restyle_selected(fill=(0.2, 0.9, 0.3))
matches_exact(shown_now(), "recolour the lower of two overlapping boxes")

# the drag picture stays on screen while the edit is being recorded (no flicker back to the old page)
seen = {}
real_tr = A.transform
def watching(*a, **k):
    v.canvas.repaint()
    seen["early"] = bool(v._preview.get(P, {}).get("early"))
    return real_tr(*a, **k)
A.transform = watching
try:
    drag(v.sel["xref"], 0, 30)
finally:
    A.transform = real_tr
assert seen.get("early"), "the drag picture vanished during the edit"
matches_exact(shown_now(), "move (picture kept during the edit)")

# arrow-key nudges: fast, and one undo step per burst
v.canvas.repaint()
spin(lambda: fresh(P) and not r.held, 20)
n_undo = len(m._undo)
before_rect = v._annot_rect(P, v.sel["xref"])
times = []
for _ in range(5):
    t0 = time.perf_counter()
    v.nudge(2, 0)
    times.append(time.perf_counter() - t0)
assert len(m._undo) == n_undo + 1, (len(m._undo), n_undo)
assert v._annot_rect(P, v.sel["xref"]).x0 > before_rect.x0 + 9
m.undo()
assert abs(v._annot_rect(P, v.sel["xref"]).x0 - before_rect.x0) < 0.01 if v.sel else True
print(f"  5 nudges: one undo step, slowest {max(times) * 1000:.0f} ms")
spin(lambda: fresh(P) and not r.held, 20)

# a page the workers couldn't render: the preview is replaced by an in-process render, not kept forever
v._failed.add(P)
v.select_annot(P, lower)
spin(lambda: v._cached_without(P, lower) is not None)
v.restyle_selected(fill=(0.9, 0.9, 0.2))
assert r.is_held(P) and P in v._preview          # shown at once while the page is held
def settled():
    v.canvas.repaint()
    return fresh(P)
spin(settled, 10)                                   # released after the pause, then rendered here
assert P not in v._preview, "preview stuck on a page rendered in-process"
assert same(P)
print("  failed page: rendered exactly in-process, no stuck preview")

# an object edit right after a content edit (Edit Text) keeps the content edit's picture
v.canvas.repaint()
spin(lambda: fresh(P) and not r.held, 20)
from PySide6.QtGui import QPixmap  # noqa: E402
marker = QPixmap(v._display_pixmap(P))
marker.fill(Qt.red)                                    # a picture that can't be mistaken for the page
v._edit_page(P, lambda d: O.whiteout(d[P], pymupdf.Rect(300, 520, 380, 560)), early=marker, content=True)
assert v._preview[P]["pm"] is marker
v._edit_page(P, lambda d: d[P].add_rect_annot(pymupdf.Rect(40, 40, 80, 80)).xref)
kept = v._preview.get(P)
assert kept and kept["pv"] == m.page_version(P) and kept["pm"].toImage().pixelColor(2, 2).red() > 200, \
    "the Edit Text picture was dropped by the next object edit"
spin(lambda: fresh(P), 20)
assert same(P)
print("  object edit after Edit Text keeps its picture: ok")

# toggling night mode drops a preview made in day mode (its colours are baked in)
v._edit_page(P, lambda d: d[P].add_rect_annot(pymupdf.Rect(40, 90, 80, 130)).xref)
assert P in v._preview
v.set_night(True)
assert v._valid_preview(P, False) is None, "day preview shown in night mode"
v.set_night(False)
spin(lambda: fresh(P) and not r.held, 20)
print("  night toggle drops day previews: ok")

# dragging before the page's base has arrived: the stand-in picture turns exact once it does
v._bases.clear()
target = next(a.xref for a in m.doc[P].annots() if a.type[0] == pymupdf.PDF_ANNOT_SQUARE)
v.select_annot(P, target)
v._bases.clear()                                       # make sure the drag starts on a stand-in
drag(target, 25, 15, wait_bg=False)
spin(lambda: fresh(P) or (v._preview.get(P) or {}).get("exact"), 20)
if not fresh(P):
    matches_exact(v._preview[P]["pm"].toImage(), "drag started before the base arrived")
else:
    assert same(P)
    print("  drag before the base arrived: exact page arrived first")

# saving ends a nudge burst, so undo can return to the saved state
spin(lambda: fresh(P) and not r.held, 20)
v.select_annot(P, v.sel["xref"] if v.sel else target)
v.nudge(1, 0)
m.save(src)
n = len(m._undo)
v.nudge(1, 0)
assert len(m._undo) == n + 1, "a nudge after saving joined the previous undo step"
print("  save ends a nudge burst: ok")

# delete
v.canvas.repaint()
spin(lambda: fresh(P) and not r.held, 20)
victim = next(a.xref for a in m.doc[P].annots() if a.type[0] == pymupdf.PDF_ANNOT_SQUARE)
v.select_annot(P, victim)
spin(lambda: v._cached_without(P, victim) is not None)
v.delete_selected_annot()
img = shown_now()
assert not any(a.xref == victim for a in m.doc[P].annots())
matches_exact(img, "delete a box")

# edit a text box in place
tb = next(a.xref for a in m.doc[P].annots() if a.type[0] == pymupdf.PDF_ANNOT_FREE_TEXT)
v.select_annot(P, tb)
spin(lambda: v._cached_without(P, tb) is not None)
v.edit_selected_text()
assert P in v._bg and P not in v._bg_wait
v.editor.setPlainText("Margin note, edited")
v.editor.finish()
img = shown_now()
pg = m.doc[P]
texts = [a.info["content"] for a in pg.annots() if a.type[0] == pymupdf.PDF_ANNOT_FREE_TEXT]
assert texts == ["Margin note, edited"], texts
matches_exact(img, "edit a text box")

# 5) zoom: old image is shown scaled meanwhile, then the new one arrives identical to in-process
v.set_zoom(v.zoom * 1.5)
v.canvas.repaint()
spin(lambda: fresh(v.current_page))
assert same(v.current_page)
print("zoom ok")

# 6) night mode
v.set_night(True)
v.canvas.repaint()
spin(lambda: fresh(v.current_page))
assert same(v.current_page)
v.set_night(False)
print("night ok")

# 7) structural change (rotate a page) -> new snapshot for the workers, correct output
ver = r.version
m.edit(lambda doc: doc[v.current_page].set_rotation(90), structural=True)
assert r.version == ver + 1 and not r.dirty
v.canvas.repaint()
spin(lambda: fresh(v.current_page))
assert same(v.current_page), "rotated page differs"
print("rotation ok")

# 8) workers crash: the service notices, replaces them, and rendering continues
old_procs = [w.proc for w in r.workers]
for p_ in old_procs:
    p_.kill()
spin(lambda: all(p_.poll() is not None for p_ in old_procs) and r.failures >= 1, 10)   # crashes detected
v.set_zoom(v.zoom * 0.8)                                 # every page now needs a new render
v.canvas.repaint()
spin(lambda: fresh(v.current_page), 40)
assert same(v.current_page)
assert r.active and r.workers and all(w.proc not in old_procs for w in r.workers), "workers not replaced"
print("worker crash survived; failures counted:", r.failures)

# 9) thumbnails in view come from the background renderer
tl = win.tab().sidebar.thumbs
tl._timer.start(0)
spin(lambda: tl._visible_rows() and all(not tl.item(i).icon().isNull() for i in tl._visible_rows()))
print("thumbnails ok")

# 9b) objects with their own appearance (e.g. stamps from other apps) keep it: drags and previews
#     never modify the document (MuPDF regenerates an appearance when its hidden flag is toggled)
Q = next(k for k in range(3, 12) if m.doc[k].rotation == 0 and k != P)
v.go_to_page(Q)
v.canvas.repaint()
spin(lambda: fresh(Q) and not r.held, 20)
def custom(d):
    page = d[Q]
    a = page.add_rect_annot(pymupdf.Rect(60, 60, 160, 140))
    a.update()
    a._setAP(b"0 0.6 0 RG 6 w 0 0 m 100 80 l 0 80 m 100 0 l S")
    return a.xref
cx = m.edit(custom, pages=[Q])
ap_xref = int(m.doc.xref_get_key(cx, "AP/N")[1].split()[0])
ap_before = m.doc.xref_stream(ap_xref)
v.canvas.repaint()
spin(lambda: fresh(Q) and not r.held, 20)
v.select_annot(Q, cx)
spin(lambda: v._cached_without(Q, cx) is not None)
img = v._cached_without(Q, cx)
assert m.doc.xref_stream(ap_xref) == ap_before, "custom appearance changed by preparing a background"
v.canvas.repaint()
spin(lambda: fresh(Q), 20)
assert same(Q)
# light-document path (rendered in-process): same guarantee
lm = DocModel(src)
lv = DocView(lm, QSettings(os.path.join(tmp, "l.ini"), QSettings.IniFormat))


def custom_light(d):
    page = d[2]
    a = page.add_rect_annot(pymupdf.Rect(60, 60, 160, 140))
    a.update()
    a._setAP(b"0 0.6 0 RG 6 w 0 0 m 100 80 l S")
    return a.xref
lx = lm.edit(custom_light, pages=[2])
lap = int(lm.doc.xref_get_key(lx, "AP/N")[1].split()[0])
lap_before = lm.doc.xref_stream(lap)
assert not lm.renderer.active
bg = lv._render_without(2, lx)
assert bg is not None and lm.doc.xref_stream(lap) == lap_before, "light path modified the appearance"
# a rotated page with a form field: the background is exact and the document stays untouched
rp = lm.doc[3]
fw = pymupdf.Widget()
fw.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
fw.field_name = "f3"
fw.rect = pymupdf.Rect(60, 200, 220, 220)
fw.field_value = "field"
def field_and_rotate(d):
    page = d[3]
    page.add_widget(fw)
    page.set_rotation(90)


def box_on_3(d):
    page = d[3]
    return page.add_rect_annot(pymupdf.Rect(60, 60, 160, 140)).xref


lm.edit(field_and_rotate, structural=True)
rx = lm.edit(box_on_3, pages=[3])
snap = lm.doc.tobytes(garbage=0, deflate=False, no_new_id=True)
bg = lv._render_without(3, rx)
assert bg is not None and lm.doc.tobytes(garbage=0, deflate=False, no_new_id=True) == snap,     "light background changed the document"
lm.close()
print("custom appearances are never modified")

# 9c) if background rendering switches itself off, held pages and their thumbnails are released
m.edit(lambda d: d[P].add_rect_annot(pymupdf.Rect(300, 500, 380, 560)).xref, pages=[P])
assert r.is_held(P)
tl._pending = [x for x in tl._pending if x != P]
r._disable()
assert not r.held and P in tl._pending, "held page not released on disable"
v.go_to_page(P)
def painted_p():
    v.canvas.repaint()
    return fresh(P)
spin(painted_p, 20)
assert same(P) and P not in v._preview
print("disable releases held pages")

# 10) closing stops the workers
procs = [w.proc for w in r.workers]
m._set_dirty(False)
win.close_tab(win.tabs.currentIndex())
spin(lambda: all(p.poll() is not None for p in procs + list(render._LIVE_PROCS)), 10)
assert not render._LIVE_PROCS or all(p.poll() is not None for p in render._LIVE_PROCS)
print("shutdown ok")

# 11) password-protected PDF: workers render it, edit/undo/redo keep it intact, saving keeps the password
sec = os.path.join(tmp, "secret.pdf")
e = pymupdf.open()
for n in range(6):
    e.new_page().insert_text((72, 100), f"Secret page {n + 1} with some words", fontsize=16)
e.save(sec, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw123", owner_pw="pw123")
e.close()
m = DocModel(sec, "pw123")
v = DocView(m, QSettings(os.path.join(tmp, "s.ini"), QSettings.IniFormat))
v.resize(900, 900)
v.show()
r = m.renderer
spin(lambda: r.active and fresh(1))
assert same(1), "protected page rendered by worker differs"
m.edit(lambda doc: doc[0].add_highlight_annot(doc[0].search_for("Secret")), pages=[0])
v.canvas.repaint()
spin(lambda: fresh(0))
assert same(0)
m.undo()
assert m.doc[0].get_text().startswith("Secret page 1") and not list(m.doc[0].annots())
v.canvas.repaint()
spin(lambda: fresh(0))
assert same(0)
m.redo()
assert len(list(m.doc[0].annots())) == 1
m.save()
chk = pymupdf.open(sec)
assert chk.needs_pass and chk.authenticate("pw123") and chk[0].get_text().startswith("Secret page 1")
chk.close()
m.close()
print("password-protected ok")
leaked = {f for f in os.listdir(tempfile.gettempdir()) if f.startswith("folio-render-")} - TEMP_BEFORE
assert not leaked, f"temp files written: {leaked}"
print("no temp files written")
print("ALL RENDER TESTS PASSED")
