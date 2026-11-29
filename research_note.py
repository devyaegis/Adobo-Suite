"""Gisa: turn PDFs into research source notes (Markdown, Obsidian-ready) with a local-AI analysis.

    python research_note.py paper.pdf [more.pdf ...] [--notes DIR] [--model llama3.2]
                            [--no-ai] [--online] [--fulltext]

- Details (title, authors, year, DOI…) come from the PDF; --online fills gaps from Crossref (sends only DOI/title).
- The analysis (summary, key findings, methods, limitations) is made by your local Ollama model, page by page, so
  every finding carries a page number you can check.
- Notes follow SOURCE_NOTES.md, so Pagbabasa adds highlights, Sulat cites them, and Obsidian links them.
  Re-running only replaces the "AI analysis" block; your own writing in the note is kept.

Works on its own: no Docker needed (talks to Ollama at $OLLAMA_HOST, default http://127.0.0.1:11434).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date

import activity
import sourcenote as sn

CONFIG = os.path.join(os.path.expanduser("~"), ".gisa.json")
OLD_CONFIG = os.path.join(os.path.expanduser("~"), ".research-bot.json")   # before the rename to Gisa
BLOCK = sn.ANALYSIS_BLOCK

MAP_PROMPT = """You are reading part of a research source. The text is split by page markers like [p. 12].
List the 3 to 6 most important points in this part: claims, findings, numbers, definitions, methods.
Rules:
- One short bullet per point, in your own words, starting with "- ".
- End every bullet with the page it comes from, like (p. 12), taken from the nearest [p. N] marker before it.
- Use only this text. No introduction, no conclusion."""

REDUCE_PROMPT = """You write a reading note about one research source for a researcher.
You get the source's details and bullet points (with page numbers) extracted from every part of it.
Write Markdown with exactly these sections:

**Summary.** 3-4 sentences: what the source is about, how it was done, what it found.

**Key findings**
- 4 to 8 bullets, each ending with its page number like (p. 12), copied from the input bullets.

**Methods & data.** 1-3 sentences (or "Not stated.").

**Limitations.** 1-3 sentences, only if the source mentions them (otherwise "Not stated in the text.").

**Key terms.** a comma-separated list.

Rules: use only the input; keep page numbers exactly as given; never invent numbers or pages."""


# ------------------------------------------------------------------ helpers
def load_config() -> dict:
    for path in (CONFIG, OLD_CONFIG):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return {}


def save_config(cfg: dict):
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except OSError:
        pass


def _host() -> str:
    h = os.environ.get("OLLAMA_HOST") or load_config().get("host") or "http://127.0.0.1:11434"
    h = h.rstrip("/")
    return h if h.startswith("http") else "http://" + h


HOST = _host()
# Use the same context size as any other app sharing the model (Jarvis: 12288): Ollama reloads the model
# whenever num_ctx changes, which on a 6 GB GPU costs seconds per switch.
NUM_CTX = int(os.environ.get("GISA_NUM_CTX") or load_config().get("num_ctx") or 8192)


def ollama(prompt: str, system: str, model: str, timeout=600, _think=True) -> str:
    body = {"model": model, "stream": False, "options": {"temperature": 0.2, "num_ctx": NUM_CTX},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if _think:
        body["think"] = False          # thinking models (qwen3…) answer much faster without it
    req = urllib.request.Request(f"{HOST}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)["message"]["content"].strip()
    except urllib.error.HTTPError as e:
        if e.code == 400 and _think and "think" in e.read().decode(errors="replace"):
            return ollama(prompt, system, model, timeout, _think=False)   # model has no thinking switch
        raise


def ollama_ok() -> bool:
    return ollama_models() is not None


def ollama_models() -> list[str] | None:
    """Installed model names, or None if Ollama can't be reached."""
    try:
        with urllib.request.urlopen(f"{HOST}/api/tags", timeout=3) as r:
            return [m.get("name", "") for m in json.load(r).get("models", [])]
    except Exception:
        return None


def has_model(installed: list[str], model: str) -> bool:
    """'llama3.2' matches 'llama3.2:latest', as Ollama itself does."""
    want = model if ":" in model else model + ":latest"
    return any(name in (model, want) for name in installed)


def page_texts(pdf: str) -> list[tuple[str, str]]:
    import pymupdf
    with pymupdf.open(pdf) as doc:
        labels = sn.page_labels(doc)
        out = []
        for i, page in enumerate(doc):
            t = page.get_text("text", flags=pymupdf.TEXT_DEHYPHENATE)
            out.append((labels[i], " ".join(t.split())))
    return out


