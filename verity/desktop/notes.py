"""Footnotes in the editor.

A reference is a superscript number in the text whose character format carries NOTE_PROP = note id. The notes live in
one frame at the end of the document (FRAME_PROP = "notes"), one paragraph per note (block NOTE_PROP = id) that starts
with its number (NOTE_NUM_PROP). They are edited in place, printed at the end of the document and saved to .docx as
real Word footnotes.
"""
from __future__ import annotations

import itertools

from PySide6.QtCore import Qt
from PySide6.QtGui import (QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextFrameFormat,
                           QTextLength)

from .docio import (NOTE_NUM_PROP, NOTE_PROP, FRAME_PROP, base_char_format, block_format, frames)

_ids = itertools.count(1)


def notes_frame(doc: QTextDocument):
    fs = frames(doc, "notes")
    return fs[0] if fs else None


def _frame_blocks(frame):
    b = frame.firstCursorPosition().block()
    end = frame.lastCursorPosition().block()
    while b.isValid():
        yield b
        if b == end:
            break
        b = b.next()


def note_blocks(doc: QTextDocument) -> dict:
    f = notes_frame(doc)
    out = {}
    if f is not None:
        for b in _frame_blocks(f):
            nid = b.blockFormat().property(NOTE_PROP)
            if nid:
                out[nid] = b
    return out


def refs(doc: QTextDocument) -> list[tuple[str, int, int]]:
    """(note id, start, end) of each reference in the text, in order."""
    f = notes_frame(doc)
    lo, hi = (f.firstPosition() - 1, f.lastPosition() + 1) if f is not None else (-1, -1)
    out = []
    b = doc.begin()
    while b.isValid():
        if not (lo <= b.position() <= hi):
            it = b.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    nid = frag.charFormat().property(NOTE_PROP)
                    if nid:
                        out.append((nid, frag.position(), frag.position() + frag.length()))
                it += 1
        b = b.next()
    return out


def _frame_format() -> QTextFrameFormat:
    ff = QTextFrameFormat()
    ff.setProperty(FRAME_PROP, "notes")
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


def _ensure_frame(doc: QTextDocument):
    f = notes_frame(doc)
    if f is not None:
        return f
    c = QTextCursor(doc)
    c.movePosition(QTextCursor.End)
    f = c.insertFrame(_frame_format())
    c.setBlockFormat(_rule_format())
    return f


def _rule_format() -> QTextBlockFormat:
    """A short rule above the notes, like Word's footnote separator."""
    bf = block_format()
    bf.setProperty(QTextBlockFormat.BlockTrailingHorizontalRulerWidth, QTextLength(QTextLength.PercentageLength, 30))
    bf.setBottomMargin(4)
    bf.setAlignment(Qt.AlignLeft)
    return bf


def build(doc: QTextDocument, order: list[str], texts: dict):
    """Create the notes frame from loaded text: texts[id] = [[(text, bold, italic), …] per paragraph]."""
    f = _ensure_frame(doc)
    c = QTextCursor(doc)
    c.setPosition(f.lastPosition())
    for i, nid in enumerate(order):
        c.insertBlock(_note_block_format(nid), note_char_format())
        c.insertText(str(i + 1), _num_format(nid))
        c.insertText(" ", note_char_format())
        paras = texts.get(nid) or [[]]
        for pi, para in enumerate(paras):
            if pi:
                c.insertText(" ", note_char_format())
            for text, bold, italic in para:
                cf = note_char_format()
                if bold:
                    cf.setFontWeight(700)
                if italic:
                    cf.setFontItalic(True)
                c.insertText(text.replace("\n", " "), cf)


def insert(doc: QTextDocument, cursor: QTextCursor) -> QTextCursor:
    """Insert a footnote at `cursor`; returns a cursor at the end of the new (empty) note text."""
    nid = f"n{next(_ids)}x{id(doc) % 997}"
    while nid in note_blocks(doc):
        nid = f"n{next(_ids)}x{id(doc) % 997}"
    c = QTextCursor(cursor)
    c.beginEditBlock()
    c.clearSelection()
    ref = QTextCharFormat(c.charFormat())
    ref.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
    ref.setProperty(NOTE_PROP, nid)
    ref.clearProperty(NOTE_NUM_PROP)
    ref.setAnchor(False)
    c.insertText("0", ref)
    f = _ensure_frame(doc)
    order = [r[0] for r in refs(doc)]
    blocks = note_blocks(doc)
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
    pos = nc.position()
    renumber(doc, in_block=True)
    c.endEditBlock()
    out = QTextCursor(doc)
    out.setPosition(min(pos, doc.characterCount() - 1))
    return out


def renumber(doc: QTextDocument, in_block: bool = False) -> bool:
    """Make reference numbers and note order follow the text; drop notes whose reference was deleted.

    Returns True if anything changed."""
    f = notes_frame(doc)
    rs = refs(doc)
    if f is None and not rs:
        return False
    if f is None:
        _ensure_frame(doc)
        f = notes_frame(doc)
    c = QTextCursor(doc)
    if not in_block:
        c.beginEditBlock()
    changed = False
    # 1. reference numbers (one id may appear only once; a pasted duplicate gets its own number but no note)
    order = list(dict.fromkeys(nid for nid, _, _ in rs))
    for nid, s, e in reversed(rs):
        want = str(order.index(nid) + 1)
        c.setPosition(s)
        c.setPosition(e, QTextCursor.KeepAnchor)
        if c.selectedText() != want:
            fmt = c.charFormat()
            c.insertText(want, fmt)
            changed = True
    # 2. notes: same order as the references, orphans removed, missing ones added
    blocks = note_blocks(doc)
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
        f = notes_frame(doc)
        first = f.firstCursorPosition().block()
        c.setPosition(first.position())
        c.setBlockFormat(_rule_format())
        c.setPosition(first.position() + first.length() - 1)
        for i, nid in enumerate(order):
            c.insertBlock(_note_block_format(nid), note_char_format())
            c.insertText(str(i + 1), _num_format(nid))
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
                    if fr.text() != str(i + 1):
                        c.setPosition(fr.position())
                        c.setPosition(fr.position() + fr.length(), QTextCursor.KeepAnchor)
                        c.insertText(str(i + 1), _num_format(nid))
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


def text_of(doc: QTextDocument, nid: str) -> str:
    b = note_blocks(doc).get(nid)
    if b is None:
        return ""
    t = b.text()
    return t.split(" ", 1)[1] if " " in t else ""
