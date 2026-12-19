"""Markdown source mode (Obsidian-compatible): highlighting and rendering for export."""
from __future__ import annotations

import re

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from .docio import STYLE_COLORS

MD_EXT = (".md", ".markdown")


def is_markdown(path: str | None) -> bool:
    return bool(path) and path.lower().endswith(MD_EXT)


def _fmt(color=None, bold=False, italic=False, size=None, bg=None, family=None):
    f = QTextCharFormat()
    if color:
        f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Bold)
    if italic:
        f.setFontItalic(True)
    if size:
        f.setFontPointSize(size)
    if bg:
        f.setBackground(QColor(bg))
    if family:
        f.setFontFamilies([family])
    return f


class MarkdownHighlighter(QSyntaxHighlighter):
    FRONT, COMMENT = 1, 2

    def __init__(self, doc):
        super().__init__(doc)
        self.rules = [
            (r"^#{1,6}\s.*$", None),  # headings handled specially
            (r"\*\*[^*\n]+\*\*|__[^_\n]+__", _fmt(bold=True)),
            (r"(?<![*\w])\*[^*\n]+\*(?!\*)|(?<![_\w])_[^_\n]+_(?!_)", _fmt(italic=True)),
            (r"`[^`\n]+`", _fmt("#a31515", family="Consolas", bg="#f3f3f3")),
            (r"!?\[\[[^\]\n]+\]\]", _fmt("#7b3fe4")),
            (r"\[@[^\]\n]+\]|(?<![\w@])@[\w:.\-]+\w", _fmt("#0b6a0b", bold=True)),
            (r"\[[^\]\n]+\]\([^)\n]+\)", _fmt("#0563c1")),
            (r"^\s*>.*$", _fmt("#555", italic=True)),
            (r"^\s*([-*+]|\d+\.)\s", _fmt("#2b579a", bold=True)),
            (r"\^[\w\-]+\s*$", _fmt("#aaa")),
            (r"#[A-Za-z][\w/\-]*", _fmt("#7b3fe4")),
        ]
        self.rules = [(QRegularExpression(p, QRegularExpression.MultilineOption), f) for p, f in self.rules]
        self.h_fmt = {n: _fmt(STYLE_COLORS[f"Heading {n}"], bold=True, size=s)
                      for n, s in ((1, 20), (2, 16), (3, 13.5), (4, 12), (5, 11), (6, 11))}
        self.dim = _fmt("#8a8a8a")
        self.key = _fmt("#2b579a")

    def highlightBlock(self, text: str):
        prev = self.previousBlockState()
        block = self.currentBlock()
        # YAML frontmatter at the top of the file
        if block.blockNumber() == 0 and text.strip() == "---":
            self.setFormat(0, len(text), self.dim)
            self.setCurrentBlockState(self.FRONT)
            return
        if prev == self.FRONT:
            self.setFormat(0, len(text), self.dim)
            m = re.match(r"^([\w\-]+):", text)
            if m:
                self.setFormat(0, m.end(), self.key)
            self.setCurrentBlockState(-1 if text.strip() == "---" else self.FRONT)
            return
        # HTML comments (tool block markers)
        start = 0
        if prev == self.COMMENT:
            end = text.find("-->")
            if end == -1:
                self.setFormat(0, len(text), self.dim)
                self.setCurrentBlockState(self.COMMENT)
                return
            self.setFormat(0, end + 3, self.dim)
            start = end + 3
        self.setCurrentBlockState(-1)
        m = re.match(r"^(#{1,6})\s", text)
        if m:
            self.setFormat(0, len(text), self.h_fmt[len(m.group(1))])
            return
        for rx, f in self.rules[1:]:
            it = rx.globalMatch(text, start)
            while it.hasNext():
                mm = it.next()
                self.setFormat(mm.capturedStart(), mm.capturedLength(), f)
        i = text.find("<!--", start)
        while i != -1:
            j = text.find("-->", i + 4)
            if j == -1:
                self.setFormat(i, len(text) - i, self.dim)
                self.setCurrentBlockState(self.COMMENT)
                return
            self.setFormat(i, j + 3 - i, self.dim)
            i = text.find("<!--", j + 3)


def render_for_export(md: str, cite_text) -> str:
    """Markdown ready for Word/PDF: no frontmatter or comments, wikilinks as text, [@key] citations rendered.

    `cite_text(match)` gets a re.Match for a [@…] group and returns the formatted citation (or None to keep it).
    """
    from ..sourcenote import split_frontmatter
    fm, body = split_frontmatter(md)
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    body = re.sub(r"!\[\[[^\]]+\]\]", "", body)
    body = re.sub(r"\[\[([^\]|#]+)(?:#[^\]|]*)?\|([^\]]+)\]\]", r"\2", body)
    body = re.sub(r"\[\[([^\]|#]+)(?:#[^\]]*)?\]\]", r"\1", body)
    body = re.sub(r"\s\^[\w\-]+$", "", body, flags=re.M)

    def rep(m):
        out = cite_text(m)
        return out if out else m.group()
    from ..citations import PANDOC_RE
    return PANDOC_RE.sub(rep, body)
