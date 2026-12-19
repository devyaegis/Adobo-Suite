""".docx XML walking with tracked changes, comments and footnotes/endnotes (read and write).

_walk yields a paragraph's runs with the revision (w:ins / w:del) they sit in; apply_rpr_xml / apply_ppr_xml
rebuild the formatting before a tracked formatting change; _LoaderNotes / _SaverNotes are the comment and note
parts of docx_read._Loader and docx_write._Saver.
"""
from __future__ import annotations

import datetime as _dt
import json
import re

from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml import etree
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextDocument

from . import docx_xml as X
from . import layout
from . import trackchanges as tc
from .docstyle import (COMMENT_PROP, HIGHLIGHT, NOTE_KIND_PROP, NOTE_NUM_PROP, NOTE_PROP, PX,
                       apply_style_to_block_format, style_char_format)


def _iter_body(container):
    """w:p and w:tbl elements in document order (looking inside content controls, e.g. Word's TOC)."""
    for child in container.iterchildren():
        if child.tag in (qn("w:p"), qn("w:tbl")):
            yield child
        elif child.tag == qn("w:sdt"):
            content = child.find(qn("w:sdtContent"))
            if content is not None:
                yield from _iter_body(content)
        elif child.tag == qn("w:customXml"):
            yield from _iter_body(child)


_DIVE = {qn("w:smartTag"), qn("w:fldSimple"), qn("w:customXml"), qn("w:dir"), qn("w:bdo")}
_REV = {qn("w:ins"): "ins", qn("w:moveTo"): "ins", qn("w:del"): "del", qn("w:moveFrom"): "del"}


def _walk(el, href=None, rev=None):
    """Paragraph content in order: ("run", r, href, rev) / ("cstart"|"cend", id, …) / ("bookmark", name, …).

    rev is None or the tracked change the run is in: (kind "ins"|"del", author, date), with a 4th item
    (author, date) for a deletion inside another author's insertion (<w:ins><w:del>)."""
    for ch in el.iterchildren():
        t = ch.tag
        if t == qn("w:r"):
            yield "run", ch, href, rev
        elif t == qn("w:hyperlink"):
            yield from _walk(ch, ch, rev)
        elif t == qn("w:sdt"):
            c = ch.find(qn("w:sdtContent"))
            if c is not None:
                yield from _walk(c, href, rev)
        elif t in _REV:
            new = (_REV[t], ch.get(qn("w:author")) or "", ch.get(qn("w:date")) or "")
            if new[0] == "del" and rev is not None and rev[0] == "ins":
                new += ((rev[1], rev[2]),)      # deleting an insertion: both stay tracked
            yield from _walk(ch, href, new)
        elif t in _DIVE:
            yield from _walk(ch, href, rev)
        elif t == qn("w:commentRangeStart"):
            yield "cstart", ch.get(qn("w:id")), None, None
        elif t == qn("w:commentRangeEnd"):
            yield "cend", ch.get(qn("w:id")), None, None
        elif t == qn("w:bookmarkStart"):
            yield "bookmark", ch.get(qn("w:name")), None, None


def _run_format(run: Run, base: QTextCharFormat, styled: bool) -> QTextCharFormat:
    """`base` with a run's own formatting (python-docx Run)."""
    cf = QTextCharFormat(base)
    if run.bold is not None:
        cf.setFontWeight(QFont.Bold if run.bold else QFont.Normal)
    if run.italic is not None:
        cf.setFontItalic(bool(run.italic))
    if run.underline:
        cf.setFontUnderline(True)
    if run.font.strike:
        cf.setFontStrikeOut(True)
    if run.font.size and not styled:
        cf.setFontPointSize(run.font.size.pt)
    if run.font.name:
        cf.setFontFamilies([run.font.name])
    if run.font.superscript:
        cf.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
    elif run.font.subscript:
        cf.setVerticalAlignment(QTextCharFormat.AlignSubScript)
    try:
        if run.font.color is not None and run.font.color.rgb is not None and not styled:
            cf.setForeground(QColor(f"#{run.font.color.rgb}"))
    except (ValueError, AttributeError):
        pass
    rp = run._r.rPr
    if rp is not None:
        hl = rp.find(qn("w:highlight"))
        shd = rp.find(qn("w:shd"))
        if hl is not None and hl.get(qn("w:val")) not in (None, "none"):
            cf.setBackground(QColor(HIGHLIGHT.get(hl.get(qn("w:val")), "#fff200")))
        elif shd is not None and shd.get(qn("w:fill")) not in (None, "auto", "FFFFFF"):
            cf.setBackground(QColor("#" + shd.get(qn("w:fill"))))
    return cf


_STYLE_IDS = {"title": "Title", "subtitle": "Subtitle", "quote": "Quote", "intensequote": "Quote"}


