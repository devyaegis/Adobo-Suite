"""Source notes: one Markdown file per source, shared by Kulo, Hain and Gisa (Adobo).

This file is vendored (copied as-is) into each app so every app works on its own.
Keep the copies in sync (in Adobo: python sync_sourcenote.py): hain/hain/sourcenote.py,
kulo/kulo/sourcenote.py, gisa/sourcenote.py.  Format spec: SOURCE_NOTES.md.

Design rules
- Plain Markdown with YAML frontmatter ("Properties" in Obsidian).
- Frontmatter is edited surgically: only the keys we set are rewritten; every other line
  (your own properties, comments, order) is left exactly as it was.
- Each tool owns one marked block and never touches anything outside it:
      <!-- kulo:highlights --> ... <!-- /kulo:highlights -->
      <!-- gisa:analysis --> ... <!-- /gisa:analysis -->
  Notes written before the renames use pagbabasa:highlights, adobo:highlights, folio:highlights or research-bot:analysis; those blocks are
  still read, and updating one switches it to the new name.
- No dependencies beyond the standard library and PyMuPDF (only for reading PDFs).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field

FORMAT_VERSION = 1
FIELDS = ["citekey", "title", "authors", "editors", "year", "item_type", "container", "volume", "issue", "pages",
          "publisher", "doi", "url", "pdf"]
ITEM_TYPES = ["article", "book", "chapter", "conference", "report", "thesis", "webpage"]

# ------------------------------------------------------------------ frontmatter
FM_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)(?:\r?\n)?^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
KEY_RE = re.compile(r"^([A-Za-z_][\w\-]*)[ \t]*:(.*)$")


def split_frontmatter(text: str) -> tuple[str | None, str]:
    m = FM_RE.match(text)
    if not m:
        return None, text
    return m.group(1), text[m.end():]


def _scalar(v: str):
    v = v.strip()
    if not v or v in ("~", "null"):
        return ""
    if v.startswith('"'):
        try:
            return json.loads(v)
        except ValueError:
            return v.strip('"')
    if v.startswith("'") and v.endswith("'") and len(v) >= 2:
        return v[1:-1].replace("''", "'")
    if v.startswith("[") and v.endswith("]"):
        return [_scalar(x) for x in _split_inline(v[1:-1]) if x.strip()]
    return re.sub(r"\s+#.*$", "", v)


def _split_inline(s: str) -> list[str]:
    out, cur, q = [], "", None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            cur += ch
        elif ch == ",":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def read_frontmatter(text: str) -> dict:
    """Flat keys, inline or block lists. Nested maps are skipped (but kept in the file)."""
    fm, _ = split_frontmatter(text)
    out: dict = {}
    if fm is None:
        return out
    key = None
    for line in fm.splitlines():
        m = KEY_RE.match(line)
        if m:
            key = m.group(1)
            val = m.group(2)
            out[key] = _scalar(val) if val.strip() else []
            continue
        lm = re.match(r"^[ \t]+-[ \t]*(.*)$", line) or re.match(r"^-[ \t]+(.*)$", line)
        if lm and key is not None and isinstance(out.get(key), list):
            out[key].append(_scalar(lm.group(1)))
    for k, v in list(out.items()):
        if v == []:
            out[k] = ""  # "key:" with nothing under it
    return out


def _yaml_str(v) -> str:
    s = str(v)
    if s == "" or re.search(r"^[\s\-?:,\[\]{}#&*!|>'\"%@`]|: |\s#|\s$|^(true|false|yes|no|null|~)$", s, re.I) \
            or re.fullmatch(r"[\d.eE+\-]+", s) and not re.fullmatch(r"\d{4}", s):
        return json.dumps(s, ensure_ascii=False)
    return s


def _yaml_lines(key: str, value) -> list[str]:
    if isinstance(value, (list, tuple)):
        if not value:
            return [f"{key}: []"]
        return [f"{key}:"] + [f"  - {_yaml_str(x)}" for x in value]
    return [f"{key}: {_yaml_str(value)}"]


def update_frontmatter(text: str, updates: dict, remove=()) -> str:
    """Set/replace only the given keys; keep everything else byte-for-byte."""
    fm, body = split_frontmatter(text)
    lines = fm.splitlines() if fm is not None else []
    # find each top-level key's line span (key line + indented continuation lines)
    spans: dict[str, tuple[int, int]] = {}
    i = 0
    while i < len(lines):
        m = KEY_RE.match(lines[i])
        if m:
            j = i + 1
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or lines[j].startswith("- ")):
                j += 1
            spans[m.group(1)] = (i, j)
            i = j
        else:
            i += 1
    edits = []
    for k in remove:
        if k in spans:
            edits.append((spans[k], []))
    appended = []
    for k, v in updates.items():
        if v is None:
            continue
        new = _yaml_lines(k, v)
        if k in spans:
            edits.append((spans[k], new))
        else:
            appended += new
    for (a, b), new in sorted(edits, key=lambda e: -e[0][0]):
        lines[a:b] = new
    lines += appended
    nl = "\r\n" if "\r\n" in text else "\n"
    return "---" + nl + nl.join(lines) + nl + "---" + nl + (body if fm is not None else text)


# ------------------------------------------------------------------ managed blocks
def _markers(name):
    return f"<!-- {name} -->", f"<!-- /{name} -->"


HIGHLIGHTS_BLOCK = "kulo:highlights"
ANALYSIS_BLOCK = "gisa:analysis"
# names used before the apps were renamed (Folio -> Adobo -> Pagbabasa -> Kulo, research bot -> Gisa)
OLD_BLOCK_NAMES = {HIGHLIGHTS_BLOCK: ("pagbabasa:highlights", "adobo:highlights", "folio:highlights"),
                   ANALYSIS_BLOCK: ("research-bot:analysis",)}


def _find_block(text: str, name: str):
    """(start, end, opening-marker length) of the marked block: the current name, else an older one."""
    for n in (name,) + OLD_BLOCK_NAMES.get(name, ()):
        a, b = _markers(n)
        i = text.find(a)
        j = text.find(b, i + 1) if i != -1 else -1
        if i != -1 and j != -1:
            return i, j + len(b), len(a), len(b)
    return None


def get_block(text: str, name: str) -> str | None:
    found = _find_block(text, name)
    if found is None:
        return None
    i, end, la, lb = found
    return text[i + la: end - lb].strip("\n")


def set_block(text: str, name: str, content: str, heading: str | None = None) -> str:
    """Replace the block's content (a block with an older name gets the new name), or append
    "## heading" + block at the end."""
    a, b = _markers(name)
    inner = f"{a}\n{content.strip()}\n{b}"
    found = _find_block(text, name)
    if found is not None:
        i, end = found[0], found[1]
        return text[:i] + inner + text[end:]
    tail = text.rstrip("\n")
    head = f"\n\n## {heading}\n" if heading else "\n\n"
    return tail + head + inner + "\n"


# ------------------------------------------------------------------ highlights
@dataclass
class Highlight:
    text: str
    page: str = ""            # printed page label
    comment: str = ""
    kind: str = "highlight"   # highlight | underline | strike | note
    color: str = ""

    @property
    def id(self) -> str:
        return "h-" + hashlib.blake2b(f"{self.page}|{self.text}|{self.comment}".encode(), digest_size=3).hexdigest()


def format_highlights(hls: list[Highlight]) -> str:
    out = []
    for h in hls:
        loc = f" (p. {h.page})" if h.page else ""
        if h.kind == "note":
            out.append(f"- **Note{loc}:** {_one_line(h.comment or h.text)} ^{h.id}")
            continue
        tag = "" if h.kind == "highlight" else f" *[{h.kind}]*"
        out.append(f"- “{_one_line(h.text)}”{loc}{tag} ^{h.id}")
        if h.comment:
            out.append(f"    - {_one_line(h.comment)}")
    return "\n".join(out) if out else "*No highlights yet.*"


def _one_line(s: str) -> str:
    return " ".join(s.replace("“", '"').replace("”", '"').split()) if s else ""


HL_RE = re.compile(r"^\s*[-*+]\s+[“\"](?P<text>.+?)[”\"](?:\s*\((?:pp?\.|page)\s*(?P<page>[\w\-–]+)\))?"
                   r"(?:\s*\*\[(?P<kind>\w+)\]\*)?\s*(?:\^[\w\-]+)?\s*$")
NOTE_RE = re.compile(r"^\s*[-*+]\s+\*\*Note(?:\s*\((?:pp?\.|page)\s*(?P<page>[\w\-–]+)\))?:\*\*\s*(?P<text>.+?)"
                     r"\s*(?:\^[\w\-]+)?\s*$")
BQ_RE = re.compile(r"^>\s?(?P<text>.+?)\s*\((?:pp?\.|page)\s*(?P<page>[\w\-–]+)\)\s*$")


def parse_highlights(text: str) -> list[Highlight]:
    """Quotes with page numbers anywhere in a note: Kulo's list format, or "> quote (p. 5)" lines."""
    _, body = split_frontmatter(text)
    out: list[Highlight] = []
    lines = body.splitlines()
    for i, line in enumerate(lines):
        m = HL_RE.match(line)
        if m:
            h = Highlight(m.group("text"), m.group("page") or "", kind=m.group("kind") or "highlight")
            if i + 1 < len(lines):
                c = re.match(r"^\s{2,}[-*+]\s+(.+)$", lines[i + 1])
                if c:
                    h.comment = c.group(1).strip()
            out.append(h)
            continue
        m = NOTE_RE.match(line)
        if m:
            out.append(Highlight("", m.group("page") or "", comment=m.group("text"), kind="note"))
            continue
        m = BQ_RE.match(line)
        if m:
            out.append(Highlight(m.group("text").strip(" “”\""), m.group("page")))
    return out


