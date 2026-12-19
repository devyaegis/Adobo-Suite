"""Import a BibTeX (.bib) or CSL-JSON file as source notes: one Markdown note per entry (SOURCE_NOTES.md).

No dependencies. The BibTeX reader handles braces, quotes, @string macros, # concatenation, month macros,
"and"-separated name lists, {Corporate Name} authors and common LaTeX accents. Existing notes are never
overwritten: an entry whose note (or citekey) already exists is skipped and reported.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field

from . import sourcenote as sn

MONTHS = {m: str(i + 1) for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

BIB_TYPES = {"article": "article", "book": "book", "booklet": "book", "mvbook": "book", "collection": "book",
             "proceedings": "book", "inbook": "chapter", "incollection": "chapter", "inreference": "chapter",
             "inproceedings": "conference", "conference": "conference", "techreport": "report", "report": "report",
             "manual": "report", "phdthesis": "thesis", "mastersthesis": "thesis", "thesis": "thesis",
             "online": "webpage", "www": "webpage", "electronic": "webpage", "webpage": "webpage"}
CSL_TYPES = {"article-journal": "article", "article-magazine": "article", "article-newspaper": "article",
             "article": "article", "review": "article", "book": "book", "chapter": "chapter",
             "entry-encyclopedia": "chapter", "entry-dictionary": "chapter", "paper-conference": "conference",
             "report": "report", "thesis": "thesis", "webpage": "webpage", "post-weblog": "webpage",
             "post": "webpage"}


@dataclass
class ImportResult:
    created: list[str] = field(default_factory=list)             # note paths
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (citekey, why)
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        out = [f"Created {len(self.created)} note{'s' if len(self.created) != 1 else ''}."]
        if self.skipped:
            out.append(f"Skipped {len(self.skipped)}: " + "; ".join(f"{k} ({why})" for k, why in self.skipped[:12])
                       + (" …" if len(self.skipped) > 12 else ""))
        if self.errors:
            out.append("Problems: " + "; ".join(self.errors[:8]) + (" …" if len(self.errors) > 8 else ""))
        return "\n".join(out)


# ------------------------------------------------------------------ LaTeX -> text
ACCENTS = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304", ".": "\u0307",
           "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328", "r": "\u030a"}
SYMBOLS = {"ss": "ß", "o": "ø", "O": "Ø", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "aa": "å", "AA": "Å",
           "l": "ł", "L": "Ł", "i": "ı", "j": "ȷ", "textendash": "–", "textemdash": "—", "&": "&", "%": "%",
           "$": "$", "#": "#", "_": "_", "{": "{", "}": "}", "textquoteright": "’", "textquoteleft": "‘", "S": "§"}


def latex_to_text(s: str) -> str:
    """Accents and symbols to Unicode, formatting commands dropped, braces removed."""
    s = re.sub(r"\\([`'^\"~=.])\s*\{?\s*\\?([A-Za-z])\s*\}?",
               lambda m: m.group(2) + ACCENTS[m.group(1)], s)
    s = re.sub(r"\\([uvHckr])\s*\{\s*\\?([A-Za-z])\s*\}|\\([uvHckr])\s+\\?([A-Za-z])",
               lambda m: (m.group(2) or m.group(4)) + ACCENTS[m.group(1) or m.group(3)], s)
    s = re.sub(r"\\(ss|ae|AE|oe|OE|aa|AA|textendash|textemdash|textquoteright|textquoteleft|[oOlLijS])(?![A-Za-z])\s?",
               lambda m: SYMBOLS[m.group(1)], s)
    s = re.sub(r"\\([&%$#_{}])", lambda m: SYMBOLS[m.group(1)], s)
    s = re.sub(r"\\(?:url|href)\s*\{([^{}]*)\}(?:\{[^{}]*\})?", r"\1", s)
    s = re.sub(r"\\(?:emph|textit|textbf|textsc|textrm|textsf|texttt|mathrm|mbox|text|uppercase|lowercase|"
               r"NoCaseChange|bibstring)\s*", "", s)
    s = re.sub(r"\\[A-Za-z]+\s*", "", s)                       # unknown commands
    s = s.replace("{", "").replace("}", "").replace("~", " ")
    s = s.replace("---", "—").replace("--", "–").replace("``", "“").replace("''", "”")
    return unicodedata.normalize("NFC", " ".join(s.split()))


# ------------------------------------------------------------------ BibTeX
class _Reader:
    def __init__(self, text: str):
        self.t, self.i = text, 0

    def ws(self):
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1

    def peek(self):
        self.ws()
        return self.t[self.i] if self.i < len(self.t) else ""

    def braced(self) -> str:
        """Text inside {...} (self.i at the opening brace), nested braces kept."""
        depth, start = 0, self.i
        while self.i < len(self.t):
            c = self.t[self.i]
            if c == "\\":
                self.i += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    self.i += 1
                    return self.t[start + 1: self.i - 1]
            self.i += 1
        raise ValueError("unbalanced braces")

    def quoted(self) -> str:
        """Text inside "..." (braces may protect quotes)."""
        self.i += 1
        start, depth = self.i, 0
        while self.i < len(self.t):
            c = self.t[self.i]
            if c == "\\":
                self.i += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            elif c == '"' and depth == 0:
                self.i += 1
                return self.t[start: self.i - 1]
            self.i += 1
        raise ValueError("unterminated quote")

    def word(self) -> str:
        self.ws()
        m = re.compile(r"[^\s,=#{}()\"]+").match(self.t, self.i)
        if not m:
            return ""
        self.i = m.end()
        return m.group()

    def value(self, macros: dict) -> str:
        parts = []
        while True:
            c = self.peek()
            if c == "{":
                parts.append(self.braced())
            elif c == '"':
                parts.append(self.quoted())
            else:
                w = self.word()
                if not w:
                    raise ValueError("missing value")
                parts.append(w if w.isdigit() else macros.get(w.lower(), MONTHS.get(w.lower()[:3], w)))
            if self.peek() == "#":
                self.i += 1
                continue
            return "".join(parts)


def _split_top(s: str, sep_re: str) -> list[str]:
    """Split on a separator only outside braces."""
    out, depth, last = [], 0, 0
    i = 0
    while i < len(s):
        c = s[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif depth == 0:
            m = re.compile(sep_re, re.I).match(s, i)
            if m and m.end() > i:
                out.append(s[last:i])
                last = i = m.end()
                continue
        i += 1
    out.append(s[last:])
    return [x.strip() for x in out if x.strip()]


def bib_name(raw: str) -> str:
    """One BibTeX name -> 'Family, Given'. A name wrapped in braces is a group author, kept whole."""
    raw = " ".join(raw.split())
    if raw.startswith("{") and raw.endswith("}") and _split_top(raw, r"\s+") == [raw]:
        name = latex_to_text(raw[1:-1])
        return f"{{{name}}}" if "," in name else name
    parts = _split_top(raw, r",")
    if len(parts) >= 2:   # "von Last, Jr, First" or "Last, First"
        fam, given = parts[0], parts[-1]
        return f"{latex_to_text(fam)}, {latex_to_text(given)}".strip(", ")
    words = _split_top(raw, r"\s+")
    if len(words) == 1:
        return latex_to_text(words[0])
    # "First von Last": the family name starts at the first lower-case word (the particle), else the last word
    i = next((k for k, w in enumerate(words[:-1]) if k and w[:1].islower()), len(words) - 1)
    return f"{latex_to_text(' '.join(words[i:]))}, {latex_to_text(' '.join(words[:i]))}"


def bib_names(value: str) -> list[str]:
    return [bib_name(n) for n in _split_top(value, r"\s+and\s+") if n.lower() != "others"]


def parse_bibtex(text: str, errors: list | None = None) -> list[sn.SourceMeta]:
    errors = errors if errors is not None else []
    macros: dict[str, str] = {}
    out = []
    pos = 0
    while True:
        at = text.find("@", pos)
        if at == -1:
            break
        r = _Reader(text)
        r.i = at + 1
        kind = r.word().lower()
        opener = r.peek()
        if not kind or opener not in "{(":
            pos = at + 1
            continue
        closer = "}" if opener == "{" else ")"
        r.i += 1
        try:
            if kind == "comment":
                if opener == "{":
                    r.i -= 1
                    r.braced()
                pos = r.i
                continue
            if kind == "preamble":
                r.value(macros)
                pos = r.i
                continue
            if kind == "string":
                name = r.word().lower()
                if r.peek() != "=":
                    raise ValueError("bad @string")
                r.i += 1
                macros[name] = r.value(macros)
                pos = r.i
                continue
            before = r.i
            key = r.word() if r.peek() not in ",=" else ""
            if r.peek() == "=":   # no key: the first word was a field name
                r.i, key = before, ""
            fields = {}
            while True:
                c = r.peek()
                if c == ",":
                    r.i += 1
                    continue
                if c == closer or not c:
                    r.i += 1
                    break
                name = r.word().lower()
                if not name or r.peek() != "=":
                    raise ValueError(f"bad field near “{text[r.i:r.i + 20].strip()}”")
                r.i += 1
                fields[name] = r.value(macros)
            pos = r.i
        except (ValueError, IndexError) as ex:
            errors.append(f"entry at line {text.count(chr(10), 0, at) + 1}: {ex}")
            pos = at + 1
            continue
        out.append(_bib_meta(kind, key, fields))
    return out


def _bib_meta(kind: str, key: str, f: dict) -> sn.SourceMeta:
    def g(*names):
        for n in names:
            if f.get(n, "").strip():
                return latex_to_text(f[n])
        return ""
    m = sn.SourceMeta()
    m.citekey = key.strip()
    online = re.search(r"https?://", f.get("url", "") + f.get("howpublished", ""))
    m.item_type = BIB_TYPES.get(kind, "webpage" if kind == "misc" and online else "report")
    m.title = g("title")
    if f.get("subtitle"):
        m.title = f"{m.title}: {g('subtitle')}"
    m.authors = bib_names(f["author"]) if f.get("author") else []
    m.editors = bib_names(f["editor"]) if f.get("editor") else []
    if not m.authors and m.editors and m.item_type == "book":   # an edited book is listed under its editors
        m.authors, m.editors = m.editors, []
    y = g("year") or g("date")
    m.year = (re.search(r"\d{4}", y) or re.search(r".*", y)).group()
    if m.item_type == "article":
        m.container = g("journal", "journaltitle")
    elif m.item_type in ("chapter", "conference"):
        m.container = g("booktitle", "maintitle")
    elif m.item_type == "webpage":
        m.container = g("organization", "publisher", "journal") or \
            (g("howpublished") if not re.search(r"https?://", f.get("howpublished", "")) else "")
    m.volume = g("volume")
    m.issue = g("number", "issue")
    m.pages = g("pages").replace("—", "–")
    m.publisher = g("publisher", "institution", "school", "organization") if m.item_type != "webpage" else ""
    m.doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", g("doi"), flags=re.I)
    m.url = f.get("url", "").strip()
    if not m.url:
        u = re.search(r"https?://[^\s{}]+", f.get("howpublished", ""))
        m.url = u.group() if u else ""
    if not m.citekey:
        m.citekey = sn.make_citekey(m)
    return m


# ------------------------------------------------------------------ CSL-JSON
def _csl_names(items) -> list[str]:
    out = []
    for a in items or []:
        if not isinstance(a, dict):
            continue
        if a.get("literal") or (a.get("family") and not a.get("given") and len(str(a["family"]).split()) > 1):
            name = str(a.get("literal") or a.get("family")).strip()
            out.append(f"{{{name}}}" if "," in name else name)
        elif a.get("family") or a.get("given"):
            fam = " ".join(x for x in (a.get("non-dropping-particle", ""), a.get("family", "")) if x)
            out.append(f"{fam}, {a.get('given', '')}".strip(", "))
    return out


def _csl_year(d) -> str:
    if not isinstance(d, dict):
        return str(d or "")[:4]
    parts = d.get("date-parts") or [[]]
    if parts and parts[0] and parts[0][0]:
        return str(parts[0][0])
    y = re.search(r"\d{4}", str(d.get("raw") or d.get("literal") or ""))
    return y.group() if y else ""


def parse_csl_json(text: str, errors: list | None = None) -> list[sn.SourceMeta]:
    errors = errors if errors is not None else []
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("items") or [data]
    out = []
    for it in data:
        if not isinstance(it, dict):
            errors.append("an entry isn't an object")
            continue
        m = sn.SourceMeta()
        m.citekey = str(it.get("citation-key") or it.get("id") or "").strip()
        m.item_type = CSL_TYPES.get(it.get("type", ""), "report")
        m.title = " ".join(str(it.get("title", "")).split())
        m.authors = _csl_names(it.get("author"))
        m.editors = _csl_names(it.get("editor"))
        if not m.authors and m.editors and m.item_type == "book":
            m.authors, m.editors = m.editors, []
        m.year = _csl_year(it.get("issued"))
        m.container = str(it.get("container-title", "") or "")
        m.volume = str(it.get("volume", "") or "")
        m.issue = str(it.get("issue", "") or "")
        m.pages = str(it.get("page", "") or "").replace("--", "–").replace("-", "–")
        m.publisher = str(it.get("publisher", "") or "")
        m.doi = str(it.get("DOI", "") or "")
        m.url = str(it.get("URL", "") or "")
        if not m.citekey or re.search(r"[/:\s]|^\d+$|^item-?\d+$", m.citekey, re.I):
            m.citekey = sn.make_citekey(m)   # Zotero's numeric ids aren't useful citekeys
        out.append(m)
    return out


# ------------------------------------------------------------------ files
def read_entries(path: str, errors: list | None = None) -> list[sn.SourceMeta]:
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        text = fh.read()
    if path.lower().endswith((".json", ".csljson")) or text.lstrip()[:1] in "[{" and not text.lstrip().startswith("@"):
        try:
            return parse_csl_json(text, errors)
        except ValueError as ex:
            if path.lower().endswith(".json"):
                raise ValueError(f"not valid CSL-JSON: {ex}") from None
    return parse_bibtex(text, errors)


def _existing_keys(folder: str) -> set[str]:
    keys = set()
    for p in sn.find_notes(folder):
        try:
            with open(p, encoding="utf-8") as fh:
                d = sn.read_frontmatter(fh.read(4000))
        except (OSError, UnicodeDecodeError):
            continue
        if d.get("citekey"):
            keys.add(str(d["citekey"]).lower())
    return keys


def import_file(path: str, folder: str) -> ImportResult:
    """Write one note per entry into `folder`. Never overwrites: existing notes/citekeys are skipped."""
    res = ImportResult()
    try:
        metas = read_entries(path, res.errors)
    except (OSError, ValueError) as ex:
        res.errors.append(str(ex))
        return res
    os.makedirs(folder, exist_ok=True)
    have = _existing_keys(folder)
    for m in metas:
        if not m.title and not m.authors:
            res.skipped.append((m.citekey or "?", "no title or authors"))
            continue
        name = sn.note_filename(m)
        target = os.path.join(folder, name)
        if m.citekey.lower() in have:
            res.skipped.append((m.citekey, "a note with this citekey exists"))
            continue
        if os.path.exists(target):
            res.skipped.append((m.citekey, f"{name} exists"))
            continue
        try:
            sn.write_note(target, m)
        except OSError as ex:
            res.errors.append(f"{m.citekey}: {ex}")
            continue
        have.add(m.citekey.lower())
        res.created.append(target)
    return res
