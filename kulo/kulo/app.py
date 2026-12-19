"""Main window."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel, QMainWindow, QMessageBox, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget, QHBoxLayout)

from . import adobo_theme
from .dialogs import CertSignDialog
from .document import DocModel
from .view import DocView
# every name the old module defined stays importable from kulo.app
from .app_common import FILTER, ZOOMS, TOOL_STYLE, SHAPES, PURPOSE, open_settings, DocumentTab
from .app_theme import ICON_DIR, themed_icon, THEME_TOKENS, STYLESHEET
from .app_menus import MenusMixin
from .app_toolbars import ToolbarsMixin
from .app_stylebar import StyleBarMixin
from .app_files import FilesMixin
from .app_docops import DocOpsMixin
from .app_commands import CommandsMixin


class MainWindow(MenusMixin, ToolbarsMixin, StyleBarMixin, FilesMixin, DocOpsMixin, CommandsMixin, QMainWindow):
    def __init__(self, files=()):
        super().__init__()
        self.settings = open_settings()
        self.setWindowTitle(f"Kulo — {PURPOSE}")
        self.setAcceptDrops(True)
        self.resize(self.settings.value("size", QSize(1280, 860)))
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setObjectName("docTabs")
        self.tabs.tabBar().setDrawBase(False)          # the stylesheet draws one quiet line instead
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.empty = self._empty_state()
        self.tabs.hide()
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tabs)
        lay.addWidget(self.empty)
        self.setCentralWidget(holder)
        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._update_actions()
        self.statusBar().showMessage("Ready")
        for f in files:
            self.open_file(f)

    def _empty_state(self) -> QWidget:
        """Shown when no document is open: what to do, and one button to do it."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)
        lay.addStretch(1)
        title = QLabel("No document open")
        title.setObjectName("emptyTitle")
        hint = QLabel("Open a PDF with Ctrl+O, or drop files here.")
        hint.setObjectName("emptyHint")
        button = QPushButton("Open a PDF…")
        button.setObjectName("emptyOpen")          # the screen's one primary action
        button.setMinimumWidth(130)
        button.clicked.connect(lambda: self.a_open.trigger())
        for x in (title, hint):
            x.setAlignment(Qt.AlignCenter)
            lay.addWidget(x)
        lay.addSpacing(10)
        lay.addWidget(button, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        return w

    # ================= helpers =================
    def tab(self) -> DocumentTab | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, DocumentTab) else None

    def view(self) -> DocView | None:
        t = self.tab()
        return t.view if t else None

    def model(self) -> DocModel | None:
        t = self.tab()
        return t.model if t else None

    def act(self, text, slot, shortcut=None, tip=None, checkable=False, icon=None):
        a = QAction(text, self)
        if icon is not None:
            self._icon_names[a] = icon
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip or shortcut:
            a.setToolTip(f"{tip or text}" + (f"  ({QKeySequence(shortcut).toString()})" if shortcut else ""))
        a.setCheckable(checkable)
        a.triggered.connect(slot)
        return a

    def _guard(self, fn):
        """Wrap an action so errors become a message box instead of a crash."""
        def run(*_):
            try:
                fn()
            except Exception as ex:  # noqa: BLE001
                QMessageBox.critical(self, "Kulo", f"{type(ex).__name__}: {ex}")
        return run

    # ---- "this looks like a scan" ----
    SCAN_SAMPLE = 12

    def sign_with_certificate(self, field=None):
        """Sign the document as it is now with a certificate, into a signed copy (opened in a new tab)."""
        from dahon import sign
        m = self.model()
        if m is None:
            return False
        if not sign.available():
            QMessageBox.information(self, "Sign with Certificate",
                                    "Certificate signatures need pyHanko: pip install pyhanko")
            return False
        dlg = CertSignDialog(self, field, self.settings)
        try:
            if not dlg.exec():
                return False
            vals = dlg.values()
        finally:
            dlg.password.clear()                         # don't keep the certificate's password around
            dlg.deleteLater()
        if m.password and QMessageBox.question(
                self, "Sign with Certificate",
                "The signed copy won't be password protected. Sign anyway?") != QMessageBox.Yes:
            return False
        base, _ = os.path.splitext(m.path or "Untitled.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save signed copy", base + "_signed.pdf", "PDF (*.pdf)")
        if not path:
            return False
        data = m.unchanged_bytes() if not m.password else None
        if data is None:                                 # edited (or protected): a clean, compacted copy
            copy = m.detached_copy()
            try:
                data = copy.tobytes(garbage=3)
            finally:
                copy.close()
        try:
            signed = sign.sign_pdf(data, vals["pfx"], vals["password"], field=field, reason=vals["reason"],
                                   location=vals["location"])
        except Exception as e:  # noqa: BLE001 - shown, never a crash
            QMessageBox.warning(self, "Sign with Certificate", f"Signing failed: {e}")
            return False
        try:
            with open(path, "wb") as f:
                f.write(signed)
        except OSError as e:
            QMessageBox.warning(self, "Sign with Certificate", f"Couldn't save the signed copy: {e}")
            return False
        self.open_file(path)
        self.statusBar().showMessage(f"Signed copy saved: {path}", 8000)
        return True

    def set_theme(self, name):
        self.settings.setValue("theme", name)
        apply_theme(QApplication.instance(), name)

    def closeEvent(self, e):
        while self.tabs.count():
            if not self.close_tab(self.tabs.count() - 1):
                e.ignore()
                return
        full = self.isMaximized() or self.isFullScreen()
        size = self.normalGeometry().size() if full else self.size()
        if not size.isEmpty():
            self.settings.setValue("size", size)
        e.accept()


def apply_theme(app: QApplication, name: str):
    """The suite's look (adobo_theme: Sarsa's colours) in the light or dark theme; 'system' follows the OS."""
    t = adobo_theme.apply(app, name, STYLESHEET.replace("@icon_dir", ICON_DIR.replace("\\", "/")))
    app.setFont(adobo_theme.ui_font(9.5))
    app.setProperty("adobo_canvas", t["canvas"])
    THEME_TOKENS.clear()
    THEME_TOKENS.update(t)
    for w in app.topLevelWidgets():
        if isinstance(w, MainWindow):
            w._apply_icons()


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "ocr":      # kulo ocr scan.pdf: no window
        from .ocr import cli
        sys.exit(cli(sys.argv[2:]))
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
    app = QApplication(sys.argv)
    app.setApplicationName("Kulo")
    app.setOrganizationName("Adobo")       # the suite
    app.setDesktopFileName("kulo")
    icon_path = os.path.join(os.path.dirname(__file__), "icon.svg")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    if sys.platform == "win32":            # its own taskbar button and icon, not Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Adobo.Kulo")
        except Exception:  # noqa: BLE001
            pass
    settings = open_settings()
    apply_theme(app, settings.value("theme", "system"))
    w = MainWindow([a for a in sys.argv[1:] if not a.startswith("-")])
    w.show()
    sys.exit(app.exec())