def apply_rpr_xml(cf: QTextCharFormat, xml: str, style: str = "Normal",
                  doc: QTextDocument | None = None) -> QTextCharFormat:
    """`cf` with the run properties of a saved <w:rPr> instead of its own: the formatting before a tracked
    formatting change. What the old properties don't set comes from the paragraph style; links, comments, notes and
    bookmarks stay."""
    if cf.isImageFormat():
        return cf
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    out = style_char_format(style, doc)
    for prop in (COMMENT_PROP, NOTE_PROP, NOTE_NUM_PROP, NOTE_KIND_PROP):
        if cf.hasProperty(prop):
            out.setProperty(prop, cf.property(prop))
    if cf.hasProperty(NOTE_PROP) or cf.hasProperty(NOTE_NUM_PROP):
        out.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
    if cf.anchorNames():
        out.setAnchorNames(cf.anchorNames())
    try:
        r_el = parse_xml(f'<w:r {nsdecls("w")}>{xml or ""}</w:r>')
        out = _run_format(Run(r_el, None), out, style != "Normal")
    except Exception:  # noqa: BLE001 - damaged property XML: the style's formatting
        pass
    if cf.isAnchor():
        out.setAnchor(True)
        out.setAnchorHref(cf.anchorHref())
        out.setForeground(cf.foreground())
        out.setFontUnderline(True)
    return out


def apply_ppr_xml(bf: QTextBlockFormat, xml: str):
    """Set the paragraph properties of a saved <w:pPr> (style, alignment, indents, spacing) on `bf`: the
    formatting before a tracked paragraph-formatting change."""
    from docx.oxml import parse_xml
    try:
        pp = parse_xml(xml) if xml else None
    except Exception:  # noqa: BLE001
        pp = None

    def child(tag):
        return pp.find(qn(tag)) if pp is not None else None
    ps = child("w:pStyle")
    sid = (ps.get(qn("w:val")) or "") if ps is not None else ""
    m = re.fullmatch(r"(?i)heading\s*(\d)", sid)
    name = f"Heading {min(6, int(m.group(1)))}" if m else _STYLE_IDS.get(sid.lower(), "Normal")
    apply_style_to_block_format(bf, name)
    jc = child("w:jc")
    v = jc.get(qn("w:val")) if jc is not None else ""
    bf.setAlignment({"center": Qt.AlignHCenter, "right": Qt.AlignRight, "end": Qt.AlignRight,
                     "both": Qt.AlignJustify, "distribute": Qt.AlignJustify}.get(v, Qt.AlignLeft))
    ind = child("w:ind")
    if name != "Quote":
        bf.setLeftMargin(0)
        bf.setRightMargin(0)
    bf.setTextIndent(0)
    if ind is not None:
        for attrs, setter in ((("w:left", "w:start"), bf.setLeftMargin), (("w:right", "w:end"), bf.setRightMargin)):
            for a in attrs:
                tw = _twips(ind.get(qn(a)))
                if tw is not None:
                    setter(tw * PX)
                    break
        first, hang = _twips(ind.get(qn("w:firstLine"))), _twips(ind.get(qn("w:hanging")))
        if first is not None:
            bf.setTextIndent(first * PX)
        elif hang is not None:
            bf.setTextIndent(-hang * PX)
    sp = child("w:spacing")
    if sp is not None:
        before, after = _twips(sp.get(qn("w:before"))), _twips(sp.get(qn("w:after")))
        if before is not None:
            bf.setTopMargin(before * PX)
        if after is not None:
            bf.setBottomMargin(after * PX)
    return bf


def _change_json(chg, tag: str) -> str:
    """A w:rPrChange / w:pPrChange as kept on a format: author, date and the old properties as XML."""
    old = chg.find(qn(tag))
    return json.dumps({"a": chg.get(qn("w:author")) or "", "d": chg.get(qn("w:date")) or "",
                       "x": etree.tostring(old, encoding="unicode") if old is not None else ""})


def _twips(v):
    try:
        return int(v) / 20.0
    except (TypeError, ValueError):
        return None


