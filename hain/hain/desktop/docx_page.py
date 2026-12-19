""".docx style colours, page setup, headers/footers and core properties (read and write).

_LoaderPage / _SaverPage are those parts of docx_read._Loader and docx_write._Saver.
"""
from __future__ import annotations

import datetime as _dt
import re

from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from lxml import etree
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextDocument

from . import docx_xml as X
from . import layout
from .docstyle import BASE_FONT, BASE_SIZE, PX, STYLE_COLORS, _spacing_default, style_char_format
from .docx_track import _walk


_THEME_NAMES = {"text1": "dk1", "text2": "dk2", "background1": "lt1", "background2": "lt2", "dark1": "dk1",
                "dark2": "dk2", "light1": "lt1", "light2": "lt2"}


def _theme_colors(d) -> dict:
    """{themeColor name: "#rrggbb"} from the document's theme (accent1…6, text1, hyperlink…)."""
    out = {}
    try:
        part = next(p for p in d.part.package.iter_parts() if str(p.partname).startswith("/word/theme/"))
        root = etree.fromstring(part.blob)
    except Exception:  # noqa: BLE001 - no theme
        return out
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    scheme = root.find(f".//{a}clrScheme")
    if scheme is None:
        return out
    for ch in scheme:
        name = etree.QName(ch).localname
        c = ch.find(f"{a}srgbClr")
        val = c.get("val") if c is not None else (ch.find(f"{a}sysClr").get("lastClr")
                                                  if ch.find(f"{a}sysClr") is not None else None)
        if val:
            out[name] = "#" + val.lower()
    for k, v in _THEME_NAMES.items():
        if v in out:
            out[k] = out[v]
    if "hlink" in out:
        out["hyperlink"] = out["hlink"]
    return out


class _LoaderPage:
    """Style colours, page setup, header/footer and properties of a .docx being opened."""

    def _style_colors(self):
        """The text colours of the file's paragraph styles (Heading 1–6, Title, Subtitle, Quote), following each
        style's base styles; a style without a colour shows in the default text colour."""
        theme = _theme_colors(self.d)
        out = {}
        for name in STYLE_COLORS:
            try:
                st = self.d.styles[name]
            except KeyError:
                continue
            color, seen = "", 0
            while st is not None and seen < 20:
                rpr = st.element.rPr
                c = rpr.find(qn("w:color")) if rpr is not None else None
                if c is not None:
                    val, th = c.get(qn("w:val")) or "", c.get(qn("w:themeColor")) or ""
                    if re.fullmatch(r"[0-9A-Fa-f]{6}", val):
                        color = "#" + val.lower()
                    elif th in theme:
                        color = theme[th]
                    break
                st = st.base_style
                seen += 1
            out[name] = color
        layout.set_meta(self.doc, "style_colors", out)

    def _page_setup(self):
        s = layout.PageSetup()
        try:
            sec = self.d.sections[0]
        except IndexError:
            layout.set_setup(self.doc, s)
            return
        emu_in = 914400
        if sec.page_width and sec.page_height:
            w, h = sec.page_width / emu_in, sec.page_height / emu_in
            s.landscape = w > h
            pw, ph = (h, w) if s.landscape else (w, h)
            s.size = layout.match_size(pw, ph)
            s.width, s.height = (layout.SIZES[s.size] if s.size in layout.SIZES else (round(pw, 2), round(ph, 2)))
        for attr in ("top", "bottom", "left", "right"):
            v = getattr(sec, f"{attr}_margin")
            if v is not None:
                setattr(s, attr, round(v / emu_in, 2))
        self._header_footer(sec, s)
        if len(self.d.sections) > 1:
            self.warn.add("several page-setup sections (the first one is used)")
        layout.set_setup(self.doc, s)

    def _header_footer(self, sec, s: layout.PageSetup):
        for which in ("header", "footer"):
            hf = getattr(sec, which)
            try:
                if hf.is_linked_to_previous:
                    continue
                paras = hf.paragraphs
            except Exception:  # noqa: BLE001
                continue
            text, align = "", "center"
            for p in paras:
                slots = [[]]
                for kind, obj, _, _rev in _walk(p._p):
                    if kind != "run":
                        continue
                    for ch in obj.iterchildren():
                        if ch.tag == qn("w:t"):
                            slots[-1].append(ch.text or "")
                        elif ch.tag == qn("w:tab"):
                            slots.append([])
                        elif ch.tag == qn("w:instrText") and (ch.text or "").strip():
                            slots[-1].append("{" + ch.text.strip().split()[0].upper() + "}")
                # fldSimple fields: their cached result is a run, mark them by the instruction
                for fs in p._p.iter(qn("w:fldSimple")):
                    instr = (fs.get(qn("w:instr")) or "").strip().split()
                    if instr:
                        shown = "".join(t.text or "" for t in fs.iter(qn("w:t")))
                        for sl in slots:
                            for i, piece in enumerate(sl):
                                if piece == shown and shown:
                                    sl[i] = "{" + instr[0].upper() + "}"
                                    break
                            else:
                                continue
                            break
                strs = ["".join(sl) for sl in slots]
                # strip the cached result runs of complex fields (between separate and end)
                strs = [re.sub(r"\{(PAGE|NUMPAGES)\}\d*", r"{\1}", x) for x in strs]
                if len(strs) == 1:
                    a = {WD_ALIGN_PARAGRAPH.CENTER: "center", WD_ALIGN_PARAGRAPH.RIGHT: "right"}.get(p.alignment,
                                                                                                  "left")
                    named = [(a, strs[0])]
                else:
                    named = list(zip(("left", "center", "right"), strs))
                for side, txt in named:
                    if "{PAGE}" in txt:
                        s.numbers = f"{which}-{side}"
                        s.number_format = "page_of" if "{NUMPAGES}" in txt else "page" if re.search(
                            r"page\s*\{PAGE\}", txt, re.I) else "n"
                        txt = re.sub(r"(?i)page\s*\{PAGE\}(\s*of\s*\{NUMPAGES\})?|\{PAGE\}(\s*of\s*\{NUMPAGES\})?",
                                     "", txt)
                    txt = re.sub(r"\{[A-Z]+\}", "", txt).strip()
                    if txt and not text:
                        text, align = txt, side
            setattr(s, which, text)
            setattr(s, f"{which}_align", align)

    def _props(self):
        cp = self.d.core_properties
        props = {"title": cp.title or "", "author": cp.author or "", "subject": cp.subject or "",
                 "keywords": cp.keywords or ""}
        if props["author"] == "python-docx":
            props["author"] = ""
        layout.set_meta(self.doc, "props", props)
        if props["title"]:
            self.doc.setMetaInformation(QTextDocument.DocumentTitle, props["title"])


