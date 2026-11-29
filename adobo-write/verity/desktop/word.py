"""Word-processor commands for the main window (Home, Insert, Layout, References, Review, View, File).

Mixed into MainWindow next to ResearchMixin; it builds its own actions (`_build_word_actions`) and wiring
(`_wire_word`). Research features (citations, review anchors, sources, Gisa, Markdown mode) live elsewhere.
"""
from __future__ import annotations

import os
import re
import uuid

from PySide6.QtCore import QByteArray, QEvent, QObject, Qt, QTimer, QUrl
from PySide6.QtGui import (QActionGroup, QColor, QImage, QKeySequence, QTextBlockFormat, QTextCharFormat, QTextCursor,
                           QTextDocument, QTextFormat, QTextImageFormat, QTextLength)
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QMenu, QMessageBox, QSizePolicy, QSlider, QToolButton,
                               QWidget)

from . import comments as cm
from . import dialogs, docio, icons, layout, notes, outline, spell, tables
from .recovery import INTERVAL_MS, Recovery

APP = "Adobo Write"
SPACINGS = (1.0, 1.15, 1.5, 2.0, 2.5, 3.0)
SIZES = (8, 9, 10, 10.5, 11, 12, 14, 16, 18, 20, 22, 24, 26, 28, 36, 48, 72)
IMAGE_FILTER = "Pictures (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tif *.tiff);;All files (*)"


def count_words(text: str) -> int:
    """Words as Word counts them: runs of non-space characters."""
    return len(re.findall(r"[^\s￼  ]+", text))


