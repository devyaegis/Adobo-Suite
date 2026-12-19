"""Tracked changes (Word's w:ins / w:del, paragraph marks, w:rPrChange / w:pPrChange) kept in the QTextDocument.

A changed run carries REV_PROP ("ins" | "del"), REV_AUTHOR_PROP and REV_DATE_PROP on its character format. It is
shown in its author's colour, underlined (inserted) or struck through (deleted); the run's own underline, strike-out
and colour are kept in REV_ORIG_PROP so saving and accepting/rejecting restore them. A picture carries the same
properties on its image format (the editor frames it in the author's colour).

An inserted or deleted paragraph mark (the break after a paragraph) is REV_PARA_PROP on that paragraph's block
format (["del", author, date, ins author, ins date] when it deletes another author's inserted mark); a
formatting-only change is REV_FMT_PROP on the run (the old <w:rPr> as XML) or REV_PFMT_PROP on the block
(the old <w:pPr>). Accepting/rejecting handles all of them: a rejected inserted paragraph mark joins the two
paragraphs, a rejected formatting change restores the old formatting.

Recording: with tracking on (the document's "track" meta, saved as Word's trackRevisions setting) the editor routes
typing, deleting, pasting and cutting through insert_format / delete_range / mark_inserted, so new text becomes an
insertion by the current author and deleted text stays in place, struck through — unless it is the author's own
pending insertion, which really goes. Another author's insertion that gets deleted keeps its insertion
(REV_UNDER_PROP), as Word nests <w:del> inside <w:ins>: rejecting the insertion removes the text, rejecting only the
deletion leaves the insertion.
"""
from __future__ import annotations

import datetime as _dt
import json
import zlib
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat

REV_PROP = QTextFormat.UserProperty + 7         # char: "ins" | "del"
REV_AUTHOR_PROP = QTextFormat.UserProperty + 8  # char: author as written in the file
REV_DATE_PROP = QTextFormat.UserProperty + 9    # char: w:date as written in the file (ISO 8601) or ""
REV_ORIG_PROP = QTextFormat.UserProperty + 10   # char: JSON of the run's own underline / strike / colour
REV_PARA_PROP = QTextFormat.UserProperty + 12   # block: JSON [kind, author, date] of its paragraph mark's change
REV_FMT_PROP = QTextFormat.UserProperty + 13    # char: JSON {"a": author, "d": date, "x": old <w:rPr> XML}
REV_PFMT_PROP = QTextFormat.UserProperty + 14   # block: JSON {"a": author, "d": date, "x": old <w:pPr> XML}
REV_UNDER_PROP = QTextFormat.UserProperty + 15  # char: JSON [author, date] of the insertion a deletion sits on
_MARK_PROPS = (REV_PROP, REV_AUTHOR_PROP, REV_DATE_PROP, REV_ORIG_PROP, REV_UNDER_PROP)

AUTHOR_COLORS = ("#b0306a", "#1d63b8", "#2a7a3b", "#8a3fb0", "#b8560b", "#00838f", "#6d4c41")
PARA_SEP = " "


def author_color(author: str) -> QColor:
    return QColor(AUTHOR_COLORS[zlib.crc32((author or "").encode("utf-8")) % len(AUTHOR_COLORS)])


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Change:
    kind: str       # "ins" | "del" (text, pictures or paragraph marks) | "fmt" (run) | "pfmt" (paragraph)
    author: str
    date: str
    start: int
    end: int
    para: bool = False      # only paragraph marks (no text)

    def describe(self) -> str:
        if self.kind == "fmt":
            what = "Formatted"
        elif self.kind == "pfmt":
            what = "Paragraph formatting changed"
        elif self.para:
            what = "Paragraph break " + ("inserted" if self.kind == "ins" else "deleted")
        else:
            what = "Inserted" if self.kind == "ins" else "Deleted"
        who = self.author or "Unknown author"
        return f"{what} by {who}" + (f", {self.date[:16].replace('T', ' ')}" if self.date else "")


