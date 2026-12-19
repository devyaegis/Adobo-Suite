"""Gisa: turn PDFs into research source notes (Markdown, Obsidian-ready) with a local-AI analysis.

    python research_note.py paper.pdf [more.pdf ...] [--notes DIR] [--model llama3.2]
                            [--no-ai] [--online] [--fulltext]

- Details (title, authors, year, DOI…) come from the PDF; --online fills gaps from Crossref (sends only DOI/title).
- The analysis (summary, key findings, methods, limitations) is made by your local Ollama model, page by page, so
  every finding carries a page number you can check.
- Notes follow SOURCE_NOTES.md, so Kulo adds highlights, Hain cites them, and Obsidian links them.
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
import pageguard
import sourcenote as sn

CONFIG = os.path.join(os.path.expanduser("~"), ".gisa.json")
OLD_CONFIG = os.path.join(os.path.expanduser("~"), ".research-bot.json")   # before the rename to Gisa
BLOCK = sn.ANALYSIS_BLOCK

MAP_PROMPT = """You are reading part of a research source. The text is split by page markers like [p. 12].
List the 3 to 8 most important points in this part: claims, findings, numbers, definitions, methods.
Rules:
- One short bullet per point, in your own words, like: "- [kind] point (p. 12)". kind is one of: finding,
  statistic, definition, method, claim, recommendation.
- End every bullet with the page it comes from, like (p. 12), taken from the nearest [p. N] marker before it.
- Each bullet must make sense on its own (name the subject; no "it" or "this study").
- Keep numbers and units exactly as written ("four degrees" stays "four degrees", never "4°C").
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

Rules: use only the input; keep page numbers, numbers and units exactly as given; never invent numbers or pages.
Start each section label exactly as shown, e.g. "**Key terms.** a, b, c"."""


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


SHOW_PROGRESS = False     # the command line turns this on: a token counter on stderr while the model writes


class Ticker:
    """Progress while the model writes: "  part 2/5 · 143 tokens" on a terminal, a dot per 50 tokens otherwise."""

    def __init__(self, label: str = "Gisa is writing", stream=None):
        self.label, self.stream, self.n, self.dots = label, stream or sys.stderr, 0, 0
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)())

    def __call__(self, tokens: int):
        self.n = tokens
        try:
            if self.tty:
                self.stream.write(f"\r    {self.label} · {tokens} tokens")
            elif tokens // 50 > self.dots:
                self.dots = tokens // 50
                self.stream.write(".")
            self.stream.flush()
        except (OSError, ValueError):
            pass

    def close(self):
        try:
            if self.tty and self.n:
                self.stream.write("\r" + " " * (len(self.label) + 24) + "\r")
            elif self.dots:
                self.stream.write("\n")
            self.stream.flush()
        except (OSError, ValueError):
            pass


def ollama(prompt: str, system: str, model: str, timeout=600, _think=True, progress=None, label="") -> str:
    """The model's answer, streamed: progress(tokens_so_far) is called as it writes (on the command line a
    counter is shown on stderr when no callback is given)."""
    ticker = None
    if progress is None and SHOW_PROGRESS:
        progress = ticker = Ticker(label or "Gisa is writing")
    body = {"model": model, "stream": True, "options": {"temperature": 0.2, "num_ctx": NUM_CTX},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if _think:
        body["think"] = False          # thinking models (qwen3…) answer much faster without it
    req = urllib.request.Request(f"{HOST}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return read_stream(r, progress)
    except urllib.error.HTTPError as e:
        if e.code == 400 and _think and "think" in e.read().decode(errors="replace"):
            return ollama(prompt, system, model, timeout, False, progress, label)   # model has no thinking switch
        raise
    finally:
        if ticker:
            ticker.close()


def read_stream(lines, progress=None) -> str:
    """Join Ollama's streamed chat reply (one JSON object per line)."""
    parts, n = [], 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        if d.get("error"):
            raise RuntimeError(f"Ollama: {d['error']}")
        piece = (d.get("message") or {}).get("content", "")
        if piece:
            parts.append(piece)
            n += 1
            if progress:
                progress(n)
        if d.get("done"):
            break
    return "".join(parts).strip()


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
    pymupdf = sn._pdf_lib()
    with pymupdf.open(pdf) as doc:
        labels = sn.page_labels(doc)
        flags = pymupdf.TEXT_DEHYPHENATE
        # Dahon reads every page in one go (in parallel for long PDFs); PyMuPDF page by page
        texts = (doc.get_texts("text", flags=flags) if hasattr(doc, "get_texts")
                 else [page.get_text("text", flags=flags) for page in doc])
        out = [(labels[i], " ".join(t.split())) for i, t in enumerate(texts)]
    return out


def is_scan(pdf: str) -> bool:
    """Most pages are images with (almost) no text: a scan. A short text PDF is not a scan."""
    pymupdf = sn._pdf_lib()
    try:
        with pymupdf.open(pdf) as doc:
            n = doc.page_count
            texts = doc.get_texts("text") if hasattr(doc, "get_texts") else [p.get_text("text") for p in doc]
            scans = sum(1 for i, t in enumerate(texts) if len("".join(t.split())) < 30 and doc[i].get_images(full=False))
    except Exception:  # noqa: BLE001
        return False
    return n > 0 and scans >= max(1, round(n * 0.6))


