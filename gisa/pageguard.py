"""Page guard: check that every page cited in AI output actually holds the claim it is attached to.

Shared by Gisa (gisa/pageguard.py, the canonical copy) and Hain (hain/hain/pageguard.py, an identical copy kept in
step by sync_sourcenote.py). Standard library only.

    guard(md, pages)   pages = [(label, text), ...] read from the PDF itself
        - a claim whose content words and numbers are on the cited page keeps its citation;
        - a claim that isn't on the cited page but clearly is on another one gets that page instead;
        - anything else, and any page label the PDF doesn't have, becomes "p. ?".
    tidy(md)           small formatting repairs for small models ("**Key terms**, …", "…, (p. 12)").
"""
from __future__ import annotations

import re

# a page label: digits, or a lowercase roman numeral (front matter); a range uses a hyphen or an en dash
_LOC = r"(?:\d+|[ivxlcdm]+)\b"
_SPAN = rf"{_LOC}(?:\s*[-–]\s*{_LOC})?"
# a list of pages ("p. 12, 14") only continues while each next number ends at "," or ")": in "on p. 2, 12 households"
# the 12 belongs to the sentence, not the citation
CITE = re.compile(rf"\bpp?\.\s*({_SPAN}(?:\s*,\s*\d+(?:\s*[-–]\s*\d+)?\b(?=\s*[,)]))*)")

MIN_SUPPORT = 0.4      # share of the claim's content words found on the page for it to count as support
STRONG_SUPPORT = 0.6   # needed to move a citation to a page that isn't next to the cited one
MARGIN = 0.25          # another page must beat the cited one by this much to take its citation

_STOP = set("""a an the of on in and or for to with from at by is are was were be been being as that this these those
it its their they them there than then which who whom whose what when where why how not no nor but also into onto
over under about after before between during per such can could may might must shall should will would has have had
do does did more most less least very much many some any each every other own same so too only just both all
we our you your he she his her i me my one ones paper study source author authors find found finds shows show shown
report reports reported note notes noted states stated says said according""".split())
_WORD = re.compile(r"[a-z][a-z'-]*[a-z]|[a-z]")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_UNITS_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
                "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
         "ninety": 90}