# ------------------------------------------------------------------ metadata
def split_name(a: str) -> tuple[str, str]:
    """"Family, Given" -> (family, given). A corporate author ("World Health Organization", no comma, or
    wrapped in braces: "{Johnson & Johnson, Inc.}") is one name with no given part."""
    a = a.strip()
    if a.startswith("{") and a.endswith("}"):
        return a[1:-1].strip(), ""
    fam, _, given = a.partition(",")
    return fam.strip(), given.strip()


def is_corporate(a: str) -> bool:
    """A group author: wrapped in braces, or more than one word with no comma ("World Health Organization")."""
    a = a.strip()
    return (a.startswith("{") and a.endswith("}")) or ("," not in a and len(a.split()) > 1)


@dataclass
class SourceMeta:
    title: str = ""
    authors: list[str] = field(default_factory=list)   # "Family, Given"; a group author has no comma
    editors: list[str] = field(default_factory=list)   # same format (chapters: the book's editors)
    year: str = ""
    item_type: str = "article"
    container: str = ""      # journal / book / website
    volume: str = ""
    issue: str = ""
    pages: str = ""
    publisher: str = ""
    doi: str = ""
    url: str = ""
    pdf: str = ""            # absolute path in memory; relative in the note
    citekey: str = ""

    def family(self, i=0) -> str:
        return split_name(self.authors[i])[0] if len(self.authors) > i else ""

    def complete(self) -> bool:
        return bool(self.title and self.authors and self.year)


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


