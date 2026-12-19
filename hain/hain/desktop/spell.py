"""Spell checking as you type, using pyspellchecker when it is installed (an optional dependency)."""
from __future__ import annotations

import os
import re
from pathlib import Path

from ..paths import data_dir
from . import adobo_theme

from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat

try:  # optional: pip install pyspellchecker
    from spellchecker import SpellChecker
except ImportError:  # pragma: no cover - depends on the environment
    SpellChecker = None

AVAILABLE = SpellChecker is not None
WORD = re.compile(r"[A-Za-zÀ-ɏ]+(?:['’][A-Za-zÀ-ɏ]+)*")
INSTALL_HINT = "Spell check needs the optional pyspellchecker package: pip install pyspellchecker"


def dictionary_path() -> Path:
    return data_dir() / "dictionary.txt"


class Speller:
    def __init__(self, language: str = "en"):
        self.sc = SpellChecker(language=language)
        self.cache: dict[str, bool] = {}
        self.user: set[str] = set()
        p = dictionary_path()
        if p.exists():
            self.user = {w.strip().lower() for w in p.read_text(encoding="utf-8").splitlines() if w.strip()}
            self.sc.word_frequency.load_words(self.user)

    def bad(self, word: str) -> bool:
        if len(word) < 2 or word.isupper():
            return False
        w = word.lower().replace("’", "'")
        r = self.cache.get(w)
        if r is None:
            r = w not in self.user and bool(self.sc.unknown([w]))
            self.cache[w] = r
        return r

    def suggestions(self, word: str, n: int = 6) -> list[str]:
        w = word.lower().replace("’", "'")
        cands = self.sc.candidates(w) or set()
        out = sorted(cands, key=lambda c: -self.sc.word_frequency[c])[:n]
        if word[:1].isupper():
            out = [c[:1].upper() + c[1:] for c in out]
        return [c for c in out if c != word]

    def add(self, word: str):
        w = word.lower().replace("’", "'")
        self.user.add(w)
        self.sc.word_frequency.load_words([w])
        self.cache[w] = False
        p = dictionary_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(w + "\n")

    def ignore(self, word: str):
        self.cache[word.lower().replace("’", "'")] = False


# The page is white paper in every theme, so the mark uses the light theme's error red, half-strength: a quieter
# cousin of the review's wavy issue underline (editor.SEV_COLOR), which stays the louder of the two.
SPELL_COLOR = QColor(adobo_theme.LIGHT["error"])
SPELL_COLOR.setAlpha(140)


class SpellHighlighter(QSyntaxHighlighter):
    """A soft red wavy underline under unknown words (layout-only: the document itself is untouched)."""

    def __init__(self, doc, speller: Speller):
        super().__init__(doc)
        self.speller = speller
        self.fmt = QTextCharFormat()
        self.fmt.setUnderlineStyle(QTextCharFormat.WaveUnderline)
        self.fmt.setUnderlineColor(SPELL_COLOR)

    def highlightBlock(self, text: str):
        for m in WORD.finditer(text):
            s, e = m.span()
            # skip URLs, e-mail addresses, citekeys and words glued to digits
            before = text[s - 1] if s else " "
            after = text[e] if e < len(text) else " "
            if before in "@/#\\_:" or after in "@/_\\" or before.isdigit() or after.isdigit():
                continue
            if self.speller.bad(m.group()):
                self.setFormat(s, e - s, self.fmt)


def word_at(block_text: str, offset: int) -> tuple[int, int, str] | None:
    for m in WORD.finditer(block_text):
        if m.start() <= offset <= m.end():
            return m.start(), m.end(), m.group()
    return None