_BIG = {"hundred": 100, "thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}
# a run of number words: "one hundred twenty", "twenty-five", "two million", "three thousand and forty"
_NUMRUN = re.compile(r"\b(?:" + "|".join(list(_TENS) + list(_UNITS_WORDS) + list(_BIG)) + r")(?:(?:[\s-]+|\s+and\s+)(?:"
                     + "|".join(list(_TENS) + list(_UNITS_WORDS) + list(_BIG)) + r"))*\b")
_SCALED = re.compile(r"(\d+(?:\.\d+)?)\s+(thousand|million|billion)\b")


def _words_value(run: str) -> int | None:
    total, cur = 0, 0
    for w in re.split(r"[\s-]+", run):
        if w == "and" or not w:
            continue
        if w in _UNITS_WORDS:
            cur += _UNITS_WORDS[w]
        elif w in _TENS:
            cur += _TENS[w]
        elif w == "hundred":
            cur = (cur or 1) * 100
        elif w in _BIG:
            total += (cur or 1) * _BIG[w]
            cur = 0
    return total + cur

# units a claim may only carry if the page carries them too (any spelling in the group counts)
_UNIT_GROUPS = [
    ("percent", re.compile(r"%|\bper ?cent\b|\bpercentage points?\b")),
    ("celsius", re.compile(r"°\s*c\b|º\s*c\b|\bcelsius\b|\bdegrees? c\b|\bcentigrade\b")),
    ("fahrenheit", re.compile(r"°\s*f\b|º\s*f\b|\bfahrenheit\b|\bdegrees? f\b")),
    ("degree", re.compile(r"[°º]|\bdegrees?\b")),
    ("dollar", re.compile(r"\$|\bdollars?\b|\busd\b")),
    ("peso", re.compile(r"₱|\bpesos?\b|\bphp\b")),
    ("euro", re.compile(r"€|\beuros?\b|\beur\b")),
    ("pound", re.compile(r"£|\bpounds? sterling\b|\bgbp\b")),
]


# ------------------------------------------------------------------ text features
def _stem(w: str) -> str:
    """A light stemmer: 'buses' ~ 'bus', 'cities' ~ 'city', 'housing' ~ 'house', 'cuts' ~ 'cut'."""
    w = w.strip("'-")
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif re.search(r"(?:ss|x|z|ch|sh)es$", w) or (w.endswith("ses") and len(w) > 5):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 3:
        w = w[:-1]
    for suf in ("ing", "ed", "ly"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: -len(suf)]
            break
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w[:7]


def content_words(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall(text.lower()) if len(w) > 2 and w not in _STOP
            and w not in _UNITS_WORDS and w not in _TENS and w not in _BIG}


def numbers(text: str) -> set[str]:
    """Numbers in the text, digits or words ("four" -> "4", "twenty-five" -> "25"), normalised."""
    low = text.lower()
    out = set()
    scaled = set()
    for m in _SCALED.finditer(low):                   # "2 million" is 2000000, as "2,000,000" or "two million" are
        v = float(m.group(1)) * _BIG[m.group(2)]
        out.add(str(int(v)) if v == int(v) else str(v))
        scaled.add(m.start(1))
    for m in _NUM.finditer(low):
        if m.start() in scaled:
            continue
        n = m.group()
        n = n.replace(",", "") if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", n) else n.replace(",", ".")
        whole, _, frac = n.partition(".")
        frac = frac.rstrip("0")
        out.add((whole.lstrip("0") or "0") + ("." + frac if frac else ""))
    for m in _NUMRUN.finditer(low):
        run = m.group().strip()
        if run in _BIG:
            continue                     # a bare "hundred"/"million" ("millions of people") is not a number
        out.add(str(_words_value(run)))
    return out


def units(text: str) -> set[str]:
    low = text.lower()
    return {name for name, rx in _UNIT_GROUPS if rx.search(low)}


class _Page:
    __slots__ = ("label", "words", "nums", "units")

    def __init__(self, label, text):
        self.label, self.words, self.nums, self.units = label, content_words(text), numbers(text), units(text)


def support(claim: str, page: _Page) -> tuple[float, bool]:
    """(share of the claim's content words on the page, are all its numbers and units on the page)."""
    words = content_words(claim)
    facts = numbers(claim) <= page.nums and units(claim) <= page.units
    if not words:
        return (1.0 if numbers(claim) else 0.0), facts
    return len(words & page.words) / len(words), facts


# ------------------------------------------------------------------ claims and citations
def _locs(span: str) -> list[str]:
    """'12, 14-15' -> ['12', '14', '15']; a numeric range lists every page in it."""
    out = []
    for part in re.split(r"\s*,\s*", span.strip()):
        ends = re.split(r"\s*[-–]\s*", part)
        if len(ends) == 2 and ends[0].isdigit() and ends[1].isdigit():
            a, b = int(ends[0]), int(ends[1])
            if b < a and len(ends[1]) < len(ends[0]):          # "212-14" means 212-214
                b = int(ends[0][: len(ends[0]) - len(ends[1])] + ends[1])
            out += [str(n) for n in range(a, b + 1)] if 0 <= b - a <= 30 else [ends[0], ends[1]]
        else:
            out += [e for e in ends if e]
    return out


_LINE_PREFIX = re.compile(r"^\s*(?:[-*+]|\d+[.)])?\s*(?:\[[a-z ]+\]\s*)?")
_SENT_END = re.compile(r"(?<=[.!?;])\s+(?=\S)")


def _clean(s: str) -> str:
    s = CITE.sub(" ", s)
    s = re.sub(r"\[p\. [^\]]*\]|\(\s*[,;]?\s*\)", " ", s)
    s = re.sub(r"\*\*[^*]{1,40}?[.:]?\*\*[.:]?", " ", s)       # "**Summary.**" headings
    s = re.sub(r"[*_`#>\[\]]", " ", s)
    return " ".join(s.split())


def _claim(line: str, start: int, prev_end: int) -> str:
    """The text a citation at line[start:] vouches for: its sentence, never past the previous citation."""
    seg = line[prev_end:start]
    if prev_end == 0:
        seg = _LINE_PREFIX.sub("", seg, count=1)
    seg = seg.rstrip(" (,;:")
    parts = [p for p in _SENT_END.split(seg) if p.strip()]
    if not parts:
        return ""
    claim = parts[-1]
    # "… happened. (p. 3)" or a too-short tail: take the sentence before too
    if len(parts) > 1 and (len(content_words(_clean(claim))) < 2 and not numbers(_clean(claim))):
        claim = parts[-2] + " " + claim
    return _clean(claim)


# ------------------------------------------------------------------ the guard
def guard(md: str, pages, *, unknown: str = "p. ?") -> str:
    """Check every page citation in md against the pages' text (see the module doc).

    pages: [(label, text)] from the PDF, or just a set of labels (then only their existence is checked)."""
    if not md:
        return md
    if isinstance(pages, (set, frozenset)):
        labels = {str(x) for x in pages}

        def exists(m):
            return m.group(0) if all(p in labels for p in _locs(m.group(1))) else unknown
        return CITE.sub(exists, md)
    book = [_Page(str(label), text or "") for label, text in pages]
    index = {p.label: i for i, p in enumerate(book)}
    out_lines = []
    for line in md.split("\n"):
        pieces, last, prev_end = [], 0, 0
        for m in CITE.finditer(line):
            locs = _locs(m.group(1))
            claim = _claim(line, m.start(), prev_end)
            pieces.append(line[last:m.start()])
            pieces.append(_judge(m.group(0), locs, claim, book, index, unknown))
            last = prev_end = m.end()
        pieces.append(line[last:])
        out_lines.append("".join(pieces))
    return "\n".join(out_lines)


def _judge(cite: str, locs: list[str], claim: str, book: list[_Page], index: dict, unknown: str) -> str:
    if not locs or any(p not in index for p in locs):
        cited = []                       # a page the PDF doesn't have: look for the claim elsewhere
    else:
        cited = [index[p] for p in locs]
    if cited and not content_words(claim) and not numbers(claim) and not units(claim):
        return cite                      # nothing checkable ("see p. 4"): the page exists, keep it
    scores = {}
    for i, page in enumerate(book):
        share, facts = support(claim, page)
        scores[i] = share if facts else -1.0
    if cited:
        # a range or a list: the claim may spread over its pages
        joined = _Page("", "")
        for i in cited:
            joined.words |= book[i].words
            joined.nums |= book[i].nums
            joined.units |= book[i].units
        share, facts = support(claim, joined)
        here = share if facts else -1.0
    else:
        here = -1.0
    others = [i for i in scores if i not in cited]
    best = max(others, key=lambda i: (scores[i], -min((abs(i - c) for c in cited), default=0)), default=None)
    near = {c + d for c in cited for d in (-1, 1)} - set(cited)
    if here >= MIN_SUPPORT:
        if best is not None and scores[best] >= max(STRONG_SUPPORT, here + MARGIN):
            return f"p. {book[best].label}"
        return cite
    if best is not None:
        need = MIN_SUPPORT if best in near else STRONG_SUPPORT
        if scores[best] >= need:
            return f"p. {book[best].label}"
    return unknown


# ------------------------------------------------------------------ formatting repairs
_SECTIONS = r"(Summary|Methods (?:&|and) data|Methods|Limitations|Key terms|Answer)"


def tidy(md: str) -> str:
    """Repair small models' usual formatting slips without changing the words."""
    if not md:
        return md
    # "**Key terms**, urban…" / "**Key terms:** …" / "**Key terms**: …" -> "**Key terms.** …"
    md = re.sub(rf"(?m)^(\s*)\*\*{_SECTIONS}\s*[.:,]?\s*\*\*\s*[.:,]?[ \t]*", r"\1**\2.** ", md)
    md = re.sub(r"(?m)^(\s*)\*\*Key findings\s*[.:,]?\s*\*\*\s*[.:,]?[ \t]*$", r"\1**Key findings**", md)
    # "finding, (p. 201)" / "finding. , (p. 201)" -> "finding (p. 201)"
    md = re.sub(r"[ \t]*[,;]+[ \t]*(\(pp?\.\s)", r" \1", md)
    # "(p. 201)," or "(p. 201)." at the end of a bullet: keep a full stop only
    md = re.sub(r"(?m)(\(pp?\.[^)\n]*\))\s*[,;]+[ \t]*$", r"\1", md)
    md = re.sub(r"(\(pp?\.[^)\n]*\))\.{2,}", r"\1.", md)
    md = re.sub(r"(?m)^(\s*[-*+]\s+)[ \t]+", r"\1", md)
    md = re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", md)
    return re.sub(r"(?m)[ \t]+$", "", md)
