"""Gisa's knowledge pool: claims from every source, cross-referenced, searchable, and answerable.

Markdown is the truth, the database is an index:
- Each source note has a `gisa:claims` block: one claim per line, `- [kind] text (p. 12) ^c-1a2b3c`, with its links
  to claims in other sources as sub-bullets (`- supports [[other#^c-9f8e7d]]`). Obsidian shows them, and its
  graph shows the links.
- Your own notes in the Knowledge folder are claims too (each bullet or short paragraph), marked as yours.
- knowledge.db (SQLite: full-text search, embeddings, links) can be rebuilt from the notes at any time: `gisa kb reindex`.

Answering has two depths: `brief` answers from the claims; `deep` first re-reads the best sources for the question,
adds the new claims it finds to the pool (so it grows), cross-references them, then answers.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import os
import re
import sqlite3
import urllib.request
from datetime import date

import research_note as rn
import sourcenote as sn

CLAIMS_BLOCK = "gisa:claims"
KINDS = ("finding", "statistic", "definition", "method", "claim", "recommendation", "mine")
RELATIONS = ("supports", "contradicts", "related")
DB_PATH = os.environ.get("GISA_DB") or os.path.join(os.path.expanduser("~"), ".local", "share", "gisa", "knowledge.db")
LINE = re.compile(r"^\s*[-*]\s*(?:\[(?P<kind>[a-z]+)\]\s*)?(?P<text>.+?)\s*"
                  r"(?:\((?:pp?\.|§)\s*(?P<loc>[^)]{1,20})\))?\s*\.?\s*(?:\^(?P<id>c-[0-9a-f]{6}))?\s*$", re.I)
LINK = re.compile(r"^\s+[-*]\s*(supports|contradicts|related)\s+\[\[(?P<target>[^\]#|]+)(?:#\^(?P<id>c-[0-9a-f]{6}))?")

JUDGE_PROMPT = """You compare one research claim (A) with candidate claims from OTHER sources.
For each candidate, decide how it relates to A:
- supports: says the same thing or gives evidence for A
- contradicts: says the opposite, or a clearly conflicting number
- related: same topic, but neither supports nor contradicts
- unrelated: different topic
Answer with one line per candidate, exactly like: 1: supports
Nothing else."""

EXTRACT_PROMPT = """You read part of a research source, split by markers like [p. 12], to answer a QUESTION.
List every claim in this text that helps answer the question: findings, statistics, definitions, methods.
Rules:
- One bullet per claim, in your own words: "- [kind] claim (p. 12)". kind is one of: finding, statistic, definition,
  method, claim, recommendation. The page comes from the nearest [p. N] marker before it.
- Keep numbers exactly as written. Use only this text.
- If nothing here helps, answer only: NONE"""

BRIEF_PROMPT = """You answer a research QUESTION using only a numbered pool of claims from the user's sources.
Each claim shows [n], its kind, the text, and its source. RELATIONS lists claims that support or contradict others.
Write Markdown with exactly these sections:

**Answer.** 2-5 sentences. Cite claims like [3] or [3][7].

**Evidence**
- 3 to 8 bullets, each one claim or a group of agreeing claims, cited like [3].

**Where sources disagree.** Contradicting claims, cited; or "No contradictions in the pool."

**Gaps.** What the pool doesn't cover that the question needs, as 1-3 short web search queries in quotes.

Rules: cite every statement; never invent numbers or claims; the user's own notes ([mine]) count as sources but say
so when an answer rests only on them."""


# ------------------------------------------------------------------ database
def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS sources(key TEXT PRIMARY KEY, title TEXT, kind TEXT, location TEXT,
                                           note TEXT, added TEXT);
        CREATE TABLE IF NOT EXISTS claims(id TEXT PRIMARY KEY, source TEXT, text TEXT, kind TEXT, loc TEXT,
                                          mine INTEGER DEFAULT 0, added TEXT);
        CREATE INDEX IF NOT EXISTS claims_source ON claims(source);
        CREATE VIRTUAL TABLE IF NOT EXISTS claims_fts USING fts5(id UNINDEXED, text);
        CREATE TABLE IF NOT EXISTS vecs(id TEXT PRIMARY KEY, model TEXT, vec BLOB);
        CREATE TABLE IF NOT EXISTS links(a TEXT, b TEXT, rel TEXT, PRIMARY KEY(a, b));
        CREATE TABLE IF NOT EXISTS judged(id TEXT PRIMARY KEY);
    """)
    return db


