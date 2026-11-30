# Dahon

*Part of the [Adobo Suite](../README.md). "Dahon" is a leaf, as in a page of a book.*

A lean, permissively licensed stand-in for the part of [PyMuPDF](https://pymupdf.readthedocs.io) the suite uses to
**read** PDFs. It runs on [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) (PDFium, the PDF engine in
Chrome; BSD-3 / Apache-2.0), so the apps that only read PDFs can ship without PyMuPDF's AGPL licence.

The names, shapes and coordinates match PyMuPDF's, so code moves over by changing one import:

```python
import dahon as pymupdf

with pymupdf.open("paper.pdf") as doc:              # or pymupdf.open(stream=pdf_bytes)
    print(doc.page_count, doc.metadata["title"], doc[0].get_label())
    for page in doc:
        page.get_text()                             # also "words", "blocks", "dict"; flags=TEXT_DEHYPHENATE, sort=True
        page.search_for("heat islands")             # [Rect, ...]
        page.get_images()                           # one entry per image (scan detection)
        for a in page.annots():                     # highlights, underlines, notes ...
            a.type, a.rect, a.vertices, a.info["content"], a.colors["stroke"]
```

**In:** documents from a path or bytes, page count, metadata, page labels; pages with their size and rotation;
text as plain text, words, blocks or spans with font sizes (`dict`); search; images; reading annotations;
`Rect`, `Quad`, `Point` and the `TEXT_*` flags.
**Not in (yet):** drawing pages, editing, saving, text recognition. Kulo still uses PyMuPDF for those.

## How does it compare with PyMuPDF?
**Same answers.** `python dahon/tests/compat_test.py` (needs PyMuPDF, only for the comparison) runs the suite's own
PDF code twice, once on each library: annotation export, citation details, page numbers, Gisa's page text and scan
check, Hain's text import. All 144 checks match. Over 145,000 words from 60 real books and papers, the differences
are mostly Dahon being more faithful: ligatures come out as plain "fi"/"fl" (so quotes and searches match what you
type), invisible zero-width spaces are dropped, and dot leaders keep every dot (PyMuPDF drops half). Known gaps:
Thai vowel marks come out in a different order; a PDF with a broken font gives garbage in both.

**Speed** (`python dahon/tests/bench.py <pdfs>`: each job in a fresh process, as when you run Gisa; median of 5):
- Papers and reports (two ~20-page papers, 6 jobs each): faster in 11 of 12 jobs, by up to 20%; Hain's import of
  one was 6% slower.
- Citation details: faster on every PDF tried, books included (up to 1.2x).
- Loading the library: under 1 ms, against PyMuPDF's 0.2-0.4 s.
- Long books (307 and ~600 pages): about even for Gisa reading the whole book (0.90 s vs 0.90 s; 1.71 s vs 1.52 s)
  and checking for a scan; slower for word-level jobs: Hain importing it (1.3x), reading its highlights (1.4-1.7x),
  page numbers when the PDF has no page labels (1.5x on the ~600-page book). PDFium itself needs about 2.6 ms to load
  a page and its text, against MuPDF's ~1.6 ms for the whole job, and starting worker processes costs ~0.3 s on
  Windows, so this is close to the floor.
- Install: about 8 MB (pypdfium2) against 105 MB (PyMuPDF).

**Long PDFs.** `doc.get_texts(...)` and `doc.annot_pages()` (Dahon's own) do a whole document at once, spreading
long ones over worker processes (one per physical core, at most 6; `DAHON_WORKERS=0` turns them off). The results
are exactly what the page-by-page loop gives. A file that provably has no annotations is answered without loading a
single page.

## Install
The suite's installer sets it up. On its own: `pip install -e ./dahon`.
