"""Documents as Markdown: a PDF from its layout (headings from font sizes larger than the body text, two-column
pages read column by column, bold and italic, lists; running heads and page numbers left out; tables come through
as plain lines of text), an EPUB from its own structure (see dahon.epub).

    python -m dahon.markdown file.pdf|file.epub [out.md]
"""
from __future__ import annotations

import os
import re
from collections import Counter

BULLET = re.compile(r"^\s*(?:[•◦▪●○‣∙·]|[-–—*])\s+")
NUMBERED = re.compile(r"^\s*(\d{1,3}|[a-z])[.)]\s+")
BOLD, ITALIC = 16, 2


def _line_text(line) -> str:
    return "".join(s["text"] for s in line["spans"]).strip()


def _styled(line) -> str:
    """The line's text with **bold** and *italic* runs (whitespace kept outside the markers)."""
    runs = []                                            # [mark, text]: neighbouring spans of one style joined
    for s in line["spans"]:
        mark = ("**" if s["flags"] & BOLD else "") + ("*" if s["flags"] & ITALIC else "")
        if runs and (runs[-1][0] == mark or not s["text"].strip()):
            runs[-1][1] += s["text"]
        else:
            runs.append([mark, s["text"]])
    parts = []
    for mark, t in runs:
        core = t.strip()
        if not core or not mark:
            parts.append(t)
            continue
        lead, trail = t[:len(t) - len(t.lstrip())], t[len(t.rstrip()):]
        parts.append(f"{lead}{mark}{core}{mark[::-1]}{trail}")
    return "".join(parts).strip()


def _size(line) -> float:
    sizes = [(round(s["size"], 1), len(s["text"].strip())) for s in line["spans"] if s["text"].strip()]
    return max(sizes, key=lambda x: x[1])[0] if sizes else 0.0


def _reading_order(blocks, width):
    """Blocks of one page in reading order. The page is cut across at its gaps; neighbouring pieces with nothing
    across the middle form one group, and a group with real text on both sides is read left column first.
    Anything across the middle (a full-width heading, figure or caption) is read where it sits."""
    mid = width / 2
    bands, bottom = [], None
    for b in sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0])):
        if bottom is None or b["bbox"][1] > bottom:
            bands.append([])
            bottom = b["bbox"][3]
        bands[-1].append(b)
        bottom = max(bottom, b["bbox"][3])

    def across(b):
        return b["bbox"][0] < mid - 4 and b["bbox"][2] > mid + 4

    groups = []                                          # [crosses the middle, blocks]
    for band in bands:
        crosses = any(across(b) for b in band)
        if groups and not crosses and not groups[-1][0]:
            groups[-1][1].extend(band)
        else:
            groups.append([crosses, list(band)])

    def chars(bs):
        return sum(len(_line_text(ln)) for b in bs for ln in b["lines"])

    out = []
    for crosses, group in groups:
        left = [b for b in group if b["bbox"][2] <= mid + 4]
        right = [b for b in group if b["bbox"][2] > mid + 4]        # (crossing blocks make it one column)
        total = chars(group) or 1
        if not crosses and left and right and min(chars(left), chars(right)) >= total * 0.2:
            out += sorted(left, key=lambda b: b["bbox"][1]) + sorted(right, key=lambda b: b["bbox"][1])
        else:
            out += sorted(group, key=lambda b: (b["bbox"][1], b["bbox"][0]))
    return out


def _in_margin(line, height) -> bool:
    """The line sits in the top or bottom 8% of the page, where running heads and page numbers go."""
    return line["bbox"][3] < height * 0.08 or line["bbox"][1] > height * 0.92


def _key(line) -> str:
    return re.sub(r"\d+", "#", _line_text(line))           # digits ignored, so 'Page 3' repeats


def _furniture(pages) -> set[str]:
    """Lines repeated in the top or bottom margin of at least half the pages."""
    if len(pages) < 3:
        return set()
    seen = Counter()
    for blocks, height in pages:
        seen.update({_key(ln) for b in blocks for ln in b["lines"] if _in_margin(ln, height)})
    return {k for k, n in seen.items() if n >= len(pages) / 2 and k}


def _furniture_line(line, height, skip) -> bool:
    """A running head or page number: only in the margins, so the same words in the body stay."""
    return _in_margin(line, height) and (_key(line) in skip or bool(re.fullmatch(r"\d{1,4}", _line_text(line))))


