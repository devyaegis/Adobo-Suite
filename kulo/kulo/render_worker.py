"""Background page renderer process.

Started by render.RenderService as `python -m kulo.render_worker`. It reads length-prefixed pickled
requests on stdin and answers on stdout, so slow pages (e.g. scanned books with JPEG 2000 images)
are decoded here instead of freezing the window. The document arrives through the pipe (never via a
file on disk) whenever it changes. It exits when stdin closes (the app quit or the worker was stopped).
"""
from __future__ import annotations

import os
import pickle
import struct
import sys


def _read_exact(f, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = f.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return bytes(buf)


def serve():
    inp = os.fdopen(os.dup(0), "rb", buffering=0)
    out = os.fdopen(os.dup(1), "wb")
    # anything printed by accident must not corrupt the protocol on stdout
    sys.stdout = sys.stderr
    import dahon as pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.store_maxsize = 128 * 1024 * 1024   # decoded-image cache per worker
    doc, version = None, None
    while True:
        head = _read_exact(inp, 4)
        if head is None:
            break
        body = _read_exact(inp, struct.unpack("<I", head)[0])
        if body is None:
            break
        msg = pickle.loads(body)
        if msg.get("op") == "quit":
            break
        try:
            if msg.get("data") is not None:               # a new version of the document
                if doc is not None:
                    doc.close()
                doc, version = None, None
                doc = pymupdf.open(stream=msg["data"], filetype="pdf")
                if doc.needs_pass and not doc.authenticate(msg.get("password") or ""):
                    raise PermissionError("password needed")
                version = msg["version"]
            if doc is None or version != msg["version"]:
                raise RuntimeError("document version not loaded")
            page = doc[msg["page"]]
            s = msg["scale"]
            # annots=False: the page content alone (used under previews); never changes the document
            pix = page.get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False, annots=bool(msg.get("annots", True)))
            res = {"id": msg["id"], "w": pix.width, "h": pix.height, "stride": pix.stride, "samples": pix.samples}
        except Exception as e:  # noqa: BLE001 - report, keep serving
            res = {"id": msg["id"], "error": f"{type(e).__name__}: {e}"}
        data = pickle.dumps(res, protocol=pickle.HIGHEST_PROTOCOL)
        out.write(struct.pack("<I", len(data)))
        out.write(data)
        out.flush()


if __name__ == "__main__":
    serve()
