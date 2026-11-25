# Folio

A fast, free PDF reader and editor for Windows and Linux (Arch/CachyOS). It's built on MuPDF, which renders faster than Adobe and opens instantly. There are no accounts, no ads and no subscription.

## Features

**Reading**
- Tabs, drag & drop, recent files, and remembered zoom and theme
- Continuous scrolling, fit width/page, Ctrl+wheel zoom, middle-drag pan
- Sidebar with page thumbnails, outline (bookmarks), and a list of all comments
- Fast full-text search with highlighted matches (Enter / Shift+Enter to step)
- Clickable links, text selection and copy, and double-click to select a line
- Dark, light or system theme, plus **Night reading** (inverts pages)
- Opens PDF, XPS, EPUB, CBZ, MOBI, FB2, SVG and images (non-PDFs are converted to PDF)

**Editing (works like macOS Preview)**
- Everything you add stays a live object. **Click** to select it, **drag** to move it, pull the **handles** to resize it (Shift keeps proportions), and use the arrow keys to nudge it (Shift moves 10 pt). **Ctrl+D** duplicates and **Del** deletes.
- **Style bar**: line colour, fill, line width, text colour and size, highlighter colour, opacity. It changes the selected object, or sets the style for new ones when nothing is selected.
- **Type straight onto the page**: Add Text, click and type. Double-click a text box to change it.
- **Fonts**: pick a font, **B**old, *I*talic, size and colour in the style bar, before you type, while you type, or for a selected text box. Text boxes use Helvetica, Times, Courier or Charis. **Edit Text** can use *any* font installed on your computer, and it's embedded in the PDF so the page looks the same everywhere.
- **Edit the PDF's own text in place**: Edit Text, then click a line. It opens right there in a matching font. Press Enter to apply or Esc to cancel.
- Sticky notes typed inline, plus highlight, underline and strikethrough
- Freehand drawing, rectangles, ellipses, lines and arrows (Shift for squares, circles and 45° lines)
- Images and **signatures** are movable, resizable objects. You draw your signature once and it's reused.
- Fill PDF forms by typing straight into the fields; checkboxes and radio buttons toggle with a click
- **Whiteout** (cover) and **Redact** (permanently removes the content underneath)
- Undo/redo (30 steps)

**Pages & documents**
- Reorder pages by dragging thumbnails; rotate, delete, duplicate, insert blank or from another file
- Extract pages, split by ranges or every N pages, merge many files
- Page numbers, watermark, flatten annotations/forms
- Password protect (AES-256 with permissions) or remove a password
- Save a compressed copy, downsample images, export text or page images, print
- Edit document properties (title, author…)

## Run it

### Windows
Double-click `run.bat` (it sets itself up the first time). To build a standalone `Folio.exe`:
```powershell
.\build-windows.ps1
```
Then set it as the default PDF app: right-click a PDF → Open with → Choose another app → Folio.exe → Always.

### Arch / CachyOS
```zsh
./install-arch.sh
folio
xdg-mime default folio.desktop application/pdf   # optional: make it the default
```

### From source (any OS)
```
python -m venv .venv
.venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
.venv/bin/python -m folio file.pdf
```

## Shortcuts
| Key | Action |
|---|---|
| V / H | Select / Hand |
| Ctrl+Shift+H | Highlight |
| T / E | Add text / Edit text |
| N / D / R / A / L | Note / Draw / Rect / Arrow / Line |
| S / W | Sign / Whiteout |
| Ctrl+F, F3 | Search, next match |
| Ctrl+1 / Ctrl+2 / Ctrl+0 | Fit page / Fit width / 100% |
| Ctrl+G | Go to page |
| F4 / F11 | Sidebar / Full screen |
| Ctrl+Shift+N | Night reading |
| Del / Ctrl+D | Delete / duplicate selected object (Del also deletes selected thumbnails) |
| Arrows (+Shift) | Nudge selected object 1 pt (10 pt) |
| Enter / Esc | Edit selected text box / deselect |

Help → Keyboard Shortcuts lists them all.

## Notes & limits
- **Edit Text** keeps the line's look by default, using the closest built-in font (Helvetica, Times or Courier, with bold and italic). Pick any installed font in the style bar to change it.
- **Redact** really deletes text and images under the box. **Whiteout** only covers them.
- Digital (certificate) signatures aren't supported yet. Sign places a signature image.
- No OCR yet. It's planned via Tesseract.

## Tests
```
.venv/Scripts/python tests/smoke_test.py
```
Builds a sample PDF and drives every tool headlessly (selection, markup, shapes, ink, edit text, notes, text boxes, redaction, signature, forms, links, undo/redo, search, page operations, rotated pages, save, password, merge and split).

## License
Folio uses PyMuPDF/MuPDF, which is AGPL-3.0. That's fine for personal use. Folio itself is under the same license.
