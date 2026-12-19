"""MainWindow's actions and menu bar."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence

from . import ops
from .dialogs import SignaturesDialog


class MenusMixin:
    """Builds the window's actions and menus."""

    # ================= actions =================
    def _build_actions(self):
        g = self._guard
        self._icon_names: dict = {}       # action or button -> icons/<name>.svg, recoloured with the theme
        self.a_open = self.act("&Open…", g(self.open_dialog), QKeySequence.Open, icon="open")
        self.a_save = self.act("&Save", g(self.save), QKeySequence.Save, icon="save")
        self.a_save_as = self.act("Save &As…", g(self.save_as), QKeySequence.SaveAs)
        self.a_optimize = self.act("Save Compressed Copy…", g(self.save_compressed))
        self.a_print = self.act("&Print…", g(self.print_doc), QKeySequence.Print)
        self.a_close = self.act("Close Tab", lambda: self.close_tab(self.tabs.currentIndex()), QKeySequence.Close)
        self.a_props = self.act("Document Properties…", g(self.properties), "Ctrl+I")
        self.a_export_text = self.act("Export Text…", g(self.export_text))
        self.a_export_img = self.act("Export Pages as Images…", g(self.export_images))
        self.a_export_md = self.act("Export as Markdown…", g(self.export_markdown), None,
                                    "The document as Markdown: headings, paragraphs, lists, emphasis (a book opened "
                                    "from an EPUB keeps its chapters and pictures)")
        self.a_export_notes = self.act("Export Highlights && Notes to Markdown…", g(self.export_notes),
                                       "Ctrl+Shift+M", "Write your highlights and notes (with page numbers) to a "
                                       "Markdown note, e.g. in Obsidian")
        self.a_copy_notes = self.act("Copy Highlights as Markdown", g(self.copy_notes))
        self.a_quit = self.act("&Quit", self.close, QKeySequence.Quit)

        self.a_undo = self.act("Undo", g(lambda: self.model().undo()), QKeySequence.Undo, icon="undo")
        self.a_redo = self.act("Redo", g(lambda: self.model().redo()), QKeySequence.Redo, icon="redo")
        self.a_copy = self.act("Copy", lambda: self.view() and self.view().copy_selection())
        self.a_find = self.act("Find…", self.focus_search, QKeySequence.Find)
        self.a_find_next = self.act("Find Next", lambda: self.view() and self.view().next_hit(1), QKeySequence.FindNext)
        self.a_find_prev = self.act("Find Previous", lambda: self.view() and self.view().next_hit(-1),
                                    QKeySequence.FindPrevious)

        self.a_zoom_in = self.act("Zoom In", lambda: self.view() and self.view().zoom_by(1.2), QKeySequence.ZoomIn,
                                icon="plus")
        self.a_zoom_in.setShortcuts([QKeySequence.ZoomIn, QKeySequence("Ctrl+=")])
        self.a_zoom_out = self.act("Zoom Out", lambda: self.view() and self.view().zoom_by(1 / 1.2), QKeySequence.ZoomOut,
                                 icon="minus")
        self.a_zoom_100 = self.act("Actual Size", lambda: self.view() and self.view().set_zoom(1.0), "Ctrl+0")
        self.a_fit_w = self.act("Fit Width", lambda: self.view() and self.view().set_zoom(0, "width"), "Ctrl+2")
        self.a_fit_p = self.act("Fit Page", lambda: self.view() and self.view().set_zoom(0, "page"), "Ctrl+1")
        self.a_next = self.act("Next Page", lambda: self.view() and self.view().next_page(), "Ctrl+PgDown",
                             icon="next")
        self.a_prev = self.act("Previous Page", lambda: self.view() and self.view().prev_page(), "Ctrl+PgUp",
                             icon="prev")
        self.a_first = self.act("First Page", lambda: self.view() and self.view().go_to_page(0), "Ctrl+Home")
        self.a_last = self.act("Last Page", lambda: self.view() and self.view().go_to_page(10 ** 6), "Ctrl+End")
        self.a_goto = self.act("Go to Page…", self.goto_dialog, "Ctrl+G")
        self.a_sidebar = self.act("Sidebar", self.toggle_sidebar, "F4", "Show or hide the sidebar", checkable=True,
                                  icon="sidebar")
        self.a_sidebar.setChecked(True)
        self.a_night = self.act("Night Reading (invert pages)", self.toggle_night, "Ctrl+Shift+N", checkable=True,
                                icon="night")
        self.a_full = self.act("Full Screen", self.toggle_full, "F11", checkable=True)
        # page layout: one page per row, two side by side, or two with the first alone (a book's cover)
        self.layout_group = QActionGroup(self)
        self.a_layouts = {}
        for key, label, tip in (("single", "Single Page", "One page per row"),
                                ("facing", "Two Pages", "Pages side by side: 1–2, 3–4, …"),
                                ("cover", "Two Pages with Cover", "The first page alone, then side by side like a "
                                                                  "book: 2–3, 4–5, …")):
            a = self.act(label, lambda _=False, k=key: self.set_page_layout(k), None, tip, checkable=True,
                         icon=f"layout-{key}")
            a.setIconVisibleInMenu(False)            # menus show the radio mark; the status-bar button the icon
            self.layout_group.addAction(a)
            self.a_layouts[key] = a
        self.a_layouts[self.settings.value("page_layout", "single")
                       if self.settings.value("page_layout", "single") in self.a_layouts else "single"].setChecked(True)
        self.a_bookmark = self.act("Add Bookmark", g(self.add_bookmark), "Ctrl+B",
                                   "Bookmark the page you're on, named after the selected text (Outline tab)")
        for a, t in ((self.a_open, "Open"), (self.a_save, "Save"), (self.a_prev, "Previous page"),
                     (self.a_next, "Next page"), (self.a_night, "Night reading")):
            a.setIconText(t)

        self.theme_group = QActionGroup(self)
        self.a_themes = {}
        for name in ("System", "Light", "Dark"):
            a = QAction(name, self, checkable=True)
            a.triggered.connect(lambda _=False, n=name.lower(): self.set_theme(n))
            self.theme_group.addAction(a)
            self.a_themes[name.lower()] = a
        self.a_themes[self.settings.value("theme", "system")].setChecked(True)

        # document tools
        self.a_merge = self.act("Merge Files…", g(self.merge))
        self.a_split = self.act("Split Document…", g(self.split))
        self.a_insert = self.act("Insert Pages from File…", g(lambda: self.tab().sidebar.thumbs.insert_from_file()))
        self.a_rot_all = self.act("Rotate All Pages Right", g(
            lambda: self.model().edit(lambda d: ops.rotate_pages(d, range(d.page_count), 90), structural=True)))
        self.a_numbers = self.act("Add Page Numbers…", g(self.page_numbers))
        self.a_watermark = self.act("Add Watermark…", g(self.watermark))
        self.a_flatten = self.act("Flatten Annotations && Forms", g(self.flatten))
        self.a_protect = self.act("Password Protect…", g(self.protect))
        self.a_unprotect = self.act("Remove Password", g(self.unprotect))
        self.a_cert_sign = self.act("Sign with Certificate…", g(lambda: self.sign_with_certificate()),
                                    None, "Add a digital signature (from a .pfx / .p12 certificate) to a signed copy")
        self.a_cert_check = self.act("Check Signatures", g(self.check_signatures))
        self.a_compress_imgs = self.act("Downsample Images (smaller file)", g(self.downsample))
        self.a_ocr = self.act("Recognise Text (OCR)…", g(self.ocr_dialog), "Ctrl+Shift+R",
                              "Make scanned pages searchable and selectable: adds an invisible text layer")
        self.a_signature = self.act("My Signatures…", lambda: SignaturesDialog(self, "My signatures").exec())

        self.a_about = self.act("About Kulo", self.about)
        self.a_keys = self.act("Keyboard Shortcuts", self.shortcuts, "F1")

        # editing tools (exclusive)
        self.tool_group = QActionGroup(self)
        self.tool_actions = {}
        tools = [
            ("select", "Select", "V", "Select text, click links, fill forms, pick annotations"),
            ("hand", "Hand", "H", "Pan the page"),
            ("highlight", "Highlight", "Ctrl+Shift+H", "Highlight text"),
            ("underline", "Underline", None, "Underline text"),
            ("strike", "Strike", None, "Strike out text"),
            ("note", "Note", "N", "Sticky note"),
            ("textbox", "Add Text", "T", "Add a text box"),
            ("edittext", "Edit Text", "E", "Edit existing text in the PDF"),
            ("ink", "Draw", "D", "Freehand drawing"),
            ("rect", "Rect", "R", "Rectangle"),
            ("ellipse", "Ellipse", None, "Ellipse"),
            ("arrow", "Arrow", "A", "Arrow"),
            ("line", "Line", "L", "Line"),
            ("image", "Image", None, "Insert an image"),
            ("signature", "Sign", "S", "Place one of your saved signatures"),
            ("whiteout", "Whiteout", "W", "Cover content with white"),
            ("redact", "Redact", None, "Permanently remove content"),
        ]
        for key, label, sc, tip in tools:
            a = self.act(label, lambda _=False, k=key: self.set_tool(k), sc, tip, checkable=True,
                         icon={"textbox": "textbox"}.get(key, key))
            # icon-only buttons: the tooltip names the tool first, then what it does
            name = {"Rect": "Rectangle", "Sign": "Signature"}.get(label, label)
            keys = f"  ({QKeySequence(sc).toString()})" if sc else ""
            a.setToolTip(f"{name}{keys}" + (f"\n{tip}" if tip.lower() not in (label.lower(), name.lower()) else ""))
            # single-letter shortcuts must not fire while typing in the search box
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut if sc and len(sc) == 1 else Qt.WindowShortcut)
            self.tool_group.addAction(a)
            self.tool_actions[key] = a
        self.tool_actions["select"].setChecked(True)

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("&File")
        f.addActions([self.a_open])
        self.recent_menu = f.addMenu("Open Recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        f.addSeparator()
        f.addActions([self.a_save, self.a_save_as, self.a_optimize])
        f.addSeparator()
        f.addActions([self.a_export_text, self.a_export_md, self.a_export_img, self.a_print])
        f.addActions([self.a_export_notes, self.a_copy_notes])
        f.addSeparator()
        f.addActions([self.a_props, self.a_close, self.a_quit])
        e = mb.addMenu("&Edit")
        e.addActions([self.a_undo, self.a_redo])
        e.addSeparator()
        e.addActions([self.a_copy, self.a_find, self.a_find_next, self.a_find_prev])
        e.addSeparator()
        e.addAction(self.a_bookmark)
        e.addSeparator()
        tm = e.addMenu("Tools")
        tm.addActions(list(self.tool_actions.values()))
        e.addAction(self.a_signature)
        v = mb.addMenu("&View")
        v.addActions([self.a_zoom_in, self.a_zoom_out, self.a_zoom_100, self.a_fit_w, self.a_fit_p])
        v.addSeparator()
        v.addActions(list(self.a_layouts.values()))
        v.addSeparator()
        v.addActions([self.a_first, self.a_prev, self.a_next, self.a_last, self.a_goto])
        v.addSeparator()
        v.addActions([self.a_sidebar, self.a_night, self.a_full])
        th = v.addMenu("Theme")
        th.addActions(list(self.a_themes.values()))
        d = mb.addMenu("&Document")
        d.addActions([self.a_merge, self.a_split, self.a_insert, self.a_rot_all])
        d.addSeparator()
        d.addActions([self.a_numbers, self.a_watermark, self.a_flatten])
        d.addSeparator()
        d.addAction(self.a_ocr)
        d.addSeparator()
        d.addActions([self.a_protect, self.a_unprotect, self.a_compress_imgs])
        d.addSeparator()
        d.addActions([self.a_cert_sign, self.a_cert_check])
        h = mb.addMenu("&Help")
        h.addActions([self.a_keys, self.a_about])
