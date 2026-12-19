"""Raw WordprocessingML helpers for what python-docx has no API for: hyperlinks, fields, bookmarks, borders,
shading and the footnotes/endnotes parts."""
from __future__ import annotations

from docx.opc.constants import CONTENT_TYPE as CT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn


def el(tag: str, **attrs) -> OxmlElement:
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(k.replace("_", ":", 1)), str(v))
    return e


def rpr(run_el):
    """The run's <w:rPr>, created first in the run if missing."""
    r = run_el.find(qn("w:rPr"))
    if r is None:
        r = el("w:rPr")
        run_el.insert(0, r)
    return r


def ppr(p_el):
    return p_el.get_or_add_pPr()


def hyperlink(p, href: str):
    """Append an empty <w:hyperlink> to paragraph `p` (external URL or #bookmark) and return it."""
    h = el("w:hyperlink")
    if href.startswith("#"):
        h.set(qn("w:anchor"), href[1:])
    else:
        h.set(qn("r:id"), p.part.relate_to(href, RT.HYPERLINK, is_external=True))
    h.set(qn("w:history"), "1")
    p._p.append(h)
    return h


def simple_field(p, instr: str, shown: str):
    """<w:fldSimple> (PAGE, NUMPAGES…) with a cached result."""
    f = el("w:fldSimple", w_instr=f" {instr} ")
    r = el("w:r")
    t = el("w:t")
    t.text = shown
    r.append(t)
    f.append(r)
    p._p.append(f)
    return f


def complex_field_run(p, kind: str, instr: str | None = None):
    """A run holding <w:fldChar w:fldCharType=kind> (begin/separate/end) or an instruction."""
    r = el("w:r")
    if instr is not None:
        t = el("w:instrText")
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = f" {instr} "
        r.append(t)
    else:
        r.append(el("w:fldChar", w_fldCharType=kind))
    p._p.append(r)
    return r


def bookmark(p, bid: int, name: str):
    p._p.insert(1 if p._p.pPr is not None else 0, el("w:bookmarkStart", w_id=bid, w_name=name))
    p._p.append(el("w:bookmarkEnd", w_id=bid))


def bottom_border(p, color="9AA0A8", size=6):
    """Word's horizontal line: a bottom paragraph border."""
    pp = ppr(p._p)
    b = el("w:pBdr")
    b.append(el("w:bottom", w_val="single", w_sz=size, w_space=1, w_color=color))
    # pBdr goes before shd/tabs/spacing/ind/jc in CT_PPr; inserting right after pStyle/keepNext etc. is safe enough
    anchor = None
    for tag in ("w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
                "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
                "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc"):
        anchor = pp.find(qn(tag))
        if anchor is not None:
            break
    if anchor is not None:
        anchor.addprevious(b)
    else:
        pp.append(b)


def has_bottom_border(p_el) -> bool:
    pp = p_el.pPr
    return pp is not None and pp.find(qn("w:pBdr")) is not None and pp.find(qn("w:pBdr")).find(qn("w:bottom")) \
        is not None


def shading(run, hex_fill: str):
    r = rpr(run._r)
    s = el("w:shd", w_val="clear", w_color="auto", w_fill=hex_fill)
    # w:shd sits late in CT_RPr: before w:fitText/w:vertAlign/w:rtl/w:cs/w:em/w:lang/w:eastAsianLayout/w:specVanish
    for tag in ("w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout",
                "w:specVanish", "w:oMath"):
        a = r.find(qn(tag))
        if a is not None:
            a.addprevious(s)
            return
    r.append(s)


def superscript(run_el):
    r = rpr(run_el)
    r.append(el("w:vertAlign", w_val="superscript"))


# ------------------------------------------------------------------ footnotes / endnotes parts
NOTE_TAG = {"foot": "w:footnote", "end": "w:endnote"}
_PARTS = {"foot": ("footnotes", CT.WML_FOOTNOTES, RT.FOOTNOTES), "end": ("endnotes", CT.WML_ENDNOTES, RT.ENDNOTES)}


def _notes_xml(kind: str) -> str:
    tag = NOTE_TAG[kind]
    sep = ("<w:p><w:pPr><w:spacing w:after=\"0\" w:line=\"240\" w:lineRule=\"auto\"/></w:pPr><w:r>{}</w:r>"
           "</w:p>")
    return (f"<{tag}s {nsdecls('w', 'r')}>"
            f"<{tag} w:type=\"separator\" w:id=\"-1\">" + sep.format("<w:separator/>") + f"</{tag}>"
            f"<{tag} w:type=\"continuationSeparator\" w:id=\"0\">" + sep.format("<w:continuationSeparator/>") +
            f"</{tag}></{tag}s>")


FOOTNOTES_XML = _notes_xml("foot")