# ------------------------------------------------------------------ formats
def mark(cf: QTextCharFormat, kind: str, author: str, date: str, under=None) -> QTextCharFormat:
    """`cf` shown as an insertion/deletion by `author` (the run's own look is kept for saving). `under`: the
    (author, date) of another author's insertion this deletion deletes."""
    if cf.isImageFormat():
        f = cf.toImageFormat()
        f.setProperty(REV_PROP, kind)
        f.setProperty(REV_AUTHOR_PROP, author or "")
        f.setProperty(REV_DATE_PROP, date or "")
        _set_under(f, kind, under)
        return f
    f = QTextCharFormat(cf)
    fg = cf.foreground().color().name() if cf.foreground().style() != Qt.NoBrush else None
    f.setProperty(REV_ORIG_PROP, json.dumps({"u": cf.fontUnderline(), "s": cf.fontStrikeOut(), "fg": fg}))
    f.setProperty(REV_PROP, kind)
    f.setProperty(REV_AUTHOR_PROP, author or "")
    f.setProperty(REV_DATE_PROP, date or "")
    _set_under(f, kind, under)
    f.setForeground(author_color(author))
    if kind == "ins":
        f.setFontUnderline(True)
    else:
        f.setFontStrikeOut(True)
    return f


def _set_under(f, kind, under):
    if kind == "del" and under:
        f.setProperty(REV_UNDER_PROP, json.dumps([under[0] or "", under[1] or ""]))
    else:
        f.clearProperty(REV_UNDER_PROP)


def plain(cf: QTextCharFormat) -> QTextCharFormat:
    """`cf` without its change mark: the run's own underline, strike-out and colour."""
    if cf.isImageFormat():
        f = cf.toImageFormat()
        for p in _MARK_PROPS:
            f.clearProperty(p)
        return f
    f = QTextCharFormat(cf)
    if not f.hasProperty(REV_PROP):
        return f
    try:
        orig = json.loads(f.stringProperty(REV_ORIG_PROP) or "{}")
    except ValueError:
        orig = {}
    for p in _MARK_PROPS:
        f.clearProperty(p)
    f.setFontUnderline(bool(orig.get("u")))
    f.setFontStrikeOut(bool(orig.get("s")))
    if orig.get("fg"):
        f.setForeground(QColor(orig["fg"]))
    else:
        f.clearForeground()
    return f


def typed_format(cf: QTextCharFormat) -> QTextCharFormat:
    """The format new text typed next to a run with `cf` gets when not tracking: no change marks of any kind."""
    f = plain(cf)
    f.clearProperty(REV_FMT_PROP)
    return f


def insert_format(cf: QTextCharFormat, author: str, date: str) -> QTextCharFormat:
    """The format new text typed with `cf` gets while tracking: an insertion by `author`."""
    return mark(typed_format(cf), "ins", author, date)


def info(cf: QTextCharFormat) -> tuple[str, str, str] | None:
    """(kind, author, date) of a marked format, else None."""
    kind = cf.stringProperty(REV_PROP)
    return (kind, cf.stringProperty(REV_AUTHOR_PROP), cf.stringProperty(REV_DATE_PROP)) if kind else None


def under(cf: QTextCharFormat) -> tuple[str, str] | None:
    """(author, date) of the insertion a deleted run deletes (another author's), else None."""
    v = _json(cf, REV_UNDER_PROP)
    return (str(v[0]), str(v[1])) if isinstance(v, list) and len(v) == 2 and cf.stringProperty(REV_PROP) == "del" \
        else None


def full_info(cf: QTextCharFormat) -> tuple | None:
    """info(), with the insertion it deletes as a 4th item when there is one (for saving: <w:ins><w:del>)."""
    i = info(cf)
    u = under(cf) if i else None
    return i + (u,) if u else i


def _json(fmt, prop):
    raw = fmt.stringProperty(prop) if fmt.hasProperty(prop) else ""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def para_info(block) -> tuple[str, str, str] | None:
    """(kind, author, date) of the change to a paragraph's mark, else None."""
    v = _json(block.blockFormat(), REV_PARA_PROP)
    return tuple(v[:3]) if isinstance(v, list) and len(v) in (3, 5) else None


def para_under(block) -> tuple[str, str] | None:
    """(author, date) of another author's insertion of a paragraph mark that is now deleted, else None."""
    v = _json(block.blockFormat(), REV_PARA_PROP)
    return (str(v[3]), str(v[4])) if isinstance(v, list) and len(v) == 5 and v[0] == "del" else None


def fmt_info(fmt) -> dict | None:
    """{"a": author, "d": date, "x": old properties XML} of a formatting change on a run or paragraph format."""
    v = _json(fmt, REV_FMT_PROP if isinstance(fmt, QTextCharFormat) else REV_PFMT_PROP)
    return v if isinstance(v, dict) else None


def set_para(doc: QTextDocument, block, rev) -> None:
    """Set (or clear, rev None) the change on a paragraph's mark."""
    bf = block.blockFormat()
    if rev:
        bf.setProperty(REV_PARA_PROP, json.dumps(list(rev)))
    elif bf.hasProperty(REV_PARA_PROP):
        bf.clearProperty(REV_PARA_PROP)
    else:
        return
    QTextCursor(block).setBlockFormat(bf)