STOPWORDS = {"a", "an", "the", "of", "on", "in", "and", "for", "to", "with", "from", "at", "by", "is", "are"}


def make_citekey(m: SourceMeta) -> str:
    fam = re.sub(r"[^a-z]", "", _ascii(m.family()).lower()) or "anon"
    word = next((w for w in re.findall(r"[a-z]+", _ascii(m.title).lower()) if w not in STOPWORDS), "")
    return f"{fam}{m.year or 'nd'}{word}"


def meta_from_frontmatter(d: dict, note_path: str | None = None) -> SourceMeta:
    m = SourceMeta()
    for k in FIELDS:
        v = d.get(k)
        if v in (None, ""):
            continue
        if k in ("authors", "editors"):
            setattr(m, k, [str(x) for x in (v if isinstance(v, list) else re.split(r"\s*;\s*", str(v)))])
        else:
            setattr(m, k, str(v))
    if not m.authors and d.get("author"):
        v = d["author"]
        m.authors = [str(x) for x in (v if isinstance(v, list) else [v])]
    m.authors = [a.strip("[]") for a in m.authors]
    m.editors = [a.strip("[]") for a in m.editors]
    if m.pdf:
        p = m.pdf.strip("[]")
        if note_path and not os.path.isabs(p):
            p = os.path.normpath(os.path.join(os.path.dirname(note_path), p))
        m.pdf = p
    if not m.citekey:
        m.citekey = make_citekey(m)
    return m


def meta_to_frontmatter(m: SourceMeta, note_path: str | None = None) -> dict:
    d = {"type": "source"}
    for k in FIELDS:
        v = getattr(m, k)
        if k == "pdf" and v and note_path:
            try:
                v = os.path.relpath(v, os.path.dirname(note_path)).replace("\\", "/")
            except ValueError:
                pass
        if v not in ("", [], None):
            d[k] = v
    return d


