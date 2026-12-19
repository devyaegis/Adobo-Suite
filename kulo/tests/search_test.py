"""Search: runs in slices between events (the window never waits long), finds the same hits as a plain loop over
the pages, in page order, fills the sidebar's Search tab as it goes, stops when a new query starts; match case and
whole words; damaged files open repaired; saving a changed signed file asks first."""
import os
import sys
import tempfile
import time

os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import dahon  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["KULO_SETTINGS"] = os.path.join(tmp, "settings.ini")
from kulo import app as kapp  # noqa: E402

LINES = ["The cat sat on the concatenated mat.", "Cats and dogs; a CAT, a Cat.", "Nothing to see on this line."]
big = os.path.join(tmp, "big.pdf")
d = dahon.open()
for i in range(300):
    p = d.new_page()
    for k, line in enumerate(LINES if i % 3 else LINES[2:]):
        p.insert_text((72, 100 + 30 * k), line, fontsize=14)
d.save(big)

qapp = QApplication([])
win = kapp.MainWindow([big])
win.show()
qapp.processEvents()
v, sb = win.view(), win.tab().sidebar


def reference(text, case=False, whole=False):
    import re
    pat = re.compile(r"(?<!\w)" + re.escape(text) + r"(?!\w)", 0 if case else re.I)
    out = []
    for i in range(v.model.page_count):
        pg = v.model.doc[i]
        for r in pg.search_for(text):
            if case and text not in pg.get_textbox(r + (-1, -1, 1, 1)):
                continue
            if whole and not pat.search(pg.get_textbox(r + (-max(r.height * 0.5, 2), -1, max(r.height * 0.5, 2), 1))):
                continue
            out.append((i, tuple(r)))
    return out


def run(text, case=False, whole=False):
    """Search to the end, measuring the longest the window had to wait."""
    done = []
    v.search_finished.connect(done.append)
    t0 = time.perf_counter()
    n = v.search(text, case, whole)
    longest = time.perf_counter() - t0
    while n is None and not done:
        t = time.perf_counter()
        qapp.processEvents()
        longest = max(longest, time.perf_counter() - t)
    v.search_finished.disconnect(done.append)
    return longest


# ---- same hits as a plain loop, in page order, found from the current page on; the window stays responsive
v.go_to_page(150)
qapp.processEvents()
longest = run("cat")
want = reference("cat")
assert [(p, tuple(r)) for p, r in v.hits] == want, (len(v.hits), len(want))
assert len(want) == 200 * 5, len(want)                          # cat, concatenated, Cats, CAT, Cat on 200 pages
assert v.hits[v.hit_idx][0] == 151, v.hits[v.hit_idx]           # the first hit from where the reader was
assert longest < 0.25, f"the window waited {longest:.2f} s"
print(f"{len(v.hits)} hits on 300 pages; longest wait {longest * 1000:.0f} ms")

# the sidebar's Search tab lists them, one row per hit, with the line as a snippet; a click goes there
assert sb.currentWidget() is sb.search and sb.search.count() == len(v.hits)
first = sb.search.item(0).text()
assert first.startswith("p.2\n") and "cat sat" in first, first
sb.search.itemClicked.emit(sb.search.item(7))
assert v.hit_idx == 7 and v.current_page == v.hits[7][0]

# ---- options
run("cat", case=True)
assert [(p, tuple(r)) for p, r in v.hits] == reference("cat", case=True) and len(v.hits) == 200 * 2
run("cat", whole=True)
assert [(p, tuple(r)) for p, r in v.hits] == reference("cat", whole=True) and len(v.hits) == 200 * 3, len(v.hits)
run("Cat", case=True, whole=True)
assert len(v.hits) == 200, len(v.hits)
run("zebra")
assert not v.hits and sb.search.count() == 1 and "No matches" in sb.search.item(0).text()
assert "No matches" in win.statusBar().currentMessage()

# ---- a new query stops the old one; clearing removes the Search tab
v.go_to_page(0)
assert v.search("cat") is None and v.searching
v.search("dogs")
run("dogs")
assert len(v.hits) == 200 and all(sb.search.item(k).text().startswith("p.") for k in range(sb.search.count()))
assert sb.search.count() == 200
before = sb.indexOf(sb.search)
win.search.setText("dogs")
win.search.setText("")                                           # the box's clear button
assert not v.hits and not v.searching and sb.indexOf(sb.search) < 0 and before >= 0

# ---- a damaged (truncated) file opens from a repaired copy; the file itself is left alone
data = open(big, "rb").read()
broken = os.path.join(tmp, "broken.pdf")
with open(broken, "wb") as f:
    f.write(data[:int(len(data) * 0.8)])
win.open_file(broken)
m = win.model()
assert m.path == broken and m.repaired and m.page_count > 100 and "Repaired a damaged file" in \
    win.statusBar().currentMessage(), win.statusBar().currentMessage()
assert open(broken, "rb").read() == data[:int(len(data) * 0.8)], "never written unless saved"
assert not m.dirty

# ---- saving a changed signed document warns first (and Cancel keeps the file as it was)
from dahon import sign  # noqa: E402

if sign.available():
    pfx = sign.make_test_certificate()
    signed = os.path.join(tmp, "signed.pdf")
    with open(signed, "wb") as f:
        f.write(sign.sign_pdf(dahon.open(big).tobytes(), pfx, "test"))
    win.open_file(signed)
    m = win.model()
    assert m.signed == 1 and m.signatures_broken_by_saving() == 0
    asked = []
    QMessageBox.warning = staticmethod(lambda *a, **k: asked.append(a[2]) or QMessageBox.Cancel)
    assert win.save() and not asked, "unchanged: written back as it was, still signed, no question"
    m.edit(lambda doc: doc[0].insert_text((72, 300), "changed"), pages=[0])
    original = open(signed, "rb").read()
    assert not win.save() and asked and "will invalidate 1 signature" in asked[0], asked
    assert open(signed, "rb").read() == original and m.dirty
    QMessageBox.warning = staticmethod(lambda *a, **k: asked.append(a[2]) or QMessageBox.Save)
    assert win.save() and len(asked) == 2 and not m.dirty
    assert m.signatures_broken_by_saving() == 0, "asked once"
else:
    print("(pyHanko not installed: signed-save warning not tested)")

print("search_test ok")
