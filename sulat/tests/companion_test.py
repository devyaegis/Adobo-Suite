"""Saving .md and .docx together: the copy is written and marked, real documents are never overwritten,
and a copy you edited elsewhere is left alone.  python tests/companion_test.py"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
tmp = tempfile.mkdtemp()
os.environ["ISIP_HOME"] = os.path.join(tmp, "no-isip")
os.environ["SULAT_DATA"] = os.path.join(tmp, "data")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import docx  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from sulat.desktop import app as dapp  # noqa: E402
from sulat.desktop import companion  # noqa: E402

qapp = QApplication(sys.argv[:1])
from PySide6.QtCore import QSettings  # noqa: E402
_settings = QSettings("Verity", "VerityWrite")
_saved = _settings.value("save_both")                  # this test flips the switch; put yours back afterwards
_settings.remove("save_both")
w = dapp.MainWindow()
assert not w.a_both.isChecked(), "off by default: Sulat saves .md only"
assert w._write(os.path.join(tmp, "plain.md")) and not os.path.exists(os.path.join(tmp, "plain.docx"))
w.a_both.setChecked(True)


def status():
    return w.statusBar().currentMessage()


# 1. a Markdown paper gets a Word copy (citations rendered), marked as a copy
md = os.path.join(tmp, "paper.md")
w.set_md_mode(True)
w.editor.setPlainText("# Urban transit\n\nFrequency is freedom.\n")
assert w._write(md)
docx_copy = os.path.join(tmp, "paper.docx")
assert os.path.isfile(docx_copy) and companion.is_copy(docx_copy) and not companion.is_copy(md)
assert "Frequency is freedom." in "\n".join(p.text for p in docx.Document(docx_copy).paragraphs)
assert "paper.docx" in status()
assert open(md, encoding="utf-8").read().startswith("# Urban transit"), "the original stays as written"

# 2. a Word paper gets a Markdown copy for Obsidian, with the marker on top
w.set_md_mode(False)
w.editor.setPlainText("Essay body text.")
essay = os.path.join(tmp, "essay.docx")
assert w._write(essay)
essay_md = os.path.join(tmp, "essay.md")
text = open(essay_md, encoding="utf-8").read()
assert text.startswith("<!-- Sulat copy of essay.docx") and "Essay body text." in text

# 3. saving again refreshes the copy
w.editor.setPlainText("Essay body text, revised.")
time.sleep(1.1)
assert w._write(essay)
assert "revised" in open(essay_md, encoding="utf-8").read()

# 4. a copy edited after the last save (say, in Obsidian) is kept, and the save still succeeds
later = time.time() + 30
os.utime(essay_md, (later, later))
w.editor.setPlainText("Essay body text, third version.")
assert w._write(essay)
assert "third" not in open(essay_md, encoding="utf-8").read() and "Kept essay.md" in status()

# 5. a real document with the same name is never overwritten
real = os.path.join(tmp, "thesis.docx")
d = docx.Document()
d.add_paragraph("My real thesis.")
d.save(real)
before = open(real, "rb").read()
w.set_md_mode(True)
w.editor.setPlainText("# Thesis notes\n")
assert w._write(os.path.join(tmp, "thesis.md"))
assert open(real, "rb").read() == before and "separate document" in status()

# 6. switched off again: only the file you saved
w.a_both.setChecked(False)
assert w._write(os.path.join(tmp, "solo.md")) and not os.path.exists(os.path.join(tmp, "solo.docx"))

# .txt has no pair
assert companion.other_path("a.txt") is None and companion.other_path("A.MD").endswith(".docx")
w.editor.document().setModified(False)
w.close()
if _saved is None:
    _settings.remove("save_both")
else:
    _settings.setValue("save_both", _saved)
print("ALL COMPANION TESTS PASSED")