def read_note(path: str) -> tuple[SourceMeta, list[Highlight], str]:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return meta_from_frontmatter(read_frontmatter(text), path), parse_highlights(text), text


def new_note(m: SourceMeta, note_path: str) -> str:
    text = update_frontmatter("", {**meta_to_frontmatter(m, note_path), "tags": ["source"]})
    authors = "; ".join(m.authors)
    body = f"# {m.title or os.path.basename(note_path)[:-3]}\n\n"
    if authors or m.year:
        body += f"{authors} ({m.year or 'n.d.'})" + (f". *{m.container}*" if m.container else "") + "\n\n"
    body += "## My notes\n\n"
    return text + "\n" + body


def write_note(path: str, m: SourceMeta | None = None, blocks: dict | None = None) -> str:
    """Create or update a note: frontmatter fields from `m`, and {name: (heading, content)} blocks."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if m is not None:
            text = update_frontmatter(text, meta_to_frontmatter(m, path))
    else:
        text = new_note(m or SourceMeta(), path)
    for name, (heading, content) in (blocks or {}).items():
        text = set_block(text, name, content, heading)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return path


def note_filename(m: SourceMeta) -> str:
    key = m.citekey or make_citekey(m)
    return re.sub(r'[\\/:*?"<>|]', "", key) + ".md"


def find_notes(folder: str) -> list[str]:
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        out += [os.path.join(root, f) for f in files if f.lower().endswith(".md")]
    return out


def find_note_for_pdf(folder: str, pdf: str) -> str | None:
    pdf = os.path.normcase(os.path.abspath(pdf))
    stem = os.path.splitext(os.path.basename(pdf))[0].lower()
    for p in find_notes(folder):
        try:
            with open(p, encoding="utf-8") as f:
                head = f.read(4000)
        except OSError:
            continue
        d = read_frontmatter(head)
        if d.get("pdf"):
            mp = meta_from_frontmatter({"pdf": d["pdf"]}, p).pdf
            if os.path.normcase(os.path.abspath(mp)) == pdf:
                return p
        if os.path.splitext(os.path.basename(p))[0].lower() == stem and d.get("type") == "source":
            return p
    return None


# ------------------------------------------------------------------ PDFs
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)


def page_labels(doc) -> list[str]:
    """Printed page numbers: PDF page labels, else numbers in headers/footers, else 1..n.

    Unnumbered pages (e.g. a book's front matter) get "" rather than an invented number.
    """
    n = doc.page_count
    try:
        labels = [doc[i].get_label() for i in range(n)]
        given = [x for x in labels if x]
        if given and len(set(given)) == len(given):
            return labels
    except Exception:
        pass
    offsets = Counter()
    first = range(min(n, 40))
    edges = None
    if hasattr(doc, "get_texts"):
        # Dahon reads just the top and bottom tenth of each page, all pages in one go (the test below still decides)
        big = 1e9
        hs = [doc.page_size(i)[1] for i in first]
        edges = doc.get_texts("words", pages=list(first),
                              clips=[[(-big, -big, big, 0.1 * h), (-big, 0.9 * h, big, big)] for h in hs])
    for i in first:
        if edges is not None:
            h, words = hs[i], edges[i]
        else:
            page = doc[i]
            h, words = page.rect.height, page.get_text("words")
        for w in words:
            if (w[3] < 0.1 * h or w[1] > 0.9 * h) and w[4].isdigit() and len(w[4]) <= 5:
                offsets[int(w[4]) - i] += 1
    if offsets:
        off, cnt = offsets.most_common(1)[0]
        if cnt >= max(2, 0.3 * min(n, 40)):
            return [str(i + off) if i + off >= 1 else "" for i in range(n)]
    return [str(i + 1) for i in range(n)]


KIND = {"Highlight": "highlight", "Underline": "underline", "StrikeOut": "strike", "Squiggly": "underline",
        "Text": "note", "FreeText": "note"}


def _pdf_lib():
    """The PDF reader: Dahon, the suite's PDF engine (PDFium + pikepdf, permissive licences)."""
    try:
        import dahon
    except ImportError:
        raise ImportError("Dahon, the Adobo Suite's PDF engine, isn't installed: pip install -e <suite>/dahon") from None
    return dahon


def pdf_annotations(pdf) -> list[Highlight]:
    """Highlights (with the text under them), underlines, strike-outs and notes, in page order.

    `pdf` is a file path or an open dahon.Document (e.g. one with unsaved annotations).
    """
    import contextlib
    pymupdf = _pdf_lib()
    out = []
    ctx = pymupdf.open(pdf) if isinstance(pdf, str) else contextlib.nullcontext(pdf)
    with ctx as doc:
        labels = page_labels(doc)
        pre = None
        if hasattr(doc, "get_annots"):
            # Dahon: every page's annotations, then the words near them, each in one go (shared with worker
            # processes for long PDFs). PyMuPDF: page by page below. The picking below is the same for both.
            pre = {pno: item for pno, item in enumerate(doc.get_annots(near_words=True, sort=True)) if item[0]}
        for pno in (sorted(pre) if pre is not None else range(doc.page_count)):
            if pre is not None:
                annots, page_words = pre[pno]
            else:
                page = doc[pno]
                annots, page_words = list(page.annots() or []), None
            if not annots:
                continue
            words = None
            for a in sorted(annots, key=lambda a: (a.rect.y0, a.rect.x0)):
                t = a.type[1]
                kind = KIND.get(t)
                if not kind:
                    continue
                comment = (a.info.get("content") or "").strip()
                color = a.colors.get("stroke")
                hexc = "#%02x%02x%02x" % tuple(int(c * 255) for c in color[:3]) if color else ""
                if kind == "note":
                    if comment:
                        out.append(Highlight("", labels[pno], comment, "note", hexc))
                    continue
                if words is None:
                    words = page_words if page_words is not None else page.get_text("words", sort=True)
                v = a.vertices or []
                quads = [pymupdf.Quad(v[i:i + 4]).rect for i in range(0, len(v) - 3, 4)] or [a.rect]
                picked = []
                for r in quads:
                    r = r + (-1, -1, 1, 1)
                    for w in words:
                        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
                        if r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1 and w not in picked:
                            picked.append(w)
                text = " ".join(w[4] for w in picked).strip()
                text = re.sub(r"(\w)- (\w)", r"\1\2", text)
                if text or comment:
                    out.append(Highlight(text, labels[pno], comment, kind, hexc))
    return out


def guess_from_pdf(pdf_path: str) -> SourceMeta:
    """Best-effort details from the PDF itself (metadata, first page). Check them before citing."""
    pymupdf = _pdf_lib()
    m = SourceMeta(pdf=os.path.abspath(pdf_path))
    with pymupdf.open(pdf_path) as doc:
        meta = doc.metadata or {}
        first = doc[0].get_text() if doc.page_count else ""
        two = first + (doc[1].get_text() if doc.page_count > 1 else "")
        d = DOI_RE.search(two)
        if d:
            m.doi = d.group(1).rstrip(".,;)")
        t = (meta.get("title") or "").strip()
        if t and len(t) > 8 and not re.search(r"\.(docx?|pdf|tex)$|^untitled|^microsoft word", t, re.I):
            m.title = t
        if not m.title and doc.page_count:
            # largest text in the top half of page 1
            spans = []
            for b in doc[0].get_text("dict")["blocks"]:
                for line in b.get("lines", []):
                    for s in line["spans"]:
                        if s["bbox"][1] < doc[0].rect.height * 0.5 and len(s["text"].strip()) > 2:
                            spans.append((round(s["size"], 1), s["text"].strip()))
            if spans:
                big = max(sz for sz, _ in spans)
                m.title = " ".join(t for sz, t in spans if sz == big)[:300]
        m.title = re.sub(r"\s+([:;])", r"\1", " ".join(m.title.split()))   # catalogue style "Title : subtitle"
        a = (meta.get("author") or "").strip()
        if a:
            a = re.sub(r",?\s*(?:\d{4}\s*-\s*(?:\d{4})?|b\.\s*\d{4}|d\.\s*\d{4})\.?", "", a)  # life dates "1962-"
            names = [x.strip() for x in re.split(r"\s*(?:;|,? and |&|,(?=\s*[A-Z][a-z]+ [A-Z]))\s*", a) if x.strip()]
            m.authors = [_family_given(x.strip(" ,.")) for x in names]
        # Year: a copyright line in the front matter, else a year on page 1, else the file's creation date
        # (skipped for scans, where it is the scanning date, not the publication date).
        front = " ".join(doc[i].get_text() for i in range(min(doc.page_count, 12)))
        cy = re.search(r"(?:©|\(c\)|copyright)\s*(?:©\s*)?(19[5-9]\d|20[0-4]\d)\b", front, re.I)
        y = re.search(r"\b(19[5-9]\d|20[0-4]\d)\b", first)
        scanned = re.search(r"scan|internet archive|abbyy|scribe|capture", f"{meta.get('creator')} "
                            f"{meta.get('producer')}", re.I)
        if cy:
            m.year = cy.group(1)
        elif y:
            m.year = y.group(1)
        elif meta.get("creationDate", "")[2:6].isdigit() and not scanned:
            m.year = meta["creationDate"][2:6]
        if doc.page_count >= 80 and not m.doi:
            m.item_type = "book"
    m.citekey = make_citekey(m)
    return m


def _family_given(name: str) -> str:
    name = " ".join(name.split())
    if "," in name:
        return name
    parts = name.split(" ")
    if len(parts) == 1:
        return name
    particles = {"van", "von", "de", "der", "den", "da", "di", "du", "le", "la", "del", "dos", "bin"}
    i = len(parts) - 1
    while i > 1 and parts[i - 1].lower() in particles:
        i -= 1
    return f"{' '.join(parts[i:])}, {' '.join(parts[:i])}"


# ------------------------------------------------------------------ Crossref (online, opt-in)
CR_TYPES = {"journal-article": "article", "book": "book", "monograph": "book", "edited-book": "book",
            "book-chapter": "chapter", "proceedings-article": "conference", "report": "report",
            "dissertation": "thesis", "posted-content": "article"}


def crossref(doi: str = "", title: str = "", timeout: int = 15) -> SourceMeta | None:
    """Look up details by DOI (or best title match) on api.crossref.org. Sends only the DOI/title."""
    ua = {"User-Agent": "source-notes/1.0 (research tools)"}
    try:
        if doi:
            url = "https://api.crossref.org/works/" + urllib.parse.quote(doi)
            with urllib.request.urlopen(urllib.request.Request(url, headers=ua), timeout=timeout) as r:
                item = json.load(r)["message"]
        elif title:
            url = "https://api.crossref.org/works?rows=1&query.bibliographic=" + urllib.parse.quote(title)
            with urllib.request.urlopen(urllib.request.Request(url, headers=ua), timeout=timeout) as r:
                items = json.load(r)["message"]["items"]
            if not items:
                return None
            item = items[0]
            got = " ".join(item.get("title", [""])).lower()
            want = set(re.findall(r"[a-z]{4,}", title.lower()))
            if want and len(want & set(re.findall(r"[a-z]{4,}", got))) < 0.6 * len(want):
                return None
        else:
            return None
    except Exception:
        return None
    m = SourceMeta()
    m.title = " ".join(item.get("title", [""])).strip()
    if item.get("subtitle"):
        m.title += ": " + item["subtitle"][0]
    m.authors = [f"{a.get('family', '')}, {a.get('given', '')}".strip(", ") for a in item.get("author", [])
                 if a.get("family") or a.get("name")] or [a.get("name", "") for a in item.get("editor", [])]
    for k in ("published-print", "published-online", "issued", "created"):
        parts = (item.get(k) or {}).get("date-parts") or [[None]]
        if parts[0] and parts[0][0]:
            m.year = str(parts[0][0])
            break
    m.item_type = CR_TYPES.get(item.get("type", ""), "article")
    m.container = " ".join(item.get("container-title", [""]))
    m.volume = str(item.get("volume", ""))
    m.issue = str(item.get("issue", ""))
    m.pages = str(item.get("page", "")).replace("-", "–")
    if m.item_type == "chapter":
        m.editors = [f"{a.get('family', '')}, {a.get('given', '')}".strip(", ") or a.get("name", "")
                     for a in item.get("editor", []) if a.get("family") or a.get("name")]
    m.publisher = item.get("publisher", "") if m.item_type in ("book", "chapter", "report") else ""
    m.doi = item.get("DOI", doi)
    m.url = "" if m.doi else item.get("URL", "")
    m.citekey = make_citekey(m)
    return m


def merge(base: SourceMeta, extra: SourceMeta) -> SourceMeta:
    """Fill empty fields of `base` from `extra`."""
    for k in FIELDS:
        if not getattr(base, k) and getattr(extra, k):
            setattr(base, k, getattr(extra, k))
    return base
