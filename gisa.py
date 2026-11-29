"""Gisa: your local research AI.

    gisa note paper.pdf [options]          PDF -> source note with a page-cited AI analysis (see gisa note --help)
    gisa paper.pdf [options]               the same (short form)
    gisa find "transit frequency"          search your source notes (no AI, instant)
    gisa ask smith2020transit "what did they measure?"
                                           answer one question from one source, with page numbers

`find` and `ask` read the notes folder remembered by `gisa note` (~/.gisa.json) unless you give --notes.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

import research_note as rn
import sourcenote as sn

ASK_PROMPT = """You are Gisa, a careful research assistant. Answer the user's question about ONE source, using only
the material given: the source's details, the reader's highlights, an earlier AI reading note, and page texts marked
[p. N].
Rules:
- Lead with the answer in 1-4 sentences, then up to 5 supporting bullets.
- End every claim with its page, like (p. 12), taken from the [p. N] marker or highlight it comes from.
- If the material doesn't answer the question, say "The source doesn't say." and what it does cover instead.
- Never invent numbers, quotes or pages. No introduction."""

WORD = re.compile(r"[a-z0-9]+")
STOP = sn.STOPWORDS | {"what", "which", "who", "how", "why", "does", "did", "do", "about", "this", "that", "they",
                       "it", "was", "were", "be", "say", "says", "paper", "source", "author", "authors"}


def terms(text: str) -> list[str]:
    return [w for w in WORD.findall(text.lower()) if w not in STOP and len(w) > 1]


def notes_dir(given: str | None) -> str:
    d = given or os.environ.get("RESEARCH_NOTES_DIR") or rn.load_config().get("notes")
    if not d or not os.path.isdir(d):
        raise SystemExit("No notes folder yet. Make a note first (gisa note paper.pdf --notes DIR) or pass --notes DIR.")
    return d


def source_notes(folder: str):
    """(path, meta, text) for every source note; full-text companions and other notes are skipped."""
    for p in sn.find_notes(folder):
        if p.endswith(".fulltext.md"):
            continue
        try:
            meta, _, text = sn.read_note(p)
        except (OSError, UnicodeDecodeError):
            continue
        if sn.read_frontmatter(text).get("type") == "source":
            yield p, meta, text


# ------------------------------------------------------------------ find
def score(q: list[str], meta: sn.SourceMeta, text: str) -> int:
    head = " ".join([meta.title, " ".join(meta.authors), meta.citekey, meta.year, meta.container]).lower()
    body = text.lower()
    s = 0
    for t in q:
        s += 5 * len(re.findall(r"\b" + re.escape(t), head)) + min(len(re.findall(r"\b" + re.escape(t), body)), 10)
    return s if all(t in head or t in body for t in q) else 0


def snippet(q: list[str], text: str, width=160) -> str:
    _, body = sn.split_frontmatter(text)
    for line in body.splitlines():
        low = line.lower()
        if line.strip() and not line.startswith("#") and any(t in low for t in q):
            line = " ".join(line.split())
            i = max(0, min(low.find(t) for t in q if t in low) - 40)
            return ("…" if i else "") + line[i:i + width] + ("…" if len(line) > i + width else "")
    return ""


def cmd_find(a) -> int:
    q = terms(" ".join(a.query))
    if not q:
        print("Give some words to search for.", file=sys.stderr)
        return 2
    hits = sorted(((score(q, m, t), p, m, t) for p, m, t in source_notes(notes_dir(a.notes))), key=lambda h: -h[0])
    hits = [h for h in hits if h[0]][:a.limit]
    if not hits:
        print(f"No source notes match: {' '.join(q)}")
        return 1
    for _, p, m, t in hits:
        who = m.family() + (" et al." if len(m.authors) > 2 else f" & {m.family(1)}" if len(m.authors) == 2 else "")
        print(f"{m.citekey} · {who or 'n.a.'} ({m.year or 'n.d.'}) · {m.title or os.path.basename(p)}")
        s = snippet(q, t)
        if s:
            print(f"    {s}")
    return 0


# ------------------------------------------------------------------ ask
def find_source(key: str, folder: str):
    if key.lower().endswith(".md") and os.path.isfile(key):
        meta, _, text = sn.read_note(key)
        return key, meta, text
    k = key.lower()
    notes = list(source_notes(folder))
    for p, m, t in notes:
        if m.citekey.lower() == k or os.path.splitext(os.path.basename(p))[0].lower() == k:
            return p, m, t
    near = [m.citekey for _, m, _ in notes if k in m.citekey.lower() or k in m.title.lower()]
    hint = f" Did you mean: {', '.join(near[:5])}?" if near else " Try: gisa find <words>"
    raise SystemExit(f"No source note “{key}”.{hint}")


def best_pages(meta: sn.SourceMeta, path: str, q: list[str], budget: int) -> list[tuple[str, str]]:
    """The pages that match the question best, read from the PDF (or the .fulltext.md note), in page order."""
    pages: list[tuple[str, str]] = []
    if meta.pdf and os.path.isfile(meta.pdf):
        try:
            pages = rn.page_texts(meta.pdf)
        except Exception:  # noqa: BLE001 - fall back to the full-text note
            pages = []
    if not pages:
        ft = os.path.join(os.path.dirname(path), f"{meta.citekey}.fulltext.md")
        if os.path.isfile(ft):
            with open(ft, encoding="utf-8") as f:
                pages = re.findall(r"^## p\. (\S+)\n\n(.*?)(?=^## p\. |\Z)", f.read(), re.M | re.S)
    ranked = sorted(range(len(pages)), key=lambda i: -sum(pages[i][1].lower().count(t) for t in q))
    keep, used = [], 0
    for i in ranked:
        if not any(t in pages[i][1].lower() for t in q):
            break
        n = len(pages[i][1].split())
        if used + n > budget:
            continue
        keep.append(i)
        used += n
    return [pages[i] for i in sorted(keep)]


def cmd_ask(a) -> int:
    is_file = a.source.lower().endswith(".md") and os.path.isfile(a.source)
    path, meta, text = find_source(a.source, None if is_file else notes_dir(a.notes))
    q = terms(a.question)
    model = a.model or os.environ.get("RESEARCH_MODEL") or rn.load_config().get("model") or "llama3.2"
    installed = rn.ollama_models()
    if installed is None:
        print(f"Ollama isn't reachable at {rn.HOST}. Start it, or read the note: {path}", file=sys.stderr)
        return 1
    if not rn.has_model(installed, model):
        print(f"The model “{model}” isn't installed. Run: ollama pull {model}", file=sys.stderr)
        return 1
    _, body = sn.split_frontmatter(text)
    budget = max(600, int(rn.NUM_CTX * 0.45) - len(body.split()))   # words; leaves room for the answer
    pages = best_pages(meta, path, q, budget)
    material = [f"TITLE: {meta.title}\nAUTHORS: {'; '.join(meta.authors)}\nYEAR: {meta.year}",
                "NOTE (highlights, earlier analysis, the reader's own notes):\n" + body.strip()]
    material += [f"[p. {label}] {t}" for label, t in pages]
    answer = rn.ollama("\n\n".join(material) + f"\n\nQUESTION: {a.question}", ASK_PROMPT, model)
    labels = {label for label, _ in pages} | set(re.findall(r"\(p\. ([\dixvlc]+)\)", body, re.I))
    print(rn.check_pages(answer, labels))
    print(f"\nSource: {meta.citekey} · {path}" + ("" if pages else " (no PDF or full text found: answered from the note only)"))
    return 0


# ------------------------------------------------------------------ main
def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if argv[0] not in ("find", "ask"):
        return rn.main(argv[1:] if argv[0] == "note" else argv)
    ap = argparse.ArgumentParser(prog="gisa")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find", help="search your source notes")
    f.add_argument("query", nargs="+")
    f.add_argument("--notes", metavar="DIR")
    f.add_argument("--limit", type=int, default=8)
    q = sub.add_parser("ask", help="ask one source a question")
    q.add_argument("source", help="citekey (from gisa find) or a note's .md path")
    q.add_argument("question")
    q.add_argument("--notes", metavar="DIR")
    q.add_argument("--model")
    a = ap.parse_args(argv)
    try:
        return cmd_find(a) if a.cmd == "find" else cmd_ask(a)
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 - Ollama problems get a human message
        print(f"error: {rn.describe_error(e, a.model if a.cmd == 'ask' and a.model else 'the model')}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
