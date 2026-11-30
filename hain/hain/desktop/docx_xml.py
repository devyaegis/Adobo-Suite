"""Raw WordprocessingML helpers for what python-docx has no API for: hyperlinks, fields, bookmarks, borders,
shading and the footnotes part."""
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


# ------------------------------------------------------------------ footnotes part
FOOTNOTES_XML = (
    f"<w:footnotes {nsdecls('w', 'r')}>"
    "<w:footnote w:type=\"separator\" w:id=\"-1\"><w:p><w:pPr><w:spacing w:after=\"0\" w:line=\"240\" "
    "w:lineRule=\"auto\"/></w:pPr><w:r><w:separator/></w:r></w:p></w:footnote>"
    "<w:footnote w:type=\"continuationSeparator\" w:id=\"0\"><w:p><w:pPr><w:spacing w:after=\"0\" w:line=\"240\" "
    "w:lineRule=\"auto\"/></w:pPr><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>"
    "</w:footnotes>")


def add_footnotes_part(document):
    """Create /word/footnotes.xml related to the main document; returns its root element."""
    root = parse_xml(FOOTNOTES_XML)
    part = XmlPart(PackURI("/word/footnotes.xml"), CT.WML_FOOTNOTES, root, document.part.package)
    document.part.relate_to(part, RT.FOOTNOTES)
    return root


def footnotes_root(document):
    for rel in document.part.rels.values():
        if rel.reltype == RT.FOOTNOTES:
            part = rel.target_part
            return part.element if hasattr(part, "element") else parse_xml(part.blob)
    return None


def footnote_reference_run(p, fid: int):
    r = el("w:r")
    superscript(r)
    r.append(el("w:footnoteReference", w_id=fid))
    p._p.append(r)
    return r


def new_footnote(root, fid: int):
    """Append <w:footnote w:id=fid> with one paragraph that starts with the footnote mark; returns the <w:p>."""
    fn = el("w:footnote", w_id=fid)
    p = el("w:p")
    pp = el("w:pPr")
    pp.append(el("w:spacing", w_after=0, w_line=240, w_lineRule="auto"))
    p.append(pp)
    r = el("w:r")
    rp = el("w:rPr")
    rp.append(el("w:vertAlign", w_val="superscript"))
    r.append(rp)
    r.append(el("w:footnoteRef"))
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
