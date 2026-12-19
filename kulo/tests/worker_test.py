"""Worker processes: started isolated (a planted json.py / pickle.py in the current folder or on PYTHONPATH is never
imported), still find kulo and dahon, and draw exactly what the window would (printing); the frozen build's
dispatch (Kulo.exe --kulo-worker ...) runs the same workers."""
import os
import pickle
import struct
import subprocess
import sys
import tempfile
import time

os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import dahon  # noqa: E402

from kulo import render  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["KULO_SETTINGS"] = os.path.join(tmp, "settings.ini")
evil = os.path.join(tmp, "evil")
os.makedirs(evil)
marker = os.path.join(tmp, "PWNED")
for name in ("json", "pickle", "struct", "dahon", "kulo"):
    with open(os.path.join(evil, name + ".py"), "w") as f:
        f.write(f"open({marker!r}, 'a').write({name!r})\nraise SystemExit(99)\n")

doc = dahon.open()
for i in range(3):
    doc.new_page().insert_text((72, 100), f"Page {i + 1}: printing draws exactly this.", fontsize=20)
data = doc.tobytes()


def frame(msg):
    b = pickle.dumps(msg, protocol=pickle.HIGHEST_PROTOCOL)
    return struct.pack("<I", len(b)) + b


def answers(out: bytes):
    res = []
    while out:
        n = struct.unpack("<I", out[:4])[0]
        res.append(pickle.loads(out[4:4 + n]))
        out = out[4 + n:]
    return res


def run(cmd, stdin: bytes, cwd=evil):
    env = dict(os.environ, PYTHONPATH=evil)          # hostile environment, too
    return subprocess.run(cmd, input=stdin, capture_output=True, cwd=cwd, env=env, timeout=120)


job = frame({"op": "render", "id": 7, "version": 1, "page": 1, "dpi": 100, "data": data}) + frame({"op": "quit"})
want = doc[1].get_pixmap(dpi=100, alpha=False).samples

# ---- the plain (python) build: isolated, cwd hostile on purpose
cmd = render.worker_command("kulo.render_worker")
assert "-I" in cmd, cmd
r = run(cmd, job)
assert not os.path.exists(marker), open(marker).read()
assert r.returncode == 0, r.stderr.decode(errors="replace")
res = answers(r.stdout)
assert len(res) == 1 and res[0]["id"] == 7 and res[0]["samples"] == want, res[0].get("error")
assert os.path.isfile(os.path.join(render.worker_cwd(), "kulo", "render_worker.py")), "workers start beside Kulo's code"

# OCR worker (imports json): isolated too; without the needed language it answers per page, never crashes
r = run(render.worker_command("kulo.ocr", "--worker", "--lang", "zzz-none", "0"), data)
assert not os.path.exists(marker), open(marker).read()
assert b'"done": true' in r.stdout, (r.stdout, r.stderr)

# ---- the frozen build's dispatch (what Kulo.exe --kulo-worker does), run isolated the same way
boot = ("import sys; sys.path[:0] = sys.argv[1:3]; sys.frozen = True; from kulo.render_worker import run_frozen_worker; "
        "sys.exit(run_frozen_worker(sys.argv[3:]))")
r = run([sys.executable, "-I", "-c", boot, ROOT, render._package_parent(dahon), "kulo.render_worker"], job)
assert not os.path.exists(marker) and r.returncode == 0, r.stderr
assert answers(r.stdout)[0]["samples"] == want
r = run([sys.executable, "-I", "-c", boot, ROOT, render._package_parent(dahon), "nope"], b"")
assert r.returncode == 2

# ---- printing in the background job: the same pictures, scaled as before
from PySide6.QtCore import QSize, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kulo.jobs import PrintJob  # noqa: E402

app = QApplication([])
size = QSize(800, 1000)
job = PrintJob(data, None, [0, 2], 100, size)
got = []
job.message.connect(lambda m: got.append(m))
job.start()
t0 = time.time()
while not any(m.get("over") for m in got) and time.time() - t0 < 60:
    app.processEvents()
    for m in got:
        if "image" in m and not m.get("_seen"):
            m["_seen"] = True
            job.release()
    time.sleep(0.01)
pages = [m for m in got if "image" in m]
assert [m["page"] for m in pages] == [0, 2] and any(m.get("done") for m in got), got
for m in pages:
    pix = doc[m["page"]].get_pixmap(dpi=100, alpha=False)
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
    exp = img.scaled(img.size().scaled(size, Qt.KeepAspectRatio), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    assert m["image"] == exp, "printing draws the same picture as before"

# cancelling stops the worker at once
job = PrintJob(data, None, [0, 1, 2], 100, size)
got = []
job.message.connect(lambda m: got.append(m))
job.start()
job.cancel()
t0 = time.time()
while not any(m.get("over") for m in got) and time.time() - t0 < 30:
    app.processEvents()
    time.sleep(0.01)
assert any(m.get("over") for m in got) and not any(m.get("failed") for m in got), got
print("worker_test ok")