def claim_id(source: str, text: str) -> str:
    norm = re.sub(r"\W+", " ", text.lower()).strip()
    return "c-" + hashlib.blake2b(f"{source}|{norm}".encode(), digest_size=3).hexdigest()


def parse_claims(text: str) -> list[dict]:
    """Claims (and their links) from a `gisa:claims` block, or from bullet lines."""
    out = []
    for line in text.splitlines():
        m = LINK.match(line)
        if m and out:
            out[-1]["links"].append((m.group(1), m.group("target").strip(), m.group("id")))
            continue
        m = LINE.match(line)
        if not m or line.startswith((" ", "\t")):
            continue
        body = m.group("text").strip()
        if len(body) < 8 or body.upper() == "NONE":
            continue
        kind = (m.group("kind") or "claim").lower()
        out.append({"text": body, "kind": kind if kind in KINDS else "claim", "loc": (m.group("loc") or "").strip(),
                    "id": m.group("id"), "links": []})
    return out


# ------------------------------------------------------------------ embeddings (optional; full-text search always works)
def embed_model() -> str:
    return os.environ.get("GISA_EMBED_MODEL") or rn.load_config().get("embed_model") or "nomic-embed-text"


def embed(texts: list[str]) -> list[list[float]] | None:
    """Vectors from Ollama's embedding model, or None if it isn't installed or reachable."""
    if not texts:
        return []
    out = []
    try:
        for i in range(0, len(texts), 32):
            body = json.dumps({"model": embed_model(), "input": texts[i:i + 32]}).encode()
            req = urllib.request.Request(f"{rn.HOST}/api/embed", body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                out += json.load(r)["embeddings"]
    except Exception:  # noqa: BLE001 - no embedding model: search falls back to words
        return None
    return out


def _pack(v):
    return array.array("f", v).tobytes()


def _unpack(b):
    a = array.array("f")
    a.frombytes(b)
    return a


def _cos(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


# ------------------------------------------------------------------ adding
def add_source(db, key, title, kind, location, note):
    db.execute("INSERT INTO sources(key, title, kind, location, note, added) VALUES(?,?,?,?,?,?) "
               "ON CONFLICT(key) DO UPDATE SET title=excluded.title, kind=excluded.kind, "
               "location=excluded.location, note=excluded.note",
               (key, title, kind, location, note, date.today().isoformat()))


def add_claims(db, source: str, claims: list[dict], mine=False) -> list[str]:
    """Store claims (new ones get vectors). Returns the ids that weren't in the pool yet."""
    new = []
    for c in claims:
        cid = c.get("id") or claim_id(source, c["text"])
        c["id"] = cid
        if db.execute("SELECT 1 FROM claims WHERE id=?", (cid,)).fetchone():
            continue
        db.execute("INSERT INTO claims(id, source, text, kind, loc, mine, added) VALUES(?,?,?,?,?,?,?)",
                   (cid, source, c["text"], "mine" if mine else c.get("kind", "claim"), c.get("loc", ""),
                    int(mine), date.today().isoformat()))
        db.execute("INSERT INTO claims_fts(id, text) VALUES(?,?)", (cid, c["text"]))
        new.append(cid)
    vecs = embed([db.execute("SELECT text FROM claims WHERE id=?", (i,)).fetchone()[0] for i in new])
    if vecs:
        db.executemany("INSERT OR REPLACE INTO vecs(id, model, vec) VALUES(?,?,?)",
                       [(i, embed_model(), _pack(v)) for i, v in zip(new, vecs)])
    db.commit()
    return new


def remove_source(db, key):
    ids = [r[0] for r in db.execute("SELECT id FROM claims WHERE source=?", (key,))]
    for i in ids:
        db.execute("DELETE FROM claims_fts WHERE id=?", (i,))
        db.execute("DELETE FROM vecs WHERE id=?", (i,))
        db.execute("DELETE FROM links WHERE a=? OR b=?", (i, i))
        db.execute("DELETE FROM judged WHERE id=?", (i,))
    db.execute("DELETE FROM claims WHERE source=?", (key,))
    db.commit()


# ------------------------------------------------------------------ finding
def _fts_query(text: str) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in sn.STOPWORDS]
    return " OR ".join(f'"{w}"' for w in words[:12])


def search(db, text: str, k=20, exclude_source: str | None = None, min_sim=0.0) -> list[tuple[float, sqlite3.Row]]:
    """Claims most like `text`: meaning (embeddings) when available, plus matching words."""
    scores: dict[str, float] = {}
    rows = db.execute("SELECT v.id, v.vec FROM vecs v JOIN claims c ON c.id=v.id WHERE v.model=?"
                      + (" AND c.source != ?" if exclude_source else ""),
                      (embed_model(), exclude_source) if exclude_source else (embed_model(),)).fetchall()
    if rows:
        q = embed([text])
        if q:
            for r in rows:
                s = _cos(q[0], _unpack(r["vec"]))
                if s >= min_sim:
                    scores[r["id"]] = s
    fq = _fts_query(text)
    if fq:
        sql = ("SELECT f.id, bm25(claims_fts) AS r FROM claims_fts f JOIN claims c ON c.id=f.id "
               "WHERE claims_fts MATCH ?" + (" AND c.source != ?" if exclude_source else "") + " ORDER BY r LIMIT ?")
        args = (fq, exclude_source, k * 2) if exclude_source else (fq, k * 2)
        for rank, r in enumerate(db.execute(sql, args)):
            scores[r["id"]] = max(scores.get(r["id"], 0), 0.55 - rank * 0.01) + (0.1 if r["id"] in scores else 0)
    best = sorted(scores.items(), key=lambda x: -x[1])[:k]
    out = []
    for cid, s in best:
        row = db.execute("SELECT c.*, s.title, s.note FROM claims c LEFT JOIN sources s ON s.key=c.source "
                         "WHERE c.id=?", (cid,)).fetchone()
        if row:
            out.append((s, row))
    return out


# ------------------------------------------------------------------ cross-referencing
def link_new(db, ids: list[str], model: str, log=print, per_claim=5) -> int:
    """Compare each claim with similar claims from other sources and record supports / contradicts / related."""
    made = 0
    todo = [i for i in ids if not db.execute("SELECT 1 FROM judged WHERE id=?", (i,)).fetchone()]
    for n, cid in enumerate(todo, 1):
        c = db.execute("SELECT * FROM claims WHERE id=?", (cid,)).fetchone()
        cands = [r for s, r in search(db, c["text"], k=per_claim, exclude_source=c["source"], min_sim=0.55)]
        if cands:
            log(f"  cross-referencing {n}/{len(todo)} …")
            listing = "\n".join(f"{i}. {r['text']}" for i, r in enumerate(cands, 1))
            answer = rn.ollama(f"A: {c['text']}\n\nCANDIDATES:\n{listing}", JUDGE_PROMPT, model, timeout=180,
                               label="cross-referencing")
            for m in re.finditer(r"(\d+)\s*[:.)-]\s*(supports|contradicts|related)", answer, re.I):
                j = int(m.group(1)) - 1
                if 0 <= j < len(cands):
                    a, b = sorted((cid, cands[j]["id"]))
                    db.execute("INSERT OR REPLACE INTO links(a, b, rel) VALUES(?,?,?)", (a, b, m.group(2).lower()))
                    made += 1
        db.execute("INSERT OR IGNORE INTO judged(id) VALUES(?)", (cid,))
        db.commit()
    return made


def links_of(db, cid):
    return db.execute("SELECT CASE WHEN a=? THEN b ELSE a END AS other, rel FROM links WHERE a=? OR b=?",
                      (cid, cid, cid)).fetchall()


# ------------------------------------------------------------------ writing claims back into notes
def _ref(db, cid):
    r = db.execute("SELECT c.id, c.mine, s.note FROM claims c LEFT JOIN sources s ON s.key=c.source WHERE c.id=?",
                   (cid,)).fetchone()
    if not r or not r["note"]:
        return None
    name = os.path.splitext(os.path.basename(r["note"]))[0]
    return f"[[{name}]]" if r["mine"] else f"[[{name}#^{r['id']}]]"


def claims_markdown(db, source: str) -> str:
    lines = []
    for c in db.execute("SELECT * FROM claims WHERE source=? ORDER BY rowid", (source,)):
        loc = f" ({c['loc']})" if c["loc"] and c["loc"].startswith("§") else (f" (p. {c['loc']})" if c["loc"] else "")
        lines.append(f"- [{c['kind']}] {c['text']}{loc} ^{c['id']}")
        for other, rel in links_of(db, c["id"]):
            ref = _ref(db, other)
            if ref:
                lines.append(f"    - {rel} {ref}")
    return "\n".join(lines)


def write_claims(db, source: str):
    """Rewrite the source note's claims block from the pool (with every link, both directions)."""
    row = db.execute("SELECT note FROM sources WHERE key=?", (source,)).fetchone()
    if not row or not row["note"] or not os.path.isfile(row["note"]):
        return
    with open(row["note"], encoding="utf-8") as f:
        text = f.read()
    body = claims_markdown(db, source)
    if not body:
        return
    head = ("*Each claim has an id (`^c-…`) and links to claims in other sources that support, contradict or relate to "
            "it. Edit freely; `gisa kb reindex` reads your changes.*")
    new = sn.set_block(text, CLAIMS_BLOCK, head + "\n\n" + body, "Claims")
    if new != text:
        with open(row["note"], "w", encoding="utf-8", newline="") as f:
            f.write(new)


def refresh_notes(db, ids):
    """Rewrite the claims blocks of every source touched by these claims or their links."""
    sources = set()
    for cid in ids:
        r = db.execute("SELECT source FROM claims WHERE id=?", (cid,)).fetchone()
        if r:
            sources.add(r["source"])
        for other, _ in links_of(db, cid):
            r = db.execute("SELECT source FROM claims WHERE id=?", (other,)).fetchone()
            if r:
                sources.add(r["source"])
    for s in sources:
        if not s.startswith("mine:"):
            write_claims(db, s)


# ------------------------------------------------------------------ ingesting
def ingest_note(db, note_path: str, claims: list[dict] | None = None) -> list[str]:
    """Add a source note (and its claims: given, or read from its claims block) to the pool."""
    meta, _, text = sn.read_note(note_path)
    fm = sn.read_frontmatter(text)
    key = meta.citekey
    kind = "web" if (fm.get("item_type") == "webpage" or (meta.url and not meta.pdf)) else "pdf"
    add_source(db, key, meta.title, kind, meta.url or meta.pdf, os.path.abspath(note_path))
    if claims is None:
        claims = parse_claims(sn.get_block(text, CLAIMS_BLOCK) or "")
    return add_claims(db, key, claims)


def mine_claims(text: str) -> list[dict]:
    """Your own notes: each bullet, or each paragraph up to ~600 characters, is one claim."""
    _, body = sn.split_frontmatter(text)
    out, para = [], []

    def flush():
        if para:
            t = " ".join(para).strip()
            if 20 <= len(t) <= 600:
                out.append({"text": t, "kind": "mine", "loc": ""})
            para.clear()

    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ">", "```", "|", "<!--")):
            flush()
            continue
        if re.match(r"^[-*+]\s+|^\d+[.)]\s+", s):
            flush()
            t = re.sub(r"^([-*+]|\d+[.)])\s+(\[[ x]\]\s+)?", "", s)
            t = re.sub(r"\s*\^[\w-]+$", "", t)
            if len(t) >= 15 and not line.startswith((" ", "\t")):
                out.append({"text": t, "kind": "mine", "loc": ""})
        else:
            para.append(s)
    flush()
    return out


