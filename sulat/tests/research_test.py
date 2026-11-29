"""Ecosystem test: Obsidian-style notes + highlighted PDFs + Markdown paper -> styles, bibliography, export.

QT_QPA_PLATFORM=offscreen python tests/research_test.py [screenshot_dir]
"""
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

import pymupdf  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import make_samples  # noqa: E402
from sulat import sourcenote as sn  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
root = make_samples.main(tempfile.mkdtemp())
refs = os.path.join(root, "references")

# --- an Obsidian vault with one source note (as Pagbabasa / Gisa would write it)
vault = os.path.join(root, "Vault")
os.makedirs(os.path.join(vault, ".obsidian"))
notes = os.path.join(vault, "Sources")
smith_pdf = os.path.join(refs, "Smith_Jones_2020_urban_heat.pdf")
m = sn.guess_from_pdf(smith_pdf)
m.container, m.volume, m.issue, m.pages, m.doi = "Journal of Applied Urban Studies", "8", "3", "201–204", "10.1234/jaus.8.3"
note_path = os.path.join(notes, "smith2020urban.md")
# written with the pre-rename marker, as notes made before the rename are
sn.write_note(note_path, m, {"folio:highlights": ("Highlights", sn.format_highlights([
    sn.Highlight("Green roofs and street trees lowered surface temperatures by up to four degrees", "203",
                 "cooling evidence")]))})
with open(note_path, "a", encoding="utf-8") as f:
    f.write("\nMy own thinking about [[Heat justice]].\n")

# --- a highlight made in a PDF viewer (stored inside the PDF, like Pagbabasa does)
lee_pdf = os.path.join(refs, "Lee_2019_remote_work.pdf")
d = pymupdf.open(lee_pdf)
pg = d[2]
q = pg.search_for("The absence of a commute was the benefit most often mentioned", quads=True)
a = pg.add_highlight_annot(q)
a.set_info(content="commute!")
a.update()
d.save(d.name, incremental=True, encryption=0)
d.close()

# --- a Markdown paper (Obsidian style)
paper = os.path.join(root, "Heat paper.md")
SRC = """---
title: "Heat, work and cities"
tags: [draft]
---
# Heat, work and cities

Night-time warming matters [@smith2020urban, p. 202]. Working from home did not reduce output; the costs were \
mainly social, with weaker ties to colleagues (Lee, 2019). See also [[Heat justice]].

<!-- a comment with "quoted words that are not a quotation" -->
"""
with open(paper, "w", encoding="utf-8") as f:
    f.write(SRC)

qapp = QApplication(sys.argv[:1])
s = QSettings("Verity", "VerityWrite")
s.setValue("notes_dirs", [notes])
s.setValue("style", "APA 7")
from sulat.desktop import app as dapp  # noqa: E402
qapp.setStyleSheet(dapp.STYLE)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
for _n in ("information", "warning", "critical"):
    setattr(QMessageBox, _n, staticmethod(lambda *a, _n=_n, **k: print(f"[{_n}]", a[2] if len(a) > 2 else a)))
w = dapp.MainWindow()
w.resize(1700, 1000)
w.show()


def wait(cond, secs=60):
    t = time.time()
    while not cond():
        qapp.processEvents()
        time.sleep(0.02)
        assert time.time() - t < secs, "timeout"
    for _ in range(30):
        qapp.processEvents()


w.open_path(paper)
wait(lambda: w.result is not None and not w.full_running and w.sources)
assert w.md_mode
keys = {x.key: x for x in w.sources}
assert "smith2020urban" in keys and keys["smith2020urban"].note, keys.keys()
lee = next(x for x in w.sources if x.meta.family() == "Lee")
assert any("absence of a commute" in h.text and h.page == "47" and h.comment == "commute!" for h in lee.highlights), \
    [(h.text, h.page) for h in lee.highlights]
smith = keys["smith2020urban"]
assert any(h.page == "203" for h in smith.highlights)
msgs = [i.message for i in w.result.issues]
assert not any("Quotation without a citation" in m for m in msgs), msgs   # comment/frontmatter ignored
c0 = next(c for c in w.result.cites if c.citekey == "smith2020urban")
t = w.result.target_for(c0)
assert t and t.label in ("202", "201", "203"), t
print("sources ok:", [x.label for x in w.sources])

# bibliography in Chicago, then convert in-text citations
w.cite_style.setCurrentText("Chicago (author-date)")
w.set_style("Chicago (author-date)")
w.update_bibliography()
wait(lambda: "## References" in w.editor.document().toPlainText())
text = w.editor.document().toPlainText()
assert "Smith, Alan, and Maria Jones. 2020. “Urban Heat Islands" in text, text[-600:]
assert "Lee, Jin. 2019." in text or "Lee, J" in text, text[-600:]
w.quick_check()
wait(lambda: w.result is not None and "## References" in w.result.text)
w.convert_citations()
text = w.editor.document().toPlainText()
assert "(Smith and Jones 2020, 202)" in text and "(Lee 2019)" in text, text[:500]
print("chicago ok")

# MLA: bibliography heading + entries are replaced, not duplicated
w.set_style("MLA 9")
w.quick_check()
wait(lambda: w.result is not None and w.result.text == w._review_text())
w.update_bibliography()
text = w.editor.document().toPlainText()
assert text.count("Works Cited") == 1 and "## References" not in text, text[-500:]
assert "vol. 8, no. 3, 2020, pp. 201–204" in text
print("mla ok")

# save: frontmatter and everything else byte-identical except our edits
w.save()
with open(paper, encoding="utf-8") as f:
    saved = f.read()
assert saved.startswith('---\ntitle: "Heat, work and cities"\ntags: [draft]\n---\n'), saved[:80]
assert "[[Heat justice]]" in saved and "<!-- a comment" in saved
print("markdown save ok")

# export to Word: rendered (no frontmatter/comments, wikilinks as text)
w._insert_at_cursor("[@smith2020urban, p. 203]")
out = os.path.join(root, "export.docx")
doc = w._export_document()
from sulat.desktop import docio  # noqa: E402
docio.save(out, doc)
from sulat.text import extract_text  # noqa: E402
x = extract_text(open(out, "rb").read(), out)
assert "title:" not in x and "<!--" not in x and "[[" not in x and "Heat justice" in x, x[:300]
assert "(Smith and Jones 203)" in x, x
print("export ok")

# insert a highlight as a quote
w.insert_highlight(smith, smith.highlights[0])
assert "“Green roofs and street trees lowered surface temperatures by up to four degrees” [@smith2020urban, p. 203]" \
    in w.editor.document().toPlainText()
print("insert highlight ok")
if shots:
    w.sources_panel.select_source(smith)
    wait(lambda: True)
    w.grab().save(os.path.join(shots, "research_md.png"))

# rich document: APA bibliography replaces the written list
w.editor.document().setModified(False)
w.open_path(os.path.join(root, "Literature Review.docx"))
wait(lambda: w.result is not None and not w.full_running and not w.md_mode)
w.set_style("APA 7")
w.update_bibliography()
text = w.editor.document().toPlainText()
assert text.count("References") == 1 and "Smith, A., & Jones, M. (2020). Urban Heat Islands" in text, text[-700:]
assert "Nguyen, T. (2017)" not in text  # never cited: not listed
print("rich bibliography ok")
if shots:
    w.grab().save(os.path.join(shots, "research_docx.png"))
w.editor.document().setModified(False)
w.close()
shutil.rmtree(root, ignore_errors=True)
print("ALL RESEARCH TESTS PASSED")
