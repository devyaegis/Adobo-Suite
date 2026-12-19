"""Kulo with an EPUB book: it opens (laid out by Dahon, no PyMuPDF), saves as a PDF, and File > Export as Markdown
writes the book's own structure with its pictures; a PDF exports from its layout."""
import io
import os
os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")   # never record test runs
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
tmp = tempfile.mkdtemp()
os.environ["KULO_SETTINGS"] = os.path.join(tmp, "settings.ini")   # leave your own settings alone
from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

from kulo import app as kapp  # noqa: E402
from kulo.document import DocModel  # noqa: E402

for name in ("information", "warning", "critical", "question"):          # never block on a dialog
    setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Yes))

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


pic = io.BytesIO()
Image.new("RGB", (300, 200), (20, 120, 60)).save(pic, "PNG")
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("mimetype", "application/epub+zip")
    z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="content.opf"/></rootfiles>'
                                         '</container>')
    z.writestr("content.opf", """<package version="3.0" unique-identifier="u"><metadata>
<dc:title>Commons Stories</dc:title><dc:creator>Elinor Example</dc:creator><dc:identifier id="u">x</dc:identifier>
</metadata><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
<item id="p" href="green.png" media-type="image/png"/></manifest><spine><itemref idref="a"/></spine></package>""")
    z.writestr("a.xhtml", """<html><body><h1>Shared Pastures</h1>
<p>Villages managed their <em>common land</em> for centuries.</p><img src="green.png" alt="A field"/>
<ul><li>rotation</li><li>limits</li></ul></body></html>""")
    z.writestr("green.png", pic.getvalue())
book = os.path.join(tmp, "Commons.epub")
with open(book, "wb") as f:
    f.write(buf.getvalue())

app = QApplication(sys.argv[:1])
m = DocModel(book)
check(m.converted and m.source_book == buf.getvalue() and m.path.endswith("Commons.pdf"),
      "an EPUB opens as a converted PDF, the book kept for Markdown")
text = " ".join(m.doc[i].get_text() for i in range(m.page_count))
check("Shared Pastures" in text and "common land" in text and "limits" in text, "its text is all there")
check(m.doc.metadata.get("title") == "Commons Stories", "the book's title")

win = kapp.MainWindow([book])
app.processEvents()
out = os.path.join(tmp, "notes", "Commons.md")
os.makedirs(os.path.dirname(out))
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out, "Markdown (*.md)"))
win.a_export_md.trigger()
md = open(out, encoding="utf-8").read()
check(md.startswith("# Commons Stories\n\n*Elinor Example*") and "## Shared Pastures" in md
      and "*common land*" in md and "- rotation\n- limits" in md and "![A field](Commons_images/green.png)" in md,
      "Export as Markdown: the book's structure")
check(os.listdir(os.path.join(tmp, "notes", "Commons_images")) == ["green.png"], "its picture beside the note")

pdf = os.path.join(tmp, "plain.pdf")
import dahon  # noqa: E402
d = dahon.open()
p = d.new_page()
p.insert_text((72, 90), "Big Title", fontsize=20, fontname="hebo")
p.insert_text((72, 130), "Body text of a plain PDF.", fontsize=11)
d.save(pdf)
win.open_file(pdf)
app.processEvents()
out2 = os.path.join(tmp, "notes", "plain.md")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out2, "Markdown (*.md)"))
win.a_export_md.trigger()
md2 = open(out2, encoding="utf-8").read()
check("## Big Title" in md2 and "Body text of a plain PDF." in md2 and not os.path.exists(out2[:-3] + "_images"),
      "Export as Markdown: a PDF from its layout (no empty pictures folder)")

for w in list(app.topLevelWidgets()):
    w.close()
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL KULO EPUB TESTS PASSED")
