"""Gisa: your local research AI.

  Sources
    gisa note paper.pdf [options]          PDF -> source note with a page-cited analysis; its claims join the pool
    gisa paper.pdf [options]               the same (short form)
    gisa web https://…                     a web page -> source note (sections §1, §2 …); its claims join the pool
    gisa find "transit frequency"          search your source notes (no AI, instant)
    gisa ask smith2020transit "what did they measure?"
                                           answer one question from one source, with page numbers

  Knowledge pool (claims from every source, cross-referenced: supports / contradicts / related)
    gisa brief "does frequency raise ridership?"           answer from the pool, citing claims
    gisa brief "…" --deep                  re-read the best sources first, add what's new to the pool, then answer
    gisa brief "…" --save                  also save the brief as a note (Briefs/ next to your notes folder)
    gisa add "Operators in Laguna pay drivers per trip"    add your own thought (Knowledge/Inbox.md)
    gisa kb                                what's in the pool
    gisa kb reindex | link | ingest        rebuild from the notes · cross-reference what's new · read Knowledge/

Your own notes in the Knowledge folder (next to your notes folder, or "knowledge" in ~/.gisa.json) are part of the
pool: each bullet or short paragraph is a claim, marked as yours.
"""
from __future__ import annotations

import argparse
import difflib
import os
import re
import sys
from datetime import date

import activity
import knowledge
import research_note as rn
import sourcenote as sn

COMMANDS = ("find", "ask", "web", "brief", "add", "kb")

ASK_PROMPT = """You are Gisa, a careful research assistant. Answer the user's question about ONE source, using only
the page texts marked [p. N]. The reader's highlights are context only: never cite them.
Rules:
- Lead with the answer in 1-4 sentences, then up to 5 supporting bullets.
- End every claim with its page, like (p. 12), taken from the [p. N] marker of the page text it comes from.
- Keep numbers and units exactly as the page writes them.
- If the material doesn't answer the question, say "The source doesn't say." and what it does cover instead.
- Never invent numbers, quotes or pages. No introduction."""

WORD = re.compile(r"[a-z0-9]+")
STOP = sn.STOPWORDS | {"what", "which", "who", "how", "why", "does", "did", "do", "about", "this", "that", "they",
                       "it", "was", "were", "be", "say", "says", "paper", "source", "author", "authors"}


def terms(text: str) -> list[str]:
    return [w for w in WORD.findall(text.lower()) if w not in STOP and len(w) > 1]


def sarsa_notes_dirs() -> list[str]:
    """Sarsa's notes folders: each skill's notes/ (wherever the skill keeps its work) and the extra folders set in
    Sarsa. Uses the suite's sarsa package when it sits next to Gisa; otherwise looks in the Sarsa home's skills/."""
    try:
        home = activity.sarsa_home()
    except Exception:  # noqa: BLE001
        return []
    if not home or not os.path.isdir(home):
        return []
    suite_sarsa = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sarsa")
    if os.path.isdir(os.path.join(suite_sarsa, "sarsa")):
        try:
            sys.path.insert(0, suite_sarsa)
            from sarsa import store   # noqa: PLC0415
            dirs = [s.notes_dir for s in store.skills()]
            return dirs + [os.path.expanduser(d) for d in store.settings().get("notes_dirs", [])]
        except Exception:  # noqa: BLE001 - an older or broken Sarsa: fall back to its folder layout
            pass
        finally:
            sys.path.remove(suite_sarsa)
    skills = os.path.join(home, "skills")
    return [os.path.join(skills, d, "notes") for d in sorted(os.listdir(skills))] if os.path.isdir(skills) else []


def notes_dirs(given: str | None = None) -> list[str]:
    """Where to look for source notes: --notes only, if given; otherwise Gisa's notes folder, any folders in
    $ADOBO_NOTES_DIRS, and every Sarsa skill's notes folder."""
    if given:
        if not os.path.isdir(given):
            raise SystemExit(f"Not a folder: {given}")
        return [given]
    cands = [os.environ.get("RESEARCH_NOTES_DIR") or rn.load_config().get("notes") or ""]
    cands += os.environ.get("ADOBO_NOTES_DIRS", "").split(os.pathsep) + sarsa_notes_dirs()
    out, seen = [], set()
    for d in cands:
        key = os.path.normcase(os.path.realpath(d)) if d else ""
        if d and key not in seen and os.path.isdir(d):
            # a folder inside one already listed would be searched twice
            if not any(key.startswith(k + os.sep) for k in seen):
                out.append(os.path.normpath(d))
                seen.add(key)
    if not out:
        raise SystemExit("No notes folder found. Make a note first (gisa note paper.pdf --notes DIR), "
                         "or pass --notes DIR.")
    return out


