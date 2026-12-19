"""Footnotes and endnotes in the editor.

A reference is a superscript number in the text whose character format carries NOTE_PROP = note id (and
NOTE_KIND_PROP = "end" for an endnote). The notes of a kind live in one frame at the end of the document
(FRAME_PROP = "notes" for footnotes, "endnotes" for endnotes), one paragraph per note (block NOTE_PROP = id) that
starts with its number (NOTE_NUM_PROP). Footnotes are numbered 1, 2, 3 and endnotes i, ii, iii, as in Word.

Footnotes are edited in their frame in the Continuous view; in Print layout the frame is hidden and each footnote is
painted at the bottom of the page its reference is on (layout.footnote_pages), and printed/exported to PDF there.
Endnotes stay at the end of the document. Both are saved to .docx as real Word footnotes/endnotes.
"""
from __future__ import annotations

import itertools

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextFrameFormat

from . import trackchanges as tc
from .docio import (NOTE_KIND_PROP, NOTE_NUM_PROP, NOTE_PROP, FRAME_PROP, base_char_format, block_format, frames)
from .docstyle import NOTE_RULE_PROP

_ids = itertools.count(1)
KINDS = ("foot", "end")
FRAME_KIND = {"foot": "notes", "end": "endnotes"}


def kind_of(cf) -> str:
    return "end" if cf.property(NOTE_KIND_PROP) == "end" else "foot"