def _kulo_ocr():
    """Kulo's text recognition, when Kulo sits next to Gisa (the Adobo suite) or is installed."""
    suite = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kulo")
    if os.path.isfile(os.path.join(suite, "kulo", "ocr.py")) and suite not in sys.path:
        sys.path.insert(0, suite)
    try:
        from kulo import ocr     # noqa: PLC0415
        return ocr
    except ImportError:
        return None


def _dahon_ocr():
    """Dahon's text recognition (the Tesseract program), when Dahon and Tesseract are installed."""
    try:
        from dahon import ocr     # noqa: PLC0415
    except ImportError:
        return None
    return ocr if ocr.available() else None


def ocr_page_texts(pdf: str, log) -> list[tuple[str, str]] | None:
    """A scan's text, recognised page by page (in memory: the PDF itself isn't changed): with Dahon and the
    Tesseract program when installed, else with Kulo. None when text recognition isn't available."""
    ocr = _dahon_ocr()
    if ocr is not None:
        import dahon     # noqa: PLC0415
        lang = ocr.default_language()
        out = []
        with dahon.open(pdf) as doc:
            labels = sn.page_labels(doc)
            log(f"  scanned PDF: recognising its text ({doc.page_count} pages, {lang}; 2-5 s per page) …")
            for i in range(doc.page_count):
                try:
                    words = ocr.recognise(doc[i], lang, ocr.DPI)
                except Exception as e:  # noqa: BLE001 - one bad page never stops the note
                    log(f"  ! page {labels[i]}: {e}")
                    words = []
                out.append((labels[i], " ".join(w[4] for w in words)))
                if (i + 1) % 10 == 0:
                    log(f"  … {i + 1}/{doc.page_count} pages")
        return out
    import dahon as pymupdf     # noqa: PLC0415 - Kulo's recognition works on Dahon pages
    ocr = _kulo_ocr()
    if ocr is None:
        log("  ! this PDF is a scan (no text) and Kulo's text recognition isn't available: install the Adobo "
            "suite, or run `kulo ocr` on it first")
        return None
    td = ocr.tessdata()
    langs = ocr.languages(td)
    if not td or not langs:
        log("  ! this PDF is a scan (no text). " + ocr.INSTALL_HELP.splitlines()[0] + " "
            + ocr.INSTALL_HELP.splitlines()[1].strip())
        return None
    lang = ocr.default_language(langs)
    out = []
    with pymupdf.open(pdf) as doc:
        labels = sn.page_labels(doc)
        log(f"  scanned PDF: recognising its text with Kulo ({doc.page_count} pages, {lang}; 2-5 s per page) …")
        for i, page in enumerate(doc):
            try:
                words = ocr.recognise(page, lang, ocr.DPI, td)
            except Exception as e:  # noqa: BLE001 - one bad page never stops the note
                log(f"  ! page {labels[i]}: {e}")
                words = []
            out.append((labels[i], " ".join(w[4] for w in words)))
            if (i + 1) % 10 == 0:
                log(f"  … {i + 1}/{doc.page_count} pages")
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


def check_pages(md: str, pages) -> str:
    """Tidy the model's Markdown and check its page citations against the PDF's pages ([(label, text)]): a claim
    not on its cited page moves to the page that holds it, or is marked (p. ?). A set of labels only checks that
    the pages exist."""
    return pageguard.guard(pageguard.tidy(md), pages)


def analyse(meta: sn.SourceMeta, pages, model: str, chunk_words: int, log) -> tuple[str, list[dict]]:
    """(the reading note, the claims found part by part: [{text, kind, loc}])."""
    import knowledge
    parts = chunks(pages, chunk_words)
    bullets = []
    for i, part in enumerate(parts, 1):
        log(f"  reading part {i}/{len(parts)} …")
        bullets.append(check_pages(ollama(part, MAP_PROMPT, model, label=f"part {i}/{len(parts)}"), pages))
    head = f"TITLE: {meta.title}\nAUTHORS: {'; '.join(meta.authors)}\nYEAR: {meta.year}\n"
    log("  writing the note …")
    out = ollama(head + "\nBULLETS:\n" + "\n".join(bullets), REDUCE_PROMPT, model, label="writing the note")
    claims = [c for c in knowledge.parse_claims("\n".join(bullets)) if c["loc"] != "?"]
    return check_pages(out, pages), claims


# ------------------------------------------------------------------ main
def process(pdf: str, notes: str, model: str, use_ai: bool, online: bool, fulltext: bool, chunk_words: int, log,
            tags=(), kb=True):
    """A PDF -> its source note (details, AI analysis, claims in the knowledge pool)."""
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
    if (use_ai or fulltext) and is_scan(pdf):
        recognised = ocr_page_texts(pdf, log)
        if recognised and any(t for _, t in recognised):
            pages, fulltext = recognised, True     # keep the recognised text, so ask and --deep can re-read it
    return _finish(meta, pages, path, model, use_ai, fulltext, chunk_words, log, tags, kb, "pages")


