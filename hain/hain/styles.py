"""Citation styles: bibliography entries and in-text citations.

Output uses light Markdown: *italic*. The editor turns it into real italics in Word documents.
Titles are used as written in the source's details (APA wants sentence case for article titles,
which can't be done reliably by machine, since proper nouns would be lower-cased).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .sourcenote import SourceMeta, split_name

STYLES = ["APA 7", "MLA 9", "Chicago (author-date)", "Harvard", "IEEE"]
HEADINGS = {"APA 7": "References", "MLA 9": "Works Cited", "Chicago (author-date)": "References",
            "Harvard": "Reference list", "IEEE": "References"}


@dataclass
class CiteItem:
    meta: SourceMeta
    page: str = ""          # "5" or "5–7"
    number: int | None = None


def _style(style: str) -> str:
    """Unknown style names fall back to APA, for in-text citations and bibliography alike."""
    return style if style in STYLES else "APA 7"


# ------------------------------------------------------------------ names
def _split(a: str) -> tuple[str, str]:
    return split_name(a)


def _initials(given: str, spaced=True) -> str:
    parts = []
    for g in given.split():
        if "-" in g:
            parts.append("-".join(x[:1] + "." for x in g.split("-") if x))
        elif g.endswith(".") and len(g) <= 3:
            parts.append(g)
        else:
            parts.append(g[:1] + ".")
    return (" " if spaced else "").join(parts)


def _fam(m: SourceMeta, i=0) -> str:
    return _split(m.authors[i])[0] if len(m.authors) > i else ""


def _join(xs: list[str], last_sep: str, sep=", ") -> str:
    if len(xs) <= 1:
        return "".join(xs)
    if len(xs) == 2:
        return f"{xs[0]}{last_sep}{xs[1]}"
    return sep.join(xs[:-1]) + sep.rstrip() + last_sep + xs[-1] if last_sep.strip() else sep.join(xs)


def _range(p: str) -> str:
    return re.sub(r"\s*[-–—]+\s*", "–", p.strip())


def _end(s: str) -> str:
    s = s.strip()
    return s if not s or s[-1] in ".?!" else s + "."


def _doi(m: SourceMeta) -> str:
    if m.doi:
        d = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", m.doi.strip(), flags=re.I)
        return f"https://doi.org/{d}"
    return m.url or ""


# ------------------------------------------------------------------ in-text
def _short_title(m: SourceMeta, style: str) -> str:
    """No author: a short title stands in, in quotes for an article or chapter (and, in MLA and Chicago,
    a web page)."""
    t = m.title.split(":")[0].strip()[:40].strip() or "Anon."
    part = (m.item_type or "article") in ("article", "chapter", "conference") or \
        (style in ("MLA 9", "Chicago (author-date)") and m.item_type == "webpage")
    return f"“{t}”" if part and t != "Anon." else t


def short_authors(m: SourceMeta, style: str, narrative=False) -> str:
    style = _style(style)
    fams = [_split(a)[0] for a in m.authors] or [_short_title(m, style)]
    n = len(fams)
    amp = " and " if narrative or style != "APA 7" else " & "
    if style in ("APA 7",):
        return fams[0] if n == 1 else f"{fams[0]}{amp}{fams[1]}" if n == 2 else f"{fams[0]} et al."
    if style == "MLA 9":
        return fams[0] if n == 1 else f"{fams[0]} and {fams[1]}" if n == 2 else f"{fams[0]} et al."
    if style == "Chicago (author-date)":
        if n <= 3:
            return fams[0] if n == 1 else f"{fams[0]} and {fams[1]}" if n == 2 else f"{fams[0]}, {fams[1]}, and {fams[2]}"
        return f"{fams[0]} et al."
    if style == "Harvard":
        if n <= 3:
            return fams[0] if n == 1 else f"{fams[0]} and {fams[1]}" if n == 2 else f"{fams[0]}, {fams[1]} and {fams[2]}"
        return f"{fams[0]} et al."
    return fams[0]


def _pg(style: str, page: str) -> str:
    if not page:
        return ""
    page = _range(page)
    multi = "–" in page
    if style in ("APA 7", "Harvard"):
        return f", {'pp.' if multi else 'p.'} {page}"
    if style == "MLA 9":
        return f" {page}"
    if style == "Chicago (author-date)":
        return f", {page}"
    return f", {'pp.' if multi else 'p.'} {page}"


def in_text(items: list[CiteItem], style: str) -> str:
    """Parenthetical citation for one or more sources."""
    style = _style(style)
    if style == "IEEE":
        if len(items) == 1:
            return f"[{items[0].number}{_pg(style, items[0].page)}]"
        return ", ".join(f"[{i.number}{_pg(style, i.page)}]" for i in items)
    parts = []
    for i in items:
        y = i.meta.year or "n.d."
        who = short_authors(i.meta, style)
        if style == "MLA 9":
            parts.append(f"{who}{_pg(style, i.page)}")
        elif style == "Chicago (author-date)":
            parts.append(f"{who} {y}{_pg(style, i.page)}")
        else:
            parts.append(f"{who}, {y}{_pg(style, i.page)}")
    return "(" + "; ".join(parts) + ")"


def narrative(item: CiteItem, style: str) -> str:
    """'Smith and Jones (2020, p. 5)' style citation used inside a sentence."""
    style = _style(style)
    if style == "IEEE":
        return f"{short_authors(item.meta, 'MLA 9')} [{item.number}{_pg(style, item.page)}]"
    who = short_authors(item.meta, style, narrative=True)
    y = item.meta.year or "n.d."
    if style == "MLA 9":
        return f"{who} ({_range(item.page)})" if item.page else who
    if style == "Chicago (author-date)":
        return f"{who} ({y}{_pg(style, item.page)})"
    return f"{who} ({y}{_pg(style, item.page)})"


# ------------------------------------------------------------------ bibliography
def _apa_authors(m):
    names = [f"{f}, {_initials(g)}".strip(", ") for f, g in map(_split, m.authors)]
    if not names:
        return ""
    if len(names) > 20:
        names = names[:19] + ["…", names[-1]]
        return ", ".join(names[:-2]) + ", … " + names[-1]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + ", & " + names[-1]


def _mla_authors(m):
    if not m.authors:
        return ""
    f0, g0 = _split(m.authors[0])
    first = f"{f0}, {g0}" if g0 else f0
    if len(m.authors) == 1:
        return first
    if len(m.authors) == 2:
        f1, g1 = _split(m.authors[1])
        return f"{first}, and {(g1 + ' ' + f1).strip()}"
    return f"{first}, et al"


def _chicago_authors(m):
    if not m.authors:
        return ""
    names = []
    for i, (f, g) in enumerate(map(_split, m.authors)):
        names.append(f"{f}, {g}".strip(", ") if i == 0 else f"{g} {f}".strip())
    if len(names) > 10:
        return ", ".join(names[:7]) + ", et al"
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]}, and {names[1]}"
    return ", ".join(names[:-1]) + ", and " + names[-1]


def _harvard_authors(m):
    names = [f"{f}, {_initials(g, spaced=False)}".strip(", ") for f, g in map(_split, m.authors)]
    if not names:
        return ""
    if len(names) >= 4:
        return f"{names[0]} et al."
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _ieee_authors(m):
    names = [f"{_initials(g)} {f}".strip() for f, g in map(_split, m.authors)]
    if not names:
        return ""
    if len(names) > 6:
        return f"{names[0]} et al."
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + ", and " + names[-1]


def _given_first(a: str, initials=False) -> str:
    f, g = _split(a)
    g = _initials(g) if initials else g
    return f"{g} {f}".strip()


def _apa_editors(m):
    names = [_given_first(e, initials=True) for e in m.editors]
    if not names:
        return ""
    who = names[0] if len(names) == 1 else f"{names[0]} & {names[1]}" if len(names) == 2 else \
        ", ".join(names[:-1]) + ", & " + names[-1]
    return f"{who} ({'Ed.' if len(names) == 1 else 'Eds.'}), "


def _mla_editors(m):
    names = [_given_first(e) for e in m.editors]
    if not names:
        return ""
    return names[0] if len(names) == 1 else f"{names[0]} and {names[1]}" if len(names) == 2 else f"{names[0]} et al."


def _chicago_editors(m):
    names = [_given_first(e) for e in m.editors]
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + ", and " + names[-1]


def _harvard_editors(m):
    names = [f"{f}, {_initials(g, spaced=False)}".strip(", ") for f, g in map(_split, m.editors)]
    if not names:
        return ""
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"{who} ({'ed.' if len(names) == 1 else 'eds'}) "


def _ieee_editors(m):
    names = [_given_first(e, initials=True) for e in m.editors]
    if not names:
        return ""
    who = names[0] if len(names) == 1 else f"{names[0]} and {names[1]}" if len(names) == 2 else \
        ", ".join(names[:-1]) + ", and " + names[-1]
    return f"{who}, {'Ed.' if len(names) == 1 else 'Eds.'}"


def bibliography_entry(m: SourceMeta, style: str, number: int | None = None) -> str:
    """One reference. With no author, the title takes the author's place (and isn't repeated after it)."""
    style = _style(style)
    t = m.item_type or "article"
    title = m.title.strip().rstrip(".") or "Untitled"
    y = m.year or "n.d."
    cont = m.container.strip()
    pages = _range(m.pages) if m.pages else ""
    link = _doi(m)
    book_like = t in ("book", "report", "thesis")
    chapter = t == "chapter" or (t == "conference" and bool(m.publisher or m.editors))

    if style == "APA 7":
        a = _apa_authors(m)
        standalone = book_like or t == "webpage"     # italic titles; articles and chapters are plain
        if a:
            head = f"{_end(a)} ({y}). "
            tt = f"*{title}*. " if standalone else f"{_end(title)} "
        else:
            head = (f"*{title}*" if standalone else title) + f". ({y}). "
            tt = ""
        if chapter:
            pg = f" (pp. {pages})" if pages else ""
            s = head + tt + f"In {_apa_editors(m)}*{cont or 'Untitled'}*{pg}." + \
                (f" {_end(m.publisher)}" if m.publisher else "")
        elif t in ("article", "conference"):
            vol = f", *{m.volume}*" if m.volume else ""
            iss = f"({m.issue})" if m.issue else ""
            pg = f", {pages}" if pages else ""
            s = head + tt + (f"*{cont}*{vol}{iss}{pg}." if cont else "")
        elif t == "webpage":
            s = head + tt + (_end(cont) if cont else "")
        else:
            s = head + tt + (_end(m.publisher) if m.publisher else "")
        return " ".join((s.strip() + (f" {link}" if link else "")).replace("..", ".").split())

    if style == "MLA 9":
        a = _mla_authors(m)
        head = _end(a) + " " if a else ""
        yr = m.year   # MLA leaves an undated work's date out rather than writing "n.d."
        if book_like:
            bits = [x for x in (m.publisher, yr) if x]
            s = head + f"*{title}*." + (" " + ", ".join(bits) + "." if bits else "")
        else:
            s = head + f"“{_end(title)}”"
            bits = []
            if cont:
                bits.append(f"*{cont}*")
            if chapter and m.editors:
                bits.append(f"edited by {_mla_editors(m)}")
            if m.volume:
                bits.append(f"vol. {m.volume}")
            if m.issue:
                bits.append(f"no. {m.issue}")
            if m.publisher and t != "article":
                bits.append(m.publisher)
            if yr:
                bits.append(yr)
            if pages:
                bits.append(f"{'pp.' if '–' in pages else 'p.'} {pages}")
            if bits:
                s += " " + ", ".join(bits) + "."
        if link:
            s += f" {link}."
        return s.replace("..", ".")

    if style == "Chicago (author-date)":
        a = _chicago_authors(m)
        quoted = f"“{_end(title)}”"
        if a:
            head = f"{_end(a)} {y}. "
            tt = (f"*{title}*. " if book_like else quoted + " ")
        else:
            head = (f"*{title}*." if book_like else quoted) + f" {y}. "
            tt = ""
        if book_like:
            s = head + tt + (_end(m.publisher) if m.publisher else "")
        elif chapter and cont:
            eds = _chicago_editors(m)
            s = head + tt + f"In *{cont}*" + (f", edited by {eds}" if eds else "") + (f", {pages}" if pages else "") + \
                "." + (f" {_end(m.publisher)}" if m.publisher else "")
        elif t == "webpage":
            s = head + tt + (_end(cont) if cont else "")
        else:
            vi = f" {m.volume}" if m.volume else ""
            vi += f" ({m.issue})" if m.issue else ""
            pg = f": {pages}" if pages else ""
            s = head + tt + (f"*{cont}*{vi}{pg}." if cont else "")
        s = s.strip()
        return (s + (f" {link}." if link else "")).replace("..", ".")

    if style == "Harvard":
        a = _harvard_authors(m)
        italic = book_like or t == "webpage"
        if a:
            head = f"{a} ({y}) "
            tt = f"*{title}*. " if italic else f"‘{title}’, "
        else:
            head = (f"*{title}*" if italic else f"‘{title}’") + f" ({y}) "
            tt = ""
        if book_like:
            s = head + tt + (_end(m.publisher) if m.publisher else "")
        elif chapter and cont:
            s = head + tt + f"in {_harvard_editors(m)}*{cont}*." + (f" {m.publisher}," if m.publisher else "") + \
                (f" pp. {pages}." if pages else "")
        elif t == "webpage":
            s = head + tt + (_end(cont) if cont else "")
        else:
            vi = f", {m.volume}" if m.volume else ""
            vi += f"({m.issue})" if m.issue else ""
            pg = f", pp. {pages}" if pages else ""
            s = head + tt + (f"*{cont}*{vi}{pg}." if cont else "")
        s = s.strip().rstrip(",")
        if not s.endswith((".", "?", "!")):
            s += "."
        if link:
            s += f" Available at: {link}."
        return s.replace(",.", ".").replace("..", ".")

    # IEEE
    a = _ieee_authors(m)
    head = f"[{number}] " if number is not None else ""
    head += f"{a}, " if a else ""
    if book_like:
        s = head + f"*{title}*." + (f" {m.publisher}," if m.publisher else "") + f" {y}."
    elif chapter and cont:
        eds = _ieee_editors(m)
        s = head + f"“{title},” in *{cont}*" + (f", {eds}" if eds else "") + \
            ((" " if eds else ", ") + m.publisher if m.publisher else "") + f", {y}" + \
            (f", pp. {pages}" if pages else "") + "."
    elif t == "webpage":
        bits = [f"“{title},”"] + ([cont + ","] if cont else []) + ([m.year + "."] if m.year else [])
        s = head + " ".join(bits)
        s = s[:-1] + "." if s.endswith(",") else s
        if m.url:
            s += f" [Online]. Available: {m.url}"
    else:
        bits = [f"“{title},”"]
        if cont:
            bits.append(f"*{cont}*,")
        if m.volume:
            bits.append(f"vol. {m.volume},")
        if m.issue:
            bits.append(f"no. {m.issue},")
        if pages:
            bits.append(f"{'pp.' if '–' in pages else 'p.'} {pages},")
        bits.append(f"{y}")
        s = head + " ".join(bits)
        s += f", doi: {re.sub(r'^https://doi.org/', '', _doi(m))}." if m.doi else "."
    return s.replace("..", ".")


def sort_key(m: SourceMeta):
    return (_fam(m).lower() or m.title.lower(), m.year, m.title.lower())


def bibliography(metas: list[SourceMeta], style: str) -> list[str]:
    """Entries in the style's order (IEEE: the order given, i.e. first citation)."""
    style = _style(style)
    if style == "IEEE":
        return [bibliography_entry(m, style, i + 1) for i, m in enumerate(metas)]
    return [bibliography_entry(m, style) for m in sorted(metas, key=sort_key)]
