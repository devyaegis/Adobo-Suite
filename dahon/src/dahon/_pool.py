"""Worker processes for long whole-document jobs, and the per-page jobs they run."""
from __future__ import annotations

import os
import sys

import pypdfium2 as _pdfium

from ._geometry import Rect


# ------------------------------------------------------------------ worker processes for long documents
# PDFium isn't thread-safe, so long whole-document jobs are shared with worker processes. Each opens the file
# itself and runs the same page code as here, so results are identical.
#
# How the work is shared: the pages are cut into small batches; this process and every worker that is up take
# the next batch whenever they're free. Fast cores do more, slow ones less (laptops mix both), and workers still
# starting up simply join in late, so nothing waits for them. Any batch a worker fails to return (it crashed,
# hung, or answered oddly) is done here instead, so a result is never missing or wrong; only slower.
#
# The workers stay up (a pool) for later jobs, and leave after 10 idle minutes. An app that stays open can start
# them early with dahon.warm(). Nothing runs in workers for short jobs, or in a frozen app.
_COST = {"text": 0.003, "words": 0.0065, "blocks": 0.0035, "dict": 0.012, "annot_pages": 0.0017,
         "annots": 0.0018}  # s per page
_WORTH_STARTING = 0.35    # s of work at least, before starting workers (they take ~0.3 s to come up)
_BATCH_SECONDS = 0.05     # aim for this much work per batch: small enough to balance, big enough to be cheap
# started with -I -S (no site, no environment): it gets exactly the two folders it needs, which is faster
_BOOT = "import sys; sys.path[:0] = sys.argv[1:3]; from dahon._worker import main; main()"
_POOL = None


def _worker_count() -> int:
    if getattr(sys, "frozen", False) or not sys.executable:
        return 0
    env = os.environ.get("DAHON_WORKERS", "")
    # every core but this process's (measured: 7 workers on an 8-thread laptop beat 3 by ~1.8x)
    return int(env) if env.strip().isdigit() else min(max((os.cpu_count() or 2) - 1, 0), 12)