class _SaverPage:
    """Styles, page setup, header/footer and properties of a .docx being written."""

    def _styles(self):
        st = self.d.styles
        normal = st["Normal"]
        normal.font.name = BASE_FONT
        normal.font.size = Pt(BASE_SIZE)
        npf = normal.paragraph_format
        npf.space_before, npf.space_after, npf.line_spacing = Pt(0), Pt(_spacing_default("Normal")[1] / PX), 1.15
        for name in ("Title", "Subtitle", "Quote") + tuple(f"Heading {i}" for i in range(1, 7)):
            try:
                s = st[name]
            except KeyError:
                continue
            before, after = _spacing_default(name)
            s.paragraph_format.space_before, s.paragraph_format.space_after = Pt(before / PX), Pt(after / PX)
            s.paragraph_format.line_spacing = 1.15
            cf = style_char_format(name, self.doc)
            s.font.size = Pt(cf.fontPointSize())
            s.font.name = cf.fontFamilies()[0] if cf.fontFamilies() else BASE_FONT
            c = cf.foreground().color() if cf.foreground().style() != Qt.NoBrush else QColor("black")
            s.font.color.rgb = RGBColor(c.red(), c.green(), c.blue())
            s.font.bold = cf.fontWeight() >= QFont.DemiBold
            s.font.italic = cf.fontItalic()
            if name == "Quote":
                s.paragraph_format.left_indent = s.paragraph_format.right_indent = Pt(36)
            ppr_el = s.element.pPr
            if ppr_el is not None:      # the template's Title has a bottom rule the editor doesn't show
                for b in ppr_el.findall(qn("w:pBdr")):
                    ppr_el.remove(b)

    def _page_setup(self):
        s = self.setup
        sec = self.d.sections[0]
        w, h = s.page_inches()
        sec.orientation = WD_ORIENT.LANDSCAPE if s.landscape else WD_ORIENT.PORTRAIT
        sec.page_width, sec.page_height = Inches(w), Inches(h)
        sec.top_margin, sec.bottom_margin = Inches(s.top), Inches(s.bottom)
        sec.left_margin, sec.right_margin = Inches(s.left), Inches(s.right)
        sec.header_distance = Inches(min(0.5, s.top / 2))
        sec.footer_distance = Inches(min(0.5, s.bottom / 2))
        content_w = w - s.left - s.right
        where, _, side = s.numbers.partition("-")
        for which, text, align in (("header", s.header, s.header_align), ("footer", s.footer, s.footer_align)):
            num = where == which
            if not text.strip() and not num:
                continue
            hf = getattr(sec, which)
            hf.is_linked_to_previous = False
            p = hf.paragraphs[0]
            p.paragraph_format.tab_stops.add_tab_stop(Inches(content_w / 2), WD_TAB_ALIGNMENT.CENTER)
            p.paragraph_format.tab_stops.add_tab_stop(Inches(content_w), WD_TAB_ALIGNMENT.RIGHT)
            slots = {"left": [], "center": [], "right": []}
            if text.strip():
                slots[align if align in slots else "center"].append(("text", text.strip()))
            if num:
                if slots[side]:
                    slots[side].append(("text", " "))
                if s.number_format in ("page", "page_of"):
                    slots[side].append(("text", "Page "))
                slots[side].append(("field", "PAGE"))
                if s.number_format == "page_of":
                    slots[side] += [("text", " of "), ("field", "NUMPAGES")]
            used = [k for k in ("left", "center", "right") if slots[k]]
            last = {"left": 0, "center": 1, "right": 2}[used[-1]]
            for i, k in enumerate(("left", "center", "right")[:last + 1]):
                if i:
                    p.add_run("\t")
                for kind, val in slots[k]:
                    if kind == "text":
                        p.add_run(val)
                    else:
                        X.simple_field(p, val, "1")

    def _props(self):
        props = layout.get_meta(self.doc, "props", {}) or {}
        cp = self.d.core_properties
        cp.title = props.get("title", "") or self.doc.metaInformation(QTextDocument.DocumentTitle) or ""
        cp.author = props.get("author", "")
        cp.subject = props.get("subject", "")
        cp.keywords = props.get("keywords", "")
        cp.last_modified_by = props.get("author", "")
        cp.comments = ""
        now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0, tzinfo=None)
        cp.modified = now
        cp.created = now
        cp.revision = 1
