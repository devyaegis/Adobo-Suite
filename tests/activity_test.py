"""Isip hooks: reading a PDF and saving highlights write learning events (and nothing when Isip isn't set up)."""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
home = os.path.join(tmp, "Isip")
os.makedirs(home)
os.environ["ISIP_HOME"] = home
os.environ["PAGBABASA_SETTINGS"] = os.path.join(tmp, "settings.ini")
os.environ["PAGBABASA_NO_WORKERS"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pagbabasa import activity, app as fapp  # noqa: E402

QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Discard)
src = os.path.join(tmp, "paper.pdf")
shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo.pdf"), src)

qapp = QApplication([])
win = fapp.MainWindow([src])
tab = win.tabs.widget(0)
assert tab.model.marks_made == 0

# a page counts after READ_SECONDS on screen; a page flicked past doesn't
tab.READ_SECONDS = 3600
tab._track_page(1)
assert tab.pages_read == set(), "pages flicked past aren't read"
tab.READ_SECONDS = 0
tab._track_page(2)
tab._track_page(3)

# highlights are counted when they're saved
tab.model.marks_made = 2
tab.model._dirty = True
assert win.save()
assert tab.model.marks_made == 0

# opened from an Isip skill: Export Highlights defaults to that skill's notes folder, and doesn't become the default
from pagbabasa import notes_export  # noqa: E402
skill_notes = os.path.join(tmp, "Vault", "Isip", "notes")
os.environ["PAGBABASA_NOTES_DIR"] = skill_notes
dlg = notes_export.ExportDialog(tab.model, win.settings, win)
assert dlg.folder.text() == skill_notes, dlg.folder.text()
del os.environ["PAGBABASA_NOTES_DIR"]
dlg2 = notes_export.ExportDialog(tab.model, win.settings, win)
assert dlg2.folder.text() != skill_notes

win.close_tab(0)
evs = activity.read_events(home)
kinds = {e["kind"]: e for e in evs}
assert set(kinds) == {"read", "highlight"}, evs
assert kinds["read"]["amount"] == 3 and kinds["read"]["unit"] == "pages" and kinds["read"]["app"] == "pagbabasa"
assert os.path.normcase(kinds["read"]["ref"]) == os.path.normcase(src)
assert kinds["highlight"]["amount"] == 2

# no Isip folder: the app works and nothing is written anywhere
os.environ["ISIP_HOME"] = os.path.join(tmp, "missing")
win.open_file(src)
t2 = win.tabs.widget(0)
t2.READ_SECONDS = 0
t2._track_page(1)
win.close_tab(0)
assert not os.path.exists(os.path.join(tmp, "missing")) and len(activity.read_events(home)) == 2
win.close()
print("ALL ACTIVITY TESTS PASSED")