def ingest_mine(db, folder: str) -> list[str]:
    """Every note in your Knowledge folder; a changed note replaces its old claims."""
    new = []
    seen = set()
    for p in sn.find_notes(folder):
        with open(p, encoding="utf-8") as f:
            text = f.read()
        key = "mine:" + os.path.relpath(p, folder).replace("\\", "/")
        seen.add(key)
        claims = mine_claims(text)
        old = {r[0] for r in db.execute("SELECT id FROM claims WHERE source=?", (key,))}
        want = {claim_id(key, c["text"]) for c in claims}
        if old and old != want:
            remove_source(db, key)
        add_source(db, key, os.path.splitext(os.path.basename(p))[0], "mine", p, os.path.abspath(p))
        new += add_claims(db, key, claims, mine=True)
    for (key,) in db.execute("SELECT key FROM sources WHERE kind='mine'").fetchall():
        if key not in seen and key.startswith("mine:") and not os.path.isfile(
                db.execute("SELECT location FROM sources WHERE key=?", (key,)).fetchone()[0] or ""):
            remove_source(db, key)
            db.execute("DELETE FROM sources WHERE key=?", (key,))
    db.commit()
    return new


def knowledge_dir(notes: str | None) -> str | None:
    """Your contributions: "knowledge" in ~/.gisa.json, else a Knowledge folder next to the notes folder."""
    d = os.environ.get("GISA_KNOWLEDGE_DIR") or rn.load_config().get("knowledge")
    if not d and notes:
        d = os.path.join(os.path.dirname(os.path.abspath(notes)), "Knowledge")
    return d