def process_web(url: str, notes: str, model: str, use_ai: bool, chunk_words: int, log, tags=(), kb=True):
    """A web page -> its source note. Its text is saved too (<citekey>.fulltext.md), so `brief --deep` can re-read it."""
    import web
    meta, sections, accessed = web.page(url)
    existing = next((p for p in sn.find_notes(notes) if not p.endswith(".fulltext.md")
                     and sn.read_note(p)[0].url.rstrip("/") == meta.url.rstrip("/")), None) if os.path.isdir(notes) else None
    if existing:
        old, _, _ = sn.read_note(existing)
        meta.citekey = old.citekey
        log(f"  updating {os.path.basename(existing)}")
    meta.citekey = meta.citekey or sn.make_citekey(meta)
    path = existing or os.path.join(notes, sn.note_filename(meta))
    path = _finish(meta, sections, path, model, use_ai, True, chunk_words, log, tags, kb, "sections")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(sn.update_frontmatter(text, {"accessed": accessed}))
    return path


def _web_locators(md: str) -> str:
    """Web pages have sections, not pages: (p. 3) -> (§3)."""
    return re.sub(r"\(pp?\.\s*([\d?]+(?:\s*[-–,]\s*\d+)*)\)", r"(§\1)", md)


def _finish(meta, pages, path, model, use_ai, fulltext, chunk_words, log, tags, kb, unit):
    blocks, links, claims = {}, [], []
    if fulltext:
        ft = os.path.join(os.path.dirname(path), f"{meta.citekey}.fulltext.md")
        os.makedirs(os.path.dirname(os.path.abspath(ft)), exist_ok=True)
        mark = "p. " if unit == "pages" else "§"
        with open(ft, "w", encoding="utf-8") as f:
            f.write(f"# {meta.title} (full text)\n\nSource note: [[{os.path.splitext(os.path.basename(path))[0]}]]\n\n")
            for label, text in pages:
                f.write(f"## {mark}{label}\n\n{text}\n\n")
        links.append(f"Full text: [[{meta.citekey}.fulltext]]")
        log(f"  full text → {os.path.basename(ft)}")
    if use_ai:
        t = time.time()
        body, claims = analyse(meta, pages, model, chunk_words, log)
        if unit == "sections":
            body = _web_locators(body)
            for c in claims:
                c["loc"] = f"§{c['loc']}" if c["loc"] else ""
        stamp = (f"*Gisa ({model}) · {date.today().isoformat()} · {len(pages)} {unit} · AI output: check against the "
                 f"source before citing.*")
        blocks[BLOCK] = ("AI analysis", "\n\n".join([stamp, body] + links))
        log(f"  analysis done in {time.time() - t:.0f}s")
    elif links:
        blocks[BLOCK] = ("AI analysis", "\n\n".join(["*No AI analysis (run without --no-ai).*"] + links))
    if not meta.complete():
        log("  ! some details are missing (title/authors/year). Fill them in the note, or use --online.")
    sn.write_note(path, meta, blocks)
    if tags:                                    # e.g. the Sarsa skill this source belongs to
        with open(path, encoding="utf-8") as f:
            text = f.read()
        have = sn.read_frontmatter(text).get("tags")
        have = have if isinstance(have, list) else [have] if have else []
        merged = list(dict.fromkeys([str(t) for t in have] + [t for t in tags if t]))
        with open(path, "w", encoding="utf-8") as f:
            f.write(sn.update_frontmatter(text, {"tags": merged}))
    if use_ai and kb and claims:
        add_to_pool(path, claims, model, log)
    activity.record("gisa", "source-note", ref=path, note="AI analysis" if use_ai else "details")
    return path


def add_to_pool(path, claims, model, log):
    """The note's claims go into the knowledge pool, are cross-referenced with other sources, and written back."""
    import knowledge
    db = knowledge.connect()
    try:
        meta, _, _ = sn.read_note(path)
        knowledge.remove_source(db, meta.citekey)     # a re-analysis replaces the old claims
        new = knowledge.ingest_note(db, path, claims)
        log(f"  {len(new)} claims added to the knowledge pool")
        made = knowledge.link_new(db, new, model, log)
        knowledge.write_claims(db, meta.citekey)
        knowledge.refresh_notes(db, new)
        if made:
            log(f"  {made} links to claims in other sources")
    finally:
        db.close()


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
    global SHOW_PROGRESS
    SHOW_PROGRESS = True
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
                    help="add a tag to the note's frontmatter, e.g. the Sarsa skill it belongs to (repeatable)")
    ap.add_argument("--no-save", action="store_true", help=argparse.SUPPRESS)   # Sarsa: don't remember these choices
    ap.add_argument("--no-kb", action="store_true", help="don't add the claims to the knowledge pool")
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
                out = process(f, notes, a.model, use_ai, a.online, a.fulltext, a.chunk_words, print, a.tag,
                              kb=not a.no_kb)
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