def source_notes(folders):
    """(path, meta, text) for every source note; full-text companions and other notes are skipped."""
    seen = set()
    for p in (p for f in ([folders] if isinstance(folders, str) else folders) for p in sn.find_notes(f)):
        key = os.path.normcase(os.path.realpath(p))
        if p.endswith(".fulltext.md") or key in seen:
            continue
        seen.add(key)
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
    dirs = notes_dirs(a.notes)
    notes = list(source_notes(dirs))
    hits = sorted(((score(q, m, t), p, m, t) for p, m, t in notes), key=lambda h: -h[0])
    hits = [h for h in hits if h[0]][:a.limit]
    if not hits:
        print(f"No source notes match: {' '.join(q)}")
        print(f"Searched {len(notes)} source note(s) in:" + "".join(f"\n  {d}" for d in dirs))
        if not notes:
            print("No notes there have 'type: source' in their frontmatter. Make one: gisa note paper.pdf")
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


def source_pages(meta: sn.SourceMeta, path: str) -> list[tuple[str, str]]:
    """Every page of the source, read from the PDF (or, for a scan, its .fulltext.md note)."""
    pages: list[tuple[str, str]] = []
    if meta.pdf and os.path.isfile(meta.pdf):
        try:
            pages = rn.page_texts(meta.pdf)
        except Exception:  # noqa: BLE001 - fall back to the full-text note
            pages = []
    if pages and rn.is_scan(meta.pdf):
        pages = []                 # a scan: its recognised text is in the .fulltext.md note
    if not pages:
        ft = os.path.join(os.path.dirname(path), f"{meta.citekey}.fulltext.md")
        if os.path.isfile(ft):
            with open(ft, encoding="utf-8") as f:
                pages = re.findall(r"^## p\. (\S+)\n\n(.*?)(?=^## p\. |\Z)", f.read(), re.M | re.S)
    return pages


def best_pages(meta: sn.SourceMeta, path: str, q: list[str], budget: int, pages=None) -> list[tuple[str, str]]:
    """The pages that match the question best, in page order."""
    pages = source_pages(meta, path) if pages is None else pages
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
    path, meta, text = find_source(a.source, None if is_file else notes_dirs(a.notes))
    q = terms(a.question)
    model = a.model or os.environ.get("RESEARCH_MODEL") or rn.load_config().get("model") or "llama3.2"
    installed = rn.ollama_models()
    if installed is None:
        print(f"Ollama isn't reachable at {rn.HOST}. Start it, or read the note: {path}", file=sys.stderr)
        return 1
    if not rn.has_model(installed, model):
        print(f"The model “{model}” isn't installed. Run: ollama pull {model}", file=sys.stderr)
        return 1
    # Evidence is the source's own page text only. The earlier AI analysis is never fed back in, and the reader's
    # highlights go in without page numbers, as context, so every page the answer cites comes from the PDF.
    try:
        hls = sn.read_note(path)[1]
    except (OSError, UnicodeDecodeError):
        hls = []
    context = "\n".join(f"- {' '.join((h.text or h.comment).split())[:300]}" for h in hls[:30] if h.text or h.comment)
    budget = max(600, int(rn.NUM_CTX * 0.45) - len(context.split()))   # words; leaves room for the answer
    every = source_pages(meta, path)
    pages = best_pages(meta, path, q, budget, every)
    material = [f"TITLE: {meta.title}\nAUTHORS: {'; '.join(meta.authors)}\nYEAR: {meta.year}"]
    if context:
        material.append("READER'S HIGHLIGHTS (context only, not evidence: do not cite these):\n" + context)
    material.append("PAGE TEXTS:" if pages else "PAGE TEXTS: none found (no PDF or full text).")
    material += [f"[p. {label}] {t}" for label, t in pages]
    answer = rn.ollama("\n\n".join(material) + f"\n\nQUESTION: {a.question}", ASK_PROMPT, model, label="answering")
    print(rn.check_pages(answer, every))       # each cited page must hold its claim (only the PDF's own pages count)
    print(f"\nSource: {meta.citekey} · {path}" + ("" if pages else " (no PDF or full text found: no page could be "
                                                                   "checked, so none is cited)"))
    return 0


