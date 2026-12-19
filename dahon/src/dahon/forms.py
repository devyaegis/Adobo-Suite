"""Form fields (PyMuPDF's page.widgets()): read a field's type, name, value and options; change its value and redraw
it (text and choice fields are drawn by qpdf's appearance generator; check boxes and radio buttons switch between the
looks they already have)."""
from __future__ import annotations

import re

import pikepdf
from pikepdf import Dictionary, Name

BUTTON, CHECKBOX, COMBOBOX, LISTBOX, RADIOBUTTON, SIGNATURE, TEXT = 1, 2, 3, 4, 5, 6, 7
_TYPE_NAMES = {BUTTON: "Button", CHECKBOX: "CheckBox", COMBOBOX: "ComboBox", LISTBOX: "ListBox",
               RADIOBUTTON: "RadioButton", SIGNATURE: "Signature", TEXT: "Text", 0: "unknown"}


def _inherited(obj, key, acroform=None):
    node, depth = obj, 0
    while node is not None and depth < 32:
        if key in node:
            return node[key]
        node = node.get("/Parent")
        depth += 1
    if acroform is not None and key in acroform:
        return acroform[key]
    return None


def _field(obj):
    """The field a widget belongs to: itself if it has a name, else its parent."""
    if "/T" in obj or obj.get("/Parent") is None:
        return obj
    return obj.Parent


def _full_name(obj) -> str:
    parts, node, depth = [], _field(obj), 0
    while node is not None and depth < 32:
        if "/T" in node:
            parts.append(str(node.T))
        node = node.get("/Parent")
        depth += 1
    return ".".join(reversed(parts))


class Widget:
    """One form field's widget on a page, PyMuPDF-style: change field_value, then update()."""

    def __init__(self, page=None, obj=None):
        if page is None:                                 # Widget(): a new field, filled in, then page.add_widget(w)
            from . import Rect
            self.parent, self._obj, self.xref = None, None, 0
            self.field_type, self.field_type_string, self.field_name, self.field_label = 0, "unknown", "", None
            self.field_value, self.field_flags, self.choice_values = "", 0, None
            self.text_font, self.text_fontsize, self.rect = "Helv", 0.0, Rect()
            return
        self.parent, self._obj = page, obj
        pdf = page.parent._editable().pdf
        self._acro = pdf.Root.get("/AcroForm")
        self.xref = obj.objgen[0]
        from . import Rect
        from .edit import Geometry
        r = [float(v) for v in obj.Rect]
        self.rect = Rect(*Geometry(page._edit_obj()).rect_mu((min(r[0], r[2]), min(r[1], r[3]),
                                                               max(r[0], r[2]), max(r[1], r[3]))))
        ft = str(_inherited(obj, "/FT") or "")
        ff = int(_inherited(obj, "/Ff") or 0)
        self.field_flags = ff
        if ft == "/Tx":
            self.field_type = TEXT
        elif ft == "/Ch":
            self.field_type = COMBOBOX if ff & (1 << 17) else LISTBOX
        elif ft == "/Btn":
            self.field_type = RADIOBUTTON if ff & (1 << 15) else BUTTON if ff & (1 << 16) else CHECKBOX
        elif ft == "/Sig":
            self.field_type = SIGNATURE
        else:
            self.field_type = 0
        self.field_type_string = _TYPE_NAMES[self.field_type]
        self.field_name = _full_name(obj)
        tu = _inherited(obj, "/TU")
        self.field_label = str(tu) if tu is not None else None
        da = str(_inherited(obj, "/DA", self._acro) or "")
        m = re.search(r"/([\w-]+)\s+([\d.]+)\s+Tf", da)
        self.text_font = m.group(1) if m else "Helv"
        self.text_fontsize = float(m.group(2)) if m else 0.0
        opt = _inherited(obj, "/Opt")
        self.choice_values = [(str(o[1]) if isinstance(o, pikepdf.Array) and len(o) > 1 else
                               str(o[0]) if isinstance(o, pikepdf.Array) else str(o)) for o in (opt or [])] or None
        self.field_value = self._value()
        self._start = self.field_value

    def _value(self):
        v = _inherited(self._obj, "/V")
        if self.field_type in (CHECKBOX, RADIOBUTTON):
            if self.field_type == RADIOBUTTON:
                on = self.on_state()
                return on if (v is not None and str(v)[1:] == on) else "Off"
            as_ = self._obj.get("/AS")
            state = str(as_)[1:] if as_ is not None else (str(v)[1:] if isinstance(v, Name) else "Off")
            return state
        if v is None:
            return ""
        if isinstance(v, pikepdf.Array):
            return [str(x) for x in v]
        return str(v)

    def button_states(self) -> dict:
        out = {}
        ap = self._obj.get("/AP")
        for k in ("/N", "/D"):
            d = ap.get(k) if ap is not None else None
            if isinstance(d, Dictionary):
                out[k[1:].lower() if k == "/N" else "down"] = [s[1:] for s in d.keys()]
        return {"normal": out.get("n"), "down": out.get("down")}

    def on_state(self):
        ap = self._obj.get("/AP")
        n = ap.get("/N") if ap is not None else None
        if isinstance(n, Dictionary):
            for k in n.keys():
                if k != "/Off":
                    return k[1:]
        return "Yes" if self.field_type == CHECKBOX else False

    def update(self):
        """Write the field's value and redraw it."""
        doc = self.parent.parent
        pdf = doc._editable().pdf
        field = _field(self._obj)
        val = self.field_value
        if self.field_type == CHECKBOX:
            on = self.on_state() or "Yes"
            state = on if val not in (False, None, "", "Off", 0) else "Off"
            field.V = Name("/" + state)
            if "/V" in self._obj:                        # some writers keep a copy of the value on the widget too
                self._obj.V = Name("/" + state)
            self._obj.AS = Name("/" + state)
        elif self.field_type == RADIOBUTTON:
            on = self.on_state() or "Yes"
            state = on if val not in (False, None, "", "Off", 0) else "Off"
            group = field if "/Kids" in field else (field.get("/Parent") or field)
            group.V = Name("/" + state)
            for kid in (group.get("/Kids") or [self._obj]):
                ap = kid.get("/AP")
                n = ap.get("/N") if ap is not None else None
                states = [k[1:] for k in n.keys()] if isinstance(n, Dictionary) else []
                kid.AS = Name("/" + state) if state in states else Name.Off
                if "/V" in kid:
                    kid.V = Name("/" + state)
        elif self.field_type in (TEXT, COMBOBOX, LISTBOX):
            field.V = pikepdf.Array([pikepdf.String(str(v)) for v in val]) if isinstance(val, (list, tuple)) \
                else pikepdf.String("" if val is None else str(val))
            if "/AP" in self._obj:
                del self._obj["/AP"]
            acro = pdf.Root.get("/AcroForm")
            if acro is not None:
                # qpdf's pass redraws every text and choice field, and resets check boxes and radio buttons to
                # what it reads from their values: their states are kept as they are
                states = [(w, w.get("/AS"), _field(w), _field(w).get("/V")) for w in _all_widgets(pdf) if "/AS" in w]
                acro.NeedAppearances = True
                try:
                    pdf.generate_appearance_streams()
                finally:
                    if "/NeedAppearances" in acro:
                        del acro["/NeedAppearances"]
                    for w, s, f, v in states:
                        w.AS = s
                        if v is not None:
                            f.V = v
        doc._edited()
        self._start = val