class _PainterFilter(QObject):
    """Format painter: the next selection made with the mouse takes the copied formatting."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, e):
        if e.type() == QEvent.MouseButtonRelease and self.win._painter_fmt is not None:
            QTimer.singleShot(0, self.win._apply_painter)
        elif e.type() == QEvent.KeyPress and e.key() == Qt.Key_Escape and self.win._painter_fmt is not None:
            self.win._end_painter()
            return True
        return False


class WordMixin:
    # ================================================================ actions
    def _build_word_actions(self):
        e = self.editor
        A = self._act

        def editor_scoped(a, *keys):
            """Shortcuts that only act while the page has focus (the PDF pane keeps its own Ctrl+C etc.)."""
            self.removeAction(a)
            e.addAction(a)
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            if keys:
                a.setShortcuts([QKeySequence(k) for k in keys])
            return a

        # ---- File
        self.a_print = A("Print…", self.print_document, QKeySequence.Print, ic=None)
        self.a_preview = A("Print preview", self.print_preview, "Ctrl+F2")
        self.a_page_setup = A("Page setup…", self.page_setup_dialog, tip="Margins, paper size and orientation")
        self.a_props = A("Properties…", self.properties_dialog, tip="Title, author and subject saved in the file")
        # ---- clipboard (the editor handles the keys itself; the tooltips name them)
        self.a_cut = A("Cut", e.cut, tip="Cut (Ctrl+X)")
        self.a_copy = A("Copy", e.copy, tip="Copy (Ctrl+C)")
        self.a_paste = A("Paste", e.paste, tip="Paste (Ctrl+V)")
        self.a_paste_plain = editor_scoped(A("Paste as plain text", e.paste_plain, "Ctrl+Shift+V",
                                             tip="Paste text only, matching the surrounding formatting "
                                                 "(Ctrl+Shift+V)"), "Ctrl+Shift+V")
        self.a_select_all = A("Select all", e.selectAll, tip="Select all (Ctrl+A)")
        self.a_painter = A("Format painter", self.start_painter, checkable=True,
                           tip="Format painter: copy the formatting at the cursor, then select text to apply it "
                               "(Esc cancels)")
        self.a_replace = A("Replace…", lambda: self.find_dialog(replace=True), "Ctrl+H")
        # ---- font
        self.a_grow = A("Grow font", lambda: self.step_font(1), "Ctrl+Shift+>",
                        tip="Increase font size (Ctrl+Shift+> or Ctrl+])")
        self.a_grow.setShortcuts([QKeySequence("Ctrl+Shift+>"), QKeySequence("Ctrl+>"), QKeySequence("Ctrl+]")])
        self.a_shrink = A("Shrink font", lambda: self.step_font(-1), "Ctrl+Shift+<",
                          tip="Decrease font size (Ctrl+Shift+< or Ctrl+[)")
        self.a_shrink.setShortcuts([QKeySequence("Ctrl+Shift+<"), QKeySequence("Ctrl+<"), QKeySequence("Ctrl+[")])
        self.case_actions = [A(t, lambda _=False, k=k: self.change_case(k)) for t, k in
                             (("Sentence case.", "sentence"), ("lowercase", "lower"), ("UPPERCASE", "upper"),
                              ("Capitalize Each Word", "title"), ("tOGGLE cASE", "toggle"))]
        self.a_case_cycle = A("Change case", lambda: self.change_case("cycle"), "Shift+F3")
        self._text_color, self._mark_color = QColor("#c00000"), QColor("#ffff00")
        self.a_color.setText("Font colour")
        self.a_color.triggered.disconnect()
        self.a_color.triggered.connect(lambda: self.set_text_color(self._text_color))
        self.a_color.setToolTip("Font colour (click the arrow for more colours)")
        self.a_mark.setText("Highlight")
        self.a_mark.triggered.disconnect()
        self.a_mark.triggered.connect(lambda: self.set_mark_color(self._mark_color))
        self.a_mark.setToolTip("Text highlight colour (click the arrow for more colours)")
        # ---- paragraph
        self.spacing_actions = []
        grp = QActionGroup(self)
        for v in SPACINGS:
            a = A(f"{v:.2f}".rstrip("0").rstrip(".") if v != 1.15 else "1.15",
                  lambda _=False, v=v: self.set_line_spacing(v), checkable=True)
            grp.addAction(a)
            self.spacing_actions.append(a)
        self.spacing_actions[0].setShortcut(QKeySequence("Ctrl+1"))
        self.spacing_actions[2].setShortcut(QKeySequence("Ctrl+5"))
        self.spacing_actions[3].setShortcut(QKeySequence("Ctrl+2"))
        for a in self.spacing_actions:
            k = a.shortcut().toString(QKeySequence.NativeText)
            a.setToolTip(f"Line spacing {a.text()}" + (f" ({k})" if k else ""))
        self.a_space_before = A("Add space before paragraph", lambda: self.toggle_space("before"))
        self.a_space_after = A("Remove space after paragraph", lambda: self.toggle_space("after"))
        self.a_paragraph = A("Paragraph…", self.paragraph_dialog, tip="Indents, spacing, line spacing and alignment")
        self.a_pilcrow = A("Show ¶", self.toggle_formatting_marks, "Ctrl+Shift+8", True,
                           tip="Show paragraph marks and other hidden formatting symbols (Ctrl+Shift+8)")
        self.a_pilcrow.setShortcuts([QKeySequence("Ctrl+Shift+8"), QKeySequence("Ctrl+*")])
        self.a_pilcrow_view = self.a_pilcrow
        self.style_shortcuts = [A(n, lambda _=False, n=n: self.apply_style(n), k) for n, k in
                                (("Normal", "Ctrl+Shift+N"), ("Heading 1", "Ctrl+Alt+1"),
                                 ("Heading 2", "Ctrl+Alt+2"), ("Heading 3", "Ctrl+Alt+3"))]
        # ---- insert
        self.a_picture = A("Picture", self.insert_picture, tip="Insert a picture from a file")
        self.a_page_break = A("Page break", self.insert_page_break, "Ctrl+Return",
                              tip="Start the next text on a new page (Ctrl+Enter)")
        self.a_page_break.setShortcuts([QKeySequence("Ctrl+Return"), QKeySequence("Ctrl+Enter")])
        self.a_hr = A("Horizontal line", self.insert_hr)
        self.a_link = A("Link", self.edit_hyperlink, "Ctrl+K", tip="Insert or edit a hyperlink (Ctrl+K)")
        self.a_date = A("Date", lambda: self.insert_text(dialogs.date_formats()[0]), "Alt+Shift+D",
                        tip="Insert today's date (Alt+Shift+D)")
        self.a_date_dialog = A("Date and time…", self.date_dialog)
        self.a_header_footer = A("Header && footer", self.header_footer_dialog,
                                 tip="Header, footer and page numbers on every page")
        self.a_footnote = A("Footnote", self.insert_footnote, "Ctrl+Alt+F",
                            tip="Insert a footnote at the cursor (Ctrl+Alt+F)")
        self.a_comment = A("Comment", self.new_comment, "Ctrl+Alt+M",
                           tip="Comment on the selected text (Ctrl+Alt+M)")
        # ---- references
        self.a_toc = A("Insert table of contents", self.insert_toc,
                       tip="A table of contents built from your headings, at the cursor")
        self.a_toc_update = A("Update table", self.insert_toc, tip="Refresh the headings and page numbers")
        self.a_toc_remove = A("Remove table of contents", self.remove_toc)
        # ---- review
        self.a_word_count = A("Word count", self.word_count_dialog, "Ctrl+Shift+G")
        self.a_spell = A("Spelling", self.toggle_spell, None, True,
                         tip="Underline misspelled words as you type; right-click one for suggestions"
                         if spell.AVAILABLE else spell.INSTALL_HINT)
        self.a_comment_delete = A("Delete comment", self.delete_comment)
        self.a_comment_prev = A("Previous comment", lambda: self.step_comment(-1))
        self.a_comment_next = A("Next comment", lambda: self.step_comment(1))
        self.a_show_comments = A("Comments pane", self.show_comments, tip="Show all comments in the side pane")
        # ---- view
        self.view_group = QActionGroup(self)
        self.a_print_layout = A("Print layout", lambda: self.set_view(True), None, True,
                                tip="Pages as they print, with margins, headers and footers")
        self.a_web_layout = A("Continuous", lambda: self.set_view(False), None, True,
                              tip="One continuous page, without page gaps (Word's Web/Draft view)")
        self.view_group.addAction(self.a_print_layout)
        self.view_group.addAction(self.a_web_layout)
        self.a_nav = A("Navigation", self.toggle_nav, None, True, tip="Headings outline: click one to go there")
        self.a_zoom_in = A("Zoom in", lambda: e.set_zoom(e.zoom * 1.1), "Ctrl+Alt+=",
                           tip="Zoom in (Ctrl+Alt+= or Ctrl+mouse wheel)")
        self.a_zoom_out = A("Zoom out", lambda: e.set_zoom(e.zoom / 1.1), "Ctrl+Alt+-",
                            tip="Zoom out (Ctrl+Alt+- or Ctrl+mouse wheel)")
        self.a_zoom_100 = A("100%", lambda: e.set_zoom(1.0), "Ctrl+0", tip="Zoom to 100% (Ctrl+0)")
        self.a_page_width = A("Page width", e.zoom_to_width)
        self.a_one_page = A("One page", e.zoom_one_page)
        self.a_focus = A("Focus", self.toggle_focus, "F11", True,
                         tip="Focus mode: just the page, full screen (F11; Esc leaves)")
        self.a_focus_exit = A("Leave focus mode", lambda: self.a_focus.isChecked() and self.a_focus.trigger(),
                              "Esc")
        self.a_focus_exit.setEnabled(False)

        ic = {self.a_cut: "cut", self.a_copy: "copy", self.a_paste: "paste",
              self.a_paste_plain: "paste_text", self.a_painter: "painter", self.a_undo: "undo", self.a_redo: "redo",
              self.a_grow: "grow", self.a_shrink: "shrink", self.a_color: "color", self.a_mark: "highlight",
              self.a_clear: "clear", self.a_left: "align_left", self.a_center: "align_center",
              self.a_right: "align_right", self.a_just: "align_justify", self.a_bullets: "bullets",
              self.a_numbers: "numbers", self.a_indent: "indent", self.a_outdent: "outdent",
              self.a_pilcrow: "pilcrow", self.a_find: "find", self.a_replace: "find",
              self.a_select_all: "select_all", self.a_paragraph: "paragraph", self.a_picture: "image",
              self.a_page_break: "page_break", self.a_hr: "hr", self.a_link: "link", self.a_date: "date",
              self.a_header_footer: "header", self.a_footnote: "footnote", self.a_comment: "comment",
              self.a_toc: "toc", self.a_toc_update: "toc", self.a_word_count: "word_count", self.a_spell: "spell",
              self.a_comment_delete: "comment_delete", self.a_comment_prev: "comment_prev",
              self.a_comment_next: "comment_next", self.a_show_comments: "comment",
              self.a_print_layout: "print_layout", self.a_web_layout: "web_layout", self.a_nav: "nav",
              self.a_zoom_in: "zoom_in", self.a_zoom_out: "zoom_out", self.a_zoom_100: "zoom_100",
              self.a_page_width: "page_width", self.a_one_page: "one_page", self.a_focus: "focus",
              self.a_print: "print", self.a_preview: "preview", self.a_page_setup: "margins",
              self.a_props: "properties", self.a_check: "check", self.a_next: "next", self.a_prev: "prev",
              self.a_marks: "marks", self.a_cite: "cite", self.a_quote: "quote_pdf", self.a_bib: "bibliography",
              self.a_convert: "convert", self.a_addpdf: "pdfs", self.a_addfolder: "folder", self.a_notes: "notes",
              self.a_crit: "ai", self.a_aisup: "support", self.a_save: "save"}
        for a, name in ic.items():
            a.setIcon(icons.get(name))
        self.a_check.setText("Check document")

    def _wire_word(self):
        e = self.editor
        doc = e.document()
        self.rich_only += [self.a_painter, self.a_grow, self.a_shrink, self.style_box, self.a_paragraph,
                           *self.spacing_actions, self.a_space_before, self.a_space_after, self.a_picture,
                           self.a_page_break, self.a_hr, self.a_footnote, self.a_comment, self.a_comment_delete,
                           self.a_toc, self.a_toc_update, self.a_toc_remove, self.a_spell, self.color_btn,
                           self.mark_btn]
        self._painter_fmt = None
        self._painter_filter = _PainterFilter(self)
        e.viewport().installEventFilter(self._painter_filter)
        e.installEventFilter(self._painter_filter)
        e.context_hooks += [tables.context_hook(e), self._image_hook, self._link_hook, self._comment_hook,
                            self._spell_hook]
        e.link_activated.connect(self._follow_link)
        e.image_inserter = self.insert_image_data
        e.comment_text = self._comment_tip
        e.comment_clicked.connect(self._comment_clicked)
        e.zoom_changed.connect(self._zoom_changed)
        e.page_changed.connect(self._page_changed)
        self.a_print_layout.setChecked(True)
        self.a_marks.setIcon(icons.get("marks"))
        # status bar: page · words · mode · zoom
        self.page_label = QLabel("")
        self.statusBar().insertPermanentWidget(0, self.page_label)
        self.zoom_widget = self._zoom_widget()
        self.statusBar().addPermanentWidget(self.zoom_widget)
        # side panes
        self.comments_panel = cm.CommentsPanel()
        self.right.addTab(self.comments_panel, "Comments")
        self.comments_panel.activated.connect(self.select_comment)
        self.comments_panel.new_requested.connect(self.new_comment)
        self.comments_panel.edit_requested.connect(self.edit_comment)
        self.comments_panel.delete_requested.connect(self.delete_comment)
        self.nav = outline.NavigationPane()
        self.nav.jump.connect(self._jump_block)
        self.nav.hide()
        self.split.insertWidget(0, self.nav)
        self.split.setStretchFactor(0, 0)
        # timers: comments/nav refresh, footnote numbering, autosave
        self._outline_timer = QTimer(self, singleShot=True, interval=400, timeout=self._refresh_side)
        self._notes_timer = QTimer(self, singleShot=True, interval=500, timeout=self._renumber_notes)
        doc.contentsChanged.connect(self._outline_timer.start)
        doc.contentsChanged.connect(self._notes_timer.start)
        e.cursorPositionChanged.connect(lambda: self.nav.isVisible() and self.nav.select_current(
            e.textCursor().blockNumber()))
        self.recovery = Recovery()
        self.autosave_timer = QTimer(self, interval=INTERVAL_MS, timeout=self.autosave)
        self.autosave_timer.start()
        # spelling
        self.speller = None
        self.spell_hl = None
        if not spell.AVAILABLE:
            self.a_spell.setEnabled(False)
        elif self.settings.value("spell", "true") == "true":
            self.a_spell.setChecked(True)
            self.toggle_spell(True)
        self._zoom_changed(e.zoom)

    def _balance_panes(self):
        """On smaller screens give the page more room than the side panes' default widths."""
        w = self.split.width()
        sizes = self.split.sizes()
        if w < 1500 and len(sizes) == 4:
            left, right = max(260, int(w * 0.2)), max(320, int(w * 0.25))
            self.split.setSizes([sizes[0], left, max(480, w - left - right - sizes[0]), right])

    # ================================================================ status bar
    def _zoom_widget(self) -> QWidget:
        w = QWidget(objectName="zoomBox")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(2)
        minus = QToolButton(text="−", objectName="zoomBtn")
        plus = QToolButton(text="+", objectName="zoomBtn")
        minus.setToolTip("Zoom out")
        plus.setToolTip("Zoom in")
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(0, 100)
        self.zoom_slider.setFixedWidth(110)
        self.zoom_slider.setToolTip("Zoom (Ctrl+mouse wheel)")
        self.zoom_pct = QToolButton(text="100%", objectName="zoomPct")
        self.zoom_pct.setToolTip("Zoom to 100% (Ctrl+0)")
        minus.clicked.connect(self.a_zoom_out.trigger)
        plus.clicked.connect(self.a_zoom_in.trigger)
        self.zoom_pct.clicked.connect(self.a_zoom_100.trigger)
        self.zoom_slider.valueChanged.connect(lambda v: self.editor.set_zoom(_slider_zoom(v)))
        for x in (minus, self.zoom_slider, plus, self.zoom_pct):
            lay.addWidget(x)
        w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        return w

    def _zoom_changed(self, z):
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(_zoom_slider(z))
        self.zoom_slider.blockSignals(False)
        self.zoom_pct.setText(f"{round(z * 100)}%")

    def _page_changed(self, page, total):
        self.page_label.setText(f"Page {page} of {total}" if total else "")

    # ================================================================ Home: clipboard, painter
    def start_painter(self, on=True):
        if not on:
            self._end_painter()
            return
        c = self.editor.textCursor()
        self._painter_fmt = QTextCharFormat(c.charFormat())
        for prop in (docio.COMMENT_PROP, docio.NOTE_PROP, docio.NOTE_NUM_PROP):
            self._painter_fmt.clearProperty(prop)
        self._painter_fmt.setAnchor(False)
        self._painter_fmt.clearProperty(QTextFormat.AnchorHref)
        self._painter_fmt.clearProperty(QTextFormat.AnchorName)
        self.editor.viewport().setCursor(Qt.CrossCursor)
        self.statusBar().showMessage("Format painter: select the text to format (Esc cancels).", 6000)

    def _apply_painter(self):
        c = self.editor.textCursor()
        if self._painter_fmt is None or not c.hasSelection():
            return
        c.beginEditBlock()
        c.setCharFormat(self._painter_fmt)
        c.endEditBlock()
        self._end_painter()

    def _end_painter(self):
        self._painter_fmt = None
        self.a_painter.setChecked(False)
        self.editor.viewport().setCursor(Qt.IBeamCursor)

    # ================================================================ Home: font
    def step_font(self, d: int):
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        if not c.hasSelection():
            f = self.editor.currentCharFormat()
            size = f.fontPointSize() or docio.BASE_SIZE
            self.editor.mergeCurrentCharFormat(self._cf(size=_step_size(size, d)))
            return
        c.beginEditBlock()
        for pos, n, f in _fragments(c):
            size = f.fontPointSize() or docio.BASE_SIZE
            cc = QTextCursor(self.editor.document())
            cc.setPosition(pos)
            cc.setPosition(pos + n, QTextCursor.KeepAnchor)
            cc.mergeCharFormat(self._cf(size=_step_size(size, d)))
        c.endEditBlock()
        self._sync_format(self.editor.currentCharFormat())

    def change_case(self, kind: str):
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        text = c.selectedText()
        if not text:
            return
        if kind == "cycle":
            # Word's Shift+F3: lowercase → UPPERCASE → Capitalize Each Word → lowercase
            kind = "upper" if text == text.lower() else "title" if text == text.upper() else "lower"
        if kind == "upper":
            new = text.upper()
        elif kind == "lower":
            new = text.lower()
        elif kind == "title":
            new = re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)?", lambda m: m.group()[:1].upper() + m.group()[1:].lower(),
                         text)
        elif kind == "toggle":
            new = text.swapcase()
        else:   # sentence
            low = text.lower()
            new = re.sub(r"(^\s*|[.!? ]\s+)([^\W\d_])", lambda m: m.group(1) + m.group(2).upper(), low)
        if new == text:
            return
        start, end = c.selectionStart(), c.selectionEnd()
        c.beginEditBlock()
        if len(new) == len(text):
            # rewrite fragment by fragment so formatting (and comments, links) stay put
            for pos, n, f in reversed(_fragments(c)):
                if f.isImageFormat():
                    continue
                cc = QTextCursor(self.editor.document())
                cc.setPosition(pos)
                cc.setPosition(pos + n, QTextCursor.KeepAnchor)
                part = new[pos - start:pos - start + n].replace(" ", "\n")
                cc.insertText(part, f)
        else:
            c.insertText(new.replace(" ", "\n"))
        c.endEditBlock()
        sel = QTextCursor(self.editor.document())
        sel.setPosition(start)
        sel.setPosition(min(end, self.editor.document().characterCount() - 1), QTextCursor.KeepAnchor)
        self.editor.setTextCursor(sel)

    def set_text_color(self, color):
        if color is None:
            f = QTextCharFormat()
            f.setForeground(QColor("black"))
            c = self.editor.textCursor()
            if not c.hasSelection():
                c.select(QTextCursor.WordUnderCursor)
            for pos, n, fr in _fragments(c):
                cc = QTextCursor(self.editor.document())
                cc.setPosition(pos)
                cc.setPosition(pos + n, QTextCursor.KeepAnchor)
                nf = QTextCharFormat(fr)
                nf.clearForeground()
                cc.setCharFormat(nf)
            return
        self._text_color = QColor(color)
        self.a_color.setIcon(icons.get("color", self._text_color))
        self.editor.merge_format(self._cf(color=self._text_color))

    def set_mark_color(self, color):
        c = self.editor.textCursor()
        if color is None:
            if not c.hasSelection():
                c.select(QTextCursor.WordUnderCursor)
            c.beginEditBlock()
            for pos, n, fr in _fragments(c):
                cc = QTextCursor(self.editor.document())
                cc.setPosition(pos)
                cc.setPosition(pos + n, QTextCursor.KeepAnchor)
                nf = QTextCharFormat(fr)
                nf.clearBackground()
                cc.setCharFormat(nf)
            c.endEditBlock()
            return
        self._mark_color = QColor(color)
        self.a_mark.setIcon(icons.get("highlight", self._mark_color))
        self.editor.merge_format(self._cf(bg=self._mark_color))

    # ================================================================ Home: paragraph
    def apply_style(self, name: str):
        if self.md_mode:
            if name == "Quote":
                c = self.editor.textCursor()
                c.movePosition(QTextCursor.StartOfBlock)
                line = c.block().text()
                c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                c.insertText(line[2:] if line.startswith("> ") else "> " + line)
            else:
                lv = {"Normal": 0, "Title": 1, "Subtitle": 2}.get(name)
                self.md_heading(lv if lv is not None else int(name[-1]))
        else:
            self.editor.apply_style(name)
        self._sync_block()
        self.editor.setFocus()

    def set_line_spacing(self, factor: float):
        self.editor.set_line_spacing(factor)
        self.editor.setFocus()

    def _sync_spacing_menu(self):
        bf = self.editor.textCursor().blockFormat()
        lt, lh = bf.lineHeightType(), bf.lineHeight()
        mult = lh / 100 if lt == QTextBlockFormat.LineHeightTypes.ProportionalHeight.value else (
            1.15 if lt == QTextBlockFormat.LineHeightTypes.SingleHeight.value else None)
        for a, v in zip(self.spacing_actions, SPACINGS):
            a.setChecked(mult is not None and abs(mult - v) < 0.01)
        self.a_space_before.setText("Remove space before paragraph" if bf.topMargin() > 0.5 else
                                    "Add space before paragraph")
        self.a_space_after.setText("Remove space after paragraph" if bf.bottomMargin() > 0.5 else
                                   "Add space after paragraph")

    def toggle_space(self, which: str):
        bf = self.editor.textCursor().blockFormat()
        if which == "before":
            self.editor.set_line_spacing(before=0 if bf.topMargin() > 0.5 else 16)
        else:
            self.editor.set_line_spacing(after=0 if bf.bottomMargin() > 0.5 else 8)

    def paragraph_dialog(self):
        c = self.editor.textCursor()
        dlg = dialogs.ParagraphDialog(c.blockFormat(), self)
        if dlg.exec():
            c.mergeBlockFormat(dlg.block_format())
            self.editor.setFocus()

    def toggle_formatting_marks(self, on: bool):
        self.editor.set_show_formatting(on)

    # ================================================================ Insert
    def insert_text(self, text: str):
        c = self.editor.textCursor()
        if self.md_mode:
            c.insertText(text, QTextCharFormat())
        else:
            c.insertText(text)      # Qt drops the picture format if the cursor sits right after an image
        self.editor.setFocus()

    def insert_symbol(self, ch: str):
        self.insert_text(ch)

    def date_dialog(self):
        dlg = dialogs.DateTimeDialog(self)
        if dlg.exec() and dlg.text():
            self.insert_text(dlg.text())

    def insert_page_break(self):
        if self.md_mode:
            return
        self.editor.insert_page_break()
        self.editor.setFocus()

    def insert_hr(self):
        if self.md_mode:
            return
        c = self.editor.textCursor()
        c.beginEditBlock()
        bf = docio.block_format()
        bf.setProperty(QTextFormat.BlockTrailingHorizontalRulerWidth, QTextLength(QTextLength.PercentageLength, 100))
        bf.setBottomMargin(8)
        if c.block().text():
            c.movePosition(QTextCursor.EndOfBlock)
            c.insertBlock(bf, docio.base_char_format())
        else:
            c.setBlockFormat(bf)
        nb = docio.block_format()
        docio.apply_style_to_block_format(nb, "Normal")
        c.insertBlock(nb, docio.base_char_format())
        c.endEditBlock()
        self.editor.setTextCursor(c)
        self.editor.setFocus()

    def _fill_table_menu(self):
        self.table_menu.clear()
        tables.fill_menu(self.table_menu, self.editor, True, self.insert_table, self.insert_table_dialog)

    def insert_table(self, rows: int, cols: int, header: bool = True):
        if self.md_mode:
            return
        tables.insert_table(self.editor, rows, cols, header)
        self.editor.setFocus()

    def insert_table_dialog(self):
        dlg = tables.InsertTableDialog(self)
        if dlg.exec():
            self.insert_table(dlg.rows.value(), dlg.cols.value(), dlg.header.isChecked())

    def _content_width_px(self) -> float:
        s = self.editor.setup
        return (s.page_inches()[0] - s.left - s.right) * layout.PPI

    def insert_picture(self, path: str | None = None):
        if self.md_mode:
            return
        if not path:
            start = self.settings.value("picture_dir", os.path.dirname(self.path) if self.path else
                                        os.path.expanduser("~"))
            path, _ = QFileDialog.getOpenFileName(self, "Insert picture", start, IMAGE_FILTER)
            if not path:
                return
            self.settings.setValue("picture_dir", os.path.dirname(path))
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as err:
            QMessageBox.warning(self, APP, f"Couldn't read the picture:\n{err}")
            return
        self.insert_image_data(data)

    def insert_image_data(self, data: bytes) -> bool:
        img = QImage.fromData(QByteArray(data))
        if img.isNull():
            QMessageBox.warning(self, APP, "That file isn't a picture Adobo Write can read.")
            return False
        ok = data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:4] == b"GIF8" or \
            data[:2] == b"BM"
        ext = ".png" if data[:4] == b"\x89PNG" else ".jpg" if data[:3] == b"\xff\xd8\xff" else \
            ".gif" if data[:4] == b"GIF8" else ".bmp" if data[:2] == b"BM" else ".png"
        if not ok:   # webp, tiff…: store as PNG so Word can open it
            from PySide6.QtCore import QBuffer, QIODevice
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            data = bytes(ba)
        name = f"adobo-img:{uuid.uuid4().hex[:12]}{ext}"
        doc = self.editor.document()
        doc.addResource(QTextDocument.ImageResource, QUrl(name), QByteArray(data))
        dpi = img.dotsPerMeterX() * 0.0254 if img.dotsPerMeterX() > 0 else 96
        w = img.width() * 96 / max(dpi, 1)
        h = img.height() * 96 / max(dpi, 1)
        maxw = self._content_width_px()
        if w > maxw:
            h, w = h * maxw / w, maxw
        f = QTextImageFormat()
        f.setName(name)
        f.setWidth(round(w, 1))
        f.setHeight(round(h, 1))
        self.editor.textCursor().insertImage(f)
        self.editor.setFocus()
        return True

    def _image_at(self, click: QTextCursor):
        for d in (0, -1):
            c = QTextCursor(click)
            c.clearSelection()
            if d:
                if not c.movePosition(QTextCursor.PreviousCharacter):
                    continue
            c.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
            f = c.charFormat()
            if f.isImageFormat() and c.selectedText() == "￼":
                return c, f.toImageFormat()
        return None, None

    def _image_hook(self, menu: QMenu, cursor, click):
        c, f = self._image_at(click)
        if c is None:
            return
        menu.addAction("Picture size…", lambda: self.picture_size(c, f))

    def picture_size(self, c: QTextCursor, f: QTextImageFormat):
        res = self.editor.document().resource(QTextDocument.ImageResource, QUrl(f.name()))
        img = QImage.fromData(res) if isinstance(res, QByteArray) else (res if isinstance(res, QImage) else QImage())
        nat = (img.width(), img.height()) if not img.isNull() else (int(f.width() or 100), int(f.height() or 100))
        w = f.width() or nat[0]
        h = f.height() or (nat[1] * w / nat[0] if nat[0] else nat[1])
        dlg = dialogs.PictureSizeDialog(w, h, nat, self._content_width_px(), self)
        if dlg.exec():
            nw, nh = dlg.size_px()
            nf = QTextImageFormat(f)
            nf.setWidth(round(nw, 1))
            nf.setHeight(round(nh, 1))
            c.setCharFormat(nf)

    # ---- hyperlinks
    def _link_extent(self, pos: int):
        """(start, end, href) of the link around `pos`, or None."""
        doc = self.editor.document()
        b = doc.findBlock(pos)
        it = b.begin()
        frs = []
        while not it.atEnd():
            fr = it.fragment()
            if fr.isValid():
                frs.append((fr.position(), fr.position() + fr.length(), fr.charFormat()))
            it += 1
        for i, (s, e, f) in enumerate(frs):
            if f.isAnchor() and f.anchorHref() and s <= pos <= e and (pos < e or i + 1 == len(frs) or
                                                                      not frs[i + 1][2].isAnchor()):
                href = f.anchorHref()
                lo, hi = i, i
                while lo > 0 and frs[lo - 1][2].anchorHref() == href:
                    lo -= 1
                while hi + 1 < len(frs) and frs[hi + 1][2].anchorHref() == href:
                    hi += 1
                return frs[lo][0], frs[hi][1], href
        return None

    def edit_hyperlink(self):
        c = self.editor.textCursor()
        ext = None if self.md_mode else self._link_extent(c.position() if not c.hasSelection() else
                                                         c.selectionStart())
        if ext:
            c.setPosition(ext[0])
            c.setPosition(ext[1], QTextCursor.KeepAnchor)
        text = c.selectedText().replace(" ", " ")
        dlg = dialogs.HyperlinkDialog(text, ext[2] if ext else "", bool(ext), self)
        if not dlg.exec():
            return
        if dlg.removed and ext:
            self._unlink(ext[0], ext[1])
            return
        url = dlg.address()
        shown = dlg.text.text() or url
        if not url:
            return
        if self.md_mode:
            c.insertText(f"[{shown}]({url})")
            return
        c.beginEditBlock()
        f = QTextCharFormat(c.charFormat())
        f.setAnchor(True)
        f.setAnchorHref(url)
        f.setForeground(QColor("#0563c1"))
        f.setFontUnderline(True)
        if c.hasSelection() and c.selectedText().replace(" ", " ") == shown:
            c.mergeCharFormat(f)
        else:
            c.insertText(shown, f)
        c.endEditBlock()
        plain = QTextCharFormat(f)
        plain.setAnchor(False)
        plain.clearProperty(QTextFormat.AnchorHref)
        plain.clearForeground()
        plain.setFontUnderline(False)
        self.editor.setTextCursor(c)
        self.editor.setCurrentCharFormat(plain)

    def _unlink(self, s: int, e: int):
        c = QTextCursor(self.editor.document())
        c.setPosition(s)
        c.setPosition(e, QTextCursor.KeepAnchor)
        c.beginEditBlock()
        for pos, n, fr in _fragments(c):
            nf = QTextCharFormat(fr)
            nf.setAnchor(False)
            nf.clearProperty(QTextFormat.AnchorHref)
            nf.clearForeground()
            nf.setFontUnderline(False)
            cc = QTextCursor(self.editor.document())
            cc.setPosition(pos)
            cc.setPosition(pos + n, QTextCursor.KeepAnchor)
            cc.setCharFormat(nf)
        c.endEditBlock()

    def _link_hook(self, menu: QMenu, cursor, click):
        ext = self._link_extent(click.position())
        if not ext or self.md_mode:
            return
        menu.addAction("Open link", lambda: self._follow_link(ext[2]))
        menu.addAction("Edit link…", self.edit_hyperlink)
        menu.addAction("Remove link", lambda: self._unlink(ext[0], ext[1]))

    def _follow_link(self, href: str):
        if not self.editor.follow_link(href):
            self.statusBar().showMessage(f"Couldn't find {href} in this document.", 5000)

    # ---- header/footer, page numbers
    def _set_setup(self, s: layout.PageSetup, msg: str = ""):
        doc = self.editor.document()
        layout.set_setup(doc, s)
        doc.setModified(True)
        self.editor.apply_layout()
        if msg:
            self.statusBar().showMessage(msg, 4000)

    def header_footer_dialog(self):
        dlg = layout.HeaderFooterDialog(self.editor.setup, self)
        if dlg.exec():
            self._set_setup(dlg.result_setup())
            if not self.editor.paged:
                self.statusBar().showMessage("Headers and footers show in Print layout (View tab) and when printed.",
                                             6000)

    def _fill_numbers_menu(self, menu: QMenu):
        menu.clear()
        s = self.editor.setup
        for key, label in layout.NUMBER_POSITIONS.items():
            a = menu.addAction(label if key != "none" else "No page numbers")
            a.setCheckable(True)
            a.setChecked(s.numbers == key)
            a.triggered.connect(lambda _=False, k=key: self._set_numbers(position=k))
        menu.addSeparator()
        for key, label in layout.NUMBER_FORMATS.items():
            a = menu.addAction(f"Format: {label}")
            a.setCheckable(True)
            a.setChecked(s.number_format == key)
            a.setEnabled(s.numbers != "none")
            a.triggered.connect(lambda _=False, k=key: self._set_numbers(fmt=k))
        menu.addSeparator()
        menu.addAction(self.a_header_footer)

    def _set_numbers(self, position=None, fmt=None):
        s = self.editor.setup
        if position is not None:
            s.numbers = position
        if fmt is not None:
            s.number_format = fmt
        self._set_setup(s)

    # ---- footnotes
    def insert_footnote(self):
        if self.md_mode:
            return
        c = self.editor.textCursor()
        if c.currentFrame() != self.editor.document().rootFrame() and c.currentTable() is None:
            self.statusBar().showMessage("Footnotes go in the main text.", 4000)
            return
        nc = notes.insert(self.editor.document(), c)
        self.editor.setTextCursor(nc)
        self.editor.ensureCursorVisible()
        self.editor.setFocus()
        self.statusBar().showMessage("Type the footnote. It's saved to Word as a real footnote.", 5000)

    def _renumber_notes(self):
        if not self.md_mode and docio.frames(self.editor.document(), "notes"):
            notes.renumber(self.editor.document())

    # ================================================================ Layout
    def _fill_margins_menu(self):
        m = self.margins_menu
        m.clear()
        s = self.editor.setup
        cur = s.margin_preset()
        for name, (t, b, l_, r) in layout.MARGINS.items():
            a = m.addAction(f"{name}    top {t:g}″  bottom {b:g}″  left {l_:g}″  right {r:g}″")
            a.setCheckable(True)
            a.setChecked(cur == name)
            a.triggered.connect(lambda _=False, v=(t, b, l_, r), n=name: self._set_margins(v, n))
        m.addSeparator()
        m.addAction("Custom margins…", self.page_setup_dialog)

    def _set_margins(self, v, name):
        s = self.editor.setup
        s.top, s.bottom, s.left, s.right = v
        self._set_setup(s, f"Margins: {name}")

    def _fill_orient_menu(self):
        m = self.orient_menu
        m.clear()
        s = self.editor.setup
        for land, label in ((False, "Portrait"), (True, "Landscape")):
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(s.landscape == land)
            a.triggered.connect(lambda _=False, v=land: self._set_orientation(v))

    def _set_orientation(self, land: bool):
        s = self.editor.setup
        s.landscape = land
        self._set_setup(s)

    def _fill_size_menu(self):
        m = self.size_menu
        m.clear()
        s = self.editor.setup
        for key, label in layout.SIZE_LABELS.items():
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(s.size == key)
            a.triggered.connect(lambda _=False, k=key: self._set_size_name(k))
        m.addSeparator()
        m.addAction("More paper sizes…", lambda: self.page_setup_dialog("size"))

    def _set_size_name(self, key):
        s = self.editor.setup
        s.set_size(key)
        self._set_setup(s, f"Paper size: {key}")

    def page_setup_dialog(self, tab="margins"):
        dlg = layout.PageSetupDialog(self.editor.setup, self, tab if isinstance(tab, str) else "margins")
        if dlg.exec():
            self._set_setup(dlg.result_setup())

    # ================================================================ References
    def insert_toc(self):
        if self.md_mode:
            return
        n = outline.insert_or_update_toc(self.editor)
        self.statusBar().showMessage(f"Table of contents: {n} heading{'s' if n != 1 else ''}. "
                                     "Ctrl+click an entry to go there." if n else
                                     "Table of contents inserted. Add headings (Home ▸ Heading 1–3), then "
                                     "Update table.", 7000)

    def remove_toc(self):
        if not outline.remove_toc(self.editor):
            self.statusBar().showMessage("There's no table of contents in this document.", 4000)

    # ================================================================ Review
    def stats(self) -> tuple[dict, bool]:
        e = self.editor
        doc = e.document()
        c = e.textCursor()
        sel = c.hasSelection()
        text = c.selectedText() if sel else doc.toPlainText()
        lines = 0
        paras = 0
        lo, hi = (c.selectionStart(), c.selectionEnd()) if sel else (0, doc.characterCount())
        b = doc.findBlock(lo)
        first_page = last_page = None
        lay = doc.documentLayout()
        while b.isValid() and b.position() <= hi:
            if b.text().strip():
                paras += 1
            bl = b.layout()
            if bl is not None:
                for i in range(bl.lineCount()):
                    ln = bl.lineAt(i)
                    s = b.position() + ln.textStart()
                    if s + ln.textLength() >= lo and s <= hi:
                        lines += 1
            if e.paged:
                pg = e.page_of(lay.blockBoundingRect(b).top())
                first_page = pg if first_page is None else first_page
                last_page = pg
            b = b.next()
        if sel:
            pages = (last_page - first_page + 1) if e.paged and first_page else 1
        else:
            pages = e.page_count() if e.paged else layout.page_count(doc)
        clean = text.replace(" ", "\n").replace(" ", "\n").replace("￼", "")
        st = {"pages": pages, "words": count_words(clean), "chars": len(re.sub(r"\s", "", clean)),
              "chars_spaces": len(clean.replace("\n", "")), "paragraphs": paras, "lines": lines}
        return st, sel

    def word_count_dialog(self):
        st, sel = self.stats()
        dialogs.WordCountDialog(st, sel, self).exec()

    # ---- comments
    def _comment_tip(self, cid: str) -> str:
        d = cm.all_comments(self.editor.document()).get(cid)
        if not d:
            return ""
        from .editor import _esc
        return f"<b>{_esc(d.get('author') or 'Comment')}</b>: {_esc(d.get('text', ''))}"

    def new_comment(self):
        if self.md_mode:
            return
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        if not c.hasSelection():
            self.statusBar().showMessage("Select the text you want to comment on.", 4000)
            return
        dlg = cm.CommentDialog(c.selectedText().replace(" ", " "), parent=self)
        if not dlg.exec() or not dlg.text():
            return
        cid = cm.add(self.editor.document(), c, dlg.text(), cm.user_name(self.settings))
        self.editor.active_comment = cid
        self._refresh_side(select=cid)
        self.right.setCurrentWidget(self.comments_panel)

    def edit_comment(self, cid: str | None = None):
        cid = cid or self.comments_panel.current() or self.editor.comment_at(self.editor.textCursor().position())
        d = cm.all_comments(self.editor.document()).get(cid or "")
        if not d:
            return
        rng = next(((s, e) for k, s, e in self.editor.comment_ranges() if k == cid), None)
        quoted = ""
        if rng:
            c = QTextCursor(self.editor.document())
            c.setPosition(rng[0])
            c.setPosition(rng[1], QTextCursor.KeepAnchor)
            quoted = c.selectedText()
        dlg = cm.CommentDialog(quoted, d.get("text", ""), self, "Edit comment")
        if dlg.exec() and dlg.text():
            cm.set_text(self.editor.document(), cid, dlg.text())
            self._refresh_side(select=cid)

    def delete_comment(self, cid: str | None = None):
        if not isinstance(cid, str):
            cid = None
        cid = cid or self.comments_panel.current() or self.editor.comment_at(self.editor.textCursor().position())
        if not cid:
            self.statusBar().showMessage("Put the cursor in commented text, or pick a comment in the pane.", 4000)
            return
        cm.remove(self.editor.document(), cid)
        self.editor.active_comment = None
        self.editor.refresh_marks()
        self._refresh_side()

    def select_comment(self, cid: str):
        rng = next(((s, e) for k, s, e in self.editor.comment_ranges() if k == cid), None)
        if not rng:
            return
        c = QTextCursor(self.editor.document())
        c.setPosition(rng[0])
        c.setPosition(rng[1], QTextCursor.KeepAnchor)
        self.editor.setTextCursor(c)
        self.editor.scroll_to_cursor(c)
        self.editor.active_comment = cid
        self.editor.refresh_marks()

    def step_comment(self, d: int):
        rs = self.editor.comment_ranges()
        if not rs:
            self.statusBar().showMessage("No comments.", 3000)
            return
        pos = self.editor.textCursor().selectionStart()
        starts = sorted({(s, k) for k, s, e in rs})
        if d > 0:
            nxt = next((k for s, k in starts if s > pos), starts[0][1])
        else:
            nxt = next((k for s, k in reversed(starts) if s < pos), starts[-1][1])
        self.select_comment(nxt)
        self._refresh_side(select=nxt)
        self.right.setCurrentWidget(self.comments_panel)

    def show_comments(self):
        self._refresh_side()
        self.right.setCurrentWidget(self.comments_panel)

    def _comment_clicked(self, cid: str):
        self.editor.active_comment = cid
        self.editor.refresh_marks()
        self._refresh_side(select=cid)

    def _comment_hook(self, menu: QMenu, cursor, click):
        if self.md_mode:
            return
        cid = self.editor.comment_at(click.position())
        if cid:
            menu.addAction(icons.get("comment"), "Edit comment…", lambda: self.edit_comment(cid))
            menu.addAction(icons.get("comment_delete"), "Delete comment", lambda: self.delete_comment(cid))
        elif cursor.hasSelection():
            menu.addAction(icons.get("comment"), "New comment…", self.new_comment)

    def _refresh_side(self, select: str | None = None):
        doc = self.editor.document()
        self.comments_panel.refresh(doc, self.editor.comment_ranges(), select)
        if self.nav.isVisible():
            self.nav.refresh(doc, self.editor.textCursor().blockNumber())

    # ---- spelling
    def toggle_spell(self, on: bool):
        if not spell.AVAILABLE:
            self.a_spell.setChecked(False)
            return
        self.settings.setValue("spell", "true" if on else "false")
        if on and not self.md_mode:
            if self.speller is None:
                try:
                    self.speller = spell.Speller()
                except Exception as err:  # noqa: BLE001 - a broken dictionary shouldn't stop the editor
                    self.statusBar().showMessage(f"Spell check unavailable: {err}", 6000)
                    self.a_spell.setChecked(False)
                    return
            if self.spell_hl is None:
                self.spell_hl = spell.SpellHighlighter(self.editor.document(), self.speller)
        elif self.spell_hl is not None:
            self.spell_hl.setDocument(None)
            self.spell_hl = None

    def _spell_hook(self, menu: QMenu, cursor, click):
        if self.spell_hl is None:
            return
        b = click.block()
        hit = spell.word_at(b.text(), click.position() - b.position())
        if not hit or not self.speller.bad(hit[2]):
            return
        s, e_, word = hit
        sugg = self.speller.suggestions(word)

        def replace(w):
            c = QTextCursor(self.editor.document())
            c.setPosition(b.position() + s)
            c.setPosition(b.position() + e_, QTextCursor.KeepAnchor)
            c.insertText(w, c.charFormat())
        for w in sugg:
            a = menu.addAction(w, lambda w=w: replace(w))
            f = a.font()
            f.setBold(True)
            a.setFont(f)
        if not sugg:
            menu.addAction("(no suggestions)").setEnabled(False)
        menu.addAction("Add to dictionary", lambda: (self.speller.add(word), self.spell_hl.rehighlight()))
        menu.addAction("Ignore", lambda: (self.speller.ignore(word), self.spell_hl.rehighlight()))

    # ================================================================ View
    def set_view(self, paged: bool):
        self.editor.set_paged(paged)
        self.a_print_layout.setChecked(paged)
        self.a_web_layout.setChecked(not paged)

    def toggle_nav(self, on: bool):
        self.nav.setVisible(on)
        if on:
            self.nav.refresh(self.editor.document(), self.editor.textCursor().blockNumber())
            sizes = self.split.sizes()
            if sizes and sizes[0] < 150:
                sizes[0] = 230
                self.split.setSizes(sizes)

    def _jump_block(self, bn: int):
        b = self.editor.document().findBlockByNumber(bn)
        if b.isValid():
            c = QTextCursor(b)
            self.editor.setTextCursor(c)
            self.editor.scroll_to_cursor(c)
            self.editor.setFocus()

    def toggle_focus(self, on: bool):
        if on:
            self._focus_state = (self.isFullScreen(), self.isMaximized(), self.left.isVisible(),
                                 self.right.isVisible(), self.nav.isVisible())
            for wdg in (self.ribbon, self.left, self.right, self.nav, self.statusBar()):
                wdg.hide()
            self.showFullScreen()
            self.statusBar().showMessage("")
        else:
            st = getattr(self, "_focus_state", (False, False, True, True, False))
            self.ribbon.show()
            self.statusBar().show()
            self.left.setVisible(st[2])
            self.right.setVisible(st[3])
            self.nav.setVisible(st[4])
            if st[0]:
                self.showFullScreen()
            elif st[1]:
                self.showMaximized()
            else:
                self.showNormal()
        self.a_focus_exit.setEnabled(on)
        self.editor.setFocus()

    # ================================================================ File
    def print_document(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageLayout(self.editor.setup.qpage_layout())
        printer.setDocName(os.path.splitext(os.path.basename(self.path or "Untitled"))[0])
        dlg = QPrintDialog(printer, self)
        dlg.setWindowTitle("Print")
        if dlg.exec():
            n = layout.render(self._print_document(), printer)
            self.statusBar().showMessage(f"Sent {n} page{'s' if n != 1 else ''} to the printer.", 5000)

    def print_preview(self):
        from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageLayout(self.editor.setup.qpage_layout())
        dlg = QPrintPreviewDialog(printer, self)
        dlg.setWindowTitle("Print preview")
        doc = self._print_document()
        dlg.paintRequested.connect(lambda p: layout.render(doc, p))
        dlg.resize(1000, 800)
        dlg.exec()

    def _print_document(self) -> QTextDocument:
        doc = self._export_document()
        if doc is not self.editor.document():
            layout.copy_meta(self.editor.document(), doc)
        return doc

    def properties_dialog(self):
        doc = self.editor.document()
        props = layout.get_meta(doc, "props", {}) or {}
        if not props.get("author"):
            props["author"] = cm.user_name(self.settings)
        st, _ = self.stats() if not self.editor.textCursor().hasSelection() else (None, None)
        info = ""
        if st:
            info = f"{st['pages']} page{'s' if st['pages'] != 1 else ''} · {st['words']:,} words · " \
                   f"{st['chars_spaces']:,} characters"
        dlg = dialogs.PropertiesDialog(props, info, self)
        if dlg.exec():
            new = dlg.props()
            if new != {k: props.get(k, "") for k in new}:
                layout.set_meta(doc, "props", new)
                doc.setMetaInformation(QTextDocument.DocumentTitle, new.get("title", ""))
                doc.setModified(True)
            if new.get("author"):
                self.settings.setValue("user_name", new["author"])

    # ---- autosave / recovery
    def autosave(self):
        doc = self.editor.document()
        if not doc.isModified():
            self.recovery.heartbeat()
            return
        try:
            self.recovery.save(doc, self.path, self.md_mode)
        except Exception as err:  # noqa: BLE001 - autosave must never interrupt writing
            self.statusBar().showMessage(f"Autosave failed: {err}", 5000)

    def offer_recovery(self):
        pending = Recovery.pending()
        if not pending:
            return
        info = pending[0]
        name = os.path.basename(info.get("path") or "") or "an untitled document"
        import datetime as dt
        when = dt.datetime.fromtimestamp(info.get("time", 0)).strftime("%d %b %Y, %H:%M")
        box = QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QMessageBox.Question)
        box.setText(f"{APP} didn't close properly last time.")
        box.setInformativeText(f"Recover your unsaved changes to {name} (autosaved {when})?")
        rec = box.addButton("Recover", QMessageBox.AcceptRole)
        box.addButton("Discard", QMessageBox.DestructiveRole)
        box.exec()
        if box.clickedButton() is rec:
            if not self._confirm_discard():
                return
            last_dir = self.settings.value("last_dir")
            self.open_path(info["data"])
            # the recovery copy is not a document of its own: keep it out of Recent and the last folder
            self.settings.setValue("recent", [p for p in (self.settings.value("recent", []) or [])
                                              if p != info["data"]])
            if last_dir:
                self.settings.setValue("last_dir", last_dir)
            self.path = None
            self.editor.document().setModified(True)
            self._title()
            orig = info.get("path")
            self.banner.setText("Recovered from autosave" + (f" of {os.path.basename(orig)}" if orig else "") +
                                ". Save it to keep these changes.")
            self.banner.show()
        Recovery.discard(info)

    # ================================================================ markdown mode hook
    def set_md_mode(self, on: bool):
        super().set_md_mode(on)
        if getattr(self, "speller", "missing") == "missing":
            return
        if on and self.spell_hl is not None:
            self.spell_hl.setDocument(None)
            self.spell_hl = None
        elif not on and self.a_spell.isChecked():
            self.toggle_spell(True)
        if on:
            self.editor.active_comment = None


# ------------------------------------------------------------------ helpers
def _fragments(c: QTextCursor) -> list[tuple[int, int, QTextCharFormat]]:
    """(position, length, format) of the text fragments inside a selection, clipped to it."""
    doc = c.document()
    s, e = c.selectionStart(), c.selectionEnd()
    out = []
    b = doc.findBlock(s)
    while b.isValid() and b.position() <= e:
        it = b.begin()
        while not it.atEnd():
            fr = it.fragment()
            if fr.isValid():
                a, z = max(s, fr.position()), min(e, fr.position() + fr.length())
                if a < z:
                    out.append((a, z - a, fr.charFormat()))
            it += 1
        b = b.next()
    return out


def _step_size(size: float, d: int) -> float:
    if d > 0:
        return next((s for s in SIZES if s > size + 0.01), size + 10)
    return next((s for s in reversed(SIZES) if s < size - 0.01), max(1, size - 1))


def _slider_zoom(v: int) -> float:
    return 0.25 + 0.75 * v / 50 if v <= 50 else 1 + 4 * (v - 50) / 50


def _zoom_slider(z: float) -> int:
    return round((z - 0.25) / 0.75 * 50) if z <= 1 else round(50 + (z - 1) / 4 * 50)
