"""Word-processor commands for the main window (Home, Insert, Layout, References, Review, View, File).

Mixed into MainWindow next to ResearchMixin; it builds its own actions (`_build_word_actions`) and wiring
(`_wire_word`). Research features (citations, review anchors, sources, Gisa, Markdown mode) live elsewhere.

WordMixin keeps the actions, wiring, pane balance and status-bar zoom; the commands are in
  word_format  Home: painter, font, paragraph
  word_insert  Insert: text, tables, pictures, hyperlinks
  word_review  notes, tracked changes, comments, spelling
  word_page    Layout, References, View, File: page setup, TOC, stats, print, properties, recovery
  word_common  constants and helpers
Every name is re-exported here, so `from .word import X` keeps working.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QActionGroup, QColor, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QSizePolicy, QSlider, QToolButton, QWidget

from . import comments as cm
from . import dialogs, icons, outline, spell, tables
from .recovery import INTERVAL_MS, Recovery
from .word_common import (APP, IMAGE_FILTER, SIZES, SPACINGS, _fragments, _review_icon,  # noqa: F401 - re-exported
                          _slider_zoom, _step_size, _track_icon, _zoom_slider, count_words, doc_words)
from .word_format import WordFormatMixin, _PainterFilter
from .word_insert import WordInsertMixin
from .word_review import WordReviewMixin
from .word_page import WordPageMixin


class WordMixin(WordFormatMixin, WordInsertMixin, WordReviewMixin, WordPageMixin):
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
        self.a_endnote = A("Endnote", self.insert_endnote, "Ctrl+Alt+D",
                           tip="Insert an endnote at the cursor (Ctrl+Alt+D); endnotes are listed at the end")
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
        # tracked changes: record, accept / reject
        self.a_track = A("Track changes", self.toggle_track, "Ctrl+Shift+E", True,
                         tip="Track changes (Ctrl+Shift+E): record your typing and deletions as changes others can "
                             "accept or reject. Your name comes from File ▸ Properties ▸ Author")
        self.a_accept = A("Accept", self.accept_change,
                          tip="Accept the tracked change at the cursor or in the selection, then go to the next one")
        self.a_reject = A("Reject", self.reject_change,
                          tip="Reject the tracked change at the cursor or in the selection, then go to the next one")
        self.a_accept_all = A("Accept all changes", self.accept_all_changes)
        self.a_reject_all = A("Reject all changes", self.reject_all_changes)
        self.a_change_prev = A("Previous change", lambda: self.step_change(-1), tip="Go to the previous tracked change")
        self.a_change_next = A("Next change", lambda: self.step_change(1), tip="Go to the next tracked change")
        self.accept_menu = QMenu(self)
        self.accept_menu.addActions([self.a_accept, self.a_accept_all])
        self.reject_menu = QMenu(self)
        self.reject_menu.addActions([self.a_reject, self.a_reject_all])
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
        for a, name in ((self.a_endnote, "footnote"), (self.a_change_prev, "prev"), (self.a_change_next, "next")):
            a.setIcon(icons.get(name))
        self.a_track.setIcon(_track_icon())
        for a in (self.a_accept, self.a_accept_all):
            a.setIcon(_review_icon(True))
        for a in (self.a_reject, self.a_reject_all):
            a.setIcon(_review_icon(False))
        self.a_check.setText("Check document")

    def _wire_word(self):
        e = self.editor
        doc = e.document()
        self.rich_only += [self.a_painter, self.a_grow, self.a_shrink, self.style_box, self.a_paragraph,
                           *self.spacing_actions, self.a_space_before, self.a_space_after, self.a_picture,
                           self.a_page_break, self.a_hr, self.a_footnote, self.a_endnote, self.a_track, self.a_accept,
                           self.a_reject, self.a_accept_all, self.a_reject_all, self.a_change_prev,
                           self.a_change_next, self.a_comment, self.a_comment_delete,
                           self.a_toc, self.a_toc_update, self.a_toc_remove, self.a_spell, self.color_btn,
                           self.mark_btn]
        self._painter_fmt = None
        self._painter_filter = _PainterFilter(self)
        e.viewport().installEventFilter(self._painter_filter)
        e.installEventFilter(self._painter_filter)
        e.context_hooks += [tables.context_hook(e), self._image_hook, self._link_hook, self._comment_hook,
                            self._note_hook, self._change_hook, self._spell_hook]
        e.cursorPositionChanged.connect(self._change_cursor)
        e.link_activated.connect(self._follow_link)
        e.image_inserter = self.insert_image_data
        e.track_author = cm.user_name(self.settings)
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
            left, right = max(210, int(w * 0.2)), max(250, int(w * 0.25))     # the splitter minimums (app.py)
            self.split.setSizes([sizes[0], left, max(340, w - left - right - sizes[0]), right])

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
