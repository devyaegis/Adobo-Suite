"""Sarsa as a desktop app: its own window (Qt's built-in web view, the same Qt as Kulo and Hain), its own icon and
taskbar button, no browser needed. Closing the window stops Sarsa.

Links to other sites open in your normal browser; Sarsa's own pages stay in the window. The window remembers its
size and place. Ctrl+R / F5 reloads, Alt+Left / Alt+Right go back and forward, Ctrl+= / Ctrl+- / Ctrl+0 zoom.
"""
from __future__ import annotations

import os
import sys
import time
import urllib.request

APP_ID = "Adobo.Sarsa"      # Windows taskbar identity (the Start menu shortcut carries the same one)
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "sarsa.svg")


def available() -> bool:
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
    except ImportError:
        return False
    return True


def _wait_until_up(url: str, seconds: float = 20) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            urllib.request.urlopen(url + "alive", timeout=1).close()
            return True
        except Exception:  # noqa: BLE001
            time.sleep(0.1)
    return False


def run(url: str, data_dir: str) -> int:
    """Show Sarsa at `url` (its server must be starting or running) until the window is closed."""
    if sys.platform == "win32":                       # its own taskbar button and icon, not Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:  # noqa: BLE001
            pass
    from PySide6.QtCore import QSettings, QUrl
    from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QMainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Sarsa")
    app.setOrganizationName("Adobo")
    app.setDesktopFileName("sarsa")                   # Linux: matched to sarsa.desktop for the taskbar icon
    app.setWindowIcon(QIcon(ICON))
    home = QUrl(url)

    def ours(u: QUrl) -> bool:
        return u.host() == home.host() and u.port() == home.port()

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, u, kind, main_frame):        # noqa: N802 (Qt's name)
            if main_frame and u.scheme() in ("http", "https") and not ours(u):
                QDesktopServices.openUrl(u)            # other sites: the normal browser
                return False
            return super().acceptNavigationRequest(u, kind, main_frame)

        def createWindow(self, _kind):                 # noqa: N802  target=_blank links
            return Outside(self.profile(), self)

        def javaScriptConsoleMessage(self, level, message, line, source):   # noqa: N802  into sarsa.log
            if level != QWebEnginePage.JavaScriptConsoleMessageLevel.InfoMessageLevel:
                print(f"[window] {message} ({source}:{line})", file=sys.stderr)

    class Outside(QWebEnginePage):
        """A page for links meant to open in a new window: Sarsa's own load here, anything else in the browser."""
        def acceptNavigationRequest(self, u, kind, main_frame):        # noqa: N802
            if ours(u):
                view.load(u)
            else:
                QDesktopServices.openUrl(u)
            self.deleteLater()
            return False

    profile = QWebEngineProfile("sarsa", app)          # kept between runs: theme, open tabs and other page settings
    store = os.path.join(data_dir, "Adobo", "sarsa-app")
    profile.setPersistentStoragePath(store)
    profile.setCachePath(os.path.join(store, "cache"))
    profile.downloadRequested.connect(lambda d: d.accept())   # exports go to your Downloads folder

    win = QMainWindow()
    view = QWebEngineView(win)
    page = Page(profile, view)
    view.setPage(page)
    win.setCentralWidget(view)
    win.setWindowTitle("Sarsa")
    win.setWindowIcon(QIcon(ICON))
    view.titleChanged.connect(lambda t: win.setWindowTitle(t or "Sarsa"))

    settings = QSettings("Adobo", "Sarsa")
    if not win.restoreGeometry(settings.value("window") or b""):
        win.resize(1320, 900)
    zoom = float(settings.value("zoom", 1.0))
    view.setZoomFactor(zoom)

    def set_zoom(z: float):
        z = min(max(round(z, 2), 0.5), 2.5)
        view.setZoomFactor(z)
        settings.setValue("zoom", z)

    for keys, act in ((("Ctrl+R", "F5"), view.reload), (("Alt+Left",), view.back), (("Alt+Right",), view.forward),
                      (("Ctrl+=", "Ctrl++"), lambda: set_zoom(view.zoomFactor() + 0.1)),
                      (("Ctrl+-",), lambda: set_zoom(view.zoomFactor() - 0.1)), (("Ctrl+0",), lambda: set_zoom(1.0))):
        for k in keys:
            QShortcut(QKeySequence(k), win, act)

    app.aboutToQuit.connect(lambda: settings.setValue("window", win.saveGeometry()))
    win.show()
    view.setHtml("<body style='background:#f6f5f2;font:15px system-ui;color:#888;display:grid;place-items:center;"
                 "height:90vh'>Opening Sarsa…</body>")
    app.processEvents()
    if not _wait_until_up(url):
        view.setHtml("<body style='font:15px system-ui;padding:40px'>Sarsa didn't start. "
                     "Run <code>sarsa</code> in a terminal to see why.</body>")
    else:
        view.load(home)
    shot = os.environ.get("SARSA_WINDOW_SHOT")        # for checking the window: save what it shows, then close
    if shot:
        from PySide6.QtCore import QTimer
        view.loadFinished.connect(lambda ok: ok and QTimer.singleShot(2500, lambda: (view.grab().save(shot),
                                                                                    app.quit())))
    return app.exec()