def _same_frame(a, b) -> bool:
    return QTextCursor(a).currentFrame() == QTextCursor(b).currentFrame()


def _has_mark(b) -> bool:
    """The paragraph ends with a real paragraph mark (not the end of a cell, frame or the document) — also the
    paragraph right before a table."""
    nb = b.next()
    if not nb.isValid():
        return False
    if _same_frame(b, nb):
        return True
    from PySide6.QtGui import QTextTable
    f = QTextCursor(nb).currentFrame()
    return isinstance(f, QTextTable) and f.parentFrame() == QTextCursor(b).currentFrame() and \
        f.firstPosition() == nb.position()


def _joins(b) -> bool:
    """Removing the paragraph's mark joins it with the next paragraph (not so before a table)."""
    nb = b.next()
    return nb.isValid() and _same_frame(b, nb)


# ------------------------------------------------------------------ the list of changes
def changes(doc: QTextDocument) -> list[Change]:
    """Every change in document order. Neighbouring pieces of the same insertion/deletion are merged, also across
    a changed paragraph mark between them; formatting changes are listed per run (merged with neighbours)."""
    out: list[Change] = []

    def add(ch: Change):
        for last in reversed(out[-3:]):
            if last.kind == ch.kind and (last.author, last.date) == (ch.author, ch.date) and last.end == ch.start:
                last.end = ch.end
                last.para = last.para and ch.para
                return
        out.append(ch)
    b = doc.begin()
    while b.isValid():
        pf = fmt_info(b.blockFormat())
        if pf is not None:
            out.append(Change("pfmt", pf.get("a", ""), pf.get("d", ""), b.position(),
                              b.position() + max(1, b.length() - 1)))
        it = b.begin()
        while not it.atEnd():
            fr = it.fragment()
            it += 1
            if not fr.isValid():
                continue
            cf = fr.charFormat()
            s, e = fr.position(), fr.position() + fr.length()
            i = info(cf)
            if i is not None:
                u = under(cf)
                if u is not None:
                    add(Change("ins", *u, s, e))
                add(Change(*i, s, e))
            f = fmt_info(cf)
            if f is not None:
                add(Change("fmt", f.get("a", ""), f.get("d", ""), s, e))
        p = para_info(b)
        if p is not None and _has_mark(b):
            sep = b.position() + b.length() - 1
            u = para_under(b)
            if u is not None:
                add(Change("ins", *u, sep, sep + 1, para=True))
            add(Change(*p, sep, sep + 1, para=True))
        b = b.next()
    out.sort(key=lambda c: c.start)
    return out


def has_changes(doc: QTextDocument) -> bool:
    return bool(changes(doc))


def change_at(doc: QTextDocument, pos: int) -> Change | None:
    """The change containing `pos` (or ending right at it, so a cursor just after a change finds it)."""
    best = None
    for ch in changes(doc):
        if ch.start <= pos < ch.end:
            return ch
        if ch.end == pos:
            best = ch
    return best


def in_range(doc: QTextDocument, start: int, end: int) -> list[Change]:
    return [ch for ch in changes(doc) if ch.start < end and ch.end > start]


# ------------------------------------------------------------------ accept / reject
def _pieces(doc: QTextDocument, start: int, end: int):
    """("text", s, e, format) for the fragments and ("para", sep, sep + 1, None) for the paragraph marks in a
    range, in document order."""
    out = []
    b = doc.findBlock(start)
    while b.isValid() and b.position() < end:
        it = b.begin()
        while not it.atEnd():
            fr = it.fragment()
            it += 1
            if not fr.isValid():
                continue
            s, e = max(fr.position(), start), min(fr.position() + fr.length(), end)
            if s < e:
                out.append(("text", s, e, fr.charFormat()))
        sep = b.position() + b.length() - 1
        if start <= sep < end and _has_mark(b):
            out.append(("para", sep, sep + 1, None))
        b = b.next()
    return out


def _remove(doc: QTextDocument, c: QTextCursor, s: int, e: int):
    """Remove [s, e); when paragraphs join, the joined one keeps the mark (and its change) of the last."""
    last = doc.findBlock(e)
    keep = last.blockFormat().stringProperty(REV_PARA_PROP) if last.isValid() else ""
    joins = doc.findBlock(s) != last
    c.setPosition(s)
    c.setPosition(e, QTextCursor.KeepAnchor)
    c.removeSelectedText()
    if joins:
        set_para(doc, doc.findBlock(s), json.loads(keep) if keep else None)


