"""Background rendering + per-page invalidation + snapshot undo, end to end (headless).

Forces background rendering on a small generated PDF (FOLIO_SLOW_MS=0), then checks that pages
rendered by worker processes are pixel-identical to in-process renders, that edits/undo/redo redraw
only the touched page, that zoom/night/rotation stay correct, that a crashed worker is survived,
that closing the document stops the workers, that nothing is written to disk, and that
password-protected PDFs work.
"""
import os
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["FOLIO_SLOW_MS"] = "0"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pymupdf  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from folio import app as fapp  # noqa: E402
from folio import render  # noqa: E402

tmp = tempfile.mkdtemp()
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
assert m.last_pages == frozenset({10}) and r.version == ver + 1 and not r.dirty
v.canvas.repaint()
spin(lambda: fresh(10))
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

# 10) closing stops the workers
procs = [w.proc for w in r.workers]
m._set_dirty(False)
win.close_tab(win.tabs.currentIndex())
spin(lambda: all(p.poll() is not None for p in procs), 10)
assert not render._LIVE_PROCS or all(p.poll() is not None for p in render._LIVE_PROCS)
print("shutdown ok")

# 11) password-protected PDF: workers render it, edit/undo/redo keep it intact, saving keeps the password
from PySide6.QtCore import QSettings  # noqa: E402
from folio.document import DocModel  # noqa: E402
from folio.view import DocView  # noqa: E402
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