def add_notes_part(document, kind: str = "foot"):
    """Create /word/footnotes.xml or /word/endnotes.xml related to the main document; returns its root element."""
    name, ct, rt = _PARTS[kind]
    root = parse_xml(_notes_xml(kind))
    part = XmlPart(PackURI(f"/word/{name}.xml"), ct, root, document.part.package)
    document.part.relate_to(part, rt)
    return root


def add_footnotes_part(document):
    return add_notes_part(document, "foot")


def notes_root(document, kind: str = "foot"):
    rt = _PARTS[kind][2]
    for rel in document.part.rels.values():
        if rel.reltype == rt:
            part = rel.target_part
            return part.element if hasattr(part, "element") else parse_xml(part.blob)
    return None


def footnotes_root(document):
    return notes_root(document, "foot")


def note_reference_run(p, fid: int, kind: str = "foot"):
    r = el("w:r")
    superscript(r)
    r.append(el("w:footnoteReference" if kind == "foot" else "w:endnoteReference", w_id=fid))
    p._p.append(r)
    return r


def footnote_reference_run(p, fid: int):
    return note_reference_run(p, fid, "foot")


def new_note(root, fid: int, kind: str = "foot"):
    """Append <w:footnote|w:endnote w:id=fid> with one paragraph that starts with the note mark; returns the <w:p>."""
    fn = el(NOTE_TAG[kind], w_id=fid)
    p = el("w:p")
    pp = el("w:pPr")
    pp.append(el("w:spacing", w_after=0, w_line=240, w_lineRule="auto"))
    p.append(pp)
    r = el("w:r")
    rp = el("w:rPr")
    rp.append(el("w:vertAlign", w_val="superscript"))
    r.append(rp)
    r.append(el("w:footnoteRef" if kind == "foot" else "w:endnoteRef"))
    p.append(r)
    r2 = el("w:r")
    t = el("w:t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = " "
    r2.append(t)
    p.append(r2)
    fn.append(p)
    root.append(fn)
    return p


def new_footnote(root, fid: int):
    return new_note(root, fid, "foot")


# ------------------------------------------------------------------ tracked changes
def revision(tag: str, rev_id: int, author: str, date: str = ""):
    """<w:ins>/<w:del>/<w:rPrChange>/<w:pPrChange> with id, author and (if known) date."""
    e = el(tag, w_id=rev_id, w_author=author or "Unknown")
    if date:
        e.set(qn("w:date"), date)
    return e


def old_props(xml: str, tag: str):
    """The saved <w:rPr>/<w:pPr> of a formatting change (an empty one when nothing was saved)."""
    if xml:
        try:
            e = parse_xml(xml)
            if e.tag == qn(tag):
                return e
        except Exception:  # noqa: BLE001 - damaged property XML: write an empty one
            pass
    return el(tag)


def paragraph_mark_revision(p_el, mark) -> None:
    """Mark a paragraph's mark inserted/deleted: <w:pPr><w:rPr><w:ins …/></w:rPr></w:pPr>."""
    pp = p_el.get_or_add_pPr()
    r = pp.find(qn("w:rPr"))
    if r is None:
        r = el("w:rPr")
        tail = [c for c in pp if c.tag in (qn("w:sectPr"), qn("w:pPrChange"))]
        if tail:
            tail[0].addprevious(r)
        else:
            pp.append(r)
    r.insert(0, mark)


def paragraph_props_change(p_el, change) -> None:
    """<w:pPrChange> goes last in the paragraph's properties."""
    p_el.get_or_add_pPr().append(change)


# CT_Settings children in schema order, up to the ones Word writes after trackRevisions
_SETTINGS_BEFORE = ("writeProtection", "view", "zoom", "removePersonalInformation", "removeDateAndTime",
                    "doNotDisplayPageBoundaries", "displayBackgroundShape", "printPostScriptOverText",
                    "printFractionalCharacterWidth", "printFormsData", "embedTrueTypeFonts", "embedSystemFonts",
                    "saveSubsetFonts", "saveFormsData", "mirrorMargins", "alignBordersAndEdges",
                    "bordersDoNotSurroundHeader", "bordersDoNotSurroundFooter", "gutterAtTop",
                    "hideSpellingErrors", "hideGrammaticalErrors", "activeWritingStyle", "proofState",
                    "formsDesign", "attachedTemplate", "linkStyles", "stylePaneFormatFilter",
                    "stylePaneSortMethod", "documentType", "mailMerge", "revisionView", "trackRevisions")


def set_track_revisions(settings_el, on: bool) -> None:
    """Word's "Track changes" switch in settings.xml."""
    for e in settings_el.findall(qn("w:trackRevisions")):
        settings_el.remove(e)
    if not on:
        return
    before = {qn("w:" + n) for n in _SETTINGS_BEFORE}
    tr = el("w:trackRevisions")
    after = next((c for c in settings_el if c.tag not in before), None)
    if after is not None:
        after.addprevious(tr)
    else:
        settings_el.append(tr)
