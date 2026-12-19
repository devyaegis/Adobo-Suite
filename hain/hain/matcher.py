"""Core similarity analysis."""
from __future__ import annotations

from datetime import datetime

from . import web
from .fingerprint import K, position_index, shingle_hashes
from .style import analyze_style
from .text import excluded_mask, find_exclusions, tokenize
from .web import SourceDoc

DEFAULTS = {
    "check_library": True,
    "check_web": False,     # opt-in: the web search sends short excerpts of the paper to DuckDuckGo/Bing
    "exclude_quotes": True,
    "exclude_refs": True,
    "min_words": 8,
    "web_queries": 8,
}


def _runs(idx: list[int]) -> list[tuple[int, int]]:
    runs = []
    for i in idx:
        if runs and i == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((i, i))
    return runs


def _coverage(sub_hashes, valid, src_index) -> dict[int, int]:
    """Map submission token index -> source token index for every shared shingle."""
    cov: dict[int, int] = {}
    prev = None
    for i, h in enumerate(sub_hashes):
        pos = src_index.get(h) if valid[i] else None
        if not pos:
            prev = None
            continue
        j = prev + 1 if prev is not None and prev + 1 in pos else pos[0]
        for d in range(K):
            cov.setdefault(i + d, j + d)
        prev = j
    return cov


def analyze(text: str, title: str, store, options: dict | None = None, author: str = "",
            exclude_doc_id: int | None = None, progress=lambda msg, frac: None,
            extra_sources: list[SourceDoc] | None = None) -> dict:
    opt = {**DEFAULTS, **(options or {})}
    min_words = max(3, int(opt["min_words"]))
    progress("Reading document", 0.05)

    tokens = tokenize(text)
    ranges = find_exclusions(text, opt["exclude_quotes"], opt["exclude_refs"])
    excluded = excluded_mask(tokens, ranges)
    countable = sum(1 for e in excluded if not e)
    hashes = shingle_hashes([t.norm for t in tokens])
    valid = [not any(excluded[i : i + K]) for i in range(len(hashes))]

    sources: list[SourceDoc] = list(extra_sources or [])
    warnings: list[str] = []
    if opt["check_library"] and store is not None:
        progress("Searching your library", 0.1)
        query = {h for h, v in zip(hashes, valid) if v}
        for doc_id, _hits in store.candidates(query, exclude=exclude_doc_id):
            d = store.get_document(doc_id)
            if d:
                label = d["title"] + (f" — {d['author']}" if d["author"] else "")
                sources.append(SourceDoc("library", label, d["text"], doc_id=doc_id))
    if opt["check_web"]:
        docs, w = web.find_sources(text, tokens, excluded, int(opt["web_queries"]), store, progress)
        sources += docs
        warnings += w

    progress("Comparing against sources", 0.8)
    results = []
    for s in sources:
        stoks = tokenize(s.text)
        cov = _coverage(hashes, valid, position_index(shingle_hashes([t.norm for t in stoks])))
        keep = {}
        for a, b in _runs(sorted(cov)):
            if b - a + 1 >= min_words:
                for i in range(a, b + 1):
                    keep[i] = cov[i]
        if keep:
            results.append((s, stoks, keep))

    # Rank sources by size; each matched word is credited to the biggest source that contains it.
    results.sort(key=lambda r: len(r[2]), reverse=True)
    owner: dict[int, int] = {}
    for ri, (_, _, keep) in enumerate(results):
        for i in keep:
            owner.setdefault(i, ri)

    found = []
    for ri, (s, stoks, keep) in enumerate(results):
        owned = sorted(i for i in keep if owner[i] == ri)
        runs = _runs(owned)
        words = len(owned)
        if words < max(3, min_words // 2):
            continue
        spans = []
        for a, b in runs:
            src = [keep[i] for i in range(a, b + 1)]
            sa, sb = min(src), max(src)
            cs, ce = stoks[sa].start, stoks[sb].end
            excerpt = s.text[cs:ce]
            if len(excerpt) > 900:
                excerpt = excerpt[:900] + "…"
            spans.append({"start": tokens[a].start, "end": tokens[b].end, "words": b - a + 1,
                          "before": s.text[max(0, cs - 120):cs], "excerpt": excerpt,
                          "after": s.text[ce:ce + 120],
                          "src_start": cs, "src_end": ce})
        found.append({"kind": s.kind, "title": s.title, "url": s.url, "doc_id": s.doc_id,
                      "path": s.path, "words": words, "spans": spans})

    found.sort(key=lambda f: f["words"], reverse=True)
    matches, out_sources = [], []
    for idx, f in enumerate(found):
        for sp in f.pop("spans"):
            matches.append({**sp, "source": idx})
        f["pct"] = round(100 * f["words"] / countable, 1) if countable else 0
        out_sources.append(f)
    matches.sort(key=lambda m: m["start"])
    matched = sum(f["words"] for f in out_sources)

    progress("Finishing report", 0.95)
    return {
        "title": title,
        "author": author,
        "created": datetime.now().isoformat(timespec="seconds"),
        "words": len(tokens),
        "counted_words": countable,
        "matched_words": matched,
        "score": round(100 * matched / countable, 1) if countable else 0.0,
        "text": text,
        "matches": matches,
        "excluded": ranges,
        "sources": out_sources,
        "web_sources_checked": sum(1 for s in sources if s.kind == "web"),
        "reference_sources_checked": sum(1 for s in sources if s.kind == "reference"),
        "library_sources_checked": sum(1 for s in sources if s.kind == "library"),
        "style": analyze_style(text),
        "options": opt,
        "warnings": warnings,
    }