def _all_widgets(pdf):
    for p in pdf.pages:
        for a in (p.obj.get("/Annots") or []):
            if isinstance(a, Dictionary) and str(a.get("/Subtype", "")) == "/Widget":
                yield a


def widgets(page, types=None):
    from .edit import annots_array
    arr = annots_array(page.parent._editable().pdf, page._edit_obj())
    for a in list(arr or []):
        if not isinstance(a, Dictionary) or str(a.get("/Subtype", "")) != "/Widget":
            continue
        w = Widget(page, a)
        if types is None or w.field_type in types:
            yield w


_FT = {TEXT: "/Tx", CHECKBOX: "/Btn", RADIOBUTTON: "/Btn", BUTTON: "/Btn", COMBOBOX: "/Ch", LISTBOX: "/Ch",
       SIGNATURE: "/Sig"}


def add_widget(page, w: Widget) -> Widget:
    """Put a new form field on the page (PyMuPDF's page.add_widget): text, check box, combo / list box."""
    from pikepdf import Array, String
    from .edit import Geometry, annots_array
    doc = page.parent
    pdf = doc._editable().pdf
    obj = page._edit_obj()
    g = Geometry(obj)
    r = g.rect_pdf(w.rect)
    rect = [min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])]
    size = w.text_fontsize or 0
    ff = int(w.field_flags or 0)
    if w.field_type == COMBOBOX:
        ff |= 1 << 17
    elif w.field_type == RADIOBUTTON:
        ff |= 1 << 15
    d = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array(rect), F=4, P=obj,
                   FT=Name(_FT.get(w.field_type, "/Tx")), T=String(w.field_name or f"field{len(rect)}"),
                   DA=String(f"0 0 0 rg /Helv {size:g} Tf"), Ff=ff)
    if w.field_label:
        d.TU = String(w.field_label)
    if w.choice_values:
        d.Opt = Array([String(str(c)) for c in w.choice_values])
    ref = pdf.make_indirect(d)
    if w.field_type in (CHECKBOX, RADIOBUTTON):
        wdt, hgt = rect[2] - rect[0], rect[3] - rect[1]
        k = min(wdt, hgt) * 0.8
        zadb = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.ZapfDingbats))

        def look(on):
            body = (f"q BT /ZaDb {k:g} Tf 0 g {wdt * 0.15:g} {hgt * 0.2:g} Td (4) Tj ET Q" if on else "")
            st = pikepdf.Stream(pdf, body.encode())
            st.Type, st.Subtype, st.BBox = Name.XObject, Name.Form, Array([0, 0, wdt, hgt])
            st.Resources = Dictionary(Font=Dictionary(ZaDb=zadb))
            return pdf.make_indirect(st)
        ref.AP = Dictionary(N=Dictionary(Yes=look(True), Off=look(False)))
        on = w.field_value not in (False, None, "", "Off", 0)
        ref.AS = Name.Yes if on else Name.Off
        ref.V = Name.Yes if on else Name.Off
    else:
        val = w.field_value
        ref.V = String("" if val is None else str(val))
    annots_array(pdf, obj, make=True).append(ref)
    from .pages import _acroform
    acro = _acroform(pdf)
    acro.Fields.append(ref)
    dr = acro.get("/DR")
    if dr is None:
        dr = acro.DR = Dictionary()
    fonts = dr.get("/Font")
    if fonts is None:
        fonts = dr.Font = Dictionary()
    if "/Helv" not in fonts:
        fonts.Helv = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                                  Encoding=Name.WinAnsiEncoding))
    if "/DA" not in acro:
        acro.DA = String("0 0 0 rg /Helv 0 Tf")
    doc._edited()
    made = Widget(page, ref)
    if w.field_type in (TEXT, COMBOBOX, LISTBOX):
        made.update()                                    # draws the value
    return made
