"""convert_pdf_advanced: PDF -> Markdown with Dahon (reading order, headings, lists, running heads)."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import dahon  # noqa: E402

import convert_pdf_advanced as cv  # noqa: E402

tmp = tempfile.mkdtemp()
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def make(name, fill, pages=3):
    d = dahon.open()
    for n in range(pages):
        fill(d.new_page(), n)
    path = os.path.join(tmp, name)
    d.save(path)
    return path


def paper(pg, n):
    pg.insert_text((72, 40), "A Study of Testing", fontsize=8)             # running head = the title
    pg.insert_text((290, 820), str(n + 1), fontsize=8)                      # page number
    if n == 0:
        pg.insert_text((72, 90), "A Study of Testing", fontsize=18, fontname="hebo")
    pg.insert_textbox((72, 110, 280, 200), "L1 left column first paragraph wraps across several lines.", fontsize=10)
    pg.insert_textbox((72, 230, 280, 330), "L2 left column second paragraph.", fontsize=10)
    pg.insert_textbox((310, 150, 520, 260), "R1 right column text after the whole left column.", fontsize=10)
    pg.insert_textbox((310, 280, 520, 330), "R2 the right column ends here.", fontsize=10)
    pg.insert_text((295, 345), "*", fontsize=10)                            # a mark in the gutter
    pg.insert_textbox((72, 380, 520, 420), "Figure 1. A full-width caption that runs across both of the columns of the page, below them.", fontsize=9)
    pg.insert_text((72, 450), "Method", fontsize=14, fontname="hebo")
    pg.insert_text((72, 480), "• first point\n• second point", fontsize=10)
    pg.insert_text((72, 530), "1. First numbered item that is long\ncontinues on a wrapped line\n2. Second item",
                   fontsize=10)
    pg.insert_text((72, 590), "A paragraph that wraps onto a line\n- and a dash line that is not a list item.",
                   fontsize=10)
    pg.insert_text((72, 640), "The steps are:\n1. mix\n2. bake", fontsize=10)
    pg.insert_text((72, 700), "1987", fontsize=10)                          # a number alone in the body


md = cv.to_markdown(make("paper.pdf", paper))
order = [md.find(k) for k in ("L1 ", "L2 ", "R1 ", "R2 ", "Figure 1.", "### Method")]
check(all(i >= 0 for i in order) and order == sorted(order), f"two columns read left first, then the caption: {order}")
check("## A Study of Testing" in md, "a heading the same as the running head is kept")
check(md.count("A Study of Testing") == 1, "the running head itself is left out")
check("\n1\n" not in md and "\n\n2\n" not in md, "page numbers left out")
check(md.splitlines().count("*") == 3, f"a gutter mark isn't doubled ({md.splitlines().count('*')} for 3 pages)")
check("- first point\n- second point" in md, "a bullet list, tight")
check("1. First numbered item that is long continues on a wrapped line\n2. Second item" in md,
      "a numbered item keeps its wrapped line")
check("A paragraph that wraps onto a line - and a dash line that is not a list item." in md,
      "a wrapped line starting with a dash stays in its paragraph")
check("The steps are:\n\n1. mix\n2. bake" in md, "a list after a line ending in ':'")
check("1987" in md, "a number alone in the body is kept")

blank = make("blank.pdf", lambda pg, n: None, 1)
check(cv.to_markdown(blank).strip() == "", "a PDF without text gives no Markdown")
check(cv.main([blank]) == 1, "and the command says so instead of writing an empty note")

# an EPUB book: its own structure, through the same command
import io  # noqa: E402
import zipfile  # noqa: E402

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("mimetype", "application/epub+zip")
    z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="c.opf"/></rootfiles></container>')
    z.writestr("c.opf", '<package version="3.0"><metadata><dc:title>Flows</dc:title></metadata><manifest>'
                        '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest>'
                        '<spine><itemref idref="a"/></spine></package>')
    z.writestr("a.xhtml", "<html><body><h1>Stocks</h1><p>A <i>stock</i> changes through flows.</p></body></html>")
epub = os.path.join(tmp, "Flows Book.epub")
with open(epub, "wb") as f:
    f.write(buf.getvalue())
md = cv.to_markdown(epub)
check(md.startswith("# Flows") and "## Stocks" in md and "A *stock* changes through flows." in md,
      "an EPUB converts from its own structure")
check(cv.main([epub]) == 0, "convert_pdf_advanced.py takes an EPUB")
note = os.path.join(tmp, "Flows_Book.md")                     # written next to the input by default
text = open(note, encoding="utf-8").read()
check(text.count("# Flows") == 1 and "epub_import" in text and not os.path.exists(note[:-3] + "_images"),
      "the note: one title, tagged as a book, no empty pictures folder")
with open(note, "a", encoding="utf-8") as f:
    f.write("my own edits")
check(cv.main([epub]) == 1 and open(note, encoding="utf-8").read().endswith("my own edits"),
      "an existing file is not overwritten without --force")
check(cv.main([epub, "--force"]) == 0 and not open(note, encoding="utf-8").read().endswith("my own edits"),
      "--force replaces it")
outdir = os.path.join(tmp, "out")
os.makedirs(outdir)
check(cv.main([epub, "--out", outdir]) == 0 and os.path.isfile(os.path.join(outdir, "Flows_Book.md")),
      "--out a folder")
check(cv.main([epub, "--out", os.path.join(tmp, "named.md")]) == 0 and os.path.isfile(os.path.join(tmp, "named.md")),
      "--out a .md file")
check(not os.path.exists(os.path.join(HERE, "2-research-writer")), "nothing is written into the Gisa folder")

if fails:
    print("FAILED:", fails)
    print(md)
    sys.exit(1)
print("ALL CONVERT TESTS PASSED")