class _LoaderNotes:
    """Comments and footnotes/endnotes of a .docx being opened (mixed into _Loader)."""

    def _load_comments(self):
        self.comments = {}
        try:
            items = list(self.d.comments)
        except Exception:  # noqa: BLE001 - no comments part
            items = []
        for i, c in enumerate(items):
            cid = f"c{i + 1}"
            self.comment_ids[str(c.comment_id)] = cid
            ts = c.timestamp
            self.comments[cid] = {"author": c.author or "", "initials": c.initials or "",
                                  "date": ts.isoformat(timespec="minutes") if ts else "", "text": c.text}

    def _load_note_texts(self, kind: str) -> dict:
        root = X.notes_root(self.d, kind)
        out = {}
        if root is None:
            return out
        for fn in root.findall(qn(X.NOTE_TAG[kind])):
            if fn.get(qn("w:type")) in ("separator", "continuationSeparator", "continuationNotice"):
                continue
            out[fn.get(qn("w:id"))] = fn
        return out

    def _note_ref(self, did: str, cf: QTextCharFormat, kind: str = "foot"):
        from .notes import label
        nid = f"{'n' if kind == 'foot' else 'e'}{len(self.note_refs) + 1}"
        self.note_refs.append((did, nid, kind))
        f = QTextCharFormat(cf)
        f.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
        f.setProperty(NOTE_PROP, nid)
        if kind == "end":
            f.setProperty(NOTE_KIND_PROP, "end")
        self.cur.insertText(label(sum(1 for r in self.note_refs if r[2] == kind) - 1, kind), f)

    def _finish_notes(self):
        if not self.note_refs:
            return
        from . import notes
        for note_kind in notes.KINDS:
            refs = [(did, nid) for did, nid, k in self.note_refs if k == note_kind]
            if refs:
                notes.build(self.doc, [nid for _, nid in refs], self._note_texts(refs, note_kind), note_kind)

    def _note_texts(self, refs, note_kind) -> dict:
        texts = {}
        mark_tag = qn("w:footnoteRef" if note_kind == "foot" else "w:endnoteRef")
        for did, nid in refs:
            fn = self.notes[note_kind].get(did)
            if fn is None:
                texts[nid] = []
                continue
            parts = []
            for p_el in fn.findall(qn("w:p")):
                para = []
                for kind, obj, link, rev in _walk(p_el):
                    if kind != "run":
                        continue
                    run = Run(obj, None)
                    if obj.find(mark_tag) is not None:
                        continue
                    text = "".join((c.text or "") if c.tag in (qn("w:t"), qn("w:delText")) else
                                   "\t" if c.tag == qn("w:tab") else "" for c in obj.iterchildren())
                    if text:
                        para.append((text, bool(run.bold), bool(run.italic), rev))
                parts.append(para)
            # drop the single space Word puts after the footnote mark
            if parts and parts[0] and parts[0][0][0].startswith(" "):
                t, *rest = parts[0][0]
                parts[0][0] = (t[1:], *rest)
            texts[nid] = parts
        return texts


class _SaverNotes:
    """Tracked changes, footnotes/endnotes and comments of a .docx being written (mixed into _Saver)."""

    def _format_change(self, run_el, cf):
        """A tracked formatting change: <w:rPrChange> with the old properties, last in the run's <w:rPr>."""
        f = tc.fmt_info(cf)
        if f is None:
            return
        self.rev_id += 1
        ch = X.revision("w:rPrChange", self.rev_id, f.get("a", ""), f.get("d", ""))
        ch.append(X.old_props(f.get("x", ""), "w:rPr"))
        X.rpr(run_el).append(ch)

    def _track(self, run_el, rev):
        """Put a written run inside <w:ins>/<w:del> with the change's author and date (joining the previous run's
        wrapper when it is the same change). A deletion of another author's insertion (rev's 4th item) goes in
        <w:ins><w:del>, as Word writes it."""
        if rev is None:
            return
        kind, author, date = rev[:3]
        if kind == "del":
            for t in run_el.findall(qn("w:t")):
                t.tag = qn("w:delText")
        if len(rev) > 3 and rev[3]:
            self._wrap(run_el, "ins", *rev[3])     # then the deletion inside it (joining the one before)
        self._wrap(run_el, kind, author, date)

    @staticmethod
    def _same(w, kind, author, date) -> bool:
        return w.tag == qn("w:" + kind) and w.get(qn("w:author")) == (author or "Unknown") and \
            (w.get(qn("w:date")) or "") == (date or "")

    def _wrap(self, run_el, kind, author, date):
        """Put `run_el` into a <w:ins>/<w:del>: the one just before it when it is the same change, else a new one."""
        prev = run_el.getprevious()
        if prev is not None and self._same(prev, kind, author, date):
            prev.append(run_el)
            return prev
        self.rev_id += 1
        w = X.el("w:" + kind, w_id=self.rev_id, w_author=author or "Unknown")
        if date:
            w.set(qn("w:date"), date)
        run_el.addprevious(w)
        w.append(run_el)
        return w

    # -------------------------------------------------- footnotes and endnotes
    def _note_ref(self, p: Paragraph, nid: str, kind: str = "foot", rev=None):
        """The reference to a note (inside <w:ins>/<w:del> when it is a tracked change) and the note's text."""
        block = self.note_blocks.get(nid)
        if self.notes_root[kind] is None:
            self.notes_root[kind] = X.add_notes_part(self.d, kind)
        self.note_ids[kind] += 1
        fid = self.note_ids[kind]
        self._track(X.note_reference_run(p, fid, kind), rev)
        np_el = X.new_note(self.notes_root[kind], fid, kind)
        if block is not None:
            self._runs(Paragraph(np_el, self.d._body), block, styled=False)

    def _comments(self):
        meta = layout.get_meta(self.doc, "comments", {}) or {}
        for cid, runs in self.comment_runs.items():
            c = meta.get(cid)
            if not c or not runs:
                continue
            com = self.d.add_comment(runs, text=c.get("text", ""), author=c.get("author", "") or "Author",
                                     initials=c.get("initials", "") or None)
            date = c.get("date")
            if date:
                try:
                    com._comment_elm.set(qn("w:date"), _dt.datetime.fromisoformat(date).strftime(
                        "%Y-%m-%dT%H:%M:00Z"))
                except (ValueError, AttributeError):
                    pass