def add_mine(text: str, notes: str | None) -> str:
    """Append one thought to Knowledge/Inbox.md (yours to edit or move)."""
    d = knowledge_dir(notes)
    if not d:
        raise SystemExit("No Knowledge folder: set \"knowledge\" in ~/.gisa.json or choose a notes folder first.")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "Inbox.md")
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8") as f:
        if new:
            f.write("# Inbox\n\n> Thoughts added with `gisa add`. Edit or move them into other notes freely.\n\n")
        f.write(f"- {' '.join(text.split())}\n")
    return path


def reindex(db, notes_dirs: list[str], mine_dir: str | None, log=print) -> dict:
    """Rebuild the pool from the notes: claims blocks (with their links) and your Knowledge folder."""
    db.executescript("DELETE FROM claims; DELETE FROM claims_fts; DELETE FROM sources; DELETE FROM links;"
                     "DELETE FROM judged;")
    pending_links, n_src = [], 0
    for folder in notes_dirs:
        for p in sn.find_notes(folder):
            if p.endswith(".fulltext.md"):
                continue
            try:
                with open(p, encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                continue
            if sn.read_frontmatter(text).get("type") != "source":
                continue
            claims = parse_claims(sn.get_block(text, CLAIMS_BLOCK) or "")
            ingest_note(db, p, claims)
            n_src += 1
            for c in claims:
                db.execute("INSERT OR IGNORE INTO judged(id) VALUES(?)", (c["id"],))
                pending_links += [(c["id"], rel, tid) for rel, _, tid in c["links"] if tid]
    for a, rel, b in pending_links:
        if db.execute("SELECT 1 FROM claims WHERE id=?", (b,)).fetchone():
            x, y = sorted((a, b))
            db.execute("INSERT OR REPLACE INTO links(a, b, rel) VALUES(?,?,?)", (x, y, rel))
    if mine_dir and os.path.isdir(mine_dir):
        ingest_mine(db, mine_dir)
    db.commit()
    s = stats(db)
    log(f"Rebuilt: {n_src} sources, {s['claims']} claims ({s['mine']} yours), {s['links']} links")
    return s


def stats(db) -> dict:
    one = lambda q: db.execute(q).fetchone()[0]
    return {"sources": one("SELECT COUNT(*) FROM sources"), "claims": one("SELECT COUNT(*) FROM claims"),
            "mine": one("SELECT COUNT(*) FROM claims WHERE mine=1"), "links": one("SELECT COUNT(*) FROM links"),
            "contradicts": one("SELECT COUNT(*) FROM links WHERE rel='contradicts'"),
            "vectors": one("SELECT COUNT(*) FROM vecs")}


# ------------------------------------------------------------------ answering
def source_pages(db, key) -> list[tuple[str, str]]:
    """The full text of a source, by page/section: the PDF, the saved web text, or your note."""
    r = db.execute("SELECT * FROM sources WHERE key=?", (key,)).fetchone()
    if not r:
        return []
    if r["kind"] == "pdf" and r["location"] and os.path.isfile(r["location"]):
        try:
            if not rn.is_scan(r["location"]):   # a scan falls through to its recognised .fulltext.md
                return rn.page_texts(r["location"])
        except Exception:  # noqa: BLE001
            pass
    if r["note"]:
        ft = os.path.join(os.path.dirname(r["note"]), f"{key}.fulltext.md")
        if os.path.isfile(ft):
            with open(ft, encoding="utf-8") as f:
                return re.findall(r"^## (?:p\. |§)(\S+)\n\n(.*?)(?=^## |\Z)", f.read(), re.M | re.S)
        if r["kind"] == "mine" and os.path.isfile(r["note"]):
            with open(r["note"], encoding="utf-8") as f:
                return [("1", f.read())]
    return []


def deepen(db, question: str, model: str, log=print, max_sources=4, budget_words=2500) -> list[str]:
    """Re-read the best sources for this question and add the claims found to the pool."""
    terms = [w for w in re.findall(r"[a-z0-9]+", question.lower()) if len(w) > 2 and w not in sn.STOPWORDS]
    ranked: dict[str, float] = {}
    for s, r in search(db, question, k=40):
        ranked[r["source"]] = ranked.get(r["source"], 0) + s
    keys = [k for k, _ in sorted(ranked.items(), key=lambda x: -x[1])][:max_sources]
    new = []
    for key in keys:
        pages = source_pages(db, key)
        if not pages:
            continue
        hit = sorted(range(len(pages)), key=lambda i: -sum(pages[i][1].lower().count(t) for t in terms))
        keep, used = [], 0
        for i in hit:
            n = len(pages[i][1].split())
            if used + n > budget_words or not any(t in pages[i][1].lower() for t in terms):
                continue
            keep.append(i)
            used += n
        if not keep:
            continue
        log(f"  re-reading {key} ({len(keep)} pages) …")
        part = "\n\n".join(f"[p. {pages[i][0]}] {pages[i][1]}" for i in sorted(keep))
        out = rn.ollama(f"QUESTION: {question}\n\n{part}", EXTRACT_PROMPT, model, label=f"re-reading {key}")
        out = rn.check_pages(out, pages)      # claims checked against the page they cite (or moved, or p. ?)
        claims = [c for c in parse_claims(out) if "(p. ?)" not in c["text"]]
        mine = key.startswith("mine:")
        got = add_claims(db, key, claims, mine=mine)
        new += got
        log(f"    {len(got)} new claims")
    return new


def brief(db, question: str, model: str, deep=False, log=print, k=24) -> tuple[str, list]:
    """An answer from the pool, citing claims. Returns (markdown, the numbered claims)."""
    if deep:
        new = deepen(db, question, model, log)
        if new:
            log(f"  cross-referencing {len(new)} new claims …")
            link_new(db, new, model, log)
            refresh_notes(db, new)
    hits = search(db, question, k=k)
    if not hits:
        return "", []
    rows = [r for _, r in hits]
    ids = {r["id"]: i for i, r in enumerate(rows, 1)}
    lines = []
    for i, r in enumerate(rows, 1):
        loc = f", {r['loc']}" if r["loc"] and r["loc"].startswith("§") else (f", p. {r['loc']}" if r["loc"] else "")
        lines.append(f"[{i}] ({r['kind']}) {r['text']} | {r['source'].removeprefix('mine:')}{loc}")
    rel = []
    for r in rows:
        for other, kind in links_of(db, r["id"]):
            if other in ids and kind != "related" and ids[r["id"]] < ids[other]:
                rel.append(f"[{ids[r['id']]}] {kind} [{ids[other]}]")
    prompt = f"QUESTION: {question}\n\nCLAIMS:\n" + "\n".join(lines) + "\n\nRELATIONS:\n" + ("\n".join(rel) or "none")
    log("  writing the brief …")
    return rn.ollama(prompt, BRIEF_PROMPT, model, label="writing the brief"), rows


def cite(md: str, rows, obsidian=False) -> str:
    """[3] -> (smith2020transit, p. 12) in a terminal, or a link to the claim in Obsidian."""
    def one(m):
        i = int(m.group(1)) - 1
        if not 0 <= i < len(rows):
            return "[?]"
        r = rows[i]
        src = r["source"].removeprefix("mine:")
        loc = f" {r['loc']}" if r["loc"] and r["loc"].startswith("§") else (f" p. {r['loc']}" if r["loc"] else "")
        if not obsidian:
            return f"({src}{',' if loc else ''}{loc})"
        name = os.path.splitext(os.path.basename(r["note"] or src))[0]
        target = f"{name}" if r["mine"] else f"{name}#^{r['id']}"
        return f"([[{target}|{src}{loc}]])"
    return re.sub(r"\[(\d+)\]", one, md)