def chunks(pages: list[tuple[str, str]], words: int) -> list[str]:
    out, cur, n = [], [], 0
    for label, text in pages:
        w = len(text.split())
        if cur and n + w > words:
            out.append("\n\n".join(cur))
            cur, n = [], 0
        # very long pages are split, keeping the page marker on each piece
        toks = text.split()
        for i in range(0, max(1, len(toks)), words):
            piece = " ".join(toks[i:i + words])
            if piece:
                cur.append(f"[p. {label}] {piece}")
                n += min(words, len(toks) - i)
            if n >= words:
                out.append("\n\n".join(cur))
                cur, n = [], 0
    if cur:
        out.append("\n\n".join(cur))
    return out


def check_pages(md: str, labels: set[str]) -> str:
    """Mark page references that don't exist in the PDF instead of passing them on silently."""
    def fix(m):
        pages = re.findall(r"[\dixvlc]+", m.group(1), re.I)
        return m.group(0) if pages and all(p in labels for p in pages) else "(p. ?)"
    return re.sub(r"\(pp?\.\s*([\dixvlc]+(?:\s*[-–]\s*[\dixvlc]+)?)\)", fix, md, flags=re.I)


def analyse(meta: sn.SourceMeta, pages, model: str, chunk_words: int, log) -> str:
    parts = chunks(pages, chunk_words)
    bullets = []
    for i, part in enumerate(parts, 1):
        log(f"  reading part {i}/{len(parts)} …")
        bullets.append(ollama(part, MAP_PROMPT, model))
    head = f"TITLE: {meta.title}\nAUTHORS: {'; '.join(meta.authors)}\nYEAR: {meta.year}\n"
    log("  writing the note …")
    out = ollama(head + "\nBULLETS:\n" + "\n".join(bullets), REDUCE_PROMPT, model)
    return check_pages(out, {label for label, _ in pages})


# ------------------------------------------------------------------ main
def process(pdf: str, notes: str, model: str, use_ai: bool, online: bool, fulltext: bool, chunk_words: int, log,
            tags=()):
    pdf = os.path.abspath(pdf)
    existing = sn.find_note_for_pdf(notes, pdf) if os.path.isdir(notes) else None
    if existing:
        meta, _, _ = sn.read_note(existing)
        meta.pdf = meta.pdf or pdf
        log(f"  updating {os.path.basename(existing)}")
    else:
        meta = sn.guess_from_pdf(pdf)
    if online:
        found = sn.crossref(doi=meta.doi) if meta.doi else sn.crossref(title=meta.title)
        if found:
            found.pdf = pdf
            meta = sn.merge(meta, found) if existing else sn.merge(found, meta)
            log("  details from Crossref")
        else:
            log("  Crossref: nothing found")
    meta.citekey = meta.citekey or sn.make_citekey(meta)
    path = existing or os.path.join(notes, sn.note_filename(meta))
    pages = page_texts(pdf)
    blocks = {}
    links = []
    if fulltext:
        ft = os.path.join(os.path.dirname(path), f"{meta.citekey}.fulltext.md")
        with open(ft, "w", encoding="utf-8") as f:
            f.write(f"# {meta.title} (full text)\n\nSource note: [[{os.path.splitext(os.path.basename(path))[0]}]]\n\n")
            for label, text in pages:
                f.write(f"## p. {label}\n\n{text}\n\n")
        links.append(f"Full text: [[{meta.citekey}.fulltext]]")
        log(f"  full text → {os.path.basename(ft)}")
    if use_ai:
        t = time.time()
        body = analyse(meta, pages, model, chunk_words, log)
        stamp = (f"*Gisa ({model}) · {date.today().isoformat()} · {len(pages)} pages · AI output: check against the "
                 f"source before citing.*")
        blocks[BLOCK] = ("AI analysis", "\n\n".join([stamp, body] + links))
        log(f"  analysis done in {time.time() - t:.0f}s")
    elif links:
        blocks[BLOCK] = ("AI analysis", "\n\n".join(["*No AI analysis (run without --no-ai).*"] + links))
    if not meta.complete():
        log("  ! some details are missing (title/authors/year). Fill them in the note, or use --online.")
    sn.write_note(path, meta, blocks)
    if tags:                                    # e.g. the Isip skill this source belongs to
        with open(path, encoding="utf-8") as f:
            text = f.read()
        have = sn.read_frontmatter(text).get("tags")
        have = have if isinstance(have, list) else [have] if have else []
        merged = list(dict.fromkeys([str(t) for t in have] + [t for t in tags if t]))
        with open(path, "w", encoding="utf-8") as f:
            f.write(sn.update_frontmatter(text, {"tags": merged}))
    activity.record("gisa", "source-note", ref=path, note="AI analysis" if use_ai else "details")
    return path


def describe_error(e: Exception, model: str) -> str:
    """A short, human reason for a failed PDF."""
    if isinstance(e, urllib.error.HTTPError) and e.code == 404:
        return f"the model “{model}” isn't installed. Run: ollama pull {model}"
    if isinstance(e, urllib.error.URLError):
        return f"lost the connection to Ollama at {HOST} ({e.reason})"
    if isinstance(e, TimeoutError):
        return "Ollama took too long to answer. Try a smaller --chunk-words or a smaller model"
    return str(e) or e.__class__.__name__


