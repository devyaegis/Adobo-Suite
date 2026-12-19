"""MainWindow's file handling: opening, tabs, recent files, saving, and drag-and-drop."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit, QMessageBox, QTabBar, QToolButton

from . import activity, adobo_theme
from .document import DocModel, PasswordError
from .app_common import FILTER, PURPOSE, DocumentTab
from .app_theme import themed_icon, THEME_TOKENS


class FilesMixin:
    """Opening, saving and closing documents."""

    # ================= tabs / files =================
    def open_dialog(self):
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        paths, _ = QFileDialog.getOpenFileNames(self, "Open", start, FILTER)
        for p in paths:
            self.open_file(p)

    def open_file(self, path):
        path = os.path.abspath(path)
        for i in range(self.tabs.count()):
            t = self.tabs.widget(i)
            if t.model.path and os.path.normcase(t.model.path) == os.path.normcase(path):
                self.tabs.setCurrentIndex(i)
                return
        if not os.path.exists(path):
            QMessageBox.warning(self, "Open", f"File not found:\n{path}")
            self._remove_recent(path)
            return
        name = os.path.basename(path)
        password, prompt = None, f"{name} is protected.\nPassword:"
        while True:
            try:
                model = DocModel(path, password)   # raises PasswordError if a password is needed
                break
            except PasswordError:
                password, ok = QInputDialog.getText(self, "Password", prompt, QLineEdit.Password)
                if not ok:
                    return
                prompt = f"Wrong password for {name}. Try again:"
            except Exception as ex:  # noqa: BLE001
                QMessageBox.critical(self, "Open", f"Couldn't open {name}:\n{ex}")
                return
        self._add_tab(model)
        self._add_recent(path)
        self.settings.setValue("last_dir", os.path.dirname(path))
        if model.repaired:
            self.statusBar().showMessage(f"Repaired a damaged file: {name} (the file itself is unchanged until you "
                                         "save)", 10000)

    def _add_tab(self, model):
        tab = DocumentTab(model, self.settings)
        v = tab.view
        v.page_changed.connect(self._on_page)
        v.zoom_changed.connect(self._on_zoom)
        v.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        v.search_progress.connect(lambda done, n, v=v: v is self.view() and done < n and self.statusBar().showMessage(
            f"Searching… {done} of {n} pages, {len(v.hits)} found", 2000))
        v.search_finished.connect(lambda n, v=v: v is self.view() and not n and self.statusBar().showMessage(
            f"No matches for “{(v._search_q or ('',))[0]}”", 5000))
        v.sign_field.connect(lambda name, m=model: m is self.model() and self.sign_with_certificate(name))
        model.changed.connect(lambda _: self._update_actions())
        model.dirty_changed.connect(lambda _: self._update_titles())
        idx = self.tabs.addTab(tab, model.title)
        self.tabs.setTabToolTip(idx, model.path or "")
        close = QToolButton()           # a quiet × instead of the style's red close icon
        close.setObjectName("tabClose")
        close.setText("×")
        close.setToolTip("Close (Ctrl+W)")
        close.setFocusPolicy(Qt.NoFocus)
        close.setCursor(Qt.ArrowCursor)
        close.clicked.connect(lambda: self.close_tab(self.tabs.indexOf(tab)))
        self.tabs.tabBar().setTabButton(idx, QTabBar.RightSide, close)
        self.tabs.setCurrentIndex(idx)
        self.tabs.show()
        self.empty.hide()
        v.style.update(self._defaults)
        v.annot_selected.connect(lambda info, v=v: v is self.view() and self._show_style(info))
        v.tool_done.connect(lambda: self.set_tool("select"))
        v.editor_opened.connect(lambda spec, v=v: v is self.view() and self._show_editor_style(spec))
        v.set_tool(self._current_tool())
        v.set_night(self.a_night.isChecked())
        v.layout_changed.connect(lambda _k, v=v: v is self.view() and self._show_layout())
        t = THEME_TOKENS or adobo_theme.tokens("light")
        tab.sidebar.outline_panel.set_icons(lambda n: themed_icon(n, t))
        tab.sidebar.setVisible(self.a_sidebar.isChecked())   # F4 applies to every tab, new ones too
        QTimer.singleShot(0, v.relayout)
        tab.hint_go.clicked.connect(lambda: self._hint_recognise(tab))
        tab.hint_no.clicked.connect(lambda: self._hint_not_now(tab))
        QTimer.singleShot(150, lambda: self._check_scan(tab))

    def _check_scan(self, tab):
        """Offer text recognition when most of the first pages are images without text. Never runs it by itself."""
        from . import ocr
        m = tab.model
        if m.path and m.path in (self.settings.value("ocr_not_now", [], type=list) or []):
            return
        n = min(m.page_count, self.SCAN_SAMPLE)
        if not n:
            return
        try:
            scans = sum(1 for i in range(n) if ocr.needs_ocr(m.doc[i]))
        except RuntimeError:      # the tab was closed meanwhile
            return
        if scans < max(1, round(n * 0.6)):
            return
        whole = "This document" if m.page_count <= n and scans == n else "This looks like a scan: it"
        tab.hint_text.setText(f"{whole} has pages without text, so they can't be searched or selected yet.")
        tab.hint.show()

    def _hint_recognise(self, tab):
        self.tabs.setCurrentWidget(tab)
        self.ocr_dialog()

    def _hint_not_now(self, tab):
        tab.hint.hide()
        if tab.model.path:
            seen = list(self.settings.value("ocr_not_now", [], type=list) or [])
            if tab.model.path not in seen:
                self.settings.setValue("ocr_not_now", (seen + [tab.model.path])[-200:])

    def close_tab(self, idx):
        if idx < 0:
            return False
        t = self.tabs.widget(idx)
        if t.model.dirty:
            self.tabs.setCurrentIndex(idx)
            r = QMessageBox.question(self, "Unsaved changes", f"Save changes to {t.model.title}?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                return False
            if r == QMessageBox.Save and not self.save():
                return False
        t.record_reading()
        self.tabs.removeTab(idx)
        t.model.close()          # stops its background renderer, if any
        t.deleteLater()
        if self.tabs.count() == 0:
            self.tabs.hide()
            self.empty.show()
        self._update_actions()
        return True

    def _on_tab_changed(self, _):
        self._update_actions()
        v = self.view()
        if v:
            self._on_page(v.current_page)
            self._on_zoom(v.zoom)
            self._show_layout()
            v.set_tool(self._current_tool())
            self._show_style(v.sel.get("info") if v.sel else None)

    def _update_titles(self):
        for i in range(self.tabs.count()):
            m = self.tabs.widget(i).model
            self.tabs.setTabText(i, ("● " if m.dirty else "") + m.title)
        m = self.model()
        self.setWindowTitle(f"{('● ' if m.dirty else '')}{m.title} — Kulo" if m else f"Kulo — {PURPOSE}")

    def _update_actions(self):
        m = self.model()
        has = m is not None
        for a in self.findChildren(QAction):
            if a in (self.a_open, self.a_quit, self.a_about, self.a_keys, self.a_merge, self.a_signature,
                     self.a_dup, self.a_del_obj,
                     self.a_full, self.a_sidebar) or a in self.a_themes.values() or a.menu():
                continue
            a.setEnabled(has)
        if has:
            self.a_undo.setEnabled(m.can_undo())
            self.a_redo.setEnabled(m.can_redo())
            self.page_spin.setMaximum(m.page_count)
            self.page_total.setText(f" / {m.page_count} ")
        else:
            self.page_total.setText(" / 0 ")
        if hasattr(self, "status_nav"):
            self.status_nav.setVisible(has)
        self._update_titles()

    # ---------- recent ----------
    def _recent(self):
        r = self.settings.value("recent", [])
        return [r] if isinstance(r, str) else list(r or [])

    def _add_recent(self, path):
        r = [p for p in self._recent() if os.path.normcase(p) != os.path.normcase(path)]
        self.settings.setValue("recent", ([path] + r)[:12])

    def _remove_recent(self, path):
        self.settings.setValue("recent", [p for p in self._recent() if p != path])

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self._recent():
            self.recent_menu.addAction(p, lambda p=p: self.open_file(p))
        if not self._recent():
            self.recent_menu.addAction("(none)").setEnabled(False)

    # ================= saving =================
    def _write(self, m, path=None) -> bool:
        """Save m; on failure (file open in another app, read-only folder…) say so and return False,
        so closing a tab or the window never discards changes that weren't written."""
        n = m.signatures_broken_by_saving()
        if n:
            # Saving rewrites the whole file; an incremental update that keeps signatures valid isn't written
            # (it needs the original's encryption and cross-reference format reproduced exactly), so ask first.
            sigs = "1 signature" if n == 1 else f"{n} signatures"
            answer = QMessageBox.warning(
                self, "Signed document",
                f"{os.path.basename(m.path or m.title)} is digitally signed. Saving will invalidate {sigs}: "
                "a signature check will report that the document was changed after signing.\n\nSave anyway?",
                QMessageBox.Save | QMessageBox.Cancel, QMessageBox.Cancel)
            if answer != QMessageBox.Save:
                return False
        try:
            m.save(path)
        except Exception as ex:  # noqa: BLE001
            QMessageBox.critical(self, "Couldn't save",
                                 f"{os.path.basename(path or m.path or m.title)} wasn't saved:\n{ex}")
            return False
        if n:
            m.signed = 0                  # the user has been told; the saved file no longer holds valid ones
        if m.marks_made:
            activity.record("kulo", "highlight", amount=m.marks_made, unit="highlights", ref=path or m.path)
            m.marks_made = 0
        return True

    def save(self):
        m = self.model()
        if not m:
            return False
        # converted documents (EPUB, images…) ask where to save, instead of writing next to the original
        if not m.path or not m.path.lower().endswith(".pdf") or m.converted:
            return self.save_as()
        if not self._write(m):
            return False
        self.statusBar().showMessage(f"Saved {m.path}", 5000)
        self._update_titles()
        return True

    def save_as(self):
        m = self.model()
        if not m:
            return False
        path, _ = QFileDialog.getSaveFileName(self, "Save As", m.path or "Untitled.pdf", "PDF (*.pdf)")
        if not path:
            return False
        if not self._write(m, path):
            return False
        idx = self.tabs.currentIndex()
        self.tabs.setTabToolTip(idx, path)
        self._add_recent(path)
        self.statusBar().showMessage(f"Saved {path}", 5000)
        self._update_titles()
        return True

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.open_file(u.toLocalFile())
