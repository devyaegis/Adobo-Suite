"""Flask web app."""
from __future__ import annotations

import os
import threading
import traceback
import uuid
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from .matcher import DEFAULTS, analyze
from .paths import data_dir, library_db
from .store import Store
from .text import SUPPORTED, clean, extract_text

HERE = Path(__file__).parent
DATA_DIR = data_dir()
DATA_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024
store = Store(str(library_db()))
JOBS: dict[str, dict] = {}


def _bool(v, default):
    if v is None:
        return default
    return str(v).lower() in ("1", "true", "on", "yes")


def _int(v, default):
    """A positive whole number from a form field, or the default (no 500 error on bad input)."""
    try:
        n = int(v)
    except (TypeError, ValueError):
        return default
    return n if n > 0 else default


def _read_uploads():
    """Return list of (title, filename, text) and list of errors."""
    items, errors = [], []
    for f in request.files.getlist("files"):
        if not f.filename:
            continue
        if not f.filename.lower().endswith(SUPPORTED):
            errors.append(f"{f.filename}: unsupported type (use {', '.join(SUPPORTED)})")
            continue
        try:
            text = extract_text(f.read(), f.filename)
        except Exception as e:
            errors.append(f"{f.filename}: could not read ({e})")
            continue
        if len(text.split()) < 20:
            errors.append(f"{f.filename}: no readable text (scanned PDFs need OCR first)")
            continue
        items.append((Path(f.filename).stem, f.filename, text))
    pasted = clean(request.form.get("text", ""))
    if pasted:
        items.append((request.form.get("title") or "Pasted text", "", pasted))
    return items, errors


@app.get("/")
def index():
    return send_from_directory(HERE / "static", "index.html")


@app.post("/api/check")
def check():
    items, errors = _read_uploads()
    if not items:
        return jsonify(error="; ".join(errors) or "Add a file or paste some text."), 400
    f = request.form
    opts = {
        "check_library": _bool(f.get("check_library"), True),
        "check_web": _bool(f.get("check_web"), DEFAULTS["check_web"]),
        "exclude_quotes": _bool(f.get("exclude_quotes"), True),
        "exclude_refs": _bool(f.get("exclude_refs"), True),
        "min_words": _int(f.get("min_words"), DEFAULTS["min_words"]),
        "web_queries": _int(f.get("web_queries"), DEFAULTS["web_queries"]),
    }
    save = _bool(f.get("save"), True)
    author = f.get("author", "").strip()
    if len(items) == 1 and f.get("title"):
        items[0] = (f.get("title"), items[0][1], items[0][2])

    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"status": "running", "message": "Queued", "progress": 0, "reports": [], "errors": errors}
    threading.Thread(target=_run, args=(jid, items, opts, save, author), daemon=True).start()
    return jsonify(job=jid)


def _run(jid, items, opts, save, author):
    job = JOBS[jid]
    try:
        # Save every file first so a batch is also checked against itself (catches copying between students).
        doc_ids = [store.add_document(t, fn, author, "submission", txt) if save else None for t, fn, txt in items]
        for n, ((title, _fn, text), doc_id) in enumerate(zip(items, doc_ids)):
            def progress(msg, frac, n=n, title=title):
                prefix = f"[{n + 1}/{len(items)}] {title}: " if len(items) > 1 else ""
                job["message"] = prefix + msg
                job["progress"] = round((n + frac) / len(items), 3)

            rep = analyze(text, title, store, opts, author=author, exclude_doc_id=doc_id, progress=progress)
            rep["doc_id"] = doc_id
            job["reports"].append(store.save_report(rep))
        job.update(status="done", progress=1, message="Done")
    except Exception as e:
        traceback.print_exc()
        job.update(status="error", message=str(e))


@app.get("/api/jobs/<jid>")
def job(jid):
    j = JOBS.get(jid)
    return (jsonify(j), 200) if j else (jsonify(error="unknown job"), 404)


@app.get("/api/reports")
def reports():
    return jsonify(store.list_reports())


@app.get("/api/reports/<int:rid>")
def report(rid):
    r = store.get_report(rid)
    return (jsonify(r), 200) if r else (jsonify(error="not found"), 404)


@app.delete("/api/reports/<int:rid>")
def delete_report(rid):
    store.delete_report(rid)
    return jsonify(ok=True)


@app.get("/api/library")
def library():
    return jsonify(store.list_documents())


@app.get("/api/library/<int:doc_id>")
def library_doc(doc_id):
    d = store.get_document(doc_id)
    return (jsonify(d), 200) if d else (jsonify(error="not found"), 404)


@app.post("/api/library")
def library_add():
    items, errors = _read_uploads()
    author = request.form.get("author", "").strip()
    ids = [store.add_document(t, fn, author, request.form.get("kind", "reference"), txt) for t, fn, txt in items]
    return jsonify(added=ids, errors=errors)


@app.delete("/api/library/<int:doc_id>")
def library_delete(doc_id):
    store.delete_document(doc_id)
    return jsonify(ok=True)


def main():
    import webbrowser

    port = int(os.environ.get("HAIN_PORT", 5055))
    url = f"http://127.0.0.1:{port}"
    print(f"Hain (web checker) running at {url}  (data: {DATA_DIR})")
    try:                                   # Dahon's PDF workers start in the background, ready for long books
        import dahon
        dahon.warm()
    except ImportError:
        pass
    if not os.environ.get("HAIN_NO_BROWSER"):
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, threaded=True)
