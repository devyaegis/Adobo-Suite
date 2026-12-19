"""MainWindow's view commands: layout, bookmarks, zoom, tools, search, go-to, display toggles, help."""
from __future__ import annotations

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from . import __version__
from .app_common import PURPOSE, SHAPES


class CommandsMixin:
    """Navigation and view commands."""

    def _on_page(self, i):
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(i + 1)
        self.page_spin.blockSignals(False)

    # ---------- page layout & bookmarks ----------
    def set_page_layout(self, key):
        v = self.view()
        if v:
            v.set_page_layout(key)       # remembered (globally: Kulo keeps no per-document state)
        else:
            self.settings.setValue("page_layout", key)
        self._show_layout()

    def _show_layout(self):
        """The status bar's layout button and the View menu show the current tab's layout."""
        v = self.view()
        key = v.page_layout if v else self.settings.value("page_layout", "single")
        a = self.a_layouts.get(key) or self.a_layouts["single"]
        a.setChecked(True)
        self.layout_button.setIcon(a.icon())
        self.layout_button.setToolTip(f"Page layout: {a.text()}")

    def add_bookmark(self):
        t = self.tab()
        if not t:
            return
        if not self.a_sidebar.isChecked():
            self.a_sidebar.setChecked(True)
            self.toggle_sidebar()
        t.sidebar.setCurrentWidget(t.sidebar.outline_panel)
        t.sidebar.outline.add_bookmark()

    def _on_zoom(self, z):
        v = self.view()
        if v and v.fit == "width":
            text = "Fit Width"
        elif v and v.fit == "page":
            text = "Fit Page"
        else:
            text = f"{round(z * 100)}%"
        self.zoom_box.setEditText(text)

    def _zoom_from_box(self):
        v = self.view()
        if not v:
            return
        t = self.zoom_box.currentText().strip().lower()
        if t.startswith("fit w"):
            v.set_zoom(0, "width")
        elif t.startswith("fit p"):
            v.set_zoom(0, "page")
        else:
            try:
                v.set_zoom(float(t.rstrip("%")) / 100)
            except ValueError:
                pass
        v.canvas.setFocus()

    # ================= view =================
    def _current_tool(self):
        for k, a in self.tool_actions.items():
            if a.isChecked():
                return k
        return "select"

    def set_tool(self, key):
        if key == "signature" and not self._choose_signature():
            key = "select"
        self.tool_actions[key].setChecked(True)
        self._sync_tool_opacity()
        if key in SHAPES:
            self._pick_shape(key)
        v = self.view()
        if v:
            v.set_tool(key)
            v.canvas.setFocus()
        if not (v and (v.sel or v.editor is not None)):
            self._show_style(None)       # the style bar follows the tool

    def _choose_signature(self) -> bool:
        """Before signing: draw one if there are none, pick one if there are several. False = cancelled."""
        from .dialogs import SignatureDialog, SignaturesDialog, list_signatures, set_current_signature
        names = list_signatures()
        if len(names) == 1:
            set_current_signature(names[0])
            return True
        dlg = SignaturesDialog(self) if names else SignatureDialog(self)
        try:
            return bool(dlg.exec())
        finally:
            dlg.deleteLater()

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _do_search(self):
        v = self.view()
        if not v:
            return
        text = self.search.text()
        q = (text, self.case_box.isChecked(), self.word_box.isChecked())
        if v.hits and getattr(v, "_last_q", None) == q:
            v.next_hit(-1 if QApplication.keyboardModifiers() & Qt.ShiftModifier else 1)
            return
        v._last_q = q
        v.search(*q)            # finishes in the background on long documents (see _add_tab for its messages)

    def goto_dialog(self):
        m = self.model()
        if m:
            n, ok = QInputDialog.getInt(self, "Go to page", "Page:", self.view().current_page + 1, 1, m.page_count)
            if ok:
                self.view().go_to_page(n - 1)

    def toggle_sidebar(self):
        for i in range(self.tabs.count()):
            self.tabs.widget(i).sidebar.setVisible(self.a_sidebar.isChecked())

    def toggle_night(self):
        for i in range(self.tabs.count()):
            self.tabs.widget(i).view.set_night(self.a_night.isChecked())

    def toggle_full(self):
        if self.a_full.isChecked():
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
        elif getattr(self, "_was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()

    # ================= misc =================
    def about(self):
        QMessageBox.about(self, "About Kulo",
                          f"<b>Kulo {__version__}</b> — {PURPOSE}<br>Part of the Adobo Suite. Fast and offline, for Windows and Linux.<br><br>"
                          f"{pymupdf.VersionBind} · {pymupdf.VersionFitz}")

    def shortcuts(self):
        rows = []
        for a in self.findChildren(QAction):
            if not a.shortcut().isEmpty() and a.text():
                rows.append(f"<tr><td>{a.text().replace('&', '')}</td><td><b>{a.shortcut().toString()}</b></td></tr>")
        QMessageBox.information(self, "Keyboard shortcuts",
                                "<table cellpadding=3>" + "".join(sorted(set(rows))) + "</table>"
                                "<p>Ctrl+wheel zooms · middle-drag pans · Del removes selected annotation/page</p>")
