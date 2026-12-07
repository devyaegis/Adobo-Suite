"""Text recognition: scans get an invisible, searchable text layer (CLI and app); undo removes it.

Real OCR needs Tesseract's language files: set TESSDATA_PREFIX to a folder with eng.traineddata, or install
Tesseract. Without them, only the parts that don't recognise anything are tested."""
import json
import os
import subprocess
import sys
import tempfile
import time

os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import dahon as pymupdf  # noqa: E402  (makes the test scans; Kulo itself runs on Dahon)

import dahon  # noqa: E402
from kulo import ocr  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["KULO_SETTINGS"] = os.path.join(tmp, "settings.ini")


def make_scan(path, lines_per_page):
    """A PDF whose pages are images of text (no text layer), like a scanner makes."""
    out = pymupdf.open()
    for lines in lines_per_page:
        src = pymupdf.open()
        p = src.new_page()
        for i, line in enumerate(lines):
            p.insert_text((72, 100 + 40 * i), line, fontsize=18)
        pix = p.get_pixmap(dpi=200)
        sp = out.new_page(width=p.rect.width, height=p.rect.height)
        sp.insert_image(sp.rect, pixmap=pix)
    out.save(path)


scan = os.path.join(tmp, "scan.pdf")
make_scan(scan, [["Bus dispatch reduces bunching at terminals."], ["Headway is the time between two buses."]])
mixed = os.path.join(tmp, "mixed.pdf")
d = pymupdf.open(scan)
d.insert_page(-1, text="This page already has plenty of real text in it, so it is not a scan at all.")
d.save(mixed)

# ---- which pages need it
with dahon.open(mixed) as doc:
    assert ocr.scanned_pages(doc) == [0, 1], ocr.scanned_pages(doc)

# ---- the text layer itself (words faked): invisible, searchable, positioned
with dahon.open(scan) as doc:
    pg = doc[0]
    n = ocr.add_text_layer(pg, [(73.0, 87.0, 102.0, 104.0, "Bus"), (108.0, 87.0, 173.0, 104.0, "dispatch")])
    assert n == 2 and pg.get_text().split() == ["Bus", "dispatch"], pg.get_text()
    w = pg.get_text("words")[1]
    assert abs(w[0] - 108) < 1 and abs(w[2] - 173) < 4, w        # the word box lines up with the scan
    assert pg.search_for("dispatch"), "searchable"
    # invisible: the page looks the same as before
    before = dahon.open(scan)[0].get_pixmap(dpi=50).samples
    assert pg.get_pixmap(dpi=50).samples == before, "the text layer must not change how the page looks"

# ---- no Tesseract: a clear message, not a crash
real = ocr.tessdata()
ocr_tessdata = ocr.tessdata
ocr.tessdata = lambda: None
r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from kulo import ocr; "
                    "ocr.tessdata = lambda: None; sys.exit(ocr.cli([sys.argv[2]]))", ROOT, scan],
                   capture_output=True, text=True)
assert r.returncode == 2 and "pacman -S tesseract" in r.stderr, r
ocr.tessdata = ocr_tessdata

if not real:
    print("ocr_test ok (no Tesseract language files: real recognition skipped)")
    sys.exit(0)

langs = ocr.languages(real)
assert "eng" in langs and ocr.default_language(langs).startswith("eng")
assert ocr.check_language("eng+xyz", langs) and "tesseract-data-xyz" in ocr.check_language("eng+xyz", langs)

# ---- command line: in place, only scanned pages, second run is a no-op
env = dict(os.environ, PYTHONPATH=ROOT)
r = subprocess.run([sys.executable, "-m", "kulo", "ocr", mixed, "--lang", "eng"], capture_output=True, text=True,
                   env=env)
assert r.returncode == 0 and "2 of 3 pages" in r.stdout, (r.stdout, r.stderr)
with pymupdf.open(mixed) as doc:
    assert "dispatch" in doc[0].get_text().lower() and "headway" in doc[1].get_text().lower(), doc[0].get_text()
    assert "already has plenty" in doc[2].get_text()
r = subprocess.run([sys.executable, "-m", "kulo", "ocr", mixed], capture_output=True, text=True, env=env)
assert r.returncode == 0 and "nothing to recognise" in r.stdout, r.stdout
out = os.path.join(tmp, "copy.pdf")
r = subprocess.run([sys.executable, "-m", "kulo", "ocr", scan, "-o", out, "--lang", "eng"], capture_output=True,
                   text=True, env=env)
assert r.returncode == 0 and os.path.exists(out) and not pymupdf.open(scan)[0].get_text().strip(), r   # -o keeps the original

# ---- the worker protocol (what the app runs)
with open(scan, "rb") as f:
    r = subprocess.run([sys.executable, "-m", "kulo.ocr", "--worker", "--lang", "eng", "0", "1"], input=f.read(),
                       capture_output=True, env=env)
msgs = [json.loads(l) for l in r.stdout.decode().splitlines()]
assert msgs[-1] == {"done": True} and [m["page"] for m in msgs[:-1]] == [0, 1] and msgs[0]["words"], msgs

# ---- the app: background process, one undo step
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from kulo import app as fapp  # noqa: E402

QMessageBox.warning = staticmethod(lambda *a, **k: print("WARNING", a[2] if len(a) > 2 else a))
QMessageBox.information = staticmethod(lambda *a, **k: None)
qapp = QApplication([])
win = fapp.MainWindow([scan])
win.show()
qapp.processEvents()
m = win.model()
rev = m.revision
win.run_ocr(m, [0, 1], "eng")
t0 = time.time()
while m.revision == rev and time.time() - t0 < 60:
    qapp.processEvents()
    time.sleep(0.02)
assert m.revision == rev + 1, "OCR result applied as one edit"
assert "dispatch" in m.doc[0].get_text().lower() and "headway" in m.doc[1].get_text().lower()
assert "Recognised" in win.statusBar().currentMessage(), win.statusBar().currentMessage()
m.undo()
assert not m.doc[0].get_text().strip(), "undo removes the text layer"
print("ocr_test ok")
