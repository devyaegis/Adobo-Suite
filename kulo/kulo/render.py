"""Background rendering for heavy documents.

Pages that take long to render (scanned books: ~0.5 s per page just to decode one JPEG 2000 image)
are rendered by worker processes (render_worker.py), so scrolling never waits on them. PyMuPDF can't
render on threads (it holds the GIL and isn't thread-safe), hence processes.

How it stays correct:
- Each change makes a new document version: the model's current bytes (kept for undo anyway). A worker
  gets the bytes through its pipe with its first job for that version, so nothing is written to disk
  (no temp files to leak, no decrypted copies of protected PDFs).
- Serialising a big file takes ~150 ms, so after a page edit the new version is made once the user
  pauses (SYNC_DELAY_MS, never while a mouse button is down). Until then the edited pages are "held":
  workers never render them (they would show the old content); views show a preview of the edit.
  When the bytes are already known (undo/redo, structural changes), the version is made at once.
- Results carry the version and the caller's key; outdated ones are discarded.
- Every request is answered exactly once: `result` (image, or None = failed: render it yourself) or
  `dropped` (abandoned because the document changed or it's no longer wanted: ask again if needed).
- If workers can't start or keep failing, the service turns itself off and views render as before.
Ordinary PDFs never start a worker: views only activate this when a page is slow to render.
"""
from __future__ import annotations

import atexit
import itertools
import os
import pickle
import struct
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

IDLE_STOP_S = 90        # stop worker processes after this long without work
JOB_TIMEOUT_S = 30      # a render that takes longer is treated as hung
MAX_FAILURES = 6        # net failures (each success pays one back) before giving up on workers
SYNC_DELAY_MS = 400     # after a page edit, wait for a pause this long before re-serialising the file
_LIVE_PROCS: set = set()
_ids = itertools.count(1)


def _kill_all():
    for p in list(_LIVE_PROCS):
        try:
            p.kill()
        except Exception:  # noqa: BLE001
            pass


atexit.register(_kill_all)


def workers_supported() -> bool:
    if os.environ.get("KULO_NO_WORKERS"):
        return False
    return not getattr(sys, "frozen", False)   # frozen builds render in-process (see README)


def _python() -> str:
    exe = sys.executable or "python"
    if os.name == "nt" and os.path.basename(exe).lower() == "pythonw.exe":
        console = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(console):
            return console
    return exe


# Workers run isolated (-I: no current folder or script folder on sys.path, no PYTHONPATH, no user site), so a
# json.py or pickle.py lying in whatever folder Kulo was started from (or in %TEMP%) is never imported. Site
# stays on (pip/editable installs keep working); the folders that hold the kulo and dahon packages are put on
# sys.path explicitly, so a run from a source checkout finds them too.
# argv: kulo's parent, dahon's parent, the user site-packages folder (or ""), the module, then its arguments.
# -I also turns off the per-user site folder, so a Kulo whose packages came from `pip install --user` passes it on.
_BOOT = ("import sys; sys.path[:0] = [p for p in sys.argv[1:3] if p]; sys.argv[3] and sys.path.append(sys.argv[3]); "
         "m = sys.argv[4]; sys.argv = [m] + sys.argv[5:]; "
         "import runpy; runpy.run_module(m, run_name='__main__', alter_sys=True)")
FROZEN_WORKER_FLAG = "--kulo-worker"    # Kulo.exe <flag> <module> args...: run a worker instead of the window


def _package_parent(module) -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(module.__file__)))


def worker_cwd() -> str:
    """The folder workers start in: where Kulo's own code is (never the user's current folder)."""
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else \
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def worker_command(module: str, *args: str) -> list[str]:
    """The command line that runs `module` (kulo.render_worker or kulo.ocr) as an isolated worker process."""
    if getattr(sys, "frozen", False):       # Kulo.exe runs the worker itself (see kulo_launcher.py)
        return [sys.executable, FROZEN_WORKER_FLAG, module, *args]
    import dahon
    return [_python(), "-I", "-c", _BOOT, worker_cwd(), _package_parent(dahon), _user_site(), module, *args]


def _user_site() -> str:
    """The per-user site-packages folder when this process uses it (a `pip install --user` setup), else ""."""
    import site
    try:
        p = site.getusersitepackages()
    except Exception:  # noqa: BLE001
        return ""
    return p if site.ENABLE_USER_SITE and p in sys.path else ""


