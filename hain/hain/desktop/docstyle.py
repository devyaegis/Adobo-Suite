"""The document model shared by every format: format properties, filters, Hain's paragraph styles and default
heading palette (STYLE_COLORS), new-paragraph formats, frames and the order of a document's top-level items.
"""
from __future__ import annotations

import re

from docx.enum.text import WD_ALIGN_PARAGRAPH
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt, QUrl
from PySide6.QtGui import (QColor, QFont, QImage, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument,
                           QTextFormat, QTextFrameFormat, QTextLength, QTextListFormat, QTextTable, QTextTableFormat)

from . import layout


EXPORT_FILTER = "Word document (*.docx);;PDF (*.pdf);;Web page (*.html)"
OPEN_FILTER = ("Documents (*.docx *.md *.markdown *.txt *.html *.htm *.pdf);;Word (*.docx);;Markdown (*.md);;"
               "Text (*.txt);;PDF (import text) (*.pdf);;All files (*)")
SAVE_FILTER = "Word document (*.docx);;Markdown (*.md);;Plain text (*.txt);;Web page (*.html)"

BASE_FONT = "Calibri"
BASE_SIZE = 11.0
HEADING_SIZES = {1: 20.0, 2: 16.0, 3: 13.0, 4: 12.0, 5: 11.0, 6: 11.0}
ALIGN_IN = {WD_ALIGN_PARAGRAPH.CENTER: Qt.AlignHCenter, WD_ALIGN_PARAGRAPH.RIGHT: Qt.AlignRight,
            WD_ALIGN_PARAGRAPH.JUSTIFY: Qt.AlignJustify}
ALIGN_OUT = {Qt.AlignHCenter: WD_ALIGN_PARAGRAPH.CENTER, Qt.AlignRight: WD_ALIGN_PARAGRAPH.RIGHT,
             Qt.AlignJustify: WD_ALIGN_PARAGRAPH.JUSTIFY}

# custom format properties
STYLE_PROP = QTextFormat.UserProperty + 1     # block: "Title" | "Subtitle" | "Quote" (headings use headingLevel)
COMMENT_PROP = QTextFormat.UserProperty + 2   # char: comment id
NOTE_PROP = QTextFormat.UserProperty + 3      # char: footnote reference id; block in the notes frame: note id
FRAME_PROP = QTextFormat.UserProperty + 4     # frame: "toc" | "notes"
NOTE_NUM_PROP = QTextFormat.UserProperty + 5  # char: the number printed at the start of a footnote's text
TOC_PROP = QTextFormat.UserProperty + 6       # block: a table-of-contents entry (level)
# UserProperty + 7 … + 10: tracked changes (trackchanges.py)
NOTE_KIND_PROP = QTextFormat.UserProperty + 11  # char: "end" on an endnote reference (footnotes have none)
# UserProperty + 12 … + 15: tracked changes (trackchanges.py)
NOTE_RULE_PROP = QTextFormat.UserProperty + 16  # block: the separator rule above a notes frame (layout paints it)

PARA_STYLES = ["Normal", "Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3", "Heading 4", "Quote"]
LINE_HEIGHT = 115.0   # % of single spacing; matches Word's 1.15 default (python-docx template)
PX = 96 / 72          # px per pt


def _spacing_default(name: str) -> tuple[float, float]:
    """(space before, space after) in px for a paragraph style."""
    if name.startswith("Heading"):
        return 12.0, 4.0
    return {"Title": (0.0, 6.0), "Subtitle": (0.0, 10.0), "Quote": (8.0, 8.0)}.get(name, (0.0, 8.0))


def base_char_format() -> QTextCharFormat:
    f = QTextCharFormat()
    f.setFontFamilies([BASE_FONT])
    f.setFontPointSize(BASE_SIZE)
    return f


