"""Headless test: export highlights & notes to a Markdown source note."""
import os
os.environ["ISIP_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-isip")   # never record test runs
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pymupdf  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pagbabasa import notes_export as ne, sourcenote as sn  # noqa: E402
from pagbabasa.document import DocModel  # noqa: E402

tmp = tempfile.mkdtemp()
pdf = os.path.join(tmp, "Garcia 2021 transport.pdf")
d = pymupdf.open()
for i, body in enumerate(["Jeepneys carry most commuters in Metro Manila.",
                          "Route maps produced by volunteers proved more accurate than official records."]):
    p = d.new_page()
    p.insert_text((72, 100), body, fontsize=12)
    p.insert_text((290, 820), str(12 + i), fontsize=9)
d.set_metadata({"title": "Informal Transport Networks in Metro Manila", "author": "Ana Garcia and Ravi Patel"})
d.save(pdf)

app = QApplication(sys.argv[:1])
model = DocModel(pdf)
page = model.doc[1]          # keep the page referenced while editing annotations
q = page.search_for("volunteers proved more accurate", quads=True)
a = page.add_highlight_annot(q)
a.set_info(content="key finding")
a.update()
page.add_text_annot((60, 60), "Compare with official GTFS feeds").update()

vault = os.path.join(tmp, "Vault")
os.makedirs(os.path.join(vault, ".obsidian"))
notes = os.path.join(vault, "Sources")
settings = QSettings(os.path.join(tmp, "s.ini"), QSettings.IniFormat)
settings.setValue("notes_dir", notes)

# unsaved highlights are read from the open document
hls, md = ne.highlights_markdown(model.doc)
assert any(h.text.startswith("volunteers proved more accurate") and h.page == "13" and h.comment == "key finding"
           for h in hls), [(h.text, h.page) for h in hls]
assert "(p. 13)" in md and "**Note (p. 13):** Compare with official GTFS feeds" in md, md
print("highlights ok")

dlg = ne.ExportDialog(model, settings)
assert dlg.f["title"].text() == "Informal Transport Networks in Metro Manila"
assert dlg.f["authors"].toPlainText().splitlines() == ["Garcia, Ana", "Patel, Ravi"]
dlg.f["year"].setText("2021")
dlg.f["container"].setText("Journal of Applied Urban Studies")
path = dlg.note_path()
meta = dlg.result_meta()
sn.write_note(path, meta, {ne.BLOCK: ("Highlights", sn.format_highlights(dlg.hls))})
text = open(path, encoding="utf-8").read()
assert os.path.basename(path) == "garcia2021informal.md", path
assert "type: source" in text and "citekey: garcia2021informal" in text and "pdf: \"../../Garcia" in text \
    or "pdf: ../../Garcia 2021 transport.pdf" in text, text[:500]
print("export ok")

# the user writes their own notes; a second export only replaces the highlights block
with open(path, "a", encoding="utf-8") as f:
    f.write("\nMy thoughts: compare with [[Lee 2019]].\n")
text = sn.update_frontmatter(open(path, encoding="utf-8").read(), {"status": "read"})
open(path, "w", encoding="utf-8").write(text)
page0 = model.doc[0]
page0.add_highlight_annot(page0.search_for("Jeepneys carry most commuters", quads=True)).update()
dlg2 = ne.ExportDialog(model, settings)
assert dlg2.existing == path, dlg2.existing
assert dlg2.f["year"].text() == "2021"            # details come back from the note
sn.write_note(dlg2.note_path(), dlg2.result_meta(), {ne.BLOCK: ("Highlights", sn.format_highlights(dlg2.hls))})
text = open(path, encoding="utf-8").read()
assert "My thoughts: compare with [[Lee 2019]]." in text and "status: read" in text
assert text.count("<!-- pagbabasa:highlights -->") == 1 and "folio:highlights" not in text and "Jeepneys carry most commuters" in text
print("re-export keeps your notes ok")
print("ALL NOTES TESTS PASSED")
