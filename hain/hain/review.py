"""Full document review: citations, reference list, quotations, source pages and plagiarism."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from . import matcher
from .citations import (Cite, RefEntry, find_references_section, fold, parse_citations, parse_references,
                        quotes_in, sentence_around, surnames)
from .refindex import RefDoc, get_refdoc
from .sourcenote import split_name
from .web import SourceDoc

ERROR, WARNING, INFO = "error", "warning", "info"


@dataclass
class Target:
    """A place in a reference PDF to show."""
    pdf: str
    page: int                 # 0-based PDF page index
    rects: list               # [(page, (x0, y0, x1, y1))]
    label: str                # printed page number
    snippet: str = ""
    score: float = 1.0
    title: str = ""

    def describe(self):
        pdfp = f"PDF page {self.page + 1}"
        if not self.label:
            return f"unnumbered page ({pdfp})"
        return f"p. {self.label}" + (f" ({pdfp})" if self.label != str(self.page + 1) else "")


@dataclass
class Issue:
    severity: str
    category: str             # citation | reference | quote | plagiarism | source
    message: str
    start: int = -1
    end: int = -1
    detail: str = ""
    target: Target | None = None
    entry: RefEntry | None = None
    claim: str = ""           # sentence that cites a source (for AI support check)


@dataclass
class Match:
    start: int
    end: int
    words: int
    source: str
    kind: str                 # reference | library | web
    cited: bool
    target: Target | None = None
    url: str | None = None
    excerpt: str = ""


@dataclass
class ReviewResult:
    text: str
    cites: list[Cite] = field(default_factory=list)
    entries: list[RefEntry] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    matches: list[Match] = field(default_factory=list)
    refdocs: dict[str, RefDoc] = field(default_factory=dict)
    entry_pdf: dict[int, str] = field(default_factory=dict)   # entry index -> pdf path
    targets: dict[int, Target] = field(default_factory=dict)  # id(cite) -> where it points
    style: str = "author-date"
    sources: list = field(default_factory=list)
    entry_source: dict = field(default_factory=dict)  # entry index -> Source
    score: float = 0.0
    plagiarism_ran: bool = False
    warnings: list[str] = field(default_factory=list)

    def target_for(self, cite: Cite) -> Target | None:
        return self.targets.get(id(cite))

    def pdf_for(self, entry: RefEntry | None) -> str | None:
        return self.entry_pdf.get(entry.index) if entry else None

    def cite_at(self, pos: int) -> Cite | None:
        best = None
        for c in self.cites:
            if c.start <= pos <= c.end:
                if best is None or (c.narrative and not best.narrative):
                    best = c
        return best

    def counts(self):
        out = {ERROR: 0, WARNING: 0, INFO: 0}
        for i in self.issues:
            out[i.severity] += 1
        return out


# ---------------------------------------------------------------- linking
def auto_link(entries: list[RefEntry], refdocs: dict[str, RefDoc], manual: dict[str, str]) -> dict[int, str]:
    """Match reference-list entries to PDFs by author, year and title words on the first pages."""
    out: dict[int, str] = {}
    used: set[str] = set()
    for e in entries:
        if e.key in manual:
            if manual[e.key] and manual[e.key] in refdocs:
                out[e.index] = manual[e.key]
                used.add(manual[e.key])
    scored = []
    for e in entries:
        if e.index in out or e.key in manual:
            continue
        title_words = [w for w in fold(e.title).split() if len(w) > 3][:10]
        for path, rd in refdocs.items():
            hay = fold(rd.first_pages[:6000] + " " + os.path.basename(path) + " " + " ".join(rd.meta.values()))
            words = set(hay.split())
            s = 0.0
            if e.surname and (e.surname in words or e.surname in hay):
                s += 2
            if e.year and e.year[:4] in hay:
                s += 1
            if title_words:
                s += 4 * sum(1 for w in title_words if w in words) / len(title_words)
            if e.doi and fold(e.doi) in hay:
                s += 5
            scored.append((s, e.index, path))
    for s, idx, path in sorted(scored, reverse=True):
        if s >= 3.5 and idx not in out and path not in used:
            out[idx] = path
            used.add(path)
    return out


def _link_cites(cites: list[Cite], entries: list[RefEntry]) -> None:
    by_key = {e.key: e for e in entries}
    for c in cites:
        e = by_key.get(c.key)
        if e is None and c.abbr:   # the reference list itself uses the abbreviation, or names it "[WHO]"
            e = by_key.get(f"{c.abbr}|{c.year}") or next(
                (x for x in entries if x.abbr == c.abbr and x.year == c.year), None)
        if e is None and c.surname and not c.year:  # MLA "(Smith 12)": author only
            same = [x for x in entries if x.surname == c.surname]
            e = same[0] if len(same) == 1 else None
        if e is None and c.surname:
            # tolerate "Organization (2020)" vs "World Health Organization", or "van Dijk" vs "Dijk"
            for x in entries:
                if x.year == c.year and x.surname and (x.surname.endswith(c.surname) or c.surname.endswith(x.surname)
                                                      or c.surname in fold(x.authors).split()):
                    e = x
                    break
        c.entry = e
        if e:
            e.cites.append(c)


def _target(rd: RefDoc, start: int, end: int, score: float, title: str) -> Target:
    rects = rd.rects(start, end)
    page = rects[0][0] if rects else rd.page_of(start)
    return Target(rd.path, page, rects, rd.label(page), rd.snippet(start, end), score, title)


def _cite_name(c: Cite) -> str:
    return c.text if c.narrative else f"({c.authors}, {c.year})" if c.authors else c.text


# ---------------------------------------------------------------- main
def _resolve_sources(res: ReviewResult, sources: list) -> dict[int, object]:
    """Attach library sources to entries and citations. Returns entry index -> Source."""
    from .library import match
    entry_src = {}
    for e in res.entries:
        s = match(e, sources)
        if s is not None:
            entry_src[e.index] = s
    src_entry = {id(s): res.entries[i] for i, s in entry_src.items()}
    by_key = {s.key.lower(): s for s in sources}
    for c in res.cites:
        if c.citekey:
            c.source = by_key.get(c.citekey.lower())
            if c.source is not None and c.entry is None:
                c.entry = src_entry.get(id(c.source))
                if c.entry is not None:
                    c.entry.cites.append(c)
        elif c.entry is not None:
            c.source = entry_src.get(c.entry.index)
        elif c.surname:
            cands = [s for s in sources if s.surname == c.surname and
                     (not c.year or (s.meta.year or "")[:4] == c.year[:4])]
            if len(cands) == 1:
                c.source = cands[0]
    return entry_src


def cite_label(c: Cite) -> str:
    if c.entry is not None:
        return c.entry.label
    if c.source is not None:
        return c.source.label
    return c.text


def run_review(text: str, pdfs: list[str], links: dict[str, str] | None = None, *, plagiarism=True,
               check_library=False, check_web=False, store=None, min_words=8, sources=None,
               progress=lambda msg, frac: None) -> ReviewResult:
    links = links or {}
    sources = sources or []
    res = ReviewResult(text=text)
    res.sources = sources
    pdfs = list(dict.fromkeys(list(pdfs) + [s.pdf for s in sources if s.pdf]))
    progress("Reading reference PDFs", 0.02)
    for i, p in enumerate(pdfs):
        try:
            res.refdocs[p] = get_refdoc(p)
        except Exception as ex:  # noqa: BLE001 - a broken PDF shouldn't stop the review
            res.warnings.append(f"Couldn't read {os.path.basename(p)}: {ex}")
        progress("Reading reference PDFs", 0.02 + 0.2 * (i + 1) / max(1, len(pdfs)))

    sec = find_references_section(text)
    body_end = sec[0] if sec else len(text)
    res.entries = parse_references(text)
    res.cites = parse_citations(text, body_end)
    res.style = "numeric" if sum(1 for c in res.cites if c.key.startswith("#")) > len(res.cites) / 2 else "author-date"
    _link_cites(res.cites, res.entries)
    entry_src = _resolve_sources(res, sources)
    src_links = {res.entries[i].key: s.pdf for i, s in entry_src.items() if s.pdf and s.pdf in res.refdocs}
    res.entry_pdf = auto_link(res.entries, res.refdocs, {**src_links, **links})
    res.entry_source = entry_src
    issues = res.issues

    def cpdf(c):
        p = res.pdf_for(c.entry) if c.entry is not None else None
        if not p and c.source is not None and c.source.pdf in res.refdocs:
            p = c.source.pdf
        return p

    # ---- reference list ----
    progress("Checking citations", 0.25)
    if res.cites and not sec:
        if sources and all(c.source is not None for c in res.cites):
            issues.append(Issue(INFO, "reference", "No reference list yet. Use References → Update bibliography "
                                "to build it from your sources.", len(text), len(text)))
        else:
            issues.append(Issue(WARNING, "reference", "No reference list found. Add a heading such as "
                                "“References”, or use References → Update bibliography.", len(text), len(text)))
    by_surname: dict[str, list[RefEntry]] = {}
    for e in res.entries:
        by_surname.setdefault(e.surname, []).append(e)

    for c in res.cites:
        if c.entry:
            continue
        if c.citekey and c.source is None:
            issues.append(Issue(ERROR, "citation", f"No source with citekey “{c.citekey}”. Check the spelling, or "
                                "add its note/PDF to your sources.", c.start, c.end))
            continue
        if c.source is not None:
            if sec:
                issues.append(Issue(WARNING, "citation", f"{c.source.label} is cited but missing from the reference "
                                    "list. Update bibliography adds it.", c.start, c.end))
            continue
        if c.key.startswith("#"):
            msg = f"Citation {c.key[1:]} has no entry in the reference list."
        elif c.surname in by_surname and sec:
            years = ", ".join(e.year for e in by_surname[c.surname])
            msg = f"Year mismatch: the reference list has {c.surname.title()} ({years}), not {c.year}."
        elif sec:
            msg = f"{_cite_name(c)} is not in the reference list."
        else:
            continue
        issues.append(Issue(ERROR, "citation", msg, c.start, c.end))

    for e in res.entries:
        if not e.cites:
            issues.append(Issue(WARNING, "reference", f"{e.label} is listed but never cited.", e.start, e.end, entry=e))
        elif res.refdocs and e.index not in res.entry_pdf:
            issues.append(Issue(INFO, "reference", f"No PDF linked for {e.label}. Link one to check quotes and pages.",
                                e.start, e.end, entry=e))
        if res.style == "author-date" and e.number is None:
            src = entry_src.get(e.index)
            names = [split_name(a)[0] for a in src.meta.authors] if src is not None and src.meta.authors \
                else surnames(e.authors)
            n = len(names)
            for c in e.cites:
                if not c.authors:
                    continue
                if re.search(r"et\s+al", c.authors) and n and n <= 2:
                    issues.append(Issue(WARNING, "citation", f"“et al.” used, but {e.label} has only {n} author(s).",
                                        c.start, c.end, entry=e))
                elif n >= 3 and not re.search(r"et\s+al", c.authors) and len(surnames(c.authors)) < n:
                    issues.append(Issue(INFO, "citation", f"Works with {n} authors are usually cited as "
                                        f"“{names[0]} et al.” (APA, MLA, Harvard).", c.start, c.end, entry=e))
    if res.style == "author-date" and len(res.entries) > 2:
        keys = [e.surname for e in res.entries if e.number is None]
        if keys != sorted(keys):
            issues.append(Issue(INFO, "reference", "Reference list isn't in alphabetical order by first author.",
                                res.entries[0].start, res.entries[-1].end))

    # ---- quotations ----
    progress("Checking quotations against sources", 0.35)
    quoted_cites: set[int] = set()
    for qs, qe, quote in quotes_in(text, body_end):
        ss, se = sentence_around(text, qs, qe)
        near = [c for c in res.cites if (qe <= c.start <= se + 2) or (ss <= c.start < qs and c.narrative)]
        if not near:
            issues.append(Issue(ERROR, "quote", "Quotation without a citation.", qs, qe, claim=quote))
            continue
        c = near[0]
        for x in near:
            if x.group == c.group:
                quoted_cites.add(id(x))
        if c.entry is None and c.source is None:
            continue
        need_page = not c.locator and res.style == "author-date"
        pdf = cpdf(c)
        hit = res.refdocs[pdf].find_quote(quote) if pdf else None
        if need_page:
            where = ""
            t = None
            if hit:
                t = _target(res.refdocs[pdf], hit[0], hit[1], hit[2], cite_label(c))
                where = f" The quote is on p. {t.label} of the source."
            issues.append(Issue(WARNING, "quote", f"Add a page number to {_cite_name(c)} for this direct quote."
                                + where, c.start, c.end, entry=c.entry, target=t))
        if not pdf:
            continue
        rd = res.refdocs[pdf]
        if not hit:
            issues.append(Issue(WARNING, "quote", f"This quote isn't in {rd.name} word for word.", qs, qe,
                                entry=c.entry, claim=quote))
            continue
        t = _target(rd, hit[0], hit[1], hit[2], cite_label(c))
        for x in near:
            if x.group == c.group and cpdf(x) == pdf:
                res.targets[id(x)] = t
        if hit[2] < 1.0:
            issues.append(Issue(INFO, "quote", f"Quote differs slightly from the source ({rd.name}, {t.describe()}).",
                                qs, qe, target=t, entry=c.entry))
        if c.pages and t.label and t.label not in _page_range(c.pages):
            issues.append(Issue(ERROR, "quote", f"Wrong page: this quote is on p. {t.label} of the source, "
                                f"but the citation says {c.locator}.", c.start, c.end, target=t, entry=c.entry))

    # ---- paraphrases: find the supporting passage ----
    progress("Finding cited pages", 0.45)
    for c in res.cites:
        if id(c) in quoted_cites:
            continue
        pdf = cpdf(c)
        if not pdf:
            continue
        rd = res.refdocs[pdf]
        ss, se = sentence_around(text, c.start, c.end)
        claim = _strip_cites(text[ss:se], res.cites, ss)
        pages = None
        if c.pages:
            want = [rd.page_for_label(p) for p in _page_range(c.pages)]
            want = [p for p in want if p is not None]
            if not want:
                issues.append(Issue(WARNING, "source", f"{rd.name} has no page {c.pages[0]} "
                                    f"(its pages run {rd.label(0)}–{rd.label(rd.page_count - 1)}).",
                                    c.start, c.end, entry=c.entry))
            else:
                pages = sorted({p for w in want for p in (w - 1, w, w + 1) if 0 <= p < rd.page_count})
        hit = rd.best_passage(claim, pages) if len(claim.split()) >= 4 else None
        if hit is None and pages:
            hit = rd.best_passage(claim)
        if hit is None:
            continue
        t = _target(rd, hit[0], hit[1], hit[2], cite_label(c))
        res.targets[id(c)] = t
        if hit[2] < 0.2:
            issues.append(Issue(INFO, "source", f"Couldn't find a passage in {rd.name} that clearly matches this "
                                "sentence. Check the citation.", c.start, c.end, target=t, entry=c.entry, claim=claim))
    for c in res.cites:
        if id(c) not in res.targets:
            pdf = cpdf(c)
            if pdf:  # at least open the right document
                rd = res.refdocs[pdf]
                p = (rd.page_for_label(c.pages[0]) if c.pages else None) or 0
                res.targets[id(c)] = Target(pdf, p, [], rd.label(p), "", 0.0, cite_label(c))

    # ---- plagiarism ----
    if plagiarism:
        progress("Checking for copied text", 0.5)
        pdf_entry = {v: k for k, v in res.entry_pdf.items()}
        pdf_source = {s.pdf: s for s in sources if s.pdf}

        def title_for(p, rd):
            if p in pdf_entry:
                return res.entries[pdf_entry[p]].label
            return pdf_source[p].label if p in pdf_source else rd.name
        docs = [SourceDoc("reference", title_for(p, rd), rd.text, path=p) for p, rd in res.refdocs.items()]
        rep = matcher.analyze(text, "doc", store, {"check_library": check_library and store is not None,
                                                    "check_web": check_web, "min_words": min_words},
                              extra_sources=docs,
                              progress=lambda m, f: progress(m, 0.5 + 0.45 * f))
        res.score = rep["score"]
        res.plagiarism_ran = True
        res.warnings += rep["warnings"]
        for m in rep["matches"]:
            src = rep["sources"][m["source"]]
            ss, _ = sentence_around(text, m["start"], m["start"])
            _, se = sentence_around(text, m["end"] - 1, m["end"])
            near = [c for c in res.cites if ss <= c.start <= se + 2]
            path = src.get("path")
            entry = res.entries[pdf_entry[path]] if path in pdf_entry else None
            known = entry is not None or path in pdf_source
            cited = bool(path and any(cpdf(c) == path for c in near))
            target = None
            if path in res.refdocs:
                target = _target(res.refdocs[path], m["src_start"], m["src_end"], 1.0, src["title"])
            mt = Match(m["start"], m["end"], m["words"], src["title"], src["kind"], cited, target, src.get("url"),
                       m["excerpt"])
            res.matches.append(mt)
            if cited:
                msg = (f"{m['words']} words copied word for word from {src['title']}. It's cited, but put it in "
                       "quotation marks or paraphrase it.")
                sev = WARNING
            elif known:
                msg = f"{m['words']} words copied from {src['title']} with no citation in this sentence."
                sev = ERROR
            else:
                where = src.get("url") or src["title"]
                msg = f"{m['words']} words match {where}, which isn't in your reference list."
                sev = ERROR
            issues.append(Issue(sev, "plagiarism", msg, m["start"], m["end"], target=target, entry=entry,
                                detail=m["excerpt"]))

    order = {ERROR: 0, WARNING: 1, INFO: 2}
    issues.sort(key=lambda i: (order[i.severity], i.start))
    progress("Done", 1.0)
    return res


def _page_range(pages: list[str]) -> list[str]:
    if len(pages) == 2 and pages[0].isdigit() and pages[1].isdigit():
        a, b = pages
        if len(b) < len(a) and int(b) < int(a):   # abbreviated range: 201–2, 145–47
            b = a[:len(a) - len(b)] + b
        if 0 <= int(b) - int(a) < 100:
            return [str(p) for p in range(int(a), int(b) + 1)]
    return pages


def _strip_cites(sentence: str, cites: list[Cite], offset: int) -> str:
    out = sentence
    spans = {(c.start, c.end): c for c in cites}
    for (start, end), c in sorted(spans.items(), key=lambda kv: -kv[0][0]):
        a, b = start - offset, end - offset
        if 0 <= a < len(sentence):
            out = out[:a] + (c.authors if c.narrative else "") + out[min(b, len(out)):]
    return " ".join(out.split())
