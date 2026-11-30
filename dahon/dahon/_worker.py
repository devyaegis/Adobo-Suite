"""A Dahon worker process. Not meant to be run by hand.

One-shot (started by dahon._parallel): reads one pickled job on stdin, runs it with the same page code as the
parent, writes the pickled result, exits.
Serving (started by dahon.warm(), argument "serve"): the same, job after job, each framed by an 8-byte length,
until stdin closes (the parent exited or closed the pool). A failing job answers (False, message) and the worker
carries on.
"""
import pickle
import sys


_OPEN = {"key": None, "doc": None}     # serving: the document of the last batch stays open for the next one


def _release():
    if _OPEN["doc"] is not None:
        _OPEN["doc"].close()
    _OPEN["key"], _OPEN["doc"] = None, None


def _run(job, keep: bool = False):
    import os
    from dahon import Document, _run_job
    if job.get("release"):              # the job is over: let go of the file (Windows locks open files)
        _release()
        return []
    src = job["src"]
    if not keep or isinstance(src, bytes):
        doc = (Document(stream=src, password=job["password"]) if isinstance(src, bytes)
               else Document(src, password=job["password"]))
        try:
            return _run_job(doc, job["job"], job["pages"])
        finally:
            doc.close()
    st = os.stat(src)
    key = (os.path.abspath(src), st.st_size, st.st_mtime_ns, job["password"])   # a changed file is reopened
    if _OPEN["key"] != key:
        _release()
        _OPEN["doc"] = Document(src, password=job["password"])
        _OPEN["key"] = key
    return _run_job(_OPEN["doc"], job["job"], job["pages"])


def _read(stream, n):
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


IDLE_EXIT = 600         # s: an idle worker leaves (the pool comes back up when it's next needed)


def serve():
    import queue
    import threading
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    jobs = queue.Queue()

    def reader():                      # blocking reads in a thread, so the idle timer below can run
        while True:
            head = _read(inp, 8)
            body = _read(inp, int.from_bytes(head, "little")) if head else None
            jobs.put(body)
            if body is None:
                return

    import dahon  # noqa: F401 - load PDFium now, then say so: the parent hands out work to ready workers only
    out.write(b"R")
    out.flush()
    threading.Thread(target=reader, daemon=True).start()
    while True:
        try:
            body = jobs.get(timeout=IDLE_EXIT)
        except queue.Empty:
            return
        if body is None:
            return
        try:
            reply = (True, _run(pickle.loads(body), keep=True))
        except Exception as e:  # noqa: BLE001 - report it; the parent falls back to doing the job itself
            reply = (False, f"{type(e).__name__}: {e}")
        data = pickle.dumps(reply, protocol=pickle.HIGHEST_PROTOCOL)
        out.write(len(data).to_bytes(8, "little") + data)
        out.flush()


def main():
    if "serve" in sys.argv[1:]:
        serve()
        return
    job = pickle.load(sys.stdin.buffer)
    result = _run(job)
    sys.stdout.buffer.write(pickle.dumps(result, protocol=pickle.HIGHEST_PROTOCOL))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
