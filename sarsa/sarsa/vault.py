"""Obsidian: which vault a folder is in, and which of its pages belong to a skill through [[wikilinks]].

A page counts as linked to a skill when
  - the skill's own pages (README, CURRICULUM, its writing/ and notes/) link to it,
  - it links to the skill ([[CS 101]]), or
  - it's named after one of the skill's lessons (a note "Matrix transformations" for that lesson).
"""
from __future__ import annotations

import os
import re
import time

LINK = re.compile(r"\[\[([^\]|#^]+)")
SKIP = {".obsidian", ".git", ".trash", ".cache", "node_modules", "Templates"}
_cache: dict[str, tuple[float, dict]] = {}


def vault_of(path: str) -> str | None:
    """The Obsidian vault (folder with .obsidian/) that contains `path`, if any."""
    p = os.path.abspath(os.path.expanduser(path))
    while True:
        if os.path.isdir(os.path.join(p, ".obsidian")):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip()).lower()


def index(root: str, ttl: float = 20) -> dict:
    """{"pages": {name: path}, "links": {path: {names}}} for every Markdown page in the vault (cached briefly)."""
    hit = _cache.get(root)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    pages, links = {}, {}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".")]
        for f in files:
            if not f.lower().endswith(".md"):
                continue
            path = os.path.join(dirpath, f)
            pages.setdefault(_key(f[:-3]), path)
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read(200_000)
            except OSError:
                continue
            links[path] = {_key(m.split("/")[-1]) for m in LINK.findall(text)}
    data = {"pages": pages, "links": links}
    _cache[root] = (time.time(), data)
    return data


def forget(root: str | None = None):
    if root:
        _cache.pop(root, None)
    else:
        _cache.clear()


HUB = 4      # a page linking this many of your skills is an index (like a curriculum table), not this skill's page


def linked_pages(root: str, own_pages: list[str], names: set[str], lessons: set[str],
                 exclude: list[str], all_skills: set[str] = frozenset()) -> list[tuple[str, str]]:
    """[(path, why)] of vault pages linked to the skill. `names`: the skill's title and slug; `exclude`: folders whose
    pages are already listed (the skill's own) or belong to Sarsa itself; `all_skills`: every skill's name, so index
    pages that link most of them aren't shown under each one."""
    idx = index(root)
    ex = [os.path.normcase(os.path.abspath(e)) for e in exclude]

    def excluded(p):
        k = os.path.normcase(os.path.abspath(p))
        return any(k == e or k.startswith(e + os.sep) for e in ex)

    out: dict[str, str] = {}
    own = {os.path.normcase(os.path.abspath(p)) for p in own_pages}
    for path, targets in idx["links"].items():                       # pages the skill's own pages link to
        if os.path.normcase(os.path.abspath(path)) in own:
            for t in targets:
                p = idx["pages"].get(t)
                if p and not excluded(p):
                    out.setdefault(p, "linked from this skill")
    want = {_key(n) for n in names}
    every = {_key(n) for n in all_skills}
    for path, targets in idx["links"].items():                       # pages that link to the skill
        if targets & want and not excluded(path) and len(targets & every) < HUB:
            out.setdefault(path, "links to this skill")
    for lesson in lessons:                                           # notes named after a lesson
        p = idx["pages"].get(_key(lesson))
        if p and not excluded(p):
            out.setdefault(p, "a lesson's topic")
    return sorted(out.items(), key=lambda kv: os.path.basename(kv[0]).lower())