# ------------------------------------------------------------------ knowledge pool
def write_dir(given: str | None) -> str:
    """Where new notes go: --notes, Gisa's notes folder, else the Sarsa home's Sources/, else ./notes."""
    d = given or os.environ.get("RESEARCH_NOTES_DIR") or rn.load_config().get("notes")
    if not d:
        home = activity.sarsa_home()
        d = os.path.join(home, "Sources") if home and os.path.isdir(home) else os.path.join(os.getcwd(), "notes")
    os.makedirs(d, exist_ok=True)
    return d


def model_ok(model: str) -> bool:
    installed = rn.ollama_models()
    if installed is None:
        print(f"Ollama isn't reachable at {rn.HOST}. Start it (or `ai on` on the Jarvis PC).", file=sys.stderr)
        return False
    if not rn.has_model(installed, model):
        print(f"The model “{model}” isn't installed. Run: ollama pull {model}", file=sys.stderr)
        return False
    if not rn.has_model(installed, knowledge.embed_model()):
        print(f"(Search by meaning is off until you run: ollama pull {knowledge.embed_model()}; words still work.)",
              file=sys.stderr)
    return True


def the_model(a) -> str:
    return getattr(a, "model", None) or os.environ.get("RESEARCH_MODEL") or rn.load_config().get("model") or "llama3.2"


def cmd_web(a) -> int:
    model = the_model(a)
    if not a.no_ai and not model_ok(model):
        return 1
    notes, failed = write_dir(a.notes), 0
    print(f"Notes folder: {notes}")
    for url in a.urls:
        print(f"• {url}")
        try:
            out = rn.process_web(url, notes, model, not a.no_ai, a.chunk_words, print, a.tag, kb=not a.no_kb)
            print(f"  → {out}")
        except ValueError as e:
            failed += 1
            print(f"  ! {e}")
        except Exception as e:  # noqa: BLE001 - keep going with the other pages
            failed += 1
            print(f"  ! failed: {rn.describe_error(e, model)}")
    return 1 if failed else 0


def sync_mine(db, model, link=True, log=print):
    """Pick up your Knowledge notes (new or changed) before answering."""
    kdir = knowledge.knowledge_dir(write_dir(None))
    if not kdir or not os.path.isdir(kdir):
        return []
    new = knowledge.ingest_mine(db, kdir)
    if new and link:
        log(f"  {len(new)} new claims from your Knowledge notes; cross-referencing …")
        knowledge.link_new(db, new, model, log)
        knowledge.refresh_notes(db, new)
    return new


def cmd_brief(a) -> int:
    model = the_model(a)
    if not model_ok(model):
        return 1
    db = knowledge.connect()
    try:
        sync_mine(db, model)
        if not knowledge.stats(db)["claims"]:
            print("The knowledge pool is empty. Analyse a source (gisa note / gisa web), or if you already have "
                  "notes with claims: gisa kb reindex")
            return 1
        md, rows = knowledge.brief(db, a.question, model, deep=a.deep)
        if not rows:
            print("Nothing in the pool matches this question. Add sources (gisa web / gisa note), or try --deep.")
            return 1
        print(knowledge.cite(md, rows))
        sources = sorted({r["source"].removeprefix("mine:") for r in rows})
        print(f"\nFrom {len(rows)} claims in {len(sources)} sources: {', '.join(sources)}")
        if len(rows) < 6 and not a.deep:
            print("The pool is thin on this. For more: gisa brief \"…\" --deep, or add sources (gisa web <url>).")
        if a.save:
            folder = os.path.join(os.path.dirname(os.path.abspath(write_dir(None))), "Briefs")
            os.makedirs(folder, exist_ok=True)
            name = re.sub(r'[\\/:*?"<>|#^\[\]]', "", a.question).strip()[:70] or "Brief"
            path = os.path.join(folder, f"{name}.md")
            text = sn.update_frontmatter("", {"type": "brief", "question": a.question, "date": date.today().isoformat(),
                                              "deep": a.deep, "tags": ["brief"]})
            with open(path, "w", encoding="utf-8") as f:
                f.write(text + f"\n# {a.question}\n\n" + knowledge.cite(md, rows, obsidian=True) + "\n")
            print(f"Saved: {path}")
        return 0
    finally:
        db.close()


