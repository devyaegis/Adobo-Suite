"""SQLite storage: library documents, fingerprints, reports, web cache."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from .fingerprint import shingle_hashes, winnow
from .text import tokenize

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, title TEXT, filename TEXT, author TEXT, kind TEXT,
  created TEXT, words INTEGER, text TEXT);
CREATE TABLE IF NOT EXISTS fingerprints(hash INTEGER, doc_id INTEGER, pos INTEGER);
CREATE INDEX IF NOT EXISTS fp_hash ON fingerprints(hash);
CREATE INDEX IF NOT EXISTS fp_doc ON fingerprints(doc_id);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY, doc_id INTEGER, title TEXT, author TEXT, created TEXT,
  score REAL, ai_score REAL, words INTEGER, data TEXT);
CREATE TABLE IF NOT EXISTS web_cache(url TEXT PRIMARY KEY, title TEXT, text TEXT, fetched TEXT);
"""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        self.path = path
        with self.db() as c:
            c.executescript(SCHEMA)
            c.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---- library ----
    def add_document(self, title, filename, author, kind, text) -> int:
        norms = [t.norm for t in tokenize(text)]
        fps = winnow(shingle_hashes(norms))
        with self.db() as c:
            cur = c.execute(
                "INSERT INTO documents(title,filename,author,kind,created,words,text) VALUES(?,?,?,?,?,?,?)",
                (title, filename, author, kind, now(), len(norms), text),
            )
            doc_id = cur.lastrowid
            c.executemany("INSERT INTO fingerprints VALUES(?,?,?)", [(h, doc_id, p) for h, p in fps])
        return doc_id

    def candidates(self, hashes: set[int], limit=25, exclude: int | None = None) -> list[tuple[int, int]]:
        if not hashes:
            return []
        with self.db() as c:
            c.execute("CREATE TEMP TABLE q(hash INTEGER PRIMARY KEY)")
            c.executemany("INSERT OR IGNORE INTO q VALUES(?)", [(h,) for h in hashes])
            rows = c.execute(
                "SELECT f.doc_id, COUNT(DISTINCT f.hash) n FROM fingerprints f JOIN q ON f.hash=q.hash "
                "WHERE f.doc_id != ? GROUP BY f.doc_id ORDER BY n DESC LIMIT ?",
                (exclude if exclude is not None else -1, limit),
            ).fetchall()
        return [(r["doc_id"], r["n"]) for r in rows]

    def get_document(self, doc_id):
        with self.db() as c:
            r = c.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        return dict(r) if r else None

    def list_documents(self):
        with self.db() as c:
            rows = c.execute(
                "SELECT id,title,filename,author,kind,created,words FROM documents ORDER BY id DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_document(self, doc_id):
        with self.db() as c:
            c.execute("DELETE FROM fingerprints WHERE doc_id=?", (doc_id,))
            c.execute("DELETE FROM documents WHERE id=?", (doc_id,))

    # ---- reports ----
    def save_report(self, rep: dict) -> int:
        with self.db() as c:
            cur = c.execute(
                "INSERT INTO reports(doc_id,title,author,created,score,ai_score,words,data) VALUES(?,?,?,?,?,?,?,?)",
                (rep.get("doc_id"), rep["title"], rep.get("author", ""), rep["created"], rep["score"],
                 rep["style"].get("score"), rep["words"], json.dumps(rep)),
            )
            return cur.lastrowid

    def list_reports(self):
        with self.db() as c:
            rows = c.execute(
                "SELECT id,doc_id,title,author,created,score,ai_score,words FROM reports ORDER BY id DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_report(self, rid):
        with self.db() as c:
            r = c.execute("SELECT id,data FROM reports WHERE id=?", (rid,)).fetchone()
        if not r:
            return None
        rep = json.loads(r["data"])
        rep["id"] = r["id"]
        return rep

    def delete_report(self, rid):
        with self.db() as c:
            c.execute("DELETE FROM reports WHERE id=?", (rid,))

    # ---- web cache ----
    def cache_get(self, url):
        with self.db() as c:
            r = c.execute("SELECT title,text FROM web_cache WHERE url=?", (url,)).fetchone()
        return (r["title"], r["text"]) if r else None

    def cache_put(self, url, title, text):
        with self.db() as c:
            c.execute("INSERT OR REPLACE INTO web_cache VALUES(?,?,?,?)", (url, title, text, now()))
