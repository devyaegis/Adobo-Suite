"""Long jobs (text recognition, printing) off the window's thread, with progress and cancel.

PDFium isn't thread-safe, so the page work itself (drawing pages, Tesseract on them) happens in an isolated worker
process (render.worker_command: the same in every build, Kulo.exe included); a QThread feeds it and reads its
answers, so the window never waits. Results reach the window as Qt signals, in the window's thread.
"""
from __future__ import annotations

import json
import os
import pickle
import struct
import subprocess
import threading

from PySide6.QtCore import QObject, QThread, Signal

from .render import worker_command, worker_cwd


def _popen(cmd: list[str]) -> subprocess.Popen:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=flags, cwd=worker_cwd())


class _Runner(QThread):
    message = Signal(object)

    def __init__(self, job: "Job"):
        super().__init__()
        self.job = job

    def run(self):
        try:
            self.job.work(self.message.emit)
        except Exception as e:  # noqa: BLE001 - reported to the window, never a crash
            if not self.job.cancelled:
                self.message.emit({"failed": f"{type(e).__name__}: {e}"})
        self.message.emit({"over": True})


class Job(QObject):
    """Runs work(emit) on a thread. Each emitted dict arrives as `message` in the window's thread; the last one is
    {"over": True}. cancel() stops the worker process at once."""

    message = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancelled = False
        self.proc: subprocess.Popen | None = None
        self._runner = _Runner(self)
        self._runner.message.connect(self._relay)      # a bound method of an object in this thread: queued

    def _relay(self, msg):
        self.message.emit(msg)
        if msg.get("over"):
            self._runner.wait()
            self.deleteLater()

    def start(self):
        self._runner.start()

    def wait(self, ms: int = 30000) -> bool:
        return self._runner.wait(ms)

    def cancel(self):
        self.cancelled = True
        p = self.proc
        if p is not None:
            try:
                p.kill()
            except OSError:
                pass

    def work(self, emit):
        raise NotImplementedError


class OcrJob(Job):
    """Recognises `pages` of the PDF `data` in the OCR worker (kulo.ocr --worker). Emits {"page", "words"} or
    {"page", "error"} per page, {"done": True} at the end, or {"failed": message}."""

    def __init__(self, data: bytes, pages, language: str, dpi: int, parent=None):
        super().__init__(parent)
        self.data, self.pages, self.language, self.dpi = data, list(pages), language, dpi

    def work(self, emit):
        p = self.proc = _popen(worker_command("kulo.ocr", "--worker", "--lang", self.language, "--dpi", str(self.dpi),
                                              *[str(n) for n in self.pages]))
        err: list[bytes] = []
        threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True).start()
        try:
            p.stdin.write(self.data)       # the document goes through the pipe; nothing is written to disk
            p.stdin.close()
        except OSError:
            pass                           # it died (or was cancelled): reported below
        done = False
        for line in p.stdout:
            if self.cancelled:
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "words" in msg:
                msg["words"] = [tuple(w) for w in msg["words"]]
            done = done or bool(msg.get("done"))
            emit(msg)
        code = p.wait()
        if not done and not self.cancelled:
            tail = b"".join(err).decode(errors="replace").strip().splitlines()
            emit({"failed": tail[-1] if tail else f"the recognition process stopped (exit code {code})"})


class PrintJob(Job):
    """Draws pages for printing in the render worker, at `dpi`, each scaled to `size` (QSize) the way printing
    always drew them. Emits {"page": n, "image": QImage}; at most AHEAD pages wait to be printed (release() one
    after printing it), so a long document never piles up in memory."""

    AHEAD = 2

    def __init__(self, data: bytes, password: str | None, pages, dpi: int, size, parent=None):
        super().__init__(parent)
        self.data, self.password, self.pages, self.dpi, self.size = data, password, list(pages), dpi, size
        self._room = threading.Semaphore(self.AHEAD)

    def release(self):
        self._room.release()

    def cancel(self):
        super().cancel()
        self._room.release()

    def work(self, emit):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        p = self.proc = _popen(worker_command("kulo.render_worker"))
        threading.Thread(target=p.stderr.read, daemon=True).start()

        def ask(msg):
            data = pickle.dumps(msg, protocol=pickle.HIGHEST_PROTOCOL)
            p.stdin.write(struct.pack("<I", len(data)) + data)
            p.stdin.flush()
            head = p.stdout.read(4)
            if len(head) < 4:
                raise RuntimeError("the page renderer stopped")
            n = struct.unpack("<I", head)[0]
            body = p.stdout.read(n)
            if len(body) < n:
                raise RuntimeError("the page renderer stopped")
            return pickle.loads(body)

        try:
            for k, n in enumerate(self.pages):
                self._room.acquire()
                if self.cancelled:
                    return
                msg = {"op": "render", "id": k, "version": 1, "page": n, "dpi": self.dpi, "password": self.password}
                if k == 0:
                    msg["data"] = self.data
                res = ask(msg)
                if "error" in res:
                    raise RuntimeError(f"page {n + 1}: {res['error']}")
                img = QImage(res["samples"], res["w"], res["h"], res["stride"], QImage.Format_RGB888)
                size = img.size().scaled(self.size, Qt.KeepAspectRatio)
                emit({"page": n, "image": img.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)})
            emit({"done": True})
        finally:
            try:
                p.stdin.close()
            except OSError:
                pass
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