def positive_int(s: str) -> int:
    try:
        n = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got “{s}”") from None
    if n < 100:
        raise argparse.ArgumentTypeError("use at least 100 words per step")
    return n


EXAMPLES = """examples:
  gisa paper.pdf                                  one PDF, notes go to the remembered folder (or ./notes)
  gisa papers/ --notes "D:/Vault/Sources"         every PDF in a folder, into your Obsidian vault
  gisa paper.pdf --online --fulltext              fill details from Crossref, also save the full text
  gisa paper.pdf --no-ai                          details and links only; Ollama not needed

Ollama is read from $OLLAMA_HOST, else "host" in ~/.gisa.json (default http://127.0.0.1:11434). The notes
folder and model are remembered there too; "num_ctx" sets the context size (default 8192)."""


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):      # “•” and “→” must not crash a redirected Windows console
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    cfg = load_config()
    ap = argparse.ArgumentParser(prog="gisa", description=__doc__.split("\n\n")[0], epilog=EXAMPLES,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdfs", nargs="+", metavar="PDF", help="PDF files, or folders of PDFs")
    ap.add_argument("--notes", metavar="DIR", default=os.environ.get("RESEARCH_NOTES_DIR") or cfg.get("notes"),
                    help="folder for the notes, e.g. your Obsidian vault's Sources folder (remembered)")
    ap.add_argument("--model", default=os.environ.get("RESEARCH_MODEL") or cfg.get("model") or "llama3.2",
                    help="Ollama model for the analysis (remembered; default %(default)s)")
    ap.add_argument("--no-ai", action="store_true", help="only details + links, no AI analysis")
    ap.add_argument("--online", action="store_true", help="fill details from Crossref (sends DOI/title only)")
    ap.add_argument("--fulltext", action="store_true", help="also write <citekey>.fulltext.md with page sections")
    ap.add_argument("--tag", action="append", default=[], metavar="TAG",
                    help="add a tag to the note's frontmatter, e.g. the Isip skill it belongs to (repeatable)")
    ap.add_argument("--no-save", action="store_true", help=argparse.SUPPRESS)   # Isip: don't remember these choices
    ap.add_argument("--chunk-words", type=positive_int, default=1500, metavar="N",
                    help="words per AI reading step; smaller fits small models but is slower (default %(default)s)")
    a = ap.parse_args(argv)
    files = []
    for p in a.pdfs:
        if os.path.isdir(p):
            found = [os.path.join(p, f) for f in sorted(os.listdir(p)) if f.lower().endswith(".pdf")]
            if not found:
                print(f"skip {p}: no PDFs in this folder", file=sys.stderr)
            files += found
        elif not os.path.exists(p):
            print(f"skip {p}: file not found", file=sys.stderr)
        elif p.lower().endswith(".pdf"):
            files.append(p)
        else:
            print(f"skip {p}: not a PDF", file=sys.stderr)
    if not files:
        print("Nothing to do: give one or more PDF files or folders (see gisa --help).", file=sys.stderr)
        return 2
    use_ai = not a.no_ai
    if use_ai:
        installed = ollama_models()
        if installed is None:
            print(f"Ollama isn't reachable at {HOST}. Start it (ollama serve, or docker compose up -d), "
                  "or run with --no-ai for details and links only.", file=sys.stderr)
            return 1
        if not has_model(installed, a.model):
            have = ", ".join(installed) or "none"
            print(f"The model “{a.model}” isn't installed in Ollama (installed: {have}).\n"
                  f"Run: ollama pull {a.model}   or choose one with --model.", file=sys.stderr)
            return 1
    notes = os.path.abspath(a.notes or os.path.join(os.getcwd(), "notes"))
    try:
        os.makedirs(notes, exist_ok=True)
    except OSError as e:
        print(f"Can't use the notes folder {notes}: {e.strerror or e}", file=sys.stderr)
        return 1
    if not a.no_save:
        cfg.update({"notes": notes, "model": a.model})
        save_config(cfg)
    print(f"Notes folder: {notes}")
    failed = 0
    try:
        for f in files:
            print(f"• {os.path.basename(f)}")
            try:
                out = process(f, notes, a.model, use_ai, a.online, a.fulltext, a.chunk_words, print, a.tag)
                print(f"  → {out}")
            except Exception as e:  # noqa: BLE001 - keep going with the other PDFs
                failed += 1
                print(f"  ! failed: {describe_error(e, a.model)}")
    except KeyboardInterrupt:
        print("\nStopped. Notes written so far are kept.")
        return 130
    if failed:
        print(f"{failed} of {len(files)} PDF(s) failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
