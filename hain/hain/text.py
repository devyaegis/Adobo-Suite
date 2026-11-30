"""Text extraction, tokenization and exclusion detection."""
from __future__ import annotations

import io
import os
import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass

WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
SUPPORTED = (".pdf", ".docx", ".txt", ".md", ".html", ".htm")


@dataclass(slots=True)
class Token:
    norm: str
    start: int
    end: int


def normalize_word(w: str) -> str:
    w = unicodedata.normalize("NFKD", w)
    w = "".join(c for c in w if not unicodedata.combining(c))
    return w.lower().replace("’", "").replace("'", "")


def tokenize(text: str) -> list[Token]:
    return [Token(normalize_word(m.group()), m.start(), m.end()) for m in WORD_RE.finditer(text)]


def clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_text(data: bytes, filename: str) -> str:
    ext = os.path.splitext(filename.lower())[1]
    if ext == ".pdf":
        from .sourcenote import _pdf_lib
        fitz = _pdf_lib()

        flags = fitz.TEXT_DEHYPHENATE | fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_MEDIABOX_CLIP
        blocks = []
        with fitz.open(stream=data, filetype="pdf") as doc:
            # Dahon reads every page in one go (in parallel for long PDFs); PyMuPDF page by page
            pages = (doc.get_texts("blocks", flags=flags, sort=True) if hasattr(doc, "get_texts")
                     else [page.get_text("blocks", flags=flags, sort=True) for page in doc])
            for page_blocks in pages:
                for b in page_blocks:
                    if b[6] == 0:
                        blocks.append(" ".join(b[4].split()))
        return clean("\n\n".join(blocks))
    if ext == ".docx":
        import docx

        d = docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return clean("\n\n".join(p for p in parts if p.strip()))
    if ext in (".html", ".htm"):
        return html_to_text(data)[1]
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return clean(data.decode(enc))
        except UnicodeDecodeError:
            continue
    return ""


def html_to_text(data: bytes | str) -> tuple[str, str]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "lxml")
    title = (soup.title.get_text(" ", strip=True) if soup.title else "")[:300]
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "iframe"]):
        tag.decompose()
    return title, clean(soup.get_text("\n"))


QUOTE_RE = re.compile(r'"[^"\n]{3,2000}?"|“[^”]{3,2000}?”|«[^»]{3,2000}?»|„[^“”]{3,2000}?[“”]')
REF_RE = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*|__)?(?:\d+\.?[ \t]*)?(references|reference list|bibliography|works cited|"
    r"literature cited|sources cited|sources)[ \t]*:?(?:\*\*|__)?[ \t]*$",
    re.I | re.M,
)


def find_exclusions(text: str, quotes: bool = True, refs: bool = True) -> list[dict]:
    out = []
    if quotes:
        out += [{"start": m.start(), "end": m.end(), "reason": "quote"} for m in QUOTE_RE.finditer(text)]
    if refs:
        hits = [m for m in REF_RE.finditer(text) if m.start() >= 0.3 * len(text)]
        if hits:
            out.append({"start": hits[-1].start(), "end": len(text), "reason": "bibliography"})
    out.sort(key=lambda r: r["start"])
    return out


def excluded_mask(tokens: list[Token], ranges: list[dict]) -> list[bool]:
    mask = [False] * len(tokens)
    starts = [t.start for t in tokens]
    for r in ranges:
        i = bisect_left(starts, r["start"])
        while i < len(tokens) and tokens[i].start < r["end"]:
            mask[i] = True
            i += 1
    return mask


SENT_RE = re.compile(r"[^.!?\n]+(?:[.!?]+|$)", re.M)


def sentences(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in SENT_RE.finditer(text) if m.group().strip()]
