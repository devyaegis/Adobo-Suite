"""Open/save .docx, .md, .txt, .html (and import .pdf) into a QTextDocument; export PDF.

The .docx mapping covers paragraph styles (Normal, Title, Subtitle, Heading 1–6, Quote, lists), character formatting,
line and paragraph spacing, indents, page breaks, tables, inline pictures, hyperlinks, bookmarks, comments,
footnotes and endnotes, tracked changes (w:ins / w:del, shown as marks and written back with their author and date),
a table of contents field, page setup, header/footer with page numbers and core properties.

This module is the entry point (load / save / export_pdf, and the other formats); the work lives in:
  docstyle    format properties, paragraph styles, Hain's heading palette (STYLE_COLORS), frames
  docx_read   .docx → document (_Loader)
  docx_write  document → .docx (_Saver)
  docx_track  tracked changes, comments and footnotes/endnotes XML (both directions)
  docx_page   style colours, page setup, header/footer, properties (both directions)
Every name is re-exported here, so `from .docio import X` keeps working.
"""
from __future__ import annotations

import os

from docx.oxml.ns import qn  # noqa: F401 - re-exported (tests use docio.qn)
from PySide6.QtGui import QTextDocument

from . import layout
from . import trackchanges as tc
from .docstyle import (ALIGN_IN, ALIGN_OUT, BASE_FONT, BASE_SIZE, COMMENT_PROP, EXPORT_FILTER, FRAME_PROP,  # noqa: F401
                       HEADING_SIZES, HIGHLIGHT, LINE_HEIGHT, NOTE_KIND_PROP, NOTE_NUM_PROP, NOTE_PROP, NUMBERED,
                       OPEN_FILTER, PARA_STYLES, PX, SAVE_FILTER, STYLE_COLORS, STYLE_PROP, TOC_PROP, XML_ILLEGAL,
                       _frame_blocks, _root_items, _spacing_default, apply_style_to_block_format, base_char_format,
                       block_format, frames, heading_char_format, image_bytes, insert_before_block, set_line_height,
                       setup_document, style_char_format, style_color, style_name, table_format)
from .docx_page import _THEME_NAMES, _theme_colors  # noqa: F401
from .docx_read import _Loader
from .docx_track import (_DIVE, _REV, _STYLE_IDS, _change_json, _iter_body, _run_format, _twips,  # noqa: F401
                         _walk, apply_ppr_xml, apply_rpr_xml)
from .docx_write import _Saver


# ------------------------------------------------------------------ open
def load(path: str, doc: QTextDocument) -> list[str]:
    """Load a file into `doc`. Returns warnings about content the editor can't keep."""
    ext = os.path.splitext(path)[1].lower()
    setup_document(doc)
    if ext == ".docx":
        return _Loader(path, doc).run()
    if ext == ".pdf":
        from ..text import extract_text
        with open(path, "rb") as f:
            doc.setPlainText(extract_text(f.read(), path))
        return ["Imported text from a PDF. Save it as a Word document to keep your edits."]
    with open(path, "rb") as f:
        raw = f.read()
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if ext in (".md", ".markdown"):
        # Source mode: the exact Markdown text (Obsidian-safe round trip)
        crlf = chr(13) + chr(10) in text
        doc.setProperty("hain_crlf", crlf)
        doc.setPlainText(text.replace(chr(13) + chr(10), chr(10)))
    elif ext in (".html", ".htm"):
        doc.setHtml(text)
    else:
        doc.setPlainText(text)
    return []


# ------------------------------------------------------------------ save
def save(path: str, doc: QTextDocument, source_mode: bool = False):
    """source_mode: the document holds Markdown source text, written back exactly."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        _Saver(doc).save(path)
        return
    if not source_mode and tc.has_changes(doc):
        doc = tc.accepted_copy(doc)     # other formats get the text as changed: deletions out, insertions in
    if source_mode and ext in (".md", ".markdown", ".txt"):
        data = doc.toPlainText()
        if doc.property("hain_crlf"):
            data = data.replace(chr(10), chr(13) + chr(10))
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(data)
        return
    if ext in (".md", ".markdown"):
        data = doc.toMarkdown()
    elif ext in (".html", ".htm"):
        data = doc.toHtml()
    else:
        data = doc.toPlainText()
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(data)


def export_pdf(path: str, doc: QTextDocument):
    return layout.export_pdf(path, doc)