def label(i: int, kind: str = "foot") -> str:
    """The mark of the i-th note (0-based): 1, 2, 3 for footnotes; i, ii, iii for endnotes."""
    if kind == "foot":
        return str(i + 1)
    n, out = i + 1, ""
    for v, r in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
                 (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= v:
            out += r
            n -= v
    return out


def notes_frame(doc: QTextDocument, kind: str = "foot"):
    fs = frames(doc, FRAME_KIND[kind])
    return fs[0] if fs else None


def _frame_blocks(frame):
    b = frame.firstCursorPosition().block()
    end = frame.lastCursorPosition().block()
    while b.isValid():
        yield b
        if b == end:
            break
        b = b.next()


def note_blocks(doc: QTextDocument, kind: str = "foot") -> dict:
    f = notes_frame(doc, kind)
    out = {}
    if f is not None:
        for b in _frame_blocks(f):
            nid = b.blockFormat().property(NOTE_PROP)
            if nid:
                out[nid] = b
    return out


def refs(doc: QTextDocument, kind: str = "foot") -> list[tuple[str, int, int]]:
    """(note id, start, end) of each reference of a kind in the text, in order."""
    spans = [(f.firstPosition() - 1, f.lastPosition() + 1) for f in (notes_frame(doc, k) for k in KINDS)
             if f is not None]
    out = []
    b = doc.begin()
    while b.isValid():
        if not any(lo <= b.position() <= hi for lo, hi in spans):
            it = b.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    nid = frag.charFormat().property(NOTE_PROP)
                    if nid and kind_of(frag.charFormat()) == kind:
                        out.append((nid, frag.position(), frag.position() + frag.length()))
                it += 1
        b = b.next()
    return out


def _frame_format(kind: str = "foot") -> QTextFrameFormat:
    ff = QTextFrameFormat()
    ff.setProperty(FRAME_PROP, FRAME_KIND[kind])
    ff.setTopMargin(18)
    ff.setPadding(0)
    ff.setBorder(0)
    return ff


def _note_block_format(nid: str) -> QTextBlockFormat:
    bf = block_format()
    bf.setLineHeight(100, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    bf.setBottomMargin(3)
    bf.setProperty(NOTE_PROP, nid)
    return bf


def note_char_format() -> QTextCharFormat:
    f = base_char_format()
    f.setFontPointSize(9.5)
    return f


def _num_format(nid: str) -> QTextCharFormat:
    f = note_char_format()
    f.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
    f.setProperty(NOTE_NUM_PROP, nid)
    return f


def _ensure_frame(doc: QTextDocument, kind: str = "foot"):
    f = notes_frame(doc, kind)
    if f is not None:
        return f
    c = QTextCursor(doc)
    c.movePosition(QTextCursor.End)
    f = c.insertFrame(_frame_format(kind))
    c.setBlockFormat(_rule_format())
    return f


def _rule_format() -> QTextBlockFormat:
    """A short rule above the notes, like Word's footnote separator. Painted by layout.paint_note_rules at the left
    margin (Qt would centre a trailing horizontal ruler)."""
    bf = block_format()
    bf.setProperty(NOTE_RULE_PROP, True)
    bf.setBottomMargin(4)
    bf.setAlignment(Qt.AlignLeft)
    return bf


def build(doc: QTextDocument, order: list[str], texts: dict, kind: str = "foot"):
    """Create the notes frame from loaded text: texts[id] = [[(text, bold, italic[, change]), …] per paragraph],
    change being None or a tracked insertion/deletion (kind, author, date)."""
    f = _ensure_frame(doc, kind)
    c = QTextCursor(doc)
    c.setPosition(f.lastPosition())
    for i, nid in enumerate(order):
        c.insertBlock(_note_block_format(nid), note_char_format())
        c.insertText(label(i, kind), _num_format(nid))
        c.insertText(" ", note_char_format())
        paras = texts.get(nid) or [[]]
        for pi, para in enumerate(paras):
            if pi:
                c.insertText(" ", note_char_format())
            for text, bold, italic, *rev in para:
                cf = note_char_format()
                if bold:
                    cf.setFontWeight(700)
                if italic:
                    cf.setFontItalic(True)
                if rev and rev[0]:
                    cf = tc.mark(cf, *rev[0])       # a tracked change inside the note stays tracked
                c.insertText(text.replace("\n", " "), cf)


def insert(doc: QTextDocument, cursor: QTextCursor, kind: str = "foot") -> QTextCursor:
    """Insert a footnote (or endnote) at `cursor`; returns a cursor at the end of the new (empty) note text."""
    nid = f"n{next(_ids)}x{id(doc) % 997}"
    while nid in note_blocks(doc, "foot") or nid in note_blocks(doc, "end"):
        nid = f"n{next(_ids)}x{id(doc) % 997}"
    c = QTextCursor(cursor)
    c.beginEditBlock()
    c.clearSelection()
    ref = QTextCharFormat(c.charFormat())
    ref.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
    ref.setProperty(NOTE_PROP, nid)
    ref.clearProperty(NOTE_NUM_PROP)
    ref.clearProperty(NOTE_KIND_PROP)
    if kind == "end":
        ref.setProperty(NOTE_KIND_PROP, "end")
    ref.setAnchor(False)
    c.insertText("0", ref)
    f = _ensure_frame(doc, kind)
    order = [r[0] for r in refs(doc, kind)]
    blocks = note_blocks(doc, kind)
    idx = order.index(nid)
    # insert after the previous note's block (or after the separator rule)
    before = next((blocks[o] for o in reversed(order[:idx]) if o in blocks), None)
    nc = QTextCursor(doc)
    if before is not None:
        nc.setPosition(before.position() + before.length() - 1)
    else:
        nc.setPosition(f.firstCursorPosition().block().position() + f.firstCursorPosition().block().length() - 1)
    nc.insertBlock(_note_block_format(nid), note_char_format())
    nc.insertText("0", _num_format(nid))
    nc.insertText(" ", note_char_format())
    out = QTextCursor(doc)          # follows the text while renumbering changes mark lengths (i → ii)
    out.setPosition(nc.position())
    renumber(doc, in_block=True, kind=kind)
    c.endEditBlock()
    return out


def renumber(doc: QTextDocument, in_block: bool = False, kind: str = "foot") -> bool:
    """Make reference numbers and note order follow the text; drop notes whose reference was deleted.

    Returns True if anything changed."""
    f = notes_frame(doc, kind)
    rs = refs(doc, kind)
    if f is None and not rs:
        return False
    if f is None:
        _ensure_frame(doc, kind)
        f = notes_frame(doc, kind)
    c = QTextCursor(doc)
    if not in_block:
        c.beginEditBlock()
    changed = False
    # 1. reference numbers (one id may appear only once; a pasted duplicate gets its own number but no note)
    order = list(dict.fromkeys(nid for nid, _, _ in rs))
    for nid, s, e in reversed(rs):
        want = label(order.index(nid), kind)
        c.setPosition(s)
        c.setPosition(e, QTextCursor.KeepAnchor)
        if c.selectedText() != want:
            fmt = c.charFormat()
            c.insertText(want, fmt)
            changed = True
    # 2. notes: same order as the references, orphans removed, missing ones added
    blocks = note_blocks(doc, kind)
    current = [nid for nid in blocks]
    if current != order:
        frags = {}
        for nid, b in blocks.items():
            if nid in order:
                bc = QTextCursor(b)
                it = b.begin()      # the text after the "N " prefix
                start = b.position()
                while not it.atEnd():
                    fr = it.fragment()
                    if fr.isValid() and fr.charFormat().hasProperty(NOTE_NUM_PROP):
                        start = fr.position() + fr.length()
                    it += 1
                if doc.characterAt(start) == " ":
                    start += 1
                bc.setPosition(start)
                bc.setPosition(b.position() + b.length() - 1, QTextCursor.KeepAnchor)
                frags[nid] = bc.selection()
        # empty the frame down to its separator rule, then look everything up again (positions moved)
        first = f.firstCursorPosition().block()
        if first.position() + first.length() <= f.lastPosition():
            c.setPosition(first.position() + first.length() - 1)
            c.setPosition(f.lastPosition(), QTextCursor.KeepAnchor)
            c.removeSelectedText()
        f = notes_frame(doc, kind)
        first = f.firstCursorPosition().block()
        c.setPosition(first.position())
        c.setBlockFormat(_rule_format())
        c.setPosition(first.position() + first.length() - 1)
        for i, nid in enumerate(order):
            c.insertBlock(_note_block_format(nid), note_char_format())
            c.insertText(label(i, kind), _num_format(nid))
            c.insertText(" ", note_char_format())
            if nid in frags:
                c.insertFragment(frags[nid])
        changed = True
    else:
        for i, nid in enumerate(order):
            b = blocks[nid]
            it = b.begin()
            while not it.atEnd():
                fr = it.fragment()
                if fr.isValid() and fr.charFormat().hasProperty(NOTE_NUM_PROP):
                    if fr.text() != label(i, kind):
                        c.setPosition(fr.position())
                        c.setPosition(fr.position() + fr.length(), QTextCursor.KeepAnchor)
                        c.insertText(label(i, kind), _num_format(nid))
                        changed = True
                    break
                it += 1
    if not order:
        # no notes left: remove the frame
        c.setPosition(f.firstPosition() - 1)
        c.setPosition(f.lastPosition() + 1, QTextCursor.KeepAnchor)
        c.removeSelectedText()
        changed = True
    if not in_block:
        c.endEditBlock()
    return changed


def note_block(doc: QTextDocument, nid: str):
    """The note paragraph of a footnote or endnote id (or None)."""
    for k in KINDS:
        b = note_blocks(doc, k).get(nid)
        if b is not None:
            return b
    return None


def text_of(doc: QTextDocument, nid: str) -> str:
    b = note_block(doc, nid)
    if b is None:
        return ""
    t = b.text()
    return t.split(" ", 1)[1] if " " in t else ""


def set_text(doc: QTextDocument, nid: str, text: str) -> bool:
    """Replace a note's text (after its number) with plain text in the note font."""
    b = note_block(doc, nid)
    if b is None:
        return False
    start = b.position()
    it = b.begin()
    while not it.atEnd():
        fr = it.fragment()
        if fr.isValid() and fr.charFormat().hasProperty(NOTE_NUM_PROP):
            start = fr.position() + fr.length()
            break
        it += 1
    if doc.characterAt(start) == " ":
        start += 1
    c = QTextCursor(doc)
    c.setPosition(start)
    c.setPosition(b.position() + b.length() - 1, QTextCursor.KeepAnchor)
    c.insertText(" ".join(text.split()), note_char_format())
    return True


def set_paged(doc: QTextDocument, paged: bool) -> bool:
    """Hide the footnote frame in Print layout (its notes are painted at the page bottoms instead); show it in the
    Continuous view, where footnotes are edited. Visibility isn't an edit: no undo step, no modified flag.
    Returns True if anything changed."""
    f = notes_frame(doc, "foot")
    if f is None:
        return False
    changed = False
    for b in _frame_blocks(f):
        if b.isVisible() == paged:
            b.setVisible(not paged)
            changed = True
    if changed:
        doc.markContentsDirty(f.firstPosition(), f.lastPosition() - f.firstPosition() + 1)
    return changed
