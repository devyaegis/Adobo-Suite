"""Headless GUI test: QT_QPA_PLATFORM=offscreen python tests/gui_test.py [screenshot_dir]"""
import os
os.environ["ISIP_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-isip")   # never record test runs
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("SULAT_DATA", tempfile.mkdtemp())

from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import make_samples  # noqa: E402
from sulat.desktop import app as dapp  # noqa: E402
from sulat.desktop import docio  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
root = make_samples.main(tempfile.mkdtemp())
doc_path = os.path.join(root, "Literature Review.docx")

qapp = QApplication(sys.argv[:1])
qapp.setStyleSheet(dapp.STYLE)
w = dapp.MainWindow()
w.resize(1700, 1000)
w.show()
w.open_path(doc_path)


def wait(cond, secs=60):
    t = time.time()
    while not cond():
        qapp.processEvents()
        time.sleep(0.02)
        assert time.time() - t < secs, "timeout"
    for _ in range(20):
        qapp.processEvents()


wait(lambda: w.result is not None and not w.full_running)
res = w.result
assert len(res.refdocs) == 3, res.refdocs
msgs = [i.message for i in res.issues]
assert any("Wrong page" in m for m in msgs), msgs
assert any("not in the reference list" in m for m in msgs), msgs
assert any("no citation in this sentence" in m for m in msgs), msgs
assert w.review_panel.list.count() == len(res.issues), (w.review_panel.list.count(), len(res.issues))
print("check ok:", len(res.issues), "issues,", res.score, "% copied")

# click into the Garcia et al. citation -> source pane shows printed p. 13
text = w.editor.document().toPlainText()
pos = text.index("Garcia et al., 2021, p. 13") + 3
c = w.editor.textCursor()
c.setPosition(pos)
w.editor.setTextCursor(c)
wait(lambda: True)
v = w.source.view()
assert v is not None and w.source.current.endswith("Garcia_Patel_Chen_2021_mobility.pdf"), w.source.current
assert v.current_page == 1, v.current_page        # PDF page 2 = printed p. 13
assert "p. 13" in w.source.where.text(), w.source.where.text()
print("citation jump ok:", w.source.where.text())
if shots:
    os.makedirs(shots, exist_ok=True)
    w.grab().save(os.path.join(shots, "write_main.png"))

# click the "wrong page" issue
for i in range(w.review_panel.list.count()):
    it = w.review_panel.list.item(i)
    if "Wrong page" in it.text():
        w.review_panel.list.setCurrentItem(it)
        w._issue_clicked(it.data(0x0100))
        break
wait(lambda: True)
assert w.source.current.endswith("Lee_2019_remote_work.pdf") and "p. 47" in w.source.where.text()
print("issue jump ok:", w.source.where.text())
if shots:
    w.grab().save(os.path.join(shots, "write_issue.png"))

# typing re-runs the quick check and anchors follow the text
c = w.editor.textCursor()
c.movePosition(QTextCursor.Start)
w.editor.setTextCursor(c)
w.editor.insertPlainText("Draft. ")
w.quick_check()
wait(lambda: w.result is not None and w.result.text.startswith("Draft."))
assert any("Wrong page" in i.message for i in w.result.issues)
print("quick check ok")

# insert a quote from the PDF selection
v = w.source.open(os.path.join(root, "references", "Smith_Jones_2020_urban_heat.pdf"))
words = v.words(2)
v.sel_page, v.sel_words = 2, words[:8]
w.source._quote()
assert "(Smith & Jones, 2020, p. 203)" in w.editor.document().toPlainText()
print("insert quote ok")

# round-trip save as docx
out = os.path.join(root, "saved.docx")
docio.save(out, w.editor.document())
from sulat.text import extract_text  # noqa: E402
saved = extract_text(open(out, "rb").read(), out)
assert "Cities, Work and Everyday Mobility" in saved and "Nguyen, T. (2017)" in saved
import docx  # noqa: E402
d = docx.Document(out)
assert d.paragraphs[0].style.name == "Heading 1", d.paragraphs[0].style.name
print("docx save ok")
w.editor.document().setModified(False)
w.close()
shutil.rmtree(root, ignore_errors=True)
print("ALL GUI TESTS PASSED")