def _restore_fmt(doc: QTextDocument, pos: int, cf: QTextCharFormat) -> QTextCharFormat:
    """`cf` with its old (pre-change) run formatting back; its insertion/deletion mark stays."""
    from . import docio
    f = fmt_info(cf) or {}
    rev = info(cf)
    base = plain(cf)
    base.clearProperty(REV_FMT_PROP)
    style = docio.style_name(doc.findBlock(pos).blockFormat())
    out = docio.apply_rpr_xml(base, f.get("x", ""), style, doc)
    return mark(out, *rev) if rev else out


def _resolve(doc: QTextDocument, items: list[Change], accept: bool) -> int:
    if not items:
        return 0
    c = QTextCursor(doc)
    c.beginEditBlock()
    # cursors follow the edits, so overlapping items (a formatting change inside an insertion) stay right
    spans = []
    for ch in items:
        a, z = QTextCursor(doc), QTextCursor(doc)
        a.setPosition(ch.start)
        z.setPosition(ch.end)
        spans.append((ch, a, z))
    spans.sort(key=lambda x: (x[0].start, x[0].kind in ("ins", "del")), reverse=True)
    for ch, a, z in spans:
        s, e = a.position(), z.position()
        if e <= s:
            continue
        who = (ch.author, ch.date)
        if ch.kind == "pfmt":
            b = doc.findBlock(s)
            pf = fmt_info(b.blockFormat())
            if pf is None:
                continue
            bf = b.blockFormat()
            bf.clearProperty(REV_PFMT_PROP)
            if not accept:
                from . import docio
                docio.apply_ppr_xml(bf, pf.get("x", ""))
            QTextCursor(b).setBlockFormat(bf)
            continue
        if ch.kind == "fmt":
            for kind, ps, pe, cf in reversed(_pieces(doc, s, e)):
                f = fmt_info(cf) if kind == "text" else None
                if f is None or (f.get("a", ""), f.get("d", "")) != who:
                    continue
                if accept:
                    nf = QTextCharFormat(cf) if not cf.isImageFormat() else cf.toImageFormat()
                    nf.clearProperty(REV_FMT_PROP)
                else:
                    nf = _restore_fmt(doc, ps, cf)
                c.setPosition(ps)
                c.setPosition(pe, QTextCursor.KeepAnchor)
                c.setCharFormat(nf)
            continue
        drop = (ch.kind == "del") == accept       # accept a deletion / reject an insertion: the text goes
        pieces = []
        for p in _pieces(doc, s, e):
            if p[0] == "text":
                i, u = info(p[3]), under(p[3])
            else:
                b = doc.findBlock(p[1])
                i, u = para_info(b), para_under(b)
            if i and i[0] == ch.kind and i[1:] == who:
                pieces.append((p, False))
            elif ch.kind == "ins" and u == who:
                pieces.append((p, True))        # a deletion of this insertion
        for (kind, ps, pe, cf), nested in reversed(pieces):
            b = doc.findBlock(ps)
            if drop:
                if kind == "para" and not _joins(b):
                    set_para(doc, b, None)      # a paragraph mark before a table stays
                else:
                    _remove(doc, c, ps, pe)
            elif kind == "para":
                if nested:                      # accepted insertion: the deletion of it stays
                    set_para(doc, b, para_info(b))
                else:                           # rejected deletion: back to the insertion it deleted, if any
                    u = para_under(b)
                    set_para(doc, b, ("ins", *u) if u else None)
            else:
                if nested:
                    nf = QTextCharFormat(cf) if not cf.isImageFormat() else cf.toImageFormat()
                    nf.clearProperty(REV_UNDER_PROP)
                else:
                    u = under(cf)
                    nf = mark(plain(cf), "ins", *u) if u else plain(cf)
                c.setPosition(ps)
                c.setPosition(pe, QTextCursor.KeepAnchor)
                c.setCharFormat(nf)
    c.endEditBlock()
    return len(items)


def accept(doc: QTextDocument, items: list[Change]) -> int:
    return _resolve(doc, items, True)


def reject(doc: QTextDocument, items: list[Change]) -> int:
    return _resolve(doc, items, False)


def accept_all(doc: QTextDocument) -> int:
    return accept(doc, changes(doc))


def reject_all(doc: QTextDocument) -> int:
    return reject(doc, changes(doc))


def accepted_copy(doc: QTextDocument) -> QTextDocument:
    """A clone of `doc` with every change accepted (for Markdown/text/HTML export)."""
    from . import layout
    clone = doc.clone()
    layout.copy_meta(doc, clone)
    accept_all(clone)
    return clone


