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

## How close is it to PyMuPDF?
`python dahon/tests/compat_test.py` (needs PyMuPDF, only for the comparison) runs the suite's own PDF code twice,
once on each library, and compares: annotation export, citation details, page numbers, Gisa's page text and scan
check, Hain's text import. All 144 checks pass. On real papers and reports, 99.5% of words come out the same; the
rest are things like letters drawn one by one in an odd order. Plain text is about as fast as PyMuPDF (0.8 s vs
0.6 s for a 307-page book); word lists are about 3x slower.

## Install
The suite's installer sets it up. On its own: `pip install -e ./dahon`.