class _Worker:
    def __init__(self, service: "RenderService"):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(worker_command("kulo.render_worker"), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags,
                                     cwd=worker_cwd())
        _LIVE_PROCS.add(self.proc)
        self.job: dict | None = None
        self.version = None             # document version this worker has loaded
        self.started_job_at = 0.0
        self.ok = False                 # has delivered at least one image
        self.dead = False
        self._service = service
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        f = self.proc.stdout
        try:
            while True:
                head = f.read(4)
                if len(head) < 4:
                    break
                n = struct.unpack("<I", head)[0]
                body = f.read(n)
                while len(body) < n:
                    more = f.read(n - len(body))
                    if not more:
                        break
                    body += more
                if len(body) < n:
                    break
                self._service._arrived.emit(self, pickle.loads(body))
        except Exception:  # noqa: BLE001 - includes the service having been deleted
            pass
        try:
            self._service._arrived.emit(self, None)   # EOF: process ended
        except Exception:  # noqa: BLE001
            pass

    def send(self, msg: dict) -> bool:
        try:
            data = pickle.dumps(msg, protocol=pickle.HIGHEST_PROTOCOL)
            self.proc.stdin.write(struct.pack("<I", len(data)) + data)
            self.proc.stdin.flush()
            return True
        except Exception:  # noqa: BLE001 - broken pipe: worker died
            return False

    def stop(self):
        """Ask the process to quit without blocking the UI; kill it if it doesn't within 3 s."""
        self.dead = True
        self.job = None
        try:
            self.send({"op": "quit"})
            self.proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        proc = self.proc

        def reap():
            try:
                proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            _LIVE_PROCS.discard(proc)
        threading.Thread(target=reap, daemon=True).start()