# Text colours of Hain's own styles (new documents). A document opened from Word keeps its styles' colours in its
# "style_colors" meta ({style name: "#rrggbb" or "" for the default text colour}); style_char_format(name, doc) uses
# those, so headings look (and save) the way the file's styles say rather than in Hain's navy.
STYLE_COLORS = {"Heading 1": "#1f3864", "Heading 2": "#1f3864", "Heading 3": "#2f5496", "Heading 4": "#2f5496",
                "Heading 5": "#2f5496", "Heading 6": "#2f5496", "Title": "#1f2a44", "Subtitle": "#5f6670",
                "Quote": "#404854"}


def style_color(name: str, doc: QTextDocument | None = None) -> str:
    """The text colour of a paragraph style ("" = the default text colour): the document's own, else Hain's."""
    if doc is not None:
        own = layout.get_meta(doc, "style_colors", None)
        if isinstance(own, dict) and name in own:
            return own[name] or ""
    return STYLE_COLORS.get(name, "")


def heading_char_format(level: int, doc: QTextDocument | None = None) -> QTextCharFormat:
    f = base_char_format()
    f.setFontPointSize(HEADING_SIZES.get(level, BASE_SIZE))
    f.setFontWeight(QFont.Bold)
    color = style_color(f"Heading {level}", doc)
    if color:
        f.setForeground(QColor(color))
    return f


def style_char_format(name: str, doc: QTextDocument | None = None) -> QTextCharFormat:
    m = re.match(r"Heading (\d)", name)
    if m:
        return heading_char_format(int(m.group(1)), doc)
    f = base_char_format()
    if name == "Title":
        f.setFontFamilies(["Calibri Light", BASE_FONT])
        f.setFontPointSize(26)
    elif name == "Subtitle":
        f.setFontPointSize(14)
    elif name == "Quote":
        f.setFontItalic(True)
    color = style_color(name, doc)
    if color:
        f.setForeground(QColor(color))
    return f


def style_name(bf: QTextBlockFormat) -> str:
    s = bf.property(STYLE_PROP)
    if s in ("Title", "Subtitle", "Quote"):
        return s
    lv = bf.headingLevel()
    return f"Heading {lv}" if lv else "Normal"


def apply_style_to_block_format(bf: QTextBlockFormat, name: str):
    """Set what a paragraph style owns on a block format: heading level, style tag, spacing, quote indent."""
    m = re.match(r"Heading (\d)", name)
    bf.setHeadingLevel(int(m.group(1)) if m else 0)
    if name in ("Title", "Subtitle", "Quote"):
        bf.setProperty(STYLE_PROP, name)
    else:
        bf.clearProperty(STYLE_PROP)
    before, after = _spacing_default(name)
    bf.setTopMargin(before)
    bf.setBottomMargin(after)
    if name == "Quote":
        bf.setLeftMargin(48)
        bf.setRightMargin(48)
    elif bf.leftMargin() == 48 and bf.rightMargin() == 48:
        bf.setLeftMargin(0)
        bf.setRightMargin(0)


def setup_document(doc: QTextDocument):
    """A blank document: default font, default page setup, no comments or properties."""
    doc.setDefaultFont(QFont(BASE_FONT, int(BASE_SIZE)))
    for key in ("page", "props", "comments", "style_colors", "track"):
        layout.set_meta(doc, key, None)
    doc.setDocumentMargin(72)
    layout.apply_margins(doc, layout.PageSetup())