def pdf_to_markdown(pdf) -> str:
    """A PDF (a path, its bytes or an open dahon Document) as Markdown."""
    import dahon
    pages = []
    own = not isinstance(pdf, dahon.Document)            # one passed in stays open for its owner
    doc = dahon.open(stream=bytes(pdf)) if isinstance(pdf, (bytes, bytearray)) else dahon.open(pdf) if own else pdf
    try:
        for page in doc:
            d = page.get_text("dict", flags=dahon.TEXT_DEHYPHENATE)
            blocks = [b for b in d["blocks"] if b.get("type", 0) == 0 and b.get("lines")]
            pages.append((_reading_order(blocks, d["width"]), d["height"]))
    finally:
        if own:
            doc.close()

    chars = Counter()
    for blocks, _ in pages:
        for b in blocks:
            for ln in b["lines"]:
                chars[_size(ln)] += len(_line_text(ln))
    body = chars.most_common(1)[0][0] if chars else 10.0
    big = sorted({s for s, n in chars.items() if s >= body * 1.15 and n >= 3}, reverse=True)[:3]
    level = {s: "#" * (i + 2) for i, s in enumerate(big)}           # the note's title is the only "#"
    skip = _furniture(pages)

    out = []
    for blocks, height in pages:
        for b in blocks:
            lines = [ln for ln in b["lines"] if _line_text(ln) and not _furniture_line(ln, height, skip)]
            if not lines:
                continue
            size = max(_size(ln) for ln in lines)
            if size in level and len(lines) <= 3:
                out.append(f"{level[size]} {' '.join(_line_text(ln) for ln in lines)}")
                continue
            para, in_list = [], False
            for k, ln in enumerate(lines):
                text = _styled(ln)
                # a list item starts a block, follows another item or a line ending in ":"; elsewhere in a
                # paragraph, a line that happens to start with a dash or "5." is just the paragraph wrapping
                opens = bool(para) and para[-1].rstrip("*").endswith(":")
                if (BULLET.match(text) or NUMBERED.match(text)) and (k == 0 or in_list or opens):
                    if para:
                        out.append(" ".join(para))
                        para = []
                    out.append(BULLET.sub("- ", text) if BULLET.match(text) else text)
                    in_list = True
                elif in_list:
                    out[-1] += " " + text                         # a list item's wrapped line
                elif para and para[-1].endswith("-") and text[:1].islower():
                    para[-1] = para[-1][:-1] + text               # a word broken at the line end
                else:
                    para.append(text)
            if para:
                out.append(" ".join(para))
    md = ""
    for i, part in enumerate(out):                        # list items stay together as one list
        tight = i and _is_item(part) and _is_item(out[i - 1])
        md += ("\n" if tight else "\n\n" if i else "") + part
    return md + "\n"


def _is_item(text: str) -> bool:
    return text.startswith("- ") or bool(NUMBERED.match(text))


def to_markdown(src, images_dir: str | None = None, images_link: str | None = None) -> str:
    """A PDF or an EPUB (a path or its bytes) as Markdown. An EPUB's pictures are saved in `images_dir` and
    linked when it's given."""
    data = src if isinstance(src, (bytes, bytearray)) else None
    if data is None and isinstance(src, str):
        with open(src, "rb") as f:
            head = f.read(4)
        if head == b"PK":
            with open(src, "rb") as f:
                data = f.read()
    if data is not None:
        from .epub import is_epub
        if is_epub(bytes(data)):
            from .epub import to_markdown as epub_markdown
            return epub_markdown(bytes(data), images_dir, images_link)
    return pdf_to_markdown(src)


def main(argv=None) -> int:
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="python -m dahon.markdown", description="A PDF or an EPUB as Markdown.")
    ap.add_argument("file")
    ap.add_argument("out", nargs="?", help="the Markdown file (default: next to the document)")
    ap.add_argument("--images", help="an EPUB's pictures go in this folder (default: <out>_images)")
    a = ap.parse_args(argv)
    out = a.out or os.path.splitext(a.file)[0] + ".md"
    images = a.images or os.path.splitext(out)[0] + "_images"
    link = os.path.relpath(images, os.path.dirname(os.path.abspath(out))).replace(os.sep, "/")
    try:
        md = to_markdown(a.file, images, link)
    except Exception as e:                               # noqa: BLE001 - say why, plainly
        print(f"Can't convert {a.file}: {e}", file=sys.stderr)
        return 1
    if os.path.isdir(images) and not os.listdir(images):
        os.rmdir(images)                                 # (a PDF, or a book without pictures)
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
