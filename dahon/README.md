# Dahon

*Part of the [Adobo Suite](../README.md). "Dahon" is a leaf, as in a page of a book.*

The suite's PDF engine: it reads, draws, searches, recognises and edits PDFs with the interface of
[PyMuPDF](https://pymupdf.readthedocs.io), on permissively licensed engines: [pypdfium2](https://github.com/pypdfium2-team/pypdfium2)
(PDFium, the PDF engine in Chrome; BSD-3 / Apache-2.0) for reading and drawing, and [pikepdf](https://github.com/pikepdf/pikepdf)
(qpdf; MPL-2.0 / Apache-2.0) for editing. Every app in the suite (Kulo, Hain, Gisa, Sarsa) runs on it, so none of
them needs PyMuPDF or its AGPL licence.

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
drawing pages (`page.get_pixmap(matrix=dahon.Matrix(s, s) | dpi=, alpha=, annots=, clip=)`, form fields
included); text recognition for scans (`dahon.ocr`, with the Tesseract program); `Rect`, `Quad`, `Point`, `Matrix`,
`Pixmap` and the `TEXT_*` flags.
**Editing:** annotations, text boxes and image stamps; page tools; document info; passwords; redaction and line
editing (text really removed); fonts embedded from your system; form fields; links; the OCR text layer; smaller
pictures. See Editing below. **Not in:** XPS documents (an optional add-on: with `pip install pymupdf`, Dahon converts
them through it).

**EPUB books** (`dahon.epub`; `python dahon/tests/epub_test.py`): `dahon.open("book.epub")` lays the book out as a PDF
(6 x 9 inch pages, each chapter on a new page) with its contents as bookmarks, its links working and its details as
the PDF's. EPUB 2 and 3; the book's styles for what they say about text (italic, bold, sizes, alignment, indents,
margins, page breaks, hidden parts; simple selectors only), its own fonts (also obfuscated ones), else installed
ones of the same kind, and a font that has them for other scripts. `epub.to_pdf(data)`, `epub.to_markdown(data,
images_dir)`, or `python -m dahon.epub book.epub [--pdf out.pdf] [--md out.md --images DIR]`. On three
publisher books (224-442 pages) the text matches PyMuPDF's conversion word for word (PyMuPDF splits ligatures
such as "ﬁ"; Dahon doesn't); it takes 0.7-1.2 s a book, PyMuPDF's C engine 0.45-1.1 s (best of 5, same
machine), and the Markdown 0.15-0.3 s.

**Markdown** (`dahon.markdown`): `to_markdown(path_or_bytes)` for a PDF (from its layout: headings by font size,
columns, bold and italic, lists; running heads and page numbers left out) or an EPUB (its own structure);
`python -m dahon.markdown file.pdf|file.epub [out.md]`.

**Drawing** is checked by `python dahon/tests/render_test.py [your.pdf ...]`: same image sizes as PyMuPDF, the same
picture within anti-aliasing (compared over 8 x 8 pixel blocks), rotated and cropped pages, clips, transparency,
annotations on and off, form fields. On 40 real PDFs (636 page drawings) every size matched and Dahon drew 14% faster.
Where the engines differ on purpose: PDFium draws zero-width "hairlines" one pixel wide (as the PDF spec asks;
MuPDF draws them fainter), and scales detailed pictures slightly differently. With `alpha=True` the RGBA is straight
(`Pixmap.premultiplied` is False; Qt: `QImage.Format_RGBA8888`), not premultiplied as in PyMuPDF.

**Text recognition**: `dahon.ocr.recognise(page, lang)` draws the page at 300 dpi, reads it with Tesseract and
returns words like `get_text("words")`, in the same coordinates (rotated pages too). Install Tesseract with
`winget install UB-Mannheim.TesseractOCR` (Windows; the suite's installer does it) or
`sudo pacman -S tesseract tesseract-data-eng` (CachyOS). Checked by `python dahon/tests/ocr_test.py`.

## How does it compare with PyMuPDF?
**Same answers.** `python dahon/tests/compat_test.py` (needs PyMuPDF, only for the comparison) runs the suite's own
PDF code twice, once on each library: annotation export, citation details, page numbers, Gisa's page text and scan
check, Hain's text import. All 144 checks match. Over 145,000 words from 60 real books and papers, the differences
are mostly Dahon being more faithful: ligatures come out as plain "fi"/"fl" (so quotes and searches match what you
type), invisible zero-width spaces are dropped, and dot leaders keep every dot (PyMuPDF drops half). Known gaps:
Thai vowel marks come out in a different order; a PDF with a broken font gives garbage in both.

**Speed** (`python dahon/tests/bench.py [--app] <pdfs>`; median of 5; an 8-thread Windows laptop; a 307-page and
a ~600-page book, and a ~20-page paper):

*Inside an app that stays open* (Hain, Sarsa: the app calls `dahon.warm()` at start-up), long books:
| Job | 307 pages | ~600 pages |
|---|---|---|
| Gisa reading the whole book | 1.6x faster | 1.5x faster |
| Is it a scan? | 1.6x faster | 1.8x faster |
| Highlights and their text | about even (1.0x) | 1.2x faster |
| Hain importing the book | about even (from 3% slower to 1.3x faster across runs) | 1.1x faster |
| Page numbers | 14x faster | 1.8x faster |
| Citation details | 1.3x faster | 1.6x faster |

On a short paper everything takes a few milliseconds with either library (Dahon is sometimes a few ms slower).

*A fresh process each time* (running Gisa from the command line): reading a whole book is even with PyMuPDF
(0.98 s vs 0.95 s; 1.43 s vs 1.46 s), scan checks within 10%, page numbers and citation details faster, and on short
papers every job is as fast or faster. Hain's import (1.2-1.3x) and reading highlights (1.3-1.9x) are slower this
way, but in the suite those only run inside Hain, where the pool is warm.

Why the two differ: PDFium needs ~3 ms to load a page and its text on one core, more than PyMuPDF spends on the
whole job (~2 ms). Dahon wins by sharing the pages with worker processes, which take ~0.3 s to start; an open app
starts them once, in the background.

Install: about 8 MB (pypdfium2) against 105 MB (PyMuPDF).

**Long PDFs.** Dahon's own whole-document calls: `doc.get_texts(option, ..., pages=, clips=)`,
`doc.get_annots(near_words=True)` (annotations and the words near them, in one pass), `doc.annot_pages()` and
`doc.page_size(i)` (no page load). They give exactly what the page-by-page loop gives. Long documents are shared
with worker processes in small batches (fast cores take more, a slow or failing worker's batches are done in-process,
so a result is never missing or different). `dahon.warm()` starts the pool early; otherwise the first long job
starts it (one worker per physical core). Workers release the file after every job (Windows locks open files) and
leave after 10 idle minutes. `DAHON_WORKERS=0` turns them off; frozen apps never use them. A file that provably has
no annotations is answered without loading a single page.

## Install
The suite's installer sets it up. On its own: `pip install -e ./dahon`.

## Editing
Annotations can be made, changed and removed with PyMuPDF's calls (`page.add_highlight_annot`, `add_underline_annot`,
`add_strikeout_annot`, `add_squiggly_annot`, `add_rect_annot`, `add_circle_annot`, `add_line_annot`,
`add_polyline_annot`, `add_polygon_annot`, `add_ink_annot`, `add_text_annot`; `annot.set_colors`, `set_border`,
`set_opacity`, `set_info`, `set_rect`, `set_line_ends`, `set_flags`, `update()`; `page.load_annot(xref)`,
`page.delete_annot`), then `doc.save()` / `doc.tobytes()`. The editable document is held by pikepdf (MPL-2.0), which
numbers objects the way PyMuPDF's xrefs do; PDFium keeps reading and drawing, reopened from the edited state.
Appearances are drawn here, matching MuPDF's. `annot.get_pixmap()` draws one annotation alone, by the same engine,
so it composes into the page drawing exactly (Kulo's edit previews). Checked by `python dahon/tests/edit_test.py`:
PyMuPDF reads Dahon's annotations back the same as its own, they look the same, and drawn-alone + composed equals the
page drawing to within 3/255, rotated pages included.

Text boxes (`page.add_freetext_annot`, rich text with a CSS-like style, in the standard PDF fonts; Charis is shown in
Times) and image stamps (`page.add_stamp_annot(rect, stamp=png_or_jpeg_bytes)`) are drawn the same way, and
`doc.xref_get_key` / `xref_set_key` / `xref_object` / `xref_stream` / `update_stream` reach any object by number.

**Pages and documents** (`python dahon/tests/pages_test.py` runs Kulo's page tools through both libraries and compares
the files): `doc.select`, `delete_pages`, `fullcopy_page` (the copy gets its own annotations), `move_page`,
`new_page`, `insert_pdf`, `insert_file`; `page.set_rotation`; `page.insert_text`, `insert_textbox`, `draw_rect` in
the standard fonts (page numbers, watermarks, white-out; `rotation_matrix` / `derotation_matrix` as PyMuPDF's);
`doc.set_metadata`, `get_toc`, `bake()` (flatten); `doc.save` / `tobytes` with `encryption=PDF_ENCRYPT_AES_256`,
`user_pw`, `owner_pw`, `permissions` (as in PyMuPDF the default writes no password; `PDF_ENCRYPT_KEEP` keeps the one
it was opened with); locked files open with `needs_pass` and `authenticate(password)`; PNG and JPEG pictures open
as one-page documents (TIFF, BMP, GIF and WebP too, through Pillow; a multi-page TIFF gives a page each), CBZ comic
books as a page per picture (`is_pdf` False, `convert_to_pdf()`). `dahon.open()`
makes a new, empty document. `doc.rewrite_images(dpi_threshold, dpi_target, quality)` shrinks pictures shown above a
resolution (in place, transparency kept).
On a 900-page, 199 MB book, deleting or moving a page takes a few milliseconds; the next drawing writes the document
once (about a second there), and that same write is what `tobytes()` returns, so an undo snapshot costs nothing more.
Undo snapshots (`tobytes()`, garbage 0) keep every object's number, as PyMuPDF does, so an app's xrefs (Kulo's
selection) still mean the same objects after an undo; saving to a file (`save()`, or `tobytes(garbage=1+)`) always
drops what nothing uses any more, so removed text never stays in a saved file.

**Text removal** (`python dahon/tests/text_test.py`, against PyMuPDF): `page.add_redact_annot(rect, fill=...)` then
`page.apply_redactions(images=, graphics=, text=)` rewrites the page's drawing: each character whose middle is in a
marked area is taken out of the file (in simple and embedded fonts, kerned text, scaled and spaced text, inside form
XObjects, on turned pages) and every other character keeps its exact place; pictures under the mark have their pixels
blanked in the file; drawings it covers are dropped. Kulo's line editing is the same with `fill=False`, then
`page.insert_text(..., fontfile=path)`: installed TrueType / OpenType fonts and `.ttc` collections are embedded once per
document (Type0, with a ToUnicode map, so the new words copy, search and select). `get_text("dict")` spans carry the
font name, bold/italic/serif flags, colour and baseline, so an edited line keeps its look and place. `Font` and
`TextWriter` (many words at once; `render_mode=3` writes the invisible OCR text layer), `page.get_fonts()`.
Fonts are embedded as subsets (only the glyphs used: a line in Arial adds ~30 kB, not 1 MB).

**Other scripts.** Text the standard fonts can't write (Chinese, Japanese, Korean, Thai, Greek, Cyrillic, Hindi ...)
in text boxes, `insert_text`, `insert_textbox` and the OCR layer is written in an installed font that has every
character (Arial, Segoe UI, Microsoft YaHei, MS Gothic, Malgun Gothic, Leelawadee, Nirmala on Windows; DejaVu and
Noto on Linux), embedded as a subset. A text box in a family that's installed (Charis SIL, say) uses that font.
Scripts that need shaping (Hindi and the other Indic scripts, Arabic, Hebrew, Tibetan, Khmer, Myanmar) are laid
out by HarfBuzz (`uharfbuzz`): conjuncts, vowel signs and joined letters, right to left with numbers and Latin words in
their place. Left-to-right shaped lines carry their words as ActualText (PDFium copies them exactly); right-to-left
lines are written glyph by glyph in drawing order, as other PDF writers do, which readers turn back into reading order.
Redaction reads composite fonts through their CMaps: Identity, embedded CMaps with mixed 1- and 2-byte codes,
Shift-JIS / EUC / GBK / Big5 encodings, and vertical writing (Identity-V, `/W2` metrics). Scanned books whose text
is kept as a picture's transparency mask (mixed raster; JBIG2) have the mask blanked too; pictures Pillow can't
decode (JBIG2) are decoded by PDFium and stored back as one-bit Flate, so only the marked pixels change.

**Forms and links**: `page.widgets()` gives each field's type, name, label, value and choices, `field_value = ...` then
`update()` fills it in (text and choice fields redrawn by qpdf); `page.add_widget(Widget())` makes one;
`page.get_links()` gives page jumps (with their target point), web links and file links; `page.get_textbox(rect)`;
`page.get_textpage_ocr(language=...)` recognises a scanned page for `get_text("words", textpage=...)`.
`page.insert_link(dict)` adds page jumps, web links, named destinations and file links; `page.annot_xrefs()` lists
every annotation (links and fields too) as PyMuPDF does.

**Making pages** (`python dahon/tests/create_test.py`, against PyMuPDF): `page.insert_image(rect, filename= /
stream= / pixmap=, keep_proportion=, rotate=)` places a picture as PyMuPDF does (pixel for pixel; the same picture is stored once);
`doc.insert_page(text=)`; `doc.set_toc(toc)` writes the outline (bookmarks); `doc.get_toc(simple=False)` gives each entry's target, action (URI / Launch / Named / GoToR), colour, bold / italic and open/closed state as PyMuPDF's dest dict, plus its original destination or action ("source"), so an outline read, edited and written back keeps every unedited entry exactly as the file had it (named destinations, Fit / FitH / FitR views, scripts).

**Certificate signatures** (`dahon.sign`, through pyHanko; MIT): `sign_pdf(data, "me.pfx", password, field=...,
reason=, location=)` signs into an existing signature field, a new visible one (`page=`, `rect=`) or invisibly, as an
incremental update; `signatures(data)` says who signed, when, whether the signed bytes are intact, whether anything
changed after signing, and whether the certificate is trusted here. A document saved without edits keeps its bytes,
so it stays signed. `make_test_certificate()` makes a throwaway self-signed one for trying it out.