def block_format() -> QTextBlockFormat:
    """A new paragraph format with the editor's line height."""
    bf = QTextBlockFormat()
    bf.setLineHeight(LINE_HEIGHT, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    return bf


def set_line_height(doc: QTextDocument):
    """Give paragraphs without their own line spacing the default 1.15 lines (display/PDF)."""
    c = QTextCursor(doc)
    c.beginEditBlock()
    b = doc.begin()
    while b.isValid():
        if b.blockFormat().lineHeightType() == QTextBlockFormat.LineHeightTypes.SingleHeight.value:
            c.setPosition(b.position())
            c.mergeBlockFormat(block_format())
        b = b.next()
    c.endEditBlock()


def insert_before_block(block, make):
    """Insert a frame or table (`make(cursor)`) at the start of `block` without moving the block's paragraph
    style onto the empty paragraph Qt splits off in front of it."""
    doc = block.document()
    bf, cf, text = block.blockFormat(), block.charFormat(), block.text()
    frame = make(QTextCursor(block))
    after = QTextCursor(doc)
    after.setPosition(frame.lastPosition() + 1)
    if after.block().text() == text:
        after.setBlockFormat(bf)
        after.setBlockCharFormat(cf)
    before = doc.findBlock(frame.firstPosition() - 1)
    if before.isValid() and not before.text() and before.position() < frame.firstPosition():
        nb = block_format()
        apply_style_to_block_format(nb, "Normal")
        bc = QTextCursor(before)
        bc.setBlockFormat(nb)
        bc.setBlockCharFormat(base_char_format())
    return frame


def frames(doc: QTextDocument, kind: str):
    """Top-level frames of a kind ("toc" / "notes")."""
    return [f for f in doc.rootFrame().childFrames() if f.frameFormat().property(FRAME_PROP) == kind]


HIGHLIGHT = {"yellow": "#ffff00", "green": "#00ff00", "cyan": "#00ffff", "magenta": "#ff00ff", "blue": "#0000ff",
             "red": "#ff0000", "darkBlue": "#000080", "darkCyan": "#008080", "darkGreen": "#008000",
             "darkMagenta": "#800080", "darkRed": "#800000", "darkYellow": "#808000", "darkGray": "#808080",
             "lightGray": "#c0c0c0", "black": "#000000", "white": "#ffffff"}


def table_format(cols: int) -> QTextTableFormat:
    fmt = QTextTableFormat()
    fmt.setBorder(1)
    fmt.setBorderBrush(QColor("#8d949e"))
    fmt.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
    fmt.setBorderCollapse(True)
    fmt.setCellPadding(5)
    fmt.setCellSpacing(0)
    fmt.setWidth(QTextLength(QTextLength.PercentageLength, 100))
    fmt.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, 100 / cols)] * cols)
    fmt.setTopMargin(4)
    fmt.setBottomMargin(8)
    return fmt


# Control characters (form feeds from PDF text, vertical tabs from Word pastes) are not allowed in .docx XML.
XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
NUMBERED = (QTextListFormat.ListDecimal, QTextListFormat.ListLowerAlpha, QTextListFormat.ListUpperAlpha,
            QTextListFormat.ListLowerRoman, QTextListFormat.ListUpperRoman)


def image_bytes(doc: QTextDocument, name: str) -> bytes | None:
    """The stored bytes of an image resource (PNG-encoded if it only exists as a decoded image)."""
    res = doc.resource(QTextDocument.ImageResource, QUrl(name))
    if isinstance(res, (QByteArray, bytes, bytearray)):
        data = bytes(res)
        if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:4] in (b"GIF8",) \
                or data[:2] == b"BM":
            return data
        img = QImage.fromData(QByteArray(data))
    elif isinstance(res, QImage):
        img = res
    elif res is not None and hasattr(res, "toImage"):
        img = res.toImage()
    else:
        return None
    if img.isNull():
        return None
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def _root_items(doc: QTextDocument):
    """("block", QTextBlock) / ("table", QTextTable) / ("toc"|"frame", QTextFrame) in order; skips footnotes."""
    root = doc.rootFrame()
    it = root.begin()
    after_notes = False
    while not it.atEnd():
        f = it.currentFrame()
        if f is not None:
            kind = f.frameFormat().property(FRAME_PROP)
            if isinstance(f, QTextTable):
                yield "table", f
            elif kind == "toc":
                yield "toc", f
            elif kind not in ("notes", "endnotes"):
                yield "frame", f
            after_notes = kind in ("notes", "endnotes")
        else:
            b = it.currentBlock()
            # the empty paragraph Qt keeps after the notes frame is not part of the text
            if b.isValid() and not (after_notes and not b.text()):
                yield "block", b
            after_notes = False
        it += 1


def _frame_blocks(frame):
    b = frame.firstCursorPosition().block()
    end = frame.lastCursorPosition().block()
    while b.isValid():
        yield b
        if b == end:
            break
        b = b.next()