class RenderService(QObject):
    """One per document. Views/thumbnails call request(); answers arrive via `result` or `dropped`."""

    result = Signal(str, int, object, object)       # tag, page, key, QImage (None = failed: render yourself)
    dropped = Signal(str, int)                       # tag, page: request abandoned, ask again if still needed
    _arrived = Signal(object, object)                # worker, message (emitted from reader threads)

    def __init__(self, model, workers: int | None = None):
        super().__init__()
        self.model = model
        self.active = False
        self.broken = not workers_supported()
        self.n_workers = workers or max(1, min(2, (os.cpu_count() or 2) - 1))
        self.workers: list[_Worker] = []
        self.pending: dict[tuple, dict] = {}         # (tag, page) -> job not yet sent
        self.version = 0
        self._data: bytes | None = None             # the current version's document bytes
        self.dirty: set[int] = set()                 # pages workers can't render correctly (fallback only)
        self.held: set[int] = set()                  # pages edited since the version workers have
        self.failures = 0
        self._last_use = time.monotonic()
        self._arrived.connect(self._on_arrived)
        model.changed.connect(self._on_change)
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._housekeeping)
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.timeout.connect(self._sync_now)

    # ---------- state ----------
    def activate(self) -> bool:
        if self.broken:
            return False
        if not self.active:
            try:
                self._new_version()
            except Exception:  # noqa: BLE001
                self.broken = True
                return False
            self.active = True
            self._timer.start()
        return True

    def is_clean(self, page: int) -> bool:
        return self.active and page not in self.dirty and page not in self.held

    def is_held(self, page: int) -> bool:
        """Edited, and the workers don't have the new version yet: show a preview, don't render."""
        return self.active and page in self.held

    def _drop_pending(self, keys=None):
        keys = list(self.pending) if keys is None else [k for k in keys if k in self.pending]
        for k in keys:
            del self.pending[k]
        for tag, page in keys:
            self.dropped.emit(tag, page)

    def _new_version(self):
        self._data = self.model.current_bytes()
        self.version += 1
        self.dirty.clear()
        released = sorted(self.held)
        self.held.clear()
        self._sync_timer.stop()
        self._drop_pending()
        for p in released:                 # callers waiting on these pages can ask now
            self.dropped.emit("view", p)
            self.dropped.emit("thumb", p)

    def _sync_now(self):
        if not self.active or not self.held:
            return
        if QApplication.mouseButtons() != Qt.NoButton:   # mid-drag: try again shortly
            self._sync_timer.start(150)
            return
        try:
            self._new_version()
        except Exception:  # noqa: BLE001
            self._disable()

    def _on_change(self, structural):
        if not self.active:
            return
        pages = self.model.last_pages
        if pages is not None and not structural and not self.model.has_current_bytes():
            # page edit: serialising now would freeze the UI, so hold these pages until the user pauses
            self.held |= set(pages)
            self._drop_pending([k for k in self.pending if k[1] in pages])
            self._sync_timer.start(SYNC_DELAY_MS)
            return
        try:
            self._new_version()
        except Exception:  # noqa: BLE001 - couldn't serialise: render the changed pages in-process
            pages = self.model.last_pages
            if structural or pages is None:
                self._disable()
                return
            self.dirty |= set(pages)
            self._drop_pending([k for k in self.pending if k[1] in pages])

    # ---------- requests ----------
    def request(self, tag: str, page: int, scale: float, key, priority: float, annots=True):
        """Ask for page `page` rendered at `scale` (annots=False: the page content without any
        annotations). Duplicate requests just update the priority."""
        # "base" (content without annotations) is allowed while a page is held: annotation edits don't
        # change the content, and views check for content edits themselves
        if not self.active or page in self.dirty or (page in self.held and tag != "base"):
            self.dropped.emit(tag, page)
            return
        self._last_use = time.monotonic()
        for w in self.workers:   # already being rendered with the same key?
            j = w.job
            if j and j["tag"] == tag and j["page"] == page and j["key"] == key and j["version"] == self.version:
                return
        self.pending[(tag, page)] = {"tag": tag, "page": page, "scale": scale, "key": key, "prio": priority,
                                     "version": self.version, "annots": bool(annots)}
        self._pump()

    def retain(self, tag: str, pages):
        """Forget queued (not yet started) requests of `tag` for pages no longer wanted."""
        keep = set(pages)
        self._drop_pending([k for k in self.pending if k[0] == tag and k[1] not in keep])

    def _pump(self):
        if not self.active or not self.pending:
            return
        self.workers = [w for w in self.workers if not w.dead]
        while len(self.workers) < self.n_workers:
            try:
                self.workers.append(_Worker(self))
            except Exception:  # noqa: BLE001
                self._disable()
                return
        for w in self.workers:
            if w.dead or w.job is not None or not self.pending:
                continue
            k = min(self.pending, key=lambda k: self.pending[k]["prio"])
            job = self.pending.pop(k)
            job["id"] = next(_ids)
            msg = {"op": "render", "id": job["id"], "version": job["version"], "page": job["page"],
                   "scale": job["scale"], "password": self.model.password, "annots": job["annots"]}
            if w.version != job["version"]:
                msg["data"] = self._data
            w.job = job
            w.started_job_at = time.monotonic()
            if w.send(msg):
                w.version = job["version"]
            else:                                    # pipe broken: the worker died
                w.dead = True
                w.job = None
                _LIVE_PROCS.discard(w.proc)
                self._failed()
                self.pending[k] = job                # another worker will take it

    # ---------- results ----------
    def _failed(self):
        self.failures += 1
        if self.failures >= MAX_FAILURES:
            self._disable()

    def _on_arrived(self, worker: _Worker, msg):
        job = worker.job
        if msg is None:                       # process ended
            worker.job = None
            if not worker.dead:
                worker.dead = True
                _LIVE_PROCS.discard(worker.proc)
                if not worker.ok and self.failures >= 1:
                    self._disable()               # workers can't even start: render in-process
                else:
                    self._failed()
            if job is not None:
                self._answer_failed(job)
            self._pump()
            return
        if job is None or msg.get("id") != job["id"]:
            return
        worker.job = None
        if "error" in msg:
            self._failed()
            self._answer_failed(job)
        else:
            worker.ok = True
            self.failures = max(0, self.failures - 1)
            ok_page = job["page"] not in self.dirty and (job["page"] not in self.held or job["tag"] == "base")
            if job["version"] == self.version and ok_page:
                img = QImage(msg["samples"], msg["w"], msg["h"], msg["stride"], QImage.Format_RGB888).copy()
                self.result.emit(job["tag"], job["page"], job["key"], img)
            else:
                self.dropped.emit(job["tag"], job["page"])   # outdated: the caller asks again
        self._pump()

    def _answer_failed(self, job):
        if job["version"] == self.version and self.active and (job["page"] not in self.held or job["tag"] == "base"):
            self.result.emit(job["tag"], job["page"], job["key"], None)
        else:
            self.dropped.emit(job["tag"], job["page"])

    def _housekeeping(self):
        now = time.monotonic()
        for w in self.workers:
            if w.job is not None and now - w.started_job_at > JOB_TIMEOUT_S:   # hung: replace it
                job = w.job
                w.job = None
                w.dead = True
                try:
                    w.proc.kill()
                except Exception:  # noqa: BLE001
                    pass
                _LIVE_PROCS.discard(w.proc)
                self._answer_failed(job)
                self._failed()
                if not self.active:
                    return
        busy = any(w.job for w in self.workers if not w.dead)
        if not busy and not self.pending and self.workers and now - self._last_use > IDLE_STOP_S:
            for w in self.workers:
                w.stop()
            self.workers = []
        if self.workers or self.pending:
            self._pump()

    def _disable(self):
        """Give up on workers for this document; views render in-process again."""
        self.broken = True
        self.active = False
        self._timer.stop()
        self._sync_timer.stop()
        released = sorted(self.held)
        self.held.clear()
        for p in released:                 # views/thumbnails render these themselves now
            self.dropped.emit("view", p)
            self.dropped.emit("thumb", p)
        jobs = list(self.pending.values())
        self.pending.clear()
        for w in self.workers:
            if w.job is not None:
                jobs.append(w.job)
            w.stop()          # clears w.job, so its EOF won't answer the job a second time
        self.workers = []
        self._data = None
        for job in jobs:
            self.result.emit(job["tag"], job["page"], job["key"], None)

    def shutdown(self):
        self._timer.stop()
        self._sync_timer.stop()
        self.held.clear()
        self.active = False
        self.pending.clear()
        for w in self.workers:
            w.stop()
        self.workers = []
        self._data = None