def cmd_add(a) -> int:
    text = " ".join(a.text).strip()
    if len(text) < 10:
        print("Write the thought as a full sentence.", file=sys.stderr)
        return 2
    path = knowledge.add_mine(text, write_dir(None))
    print(f"Added to {path}")
    db = knowledge.connect()
    try:
        model = the_model(a)
        new = sync_mine(db, model, link=not a.no_link and rn.ollama_models() is not None)
        print(f"{len(new)} new claim(s) in the pool.")
        return 0
    finally:
        db.close()


def cmd_kb(a) -> int:
    db = knowledge.connect()
    try:
        if a.action == "reindex":
            knowledge.reindex(db, notes_dirs(None), knowledge.knowledge_dir(write_dir(None)))
        elif a.action == "ingest":
            new = sync_mine(db, the_model(a), link=False)
            print(f"{len(new)} new claim(s) from your Knowledge notes. Cross-reference them with: gisa kb link")
        elif a.action == "link":
            model = the_model(a)
            if not model_ok(model):
                return 1
            todo = [r[0] for r in db.execute("SELECT id FROM claims WHERE id NOT IN (SELECT id FROM judged)")]
            print(f"Cross-referencing {len(todo)} claim(s) …")
            made = knowledge.link_new(db, todo, model)
            knowledge.refresh_notes(db, todo)
            print(f"{made} link(s) made.")
        s = knowledge.stats(db)
        print(f"Knowledge pool: {s['sources']} sources · {s['claims']} claims ({s['mine']} yours) · {s['links']} links "
              f"({s['contradicts']} contradictions) · search by meaning: "
              + ("on" if s["vectors"] else f"off (ollama pull {knowledge.embed_model()})"))
        print(f"Database: {knowledge.DB_PATH}")
        return 0
    finally:
        db.close()


# ------------------------------------------------------------------ main
def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        try:                 # UTF-8 so "…" and "§" survive a pipe on Windows (the console's code page can't hold them)
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    rn.SHOW_PROGRESS = True          # a token counter on stderr while the model writes
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    first = argv[0]
    if (first not in COMMANDS and first != "note" and not first.startswith("-") and not os.path.exists(first)
            and not first.lower().endswith(".pdf") and not any(ch in first for ch in "*?/\\")):
        # a typo'd command, not a file: say so instead of "skip …: file not found"
        close = difflib.get_close_matches(first.lower(), COMMANDS + ("note",), n=2, cutoff=0.5)
        hint = f" Did you mean {' or '.join(repr(c) for c in close)}?" if close else ""
        print(f"Unknown command '{first}'.{hint} See gisa --help.", file=sys.stderr)
        return 2
    if argv[0] not in COMMANDS:
        argv = argv[1:] if argv[0] == "note" else argv
        if not any(a == "--notes" or a.startswith("--notes=") for a in argv) and not (
                os.environ.get("RESEARCH_NOTES_DIR") or rn.load_config().get("notes")):
            # no notes folder chosen yet: use the Sarsa home's Sources folder rather than ./notes
            home = activity.sarsa_home()
            if home and os.path.isdir(home):
                argv = argv + ["--notes", os.path.join(home, "Sources")]
        return rn.main(argv)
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
    w = sub.add_parser("web", help="web page(s) -> source notes")
    w.add_argument("urls", nargs="+")
    w.add_argument("--notes", metavar="DIR")
    w.add_argument("--model")
    w.add_argument("--no-ai", action="store_true")
    w.add_argument("--no-kb", action="store_true")
    w.add_argument("--tag", action="append", default=[])
    w.add_argument("--chunk-words", type=rn.positive_int, default=1500)
    b = sub.add_parser("brief", help="answer from the knowledge pool")
    b.add_argument("question")
    b.add_argument("--deep", action="store_true", help="re-read the best sources first and grow the pool")
    b.add_argument("--save", action="store_true", help="save the brief as a note")
    b.add_argument("--model")
    d = sub.add_parser("add", help="add your own thought to the pool")
    d.add_argument("text", nargs="+")
    d.add_argument("--no-link", action="store_true")
    d.add_argument("--model")
    k = sub.add_parser("kb", help="the knowledge pool")
    k.add_argument("action", nargs="?", default="stats", choices=["stats", "reindex", "link", "ingest"])
    k.add_argument("--model")
    a = ap.parse_args(argv)
    try:
        return {"find": cmd_find, "ask": cmd_ask, "web": cmd_web, "brief": cmd_brief, "add": cmd_add,
                "kb": cmd_kb}[a.cmd](a)
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 - Ollama problems get a human message
        print(f"error: {rn.describe_error(e, a.model if a.cmd == 'ask' and a.model else 'the model')}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
