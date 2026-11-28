"""Gisa: turn PDFs into research source notes (Markdown, Obsidian-ready) with a local-AI analysis.

    python research_note.py paper.pdf [more.pdf ...] [--notes DIR] [--model llama3.2]
                            [--no-ai] [--online] [--fulltext]

- Details (title, authors, year, DOI…) come from the PDF; --online fills gaps from Crossref (sends only DOI/title).
- The analysis (summary, key findings, methods, limitations) is made by your local Ollama model, page by page, so
  every finding carries a page number you can check.
- Notes follow SOURCE_NOTES.md, so Adobo adds highlights, Adobo Write cites them, and Obsidian links them.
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
import urllib.request
from datetime import date

import sourcenote as sn

CONFIG = os.path.join(os.path.expanduser("~"), ".gisa.json")
OLD_CONFIG = os.path.join(os.path.expanduser("~"), ".research-bot.json")   # before the rename to Gisa
HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
if not HOST.startswith("http"):
    HOST = "http://" + HOST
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


def ollama(prompt: str, system: str, model: str, timeout=600) -> str:
    body = json.dumps({"model": model, "stream": False, "options": {"temperature": 0.2, "num_ctx": 8192},
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(f"{HOST}/api/chat", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)["message"]["content"].strip()


def ollama_ok() -> bool:
    try:
        with urllib.request.urlopen(f"{HOST}/api/tags", timeout=3):
            return True
    except Exception:
        return False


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
def process(pdf: str, notes: str, model: str, use_ai: bool, online: bool, fulltext: bool, chunk_words: int, log):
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
    return path


def main(argv=None):
    cfg = load_config()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pdfs", nargs="+", help="PDF files (or folders of PDFs)")
    ap.add_argument("--notes", default=os.environ.get("RESEARCH_NOTES_DIR") or cfg.get("notes"),
                    help="folder for the notes, e.g. your Obsidian vault's Sources folder (remembered)")
    ap.add_argument("--model", default=os.environ.get("RESEARCH_MODEL") or cfg.get("model") or "llama3.2")
    ap.add_argument("--no-ai", action="store_true", help="only details + links, no AI analysis")
    ap.add_argument("--online", action="store_true", help="fill details from Crossref (sends DOI/title only)")
    ap.add_argument("--fulltext", action="store_true", help="also write <citekey>.fulltext.md with page sections")
    ap.add_argument("--chunk-words", type=int, default=1500, help="words per AI reading step (smaller = slower, "
                                                                   "fits small models)")
    a = ap.parse_args(argv)
    notes = os.path.abspath(a.notes or os.path.join(os.getcwd(), "notes"))
    os.makedirs(notes, exist_ok=True)
    cfg.update({"notes": notes, "model": a.model})
    save_config(cfg)
    files = []
    for p in a.pdfs:
        if os.path.isdir(p):
            files += [os.path.join(p, f) for f in sorted(os.listdir(p)) if f.lower().endswith(".pdf")]
        elif p.lower().endswith(".pdf") and os.path.exists(p):
            files.append(p)
        else:
            print(f"skip {p}: not a PDF")
    use_ai = not a.no_ai
    if use_ai and not ollama_ok():
        print(f"Ollama isn't reachable at {HOST}. Start it (ollama serve / docker compose up -d) or use --no-ai.")
        return 1
    print(f"Notes folder: {notes}")
    for f in files:
        print(f"• {os.path.basename(f)}")
        try:
            out = process(f, notes, a.model, use_ai, a.online, a.fulltext, a.chunk_words, print)
            print(f"  → {out}")
        except Exception as e:  # noqa: BLE001 - keep going with the other PDFs
            print(f"  ! failed: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