class _Pool:
    def __init__(self, n: int):
        import threading
        self.n = n
        self.lock = threading.Lock()             # one job at a time; a second caller just works alone
        self.procs: list = [None] * n
        self.ready = [threading.Event() for _ in range(n)]
        self.closed = False
        threading.Thread(target=self._spawn, daemon=True).start()   # never makes the caller wait

    def _spawn(self):
        import subprocess
        import threading
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        pkg_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        lib_dir = os.path.dirname(os.path.dirname(os.path.abspath(_pdfium.__file__)))
        for i in range(self.n):
            if self.closed:
                return
            try:
                p = subprocess.Popen([sys.executable, "-I", "-S", "-c", _BOOT, pkg_dir, lib_dir, "serve"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=flags)
            except OSError:
                return
            self.procs[i] = p
            threading.Thread(target=self._await_ready, args=(i, p), daemon=True).start()

    def _await_ready(self, i: int, p):
        try:
            if p.stdout.read(1) == b"R":           # the worker has loaded PDFium and waits for work
                self.ready[i].set()
        except (OSError, ValueError):
            pass

    def usable(self) -> bool:
        return not self.closed and any(p is None or p.poll() is None for p in self.procs)

    def close(self):
        self.closed = True
        for p in self.procs:                      # workers hold nothing worth finishing: stop them now
            if p is not None:
                try:
                    p.kill()
                    p.wait(timeout=2)
                except Exception:  # noqa: BLE001
                    pass


def warm(workers: int | None = None) -> int:
    """Start Dahon's worker processes now, in the background, so a later long-document job doesn't wait for them.
    For apps that stay open; harmless to call again. Returns how many workers are (being) started."""
    global _POOL
    n = _worker_count() if workers is None else max(int(workers), 0)
    if n < 1:
        return 0
    if _POOL is not None and _POOL.usable() and _POOL.n == n:
        return n
    _close_pool()
    _POOL = _Pool(n)
    import atexit
    atexit.register(_close_pool)
    return n


def _close_pool():
    global _POOL
    if _POOL is not None:
        _POOL.close()
        _POOL = None


def _parallel(doc: Document, job: tuple, pages: list[int]):
    """The job's per-page results, shared with worker processes; None to run it here as usual instead."""
    global _POOL
    c = _COST.get(job[1] if job[0] == "text" else job[0], 0.005)
    pool = _POOL
    if pool is not None and not pool.usable():     # its workers left after idling: start again for later
        _close_pool()
        pool = None
    if pool is None:
        if len(pages) * c < _WORTH_STARTING or _worker_count() < 1:
            return None
        # started by a job (not by an app's warm()): one worker per physical core, so starting them doesn't
        # crowd out the job itself; an app that wants every core calls dahon.warm() early
        warm(max(min(_worker_count(), (os.cpu_count() or 2) // 2), 1))
        pool = _POOL
        if pool is None:
            return None
    elif len(pages) * c < 0.02:                     # a couple of pages: not worth even a message
        return None
    if not pool.lock.acquire(blocking=False):
        return None
    try:
        return _share(pool, doc, job, pages, c)
    finally:
        pool.lock.release()


def _share(pool: _Pool, doc: Document, job: tuple, pages: list[int], c: float) -> list:
    import pickle
    import tempfile
    import threading
    import time
    size = max(1, int(_BATCH_SECONDS / c))
    batches = [pages[i:i + size] for i in range(0, len(pages), size)]
    results: list = [None] * len(batches)
    queue = list(range(len(batches)))[::-1]        # pop() takes the next batch, in page order
    qlock = threading.Lock()
    trouble = []

    def take():
        with qlock:
            return queue.pop() if queue else None

    src, tmp = doc._src, None
    if isinstance(src, bytes):                     # opened from memory: workers read one temporary copy
        fd, tmp = tempfile.mkstemp(prefix="dahon-", suffix=".pdf")
        with os.fdopen(fd, "wb") as f:
            f.write(src)
        src = tmp

    def feed(i: int):
        while not pool.ready[i].wait(0.01):        # not up yet: join in later, unless there's nothing left
            with qlock:
                if not queue:
                    return
            if pool.closed:
                return
        p = pool.procs[i]
        while True:
            k = take()
            if k is None:
                return
            try:
                data = pickle.dumps({"src": src, "password": doc._password, "job": job, "pages": batches[k]},
                                    protocol=pickle.HIGHEST_PROTOCOL)
                p.stdin.write(len(data).to_bytes(8, "little") + data)
                p.stdin.flush()
                from dahon._worker import _read
                head = _read(p.stdout, 8)
                body = _read(p.stdout, int.from_bytes(head, "little")) if head else None
                if body is None:
                    raise OSError("a Dahon worker stopped")
                ok, value = pickle.loads(body)
                if not ok or not isinstance(value, list) or len(value) != len(batches[k]):
                    raise ValueError("a Dahon worker answered oddly")
                results[k] = value
            except Exception:  # noqa: BLE001 - this worker is out; its batch gets done here
                trouble.append(i)
                return

    try:
        feeders = [threading.Thread(target=feed, args=(i,), daemon=True) for i in range(pool.n)]
        for t in feeders:
            t.start()
        start = time.perf_counter()
        while True:                                # this process works through batches too
            k = take()
            if k is None:
                break
            results[k] = _run_job(doc, job, batches[k])
        # wait for batches still out with workers, but never long: a slow one is redone here
        deadline = time.perf_counter() + max(5.0, 4 * (time.perf_counter() - start))
        for t in feeders:
            t.join(max(0.0, deadline - time.perf_counter()))
        stuck = any(t.is_alive() for t in feeders)
        done = list(results)                       # a snapshot: a late worker can't change it now
        if not stuck and not trouble:              # workers keep the file open between batches: release it
            try:
                rel = pickle.dumps({"release": True}, protocol=pickle.HIGHEST_PROTOCOL)
                from dahon._worker import _read
                for i, p in enumerate(pool.procs):
                    if p is not None and pool.ready[i].is_set() and p.poll() is None:
                        p.stdin.write(len(rel).to_bytes(8, "little") + rel)
                        p.stdin.flush()
                        head = _read(p.stdout, 8)
                        if not head or _read(p.stdout, int.from_bytes(head, "little")) is None:
                            raise OSError("a Dahon worker stopped")
            except (OSError, ValueError):
                trouble.append(-1)
        for k, r in enumerate(done):
            if r is None:
                done[k] = _run_job(doc, job, batches[k])
        if stuck or trouble:                       # a worker misbehaved: start clean next time
            pool.close()
            if _POOL is pool:
                _close_pool()
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
    out = []
    for r in done:
        out += r
    return out


def _annots_area(anns) -> tuple:
    """The area a page's annotations cover (their rects and quad points), 3 pt around it."""
    xs, ys = [], []
    for a in anns:
        for p in (a.vertices or []):
            xs.append(p[0])
            ys.append(p[1])
        xs += [a.rect[0], a.rect[2]]
        ys += [a.rect[1], a.rect[3]]
    return (min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3)


def _is_rect_list(c) -> bool:
    return isinstance(c, (list, tuple)) and len(c) > 0 and isinstance(c[0], (list, tuple, Rect))


def _run_job(doc: Document, job: tuple, pages: list[int]) -> list:
    if job[0] == "text":
        _, option, flags, sort, clipmap = job
        out = []
        for i in pages:
            clip = clipmap.get(i) if clipmap else None
            if clip is not None and _is_rect_list(clip):
                if option == "dict":
                    raise ValueError("several clips at once work for text, words and blocks, not dict")
                parts = [doc[i].get_text(option, flags=flags, sort=sort, clip=c) for c in clip]
                out.append("".join(parts) if option == "text" else [x for part in parts for x in part])
            else:
                out.append(doc[i].get_text(option, flags=flags, sort=sort, clip=clip))
        return out
    if job[0] == "annot_pages":
        return [doc[i]._has_annots() for i in pages]
    if job[0] == "annots":
        near = job[1]
        out = []
        for i in pages:
            anns = list(doc[i].annots())
            if near is None:
                out.append(anns)
            elif not anns:
                out.append((anns, None))
            else:
                out.append((anns, doc[i].get_text("words", sort=near[0], clip=_annots_area(anns))))
        return out
    raise ValueError(f"unknown job {job[0]!r}")


# used inside functions only; imported last because these modules import this one too
from ._document import Document  # noqa: E402
