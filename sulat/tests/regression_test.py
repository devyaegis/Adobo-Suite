"""Regression tests for fixed bugs: QT_QPA_PLATFORM=offscreen python tests/regression_test.py"""
import os
os.environ["ISIP_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-isip")   # never record test runs
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("SULAT_DATA", tempfile.mkdtemp())
os.environ["OLLAMA_HOST"] = "http://127.0.0.1:9"   # nothing listens here: Gisa must fail politely

import docx  # noqa: E402
from PySide6.QtCore import QMimeData  # noqa: E402
from PySide6.QtGui import QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import make_samples  # noqa: E402
from sulat import llm  # noqa: E402
from sulat.review import _page_range, run_review  # noqa: E402

root = make_samples.main(tempfile.mkdtemp())

# --- abbreviated page ranges (MLA "201–2", Chicago "145–47") are expanded, not read as a backwards range
assert _page_range(["201", "2"]) == ["201", "202"]
assert _page_range(["145", "47"]) == ["145", "146", "147"]
assert _page_range(["12", "14"]) == ["12", "13", "14"]
assert _page_range(["xii", "xiv"]) == ["xii", "xiv"]
pdf = os.path.join(root, "references", "Smith_Jones_2020_urban_heat.pdf")
body = ("Heat matters. “Green roofs and street trees lowered surface temperatures by up to four degrees” "
        "(Smith & Jones, 2020, pp. {}).\n\nReferences\n\nSmith, A., & Jones, M. (2020). Urban heat islands and "
        "public health in Southeast Asian cities. Journal of Applied Urban Studies, 8(3), 201–204.\n")
ok = run_review(body.format("202–3"), [pdf], plagiarism=False)
assert not any("Wrong page" in i.message for i in ok.issues), [i.message for i in ok.issues]
bad = run_review(body.format("210–11"), [pdf], plagiarism=False)
assert any("Wrong page" in i.message for i in bad.issues), [i.message for i in bad.issues]
print("abbreviated page ranges ok")

# --- "Search the web too" in the desktop app runs without a library store (used to crash on the cache)
from sulat import web  # noqa: E402


class _Page:
    headers = {"content-type": "text/plain"}
    encoding = "utf-8"

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        yield ("word " * 40).encode()


_get, web.requests.get = web.requests.get, lambda *a, **k: _Page()
try:
    got = web.fetch("https://example.org/page", None)
finally:
    web.requests.get = _get
assert got is not None and got.text.startswith("word"), got
print("web fetch without store ok")

# --- Gisa explains a missing Ollama instead of printing a raw exception
try:
    llm.critique("Some text to critique here.")
    raise AssertionError("expected a connection error")
except Exception as e:  # noqa: BLE001
    assert "isn't running" in llm.describe_error(e), llm.describe_error(e)
print("ollama error message ok")

app = QApplication(sys.argv[:1])
from sulat.desktop import app as dapp  # noqa: E402
from sulat.desktop import docio  # noqa: E402

dapp.apply_look(app)

# --- .docx save survives control characters (form feeds from PDF text, vertical tabs from Word)
d = QTextDocument()
d.setPlainText("Page one\x0cPage two\x0bline\x07 bell")
out = os.path.join(root, "ctrl.docx")
docio.save(out, d)
assert docx.Document(out).paragraphs[0].text == "Page one\nPage two\nline bell", docx.Document(out).paragraphs[0].text
print("docx control characters ok")

w = dapp.MainWindow()
w.show()

# --- the app stylesheet must not change the document font: new text is Calibri 11 like the toolbar says
f = w.editor.document().defaultFont()
assert (f.family(), f.pointSizeF()) == (docio.BASE_FONT, docio.BASE_SIZE), (f.family(), f.pointSizeF())
print("editor font ok")

# --- Markdown source mode pastes plain text, never rich formatting
w.set_md_mode(True)
m = QMimeData()
m.setHtml("<b style='background:yellow'>bold</b> text")
m.setText("bold text")
w.editor.insertFromMimeData(m)
c = w.editor.textCursor()
c.setPosition(1)
assert w.editor.toPlainText() == "bold text" and c.charFormat().fontWeight() < 600
w.set_md_mode(False)
print("markdown paste ok")

# --- a failed open doesn't leave the editor in the other file's mode (which would save in the wrong format)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)
w.editor.document().setModified(False)
w.open_path(os.path.join(root, "missing.md"))
assert not w.md_mode
print("failed open ok")

# --- a new document doesn't inherit the previous document's copied-text score
w.plag_score = 37.0
w.new_doc()
assert w.plag_score is None and w.review_panel.score.text() == ""
w.editor.insertPlainText("A new draft (Smith & Jones, 2020).")
w._set_result(run_review(w.editor.toPlainText(), [], plagiarism=False), full=False)
assert not w.result.plagiarism_ran and w.review_panel.score.text() == ""
print("score reset ok")

# --- one Find dialog, reused
w.find_dialog()
first = w._find_dlg
w.find_dialog()
assert w._find_dlg is first
first.close()
print("find dialog ok")

w.editor.document().setModified(False)
w.close()
print("ALL REGRESSION TESTS PASSED")
