"""MainWindow's style bar: colour, width, opacity and font controls for the tool or selected object."""
from __future__ import annotations

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QSpinBox, QToolBar, QToolButton

from . import fonts
from .dialogs import ColorButton
from .app_common import TOOL_STYLE


class StyleBarMixin:
    """The style bar and its sync with the view."""

    # ================= style bar (Preview-like inspector) =================
    def _rgb_setting(self, key, default):
        v = self.settings.value(key, default)
        if v in (None, "none", "", []):
            return None
        try:
            return tuple(float(x) for x in v)
        except (TypeError, ValueError):
            return default

    def _build_stylebar(self):
        """The style of what is being made or is selected. Hidden while reading: it shows for a tool that makes styled
        items, a selected annotation or text being typed, with only the controls that apply."""
        self.addToolBarBreak()
        sb = QToolBar("Style")
        sb.setObjectName("style")
        sb.setMovable(False)
        sb.setFloatable(False)
        sb.setIconSize(QSize(20, 20))
        sb.toggleViewAction().setVisible(False)
        self.addToolBar(sb)
        self.style_label = QLabel()
        self.style_label.setObjectName("styleLabel")
        self.style_label.setMinimumWidth(120)
        sb.addWidget(self.style_label)
        self.c_stroke = ColorButton(self._rgb_setting("pen", (0.9, 0.1, 0.1)), tip="Line / border colour")
        self.c_fill = ColorButton(self._rgb_setting("fill", None), allow_none=True, tip="Fill colour")
        self.s_width = QDoubleSpinBox()
        self.s_width.setRange(0.5, 20)
        self.s_width.setSingleStep(0.5)
        self.s_width.setSuffix(" pt")
        self.s_width.setDecimals(1)
        self.s_width.setValue(float(self.settings.value("width", 2)))
        self.c_text = ColorButton(self._rgb_setting("textcolor", (0, 0, 0)), tip="Text colour")
        self.f_font = QComboBox()
        self.f_font.setEditable(True)
        self.f_font.setInsertPolicy(QComboBox.NoInsert)
        self.f_font.setMinimumContentsLength(14)
        self.f_font.setMaxVisibleItems(24)
        self.f_font.setToolTip("Font. Text boxes use Helvetica, Times, Courier or Charis.\n"
                               "Edit Text can use any font installed on this computer.")
        self.f_font.addItem(fonts.ORIGINAL, fonts.ORIGINAL)
        for name in fonts.BUILTIN:
            self.f_font.addItem(name, name)
        self.f_font.insertSeparator(self.f_font.count())
        for fam in fonts.families():
            self.f_font.addItem(fam, fam)
        self.f_font.lineEdit().setPlaceholderText("Font")
        start_font = self.settings.value("font", "Helvetica")
        self._set_font_combo(start_font if self.f_font.findData(start_font) >= 0 else "Helvetica")
        self.b_bold = QToolButton()
        self.b_bold.setText("B")
        self.b_bold.setCheckable(True)
        self.b_bold.setToolTip("Bold")
        self.b_bold.setObjectName("boldBtn")
        self.b_bold.setAccessibleName("Bold")
        self.b_bold.setChecked(self.settings.value("bold", "false") in (True, "true"))
        self.b_italic = QToolButton()
        self.b_italic.setText("I")
        self.b_italic.setCheckable(True)
        self.b_italic.setToolTip("Italic")
        self.b_italic.setObjectName("italicBtn")
        self.b_italic.setAccessibleName("Italic")
        self.b_italic.setChecked(self.settings.value("italic", "false") in (True, "true"))
        self.s_size = QSpinBox()
        self.s_size.setRange(5, 144)
        self.s_size.setSuffix(" pt")
        self.s_size.setValue(int(float(self.settings.value("fontsize", 14))))
        self.c_marker = ColorButton(self._rgb_setting("hl", (1.0, 0.85, 0.1)), tip="Highlighter colour")
        self.s_opacity = QSpinBox()
        self.s_opacity.setRange(10, 100)
        self.s_opacity.setSingleStep(10)
        self.s_opacity.setSuffix(" %")
        self.s_opacity.setValue(self._tool_opacity(self._current_tool()))
        for w in (self.s_width, self.s_size, self.s_opacity):
            w.setMaximumWidth(84)
        self.style_widgets = {}
        self.style_actions = {}       # key -> toolbar actions of its label and control (to show only what applies)
        self.f_font.setAccessibleName("Font")
        self.s_size.setAccessibleName("Font size")
        self.s_width.setAccessibleName("Line width")
        self.s_opacity.setAccessibleName("Opacity")
        layout = (("Line", "stroke", self.c_stroke), ("Fill", "fill", self.c_fill),
                  ("Width", "width", self.s_width),
                  ("Font", "font", self.f_font), ("", "bold", self.b_bold), ("", "italic", self.b_italic),
                  ("Size", "size", self.s_size), ("", "text", self.c_text),
                  ("Marker", "marker", self.c_marker), ("Opacity", "opacity", self.s_opacity))
        for label, key, w in layout:
            lab = QLabel(label)
            lab.setObjectName("styleField")
            acts = []
            if label:                 # B, I and the text colour sit right next to the font
                acts.append(sb.addWidget(lab))
            acts.append(sb.addWidget(w))
            self.style_widgets[key] = (lab, w)
            self.style_actions[key] = acts
            if isinstance(w, ColorButton):
                w.changed.connect(lambda k=key: self._style_changed(k))
            elif isinstance(w, QToolButton):
                w.toggled.connect(lambda _=False, k=key: self._style_changed(k))
            elif isinstance(w, QComboBox):
                w.activated.connect(lambda _=0, k=key: self._style_changed(k))
            else:
                w.valueChanged.connect(lambda _=None, k=key: self._style_changed(k))
        self._obj_sep = sb.addSeparator()
        self.a_dup = self.act("Duplicate", lambda: self.view() and self.view().duplicate_selected(), None,
                              "Duplicate selected object (Ctrl+D)", icon="duplicate")
        self.a_del_obj = self.act("Delete", lambda: self.view() and self.view().delete_selected_annot(), None,
                                  "Delete selected object (Del)", icon="delete")
        sb.addActions([self.a_dup, self.a_del_obj])
        sb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        for a in (self.a_dup, self.a_del_obj):
            sb.widgetForAction(a).setAccessibleName(a.text())
        self.style_bar = sb
        from .view import InlineEditor
        InlineEditor.keep_alive = lambda w: w is self.style_bar or self.style_bar.isAncestorOf(w)
        InlineEditor.on_style_key = self._editor_style_key
        self.s_size.setKeyboardTracking(False)   # a typed size applies on Enter, not at every digit
        self._push_defaults()
        self._show_style(None)

    def _set_font_combo(self, name):
        idx = self.f_font.findData(name)
        if idx < 0:
            idx = self.f_font.findData("Helvetica")
        self.f_font.setCurrentIndex(idx)

    def _font_value(self):
        idx = self.f_font.findText(self.f_font.currentText())
        return self.f_font.itemData(idx) if idx >= 0 else "Helvetica"

    def _style_value(self, key):
        if key == "font":
            return self._font_value()
        if key == "bold":
            return self.b_bold.isChecked()
        if key == "italic":
            return self.b_italic.isChecked()
        return {"stroke": self.c_stroke.rgb, "fill": self.c_fill.rgb, "width": self.s_width.value(),
                "text": self.c_text.rgb, "size": float(self.s_size.value()), "marker": self.c_marker.rgb,
                "opacity": self.s_opacity.value() / 100}[key]

    def _style_changed(self, key):
        v = self.view()
        val = self._style_value(key)
        text_keys = {"font": "font", "bold": "bold", "italic": "italic", "size": "size", "text": "color"}
        if v and v.editor is not None:
            if key in text_keys:
                typing_box = bool(v.editor.spec) and "base14" not in v.editor.spec
                if key == "font" and typing_box and not fonts.is_builtin(val):
                    self.statusBar().showMessage(f"Text boxes can't embed {val}; using "
                                                 f"{fonts.nearest_builtin(val)}. Edit Text can use any font.", 7000)
                    val = fonts.nearest_builtin(val)
                    self.f_font.blockSignals(True)
                    self._set_font_combo(val)
                    self.f_font.blockSignals(False)
                v.editor_set(**{text_keys[key]: val})
                # back to the text, so typing goes on in the box (spin arrows keep working without focus)
                QTimer.singleShot(0, lambda: v.editor and v.editor.setFocus())
            return
        if v and v.sel and (v.sel.get("info") or {}).get("is_text") and key in ("font", "bold", "italic"):
            if key == "font" and not fonts.is_builtin(val):
                self.statusBar().showMessage(f"Text boxes can't embed {val}; using {fonts.nearest_builtin(val)}. "
                                             "Use Edit Text to write with any installed font.", 7000)
                val = fonts.nearest_builtin(val)
            v.restyle_text_selected(**{key: val})
            return
        if key in ("font", "bold", "italic") and not (v and v.sel):
            self.settings.setValue(key, val)
            self._push_defaults()
            return
        if v and v.sel:
            inf = v.sel.get("info") or {}
            kw = {"stroke": {"stroke": val}, "fill": {"fill": val}, "width": {"width": val},
                  "text": {"text_color": val}, "size": {"fontsize": val},
                  "marker": {"stroke": val}, "opacity": {"opacity": val}}[key]
            if inf.get("is_text") and key == "stroke":
                return
            try:
                v.restyle_selected(**kw)
            except Exception as ex:  # noqa: BLE001
                self.statusBar().showMessage(f"Can't change that on this object ({ex})", 5000)
            return
        # nothing selected: these become the defaults for new objects
        store = {"stroke": "pen", "fill": "fill", "width": "width", "text": "textcolor", "size": "fontsize",
                 "marker": "hl", "opacity": f"opacity_{self._current_tool()}"}[key]   # each tool its own opacity
        sv = self.s_opacity.value() if key == "opacity" else val
        self.settings.setValue(store, "none" if sv is None else (list(sv) if isinstance(sv, tuple) else sv))
        self._push_defaults()

    def _tool_opacity(self, tool) -> int:
        """A tool's default opacity (%). Each tool keeps its own; until set, text markup keeps the one setting
        older versions shared by every tool, and everything else is fully opaque."""
        v = self.settings.value(f"opacity_{tool}")
        if v is None:
            v = self.settings.value("opacity", 100) if tool in ("highlight", "underline", "strike", "squiggly") else 100
        try:
            return max(10, min(100, int(float(v))))
        except (TypeError, ValueError):
            return 100

    def _sync_tool_opacity(self):
        """The current tool's own opacity becomes the default for new objects."""
        self.s_opacity.blockSignals(True)
        self.s_opacity.setValue(self._tool_opacity(self._current_tool()))
        self.s_opacity.blockSignals(False)
        self._push_defaults()

    def _editor_style_key(self, action):
        """Ctrl+B / Ctrl+I / Ctrl+] / Ctrl+[ in a text box being typed: through the bar, so it shows the change."""
        if action == "bold":
            self.b_bold.toggle()
        elif action == "italic":
            self.b_italic.toggle()
        else:
            self.s_size.stepBy(1 if action == "bigger" else -1)

    def _push_defaults(self):
        st = {"stroke": self.c_stroke.rgb or (0, 0, 0), "fill": self.c_fill.rgb, "width": self.s_width.value(),
              "opacity": self.s_opacity.value() / 100, "fontsize": float(self.s_size.value()),
              "text_color": self.c_text.rgb or (0, 0, 0), "highlight": self.c_marker.rgb or (1, 0.85, 0.1),
              "font": self._font_value(), "bold": self.b_bold.isChecked(), "italic": self.b_italic.isChecked()}
        self._defaults = st
        for i in range(self.tabs.count()):
            self.tabs.widget(i).view.style.update(st)

    def _show_style(self, info):
        """Show the selected object's style in the bar (or the defaults when nothing is selected)."""
        ctrls = [w for _, w in self.style_widgets.values()]
        for w in ctrls:
            w.blockSignals(True)
        try:
            if info is None:
                d = self._defaults
                self.c_stroke.set_rgb(d["stroke"])
                self.c_fill.set_rgb(d["fill"])
                self.s_width.setValue(d["width"])
                self.c_text.set_rgb(d["text_color"])
                self.s_size.setValue(int(d["fontsize"]))
                self.c_marker.set_rgb(d["highlight"])
                self.s_opacity.setValue(int(round(d["opacity"] * 100)))
                self._set_font_combo(d["font"])
                self.b_bold.setChecked(d["bold"])
                self.b_italic.setChecked(d["italic"])
                name, keys = TOOL_STYLE.get(self._current_tool(), ("New items", tuple(self.style_widgets)))
                self.style_label.setText(f"New {name.lower()}" if name != "New items" else name)
                enabled = {k: k in keys for k in self.style_widgets}
                self.a_dup.setEnabled(False)
                self.a_del_obj.setEnabled(False)
            else:
                markup = info["type"] in (pymupdf.PDF_ANNOT_HIGHLIGHT, pymupdf.PDF_ANNOT_UNDERLINE,
                                          pymupdf.PDF_ANNOT_STRIKE_OUT, pymupdf.PDF_ANNOT_SQUIGGLY)
                stamp = info["type"] == pymupdf.PDF_ANNOT_STAMP
                is_text = info["is_text"]
                names = {"Square": "Rectangle", "Circle": "Ellipse", "FreeText": "Text box", "Text": "Note",
                         "Stamp": "Image", "Ink": "Drawing", "StrikeOut": "Strikethrough"}
                self.style_label.setText(f"{names.get(info['name'], info['name'])} selected")
                if info.get("stroke"):
                    (self.c_marker if markup else self.c_stroke).set_rgb(info["stroke"])
                self.c_fill.set_rgb(info.get("fill"))
                self.s_width.setValue(info.get("width") or 1)
                self.s_opacity.setValue(int(round((info.get("opacity") or 1) * 100)))
                if is_text:
                    self.c_text.set_rgb(info.get("text_color"))
                    self.s_size.setValue(int(round(info.get("fontsize") or 12)))
                    self._set_font_combo(info.get("font", "Helvetica"))
                    self.b_bold.setChecked(bool(info.get("bold")))
                    self.b_italic.setChecked(bool(info.get("italic")))
                enabled = {"stroke": not (markup or stamp or is_text), "fill": info["fillable"],
                           "width": not (markup or stamp or is_text or info["type"] == pymupdf.PDF_ANNOT_TEXT),
                           "text": is_text, "size": is_text, "marker": markup, "opacity": True,
                           "font": is_text, "bold": is_text, "italic": is_text}
                self.a_dup.setEnabled(True)
                self.a_del_obj.setEnabled(True)
            for k, (lab, w) in self.style_widgets.items():
                lab.setEnabled(enabled[k])
                w.setEnabled(enabled[k])
            self._fit_style_bar(enabled, selected=info is not None)
        finally:
            for w in ctrls:
                w.blockSignals(False)

    def _fit_style_bar(self, enabled: dict, selected: bool = False, typing: bool = False):
        """Show the style bar only when it has something to style, with only the controls that apply."""
        for k, acts in self.style_actions.items():
            for a in acts:
                a.setVisible(enabled[k])
        for a in (self._obj_sep, self.a_dup, self.a_del_obj):
            a.setVisible(selected)
        self.style_bar.setVisible(selected or typing or self._current_tool() in TOOL_STYLE)

    def _show_editor_style(self, spec):
        """While typing on the page, the style bar edits the text being typed."""
        ctrls = [w for _, w in self.style_widgets.values()]
        for w in ctrls:
            w.blockSignals(True)
        try:
            self._set_font_combo(spec.get("font") or fonts.ORIGINAL)
            self.b_bold.setChecked(bool(spec.get("bold")))
            self.b_italic.setChecked(bool(spec.get("italic")))
            self.s_size.setValue(int(round(spec.get("size") or 12)))
            self.c_text.set_rgb(spec.get("color") or (0, 0, 0))
            self.style_label.setText("Editing page text" if "base14" in spec else "Typing")
            enabled = {}
            for k, (lab, w) in self.style_widgets.items():
                enabled[k] = on = k in ("font", "bold", "italic", "size", "text")
                lab.setEnabled(on)
                w.setEnabled(on)
            self.a_dup.setEnabled(False)
            self.a_del_obj.setEnabled(False)
            self._fit_style_bar(enabled, typing=True)
        finally:
            for w in ctrls:
                w.blockSignals(False)