# ------------------------------------------------------------------ the text as changed
def visible_text(doc: QTextDocument, start: int = 0, end: int | None = None) -> str:
    """The document's text (or a range of it) as it reads with every change accepted: deleted text and deleted
    paragraph marks left out. Paragraphs are separated by "\\n" like toPlainText()."""
    if end is None:
        end = doc.characterCount()
    out = []
    b = doc.findBlock(start)
    while b.isValid() and b.position() < end:
        it = b.begin()
        while not it.atEnd():
            fr = it.fragment()
            it += 1
            if not fr.isValid():
                continue
            s, e = max(fr.position(), start), min(fr.position() + fr.length(), end)
            if s < e and (info(fr.charFormat()) or ("",))[0] != "del":
                out.append(fr.text()[s - fr.position():e - fr.position()])
        sep = b.position() + b.length() - 1
        if start <= sep < end and b.next().isValid():
            p = para_info(b)
            out.append("" if p and p[0] == "del" and _joins(b) else "\n")
        b = b.next()
    return "".join(out).replace(" ", "\n")


# ------------------------------------------------------------------ recording
def is_deleted_at(doc: QTextDocument, pos: int) -> bool:
    """The character at `pos` is deleted text or a deleted paragraph mark."""
    if pos < 0 or pos >= doc.characterCount() - 1:
        return False
    if doc.characterAt(pos) == PARA_SEP:
        p = para_info(doc.findBlock(pos))
        return bool(p and p[0] == "del")
    c = QTextCursor(doc)
    c.setPosition(pos + 1)
    return (info(c.charFormat()) or ("",))[0] == "del"


def adjacent_date(doc: QTextDocument, pos: int, kind: str, author: str) -> str | None:
    """The date of `author`'s change of `kind` touching `pos`, so continued typing/deleting extends it."""
    c = QTextCursor(doc)
    for p in (pos, pos + 1):
        if 0 < p < doc.characterCount():
            c.setPosition(p)
            if c.atBlockStart():
                continue
            i = info(c.charFormat())
            if i and i[0] == kind and i[1] == author:
                return i[2]
    return None


def delete_range(doc: QTextDocument, start: int, end: int, author: str, date: str | None = None) -> tuple[int, int]:
    """Delete [start, end) as a tracked change by `author`: the author's own pending insertions really go, text
    that is already deleted stays as it is, everything else is marked deleted. Returns the range's (start, end)
    afterwards. One undo step."""
    if end <= start:
        return start, end
    from .docio import NOTE_NUM_PROP
    date = date or adjacent_date(doc, start, "del", author) or adjacent_date(doc, end - 1, "del", author) or now()
    removed = 0
    c = QTextCursor(doc)
    c.beginEditBlock()
    for kind, s, e, cf in reversed(_pieces(doc, start, end)):
        if kind == "text":
            if cf.hasProperty(NOTE_NUM_PROP):
                continue        # a note's own number isn't text
            i = info(cf)
            if i and i[0] == "ins" and i[1] == author:
                _remove(doc, c, s, e)
                removed += e - s
            elif not (i and i[0] == "del"):
                # another author's pending insertion stays one, now deleted by `author` (Word's <w:ins><w:del>)
                c.setPosition(s)
                c.setPosition(e, QTextCursor.KeepAnchor)
                c.setCharFormat(mark(plain(cf), "del", author, date, i[1:] if i else None))
        else:
            b = doc.findBlock(s)
            p = para_info(b)
            if p and p[0] == "ins" and p[1] == author:
                if _joins(b):
                    _remove(doc, c, s, e)
                    removed += 1
                else:
                    set_para(doc, b, None)
            elif not (p and p[0] == "del"):
                set_para(doc, b, ("del", author, date) + (tuple(p[1:]) if p else ()))
    c.endEditBlock()
    return start, end - removed


def mark_inserted(doc: QTextDocument, start: int, end: int, author: str, date: str | None = None):
    """Mark [start, end) — text just inserted — as an insertion by `author` (paragraph marks included)."""
    if end <= start:
        return
    date = date or adjacent_date(doc, start, "ins", author) or now()
    c = QTextCursor(doc)
    c.beginEditBlock()
    for kind, s, e, cf in _pieces(doc, start, end):
        if kind == "text":
            i = info(cf)
            if i and i[:2] == ("ins", author):
                continue
            c.setPosition(s)
            c.setPosition(e, QTextCursor.KeepAnchor)
            nf = insert_format(cf, author, date)
            c.setCharFormat(nf)
        else:
            set_para(doc, doc.findBlock(s), ("ins", author, date))
    c.endEditBlock()
