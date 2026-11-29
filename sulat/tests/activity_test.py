"""Isip hook: saving a document records the words added since the last save (never words removed)."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
tmp = tempfile.mkdtemp()
home = os.path.join(tmp, "Isip")
os.makedirs(home)
os.environ["ISIP_HOME"] = home
os.environ["SULAT_DATA"] = os.path.join(tmp, "data")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication  # noqa: E402

from sulat import activity  # noqa: E402
from sulat.desktop import app as dapp  # noqa: E402

qapp = QApplication(sys.argv[:1])
w = dapp.MainWindow()
doc = os.path.join(tmp, "essay.docx")

w.editor.setPlainText("One two three four five.")
assert w._write(doc)
w.path = doc
w.editor.setPlainText("One two three four five. Six seven eight.")
assert w._write(doc)
w.editor.setPlainText("One two.")                       # deleting isn't negative work
assert w._write(doc)
w.open_path(doc)                                         # reopening sets the baseline: no event without new words
assert w._write(doc)

evs = [e for e in activity.read_events(home) if e["kind"] == "write"]
assert [e["amount"] for e in evs] == [5, 3], evs
assert all(e["app"] == "sulat" and os.path.normcase(e["ref"]) == os.path.normcase(doc) for e in evs)
w.editor.document().setModified(False)
w.close()
print("ALL ACTIVITY TESTS PASSED")
