"""Parse in-text citations (APA/Harvard author-date and numeric) and the reference list."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .text import QUOTE_RE, REF_RE, normalize_word

YEAR = r"(?:1[6-9]\d{2}|20\d{2})[a-z]?|n\.\s?d\.|in press|forthcoming"
LOC = r"(?:pp?\.|pages?|para\.|paras\.|ch\.|chap\.|sec\.)\s*[\dixvlc]+(?:\s*[-–—]\s*[\dixvlc]+)?"
NAME = r"(?:(?:van|von|de|der|den|du|da|di|le|la|del|bin|al)\s+)*[A-Z][\w'’\-]+"
AUTHORS = (
    rf"{NAME}(?:\s+et\s+al\.?|(?:\s*,\s*{NAME})*(?:\s*,?\s*(?:&|and)\s+{NAME}))?"
)

# Group authors and their abbreviations: "World Health Organization (WHO, 2022)",
# "(World Health Organization [WHO], 2022)", then "(WHO, 2022)".
ABBR = r"[A-Z][A-Z0-9&\-]{1,11}"
GROUP = r"[A-Z][\w'’\-]*(?:\s+(?:(?:of|for|and|the|on|in|&)\s+)*[A-Z][\w'’\-]*){1,9}"
LEAD_WORDS = re.compile(r"^(?:(?:the|in|according to|as|by|for|from|see|per|since|while|when|both|and|but)\s+)+", re.I)
ABBR_TAIL = re.compile(rf"\s*[\[(](?P<abbr>{ABBR})[\])]\s*$")

BARE = r"\d{1,4}(?:\s*[-–]\s*\d{1,4})?"
PAREN_RE = re.compile(r"\(([^()]{0,400}?(?:" + YEAR + r")[^()]{0,200}?)\)")
PART_RE = re.compile(
    rf"^\s*(?:(?:see also|see|e\.g\.,?|cf\.|i\.e\.,?|as cited in)\s+)?(?P<authors>[^;]+?),?\s+"
    rf"(?P<years>(?:{YEAR})(?:\s*,\s*(?:{YEAR}))*)(?:\s*,\s*(?P<loc>{LOC}|{BARE}))?\s*$",
    re.I,
)
NARR_RE = re.compile(
    rf"(?P<authors>{AUTHORS})(?:['’]s)?\s+\((?P<years>(?:{YEAR})(?:\s*,\s*(?:{YEAR}))*)"
    rf"(?:\s*,\s*(?P<loc>{LOC}|{BARE}))?\)"
)
NARR_ABBR_RE = re.compile(
    rf"(?P<authors>{GROUP})\s+\((?P<abbr>{ABBR}),\s*(?P<years>(?:{YEAR})(?:\s*,\s*(?:{YEAR}))*)"
    rf"(?:\s*,\s*(?P<loc>{LOC}|{BARE}))?\)"
)
NUM_RE = re.compile(r"\[(\d{1,3}(?:\s*[-–,]\s*\d{1,3})*)(?:\s*,\s*(" + LOC + r"))?\]")
PAGE_NUM_RE = re.compile(r"[\dixvlc]+", re.I)
# MLA: (Smith 202), (Smith and Jones 201–2), (Garcia et al. 13)
MLA_RE = re.compile(rf"\((?P<authors>{AUTHORS})\s+(?P<loc>{BARE})\)")
# Pandoc / Obsidian: [@smith2020urban, p. 5; @lee2019]
PANDOC_RE = re.compile(r"\[(?P<inner>[^\[\]]*?-?@\w[^\[\]]*)\]")
PANDOC_PART = re.compile(rf"^\s*(?:[^@;]*?\s)?-?@(?P<key>\w[\w:.#$%&\-+?<>~/]*?)(?:\s*,\s*(?P<loc>{LOC}|{BARE}))?\s*$",
                         re.I)


@dataclass
class Cite:
    start: int            # span of the whole citation in the document
    end: int
    text: str
    key: str              # "smith|2020" or "#3"
    surname: str = ""
    year: str = ""
    authors: str = ""
    locator: str = ""     # "p. 12"
    narrative: bool = False
    group: int = 0        # citations sharing one parenthesis share a group id
    entry: "RefEntry | None" = None
    citekey: str = ""     # Pandoc/Obsidian style [@citekey]
    source: object = None  # library.Source when known
    abbr: str = ""        # folded abbreviation of a group author ("who"), when one was used or introduced

    @property
    def pages(self) -> list[str]:
        return PAGE_NUM_RE.findall(self.locator.split(".", 1)[-1]) if self.locator else []


@dataclass
class RefEntry:
    index: int
    start: int
    end: int
    text: str
    surname: str = ""
    year: str = ""
    authors: str = ""
    title: str = ""
    doi: str = ""
    url: str = ""
    number: int | None = None
    abbr: str = ""        # "World Health Organization [WHO]. (2022)": folded "who"
    cites: list = field(default_factory=list)

    @property
    def key(self):
        return f"#{self.number}" if self.number is not None else f"{self.surname}|{self.year}"

    @property
    def label(self):
        if self.number is not None:
            return f"[{self.number}] {self.text[:60]}"
        who = self.authors_short()
        return f"{who} ({self.year})"

    def authors_short(self):
        names = surnames(self.authors)
        if len(names) >= 3:
            return f"{names[0]} et al."
        return " & ".join(names) or self.surname.title()


def fold(s: str) -> str:
    return " ".join(normalize_word(w) for w in re.findall(r"[^\W_]+", s))


def is_group(authors: str) -> bool:
    """'World Health Organization', 'Department of Health and Social Care': one group author, not a list of
    people. People are written 'Smith, J.' or 'Smith and Lee' in citations and reference lists."""
    a = authors.strip().strip("{}").strip()
    if authors.strip().startswith("{"):
        return True                                  # "{Johnson & Johnson, Inc.}": marked as one name
    if not a or "," in a or len(a.split()) < 2 or re.search(r"\b[A-Z]\.|\bet\s+al", a):
        return False
    parts = [p for p in re.split(r"\s*(?:&|\band\b)\s*", a) if p]
    if len(parts) < 2:
        return True                                  # several words, no "and": "World Health Organization"
    # "Dela Cruz & Santos", "Smith and De Guzman": people, each a surname of a word or two (plus particles).
    # "Department of Health and Social Care": a group, because a part has a small word ("of") or is long.
    return not all(_surname_like(p) for p in parts)


PARTICLES = {"van", "von", "de", "der", "den", "du", "da", "di", "le", "la", "del", "dela", "delos", "de los", "dos",
             "das", "san", "santa", "bin", "binti", "al", "el", "ibn", "y", "mac", "st", "st."}


def _surname_like(part: str) -> bool:
    words = part.split()
    core = [w for w in words if w.lower() not in PARTICLES]
    return 1 <= len(core) <= 2 and all(re.fullmatch(r"[^\W\d_][\w'’\-]*", w) and w[0].isupper() for w in core)


def surnames(authors: str) -> list[str]:
    """'Smith, J., Lee, K. A., & Brown, T.' -> ['Smith', 'Lee', 'Brown']; also 'Smith and Lee'.
    A group author is one name: 'World Health Organization' -> ['World Health Organization']."""
    if is_group(authors):
        return [authors.strip().strip("{}").strip()]
    a = re.sub(r"\bet al\.?", "", authors)
    a = re.sub(r"\s*(?:,\s*)?(?:&|\band\b)\s*", ", ", a)
    out = []
    for part in [p.strip() for p in a.split(",")]:
        if not part:
            continue
        # skip initials like "J." or "K. A."
        if re.fullmatch(r"(?:[A-Z]\.[\s\-]*|[A-Z](?:[\s\-]+|$))+", part):   # not "UNICEF"
            continue
        out.append(part.split()[-1] if " " in part and not re.match(r"^(van|von|de|der|le|la|del)\b", part, re.I) else part)
    return out


def first_surname(authors: str) -> str:
    s = re.sub(r"^\s*the\s+", "", authors.strip(), flags=re.I)
    if is_group(s):
        return fold(s)
    s = re.split(r"\s+et al|\s*,|\s+&\s+|\s+and\s+", s)[0]
    return fold(s)


def _years(s: str) -> list[str]:
    return [y.strip().replace(" ", "") for y in s.split(",") if y.strip()]


def find_references_section(text: str) -> tuple[int, int, int] | None:
    """(heading start, entries start, end) of the reference list."""
    hits = [m for m in REF_RE.finditer(text) if m.start() >= 0.3 * len(text)]
    if not hits:
        return None
    m = hits[-1]
    return m.start(), m.end(), len(text)


def parse_references(text: str) -> list[RefEntry]:
    sec = find_references_section(text)
    if not sec:
        return []
    entries = []
    pos = sec[1]
    for para in re.split(r"(\n+)", text[sec[1]:sec[2]]):
        s, e = pos, pos + len(para)
        pos = e
        line = para.strip()
        if not line or len(line) < 12:
            continue
        lead = len(para) - len(para.lstrip())
        if line.startswith("#") or line.startswith("<!--"):
            break  # next heading or block: end of the reference list
        bullet = re.match(r"[-*+]\s+", line)
        if bullet:
            lead += bullet.end()
            line = line[bullet.end():]
        ent = RefEntry(index=len(entries), start=s + lead, end=s + lead + len(line), text=line)
        m = re.match(r"^\[?(\d{1,3})[\].]\s+", line)
        if m:
            ent.number = int(m.group(1))
            body = line[m.end():]
        else:
            body = line
        ym = re.search(r"\((" + YEAR + r")\)", body, re.I) or re.search(r"\b(" + YEAR + r")\b", body, re.I)
        if ym:
            ent.year = ym.group(1).replace(" ", "").lower()
            ent.authors = body[: ym.start()].strip(" .,(")
            ab = ABBR_TAIL.search(ent.authors)
            if ab and ab.start() > 0:
                ent.abbr = fold(ab.group("abbr"))
                ent.authors = ent.authors[: ab.start()].strip(" .,")
            rest = body[ym.end():].lstrip(" ).")
            ent.title = re.split(r"(?<=[.?!])\s", rest, 1)[0].strip()
        else:
            ent.authors = body.split(".")[0]
        if ent.number is not None and not ym:
            ent.title = body
        ent.surname = first_surname(ent.authors)
        d = re.search(r"\b10\.\d{4,9}/[^\s\"<>]+", body)
        if d:
            ent.doi = d.group().rstrip(".")
        u = re.search(r"https?://\S+", body)
        if u:
            ent.url = u.group().rstrip(".")
        entries.append(ent)
    return entries


def parse_citations(text: str, body_end: int | None = None) -> list[Cite]:
    body_end = len(text) if body_end is None else body_end
    cites: list[Cite] = []
    group = 0
    taken: list[tuple[int, int]] = []
    abbrs: dict[str, str] = {}   # folded abbreviation -> folded group name

    for m in NARR_ABBR_RE.finditer(text, 0, body_end):
        full = LEAD_WORDS.sub("", m.group("authors"))
        if len(full.split()) < 2 or not full[:1].isupper():
            continue
        group += 1
        sur, ab = first_surname(full), fold(m.group("abbr"))
        abbrs.setdefault(ab, sur)
        start = m.start() + len(m.group("authors")) - len(full)
        for y in _years(m.group("years")):
            cites.append(Cite(start, m.end(), text[start:m.end()], f"{sur}|{y.lower()}", sur, y.lower(), full,
                              m.group("loc") or "", True, group, abbr=ab))
        taken.append((m.start(), m.end()))

    for m in NARR_RE.finditer(text, 0, body_end):
        if any(a <= m.start() < b for a, b in taken):
            continue
        group += 1
        for y in _years(m.group("years")):
            sur = first_surname(m.group("authors"))
            cites.append(Cite(m.start(), m.end(), m.group(), f"{sur}|{y.lower()}", sur, y.lower(),
                              m.group("authors"), m.group("loc") or "", True, group))
        taken.append((m.start(), m.end()))

    for m in PAREN_RE.finditer(text, 0, body_end):
        if any(a <= m.start() < b for a, b in taken):
            continue
        group += 1
        inner_start = m.start(1)
        offset = 0
        for part in m.group(1).split(";"):
            pm = PART_RE.match(part)
            ps = inner_start + offset
            offset += len(part) + 1
            if not pm or not re.search(r"[A-Za-z]{2}", pm.group("authors")):
                continue
            authors = pm.group("authors").strip()
            if len(authors) > 120 or len(authors.split()) > 12:
                continue
            ab = ""
            tail = ABBR_TAIL.search(authors)
            if tail and tail.start() > 0:   # "(World Health Organization [WHO], 2022)" introduces WHO
                ab = fold(tail.group("abbr"))
                authors = authors[: tail.start()].strip()
            sur = first_surname(authors)
            if ab:
                abbrs.setdefault(ab, sur)
            for y in _years(pm.group("years")):
                cites.append(Cite(m.start(), m.end(), m.group(), f"{sur}|{y.lower()}", sur, y.lower(),
                                  authors, pm.group("loc") or "", False, group, abbr=ab))

    for m in PANDOC_RE.finditer(text, 0, body_end):
        group += 1
        taken.append((m.start(), m.end()))
        for part in m.group("inner").split(";"):
            pm = PANDOC_PART.match(part)
            if pm:
                k = pm.group("key").rstrip(".,")
                cites.append(Cite(m.start(), m.end(), m.group(), "@" + k, locator=pm.group("loc") or "",
                                  group=group, citekey=k))

    for m in MLA_RE.finditer(text, 0, body_end):
        if any(a <= m.start() < b for a, b in taken) or re.fullmatch(r"1[6-9]\d\d|20\d\d", m.group("loc")):
            continue
        group += 1
        sur = first_surname(m.group("authors"))
        cites.append(Cite(m.start(), m.end(), m.group(), f"{sur}|", sur, "", m.group("authors"),
                          m.group("loc"), False, group))
        taken.append((m.start(), m.end()))

    for m in NUM_RE.finditer(text, 0, body_end):
        if any(a <= m.start() < b for a, b in taken):
            continue
        group += 1
        nums = []
        for chunk in m.group(1).split(","):
            r = re.split(r"\s*[-–]\s*", chunk.strip())
            if len(r) == 2 and r[0].isdigit() and r[1].isdigit() and int(r[1]) - int(r[0]) < 50:
                nums += range(int(r[0]), int(r[1]) + 1)
            elif r[0].isdigit():
                nums.append(int(r[0]))
        for n in nums:
            cites.append(Cite(m.start(), m.end(), m.group(), f"#{n}", locator=m.group(2) or "", group=group))

    # "(WHO, 2022)" after the abbreviation was introduced (anywhere in the text) means the full group name
    for c in cites:
        if c.surname in abbrs and not c.citekey and abbrs[c.surname] != c.surname:
            c.abbr, c.surname = c.surname, abbrs[c.surname]
            c.key = f"{c.surname}|{c.year}"
    cites.sort(key=lambda c: c.start)
    return cites


ABBREV = {"p", "pp", "al", "eg", "e.g", "ie", "i.e", "cf", "vs", "dr", "mr", "mrs", "ms", "prof", "fig", "no",
          "vol", "ed", "eds", "ch", "chap", "para", "sec", "st", "etc", "approx", "n.d", "d", "u.s", "jr", "inc"}


def _is_end(text: str, i: int) -> bool:
    """Is text[i] a sentence-ending character?"""
    c = text[i]
    if c == "\n":
        return True
    if c not in ".!?":
        return False
    if i + 1 < len(text) and not text[i + 1].isspace():
        return False
    if c == ".":
        j = i
        while j > 0 and (text[j - 1].isalpha() or text[j - 1] == "."):
            j -= 1
        word = text[j:i].lower()
        if word in ABBREV or (len(word) == 1 and word.isalpha()):
            return False
        # inside an open parenthesis, e.g. "(Smith, 2020, p. 5)"
        k = text.rfind("(", max(0, i - 200), i)
        if k != -1 and text.find(")", k, i) == -1:
            return False
    return True


def sentence_around(text: str, start: int, end: int) -> tuple[int, int]:
    """Sentence containing [start, end)."""
    s = start
    while s > 0 and not _is_end(text, s - 1):
        s -= 1
        if start - s > 800:
            break
    e = end
    while e < len(text) and not _is_end(text, e):
        e += 1
        if e - end > 800:
            break
    if e < len(text) and text[e] in ".!?":
        e += 1
        while e < len(text) and text[e] in "\"”’'":
            e += 1
    while s < e and text[s].isspace():
        s += 1
    return s, e


def quotes_in(text: str, body_end: int) -> list[tuple[int, int, str]]:
    out = []
    for m in QUOTE_RE.finditer(text, 0, body_end):
        inner = m.group()[1:-1].strip()
        if len(inner.split()) >= 4:
            out.append((m.start(), m.end(), inner))
    return out
