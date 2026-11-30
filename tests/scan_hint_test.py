"""The "looks like a scan" bar: shown for scans only, Not now is remembered, Recognise Text opens OCR."""
import os
import sys
import tempfile
import time

os.environ["ISIP_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-isip")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
tmp = tempfile.mkdtemp()
os.environ["PAGBABASA_SETTINGS"] = os.path.join(tmp, "settings.ini")
import pymupdf  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pagbabasa import app as fapp  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None


def make(path, scanned):
    out = pymupdf.open()
    for n in range(3):
        src = pymupdf.open()
        p = src.new_page()
        p.insert_text((72, 100), f"Franchise report page {n + 1}: operators and routes.", fontsize=16)
        if scanned:
            sp = out.new_page(width=p.rect.width, height=p.rect.height)
            sp.insert_image(sp.rect, pixmap=p.get_pixmap(dpi=120))
        else:
            out.insert_pdf(src)
    out.save(path)


scan, text = os.path.join(tmp, "scan.pdf"), os.path.join(tmp, "text.pdf")
make(scan, True)
make(text, False)

qapp = QApplication([])


def settle(ms=400):
    end = time.time() + ms / 1000
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.01)


for theme in ("light", "dark"):
    fapp.apply_theme(qapp, theme)
    win = fapp.MainWindow([scan, text])
    win.resize(1100, 720)
    win.show()
    settle()
    t_scan, t_text = win.tabs.widget(0), win.tabs.widget(1)
    assert not t_scan.hint.isHidden() and "can't be searched" in t_scan.hint_text.text(), t_scan.hint_text.text()
    assert t_text.hint.isHidden(), "a normal PDF gets no bar"
    if shots:
        win.tabs.setCurrentIndex(0)
        settle(300)
        win.grab().save(os.path.join(shots, f"scan_hint_{theme}.png"))
    if theme == "light":
        # Recognise Text opens the OCR dialog for this tab (dialog stubbed)
        called = []
        win.ocr_dialog = lambda: called.append(win.model())
        win.tabs.setCurrentIndex(1)
        t_scan.hint_go.click()
        assert called and called[0] is t_scan.model and win.tabs.currentWidget() is t_scan
        # Not now hides it and is remembered for this file
        t_scan.hint_no.click()
        assert t_scan.hint.isHidden()
        win.close()
        win2 = fapp.MainWindow([scan])
        win2.show()
        settle()
        assert win2.tabs.widget(0).hint.isHidden(), "Not now is remembered"
        win2.close()
        os.remove(os.environ["PAGBABASA_SETTINGS"])     # fresh settings for the dark run
    else:
        win.close()
print("scan_hint_test ok")
