# Kulo

*Part of the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite). Formerly Pagbabasa, before that Adobo, and before that Folio; the code is in the `kulo` Python package.*

A fast, free PDF reader and editor for Windows and Linux. It's built on Dahon, the suite's own PDF engine (Chrome's PDFium for reading and drawing, qpdf for editing), and opens instantly. There are no accounts, no ads and no subscription.

![Kulo with a paper open: two highlights, a sticky note and the Notes sidebar](../docs/screenshots/kulo.png)

## Features

**Reading**
- Tabs, drag & drop, recent files, and remembered zoom and theme
- Continuous scrolling, fit width/page, Ctrl+wheel zoom, middle-drag pan
- **Single page, two pages side by side, or two pages with a cover** (the first page alone, like a book), from the View menu or the status bar; it works with every zoom (Fit Width fits the spread), tool and search, and is remembered
- Sidebar with page thumbnails, outline (bookmarks), and a list of all comments
- **Edit bookmarks** in the Outline tab: **Ctrl+B** bookmarks the page you're on (named after the selected text, or the page), **F2** or double-click renames, **Del** deletes, drag to reorder or nest (or **Alt+arrows**: indent, outdent, move), and "Set to current page" re-points one. Saved into the PDF's own outline, and undoable
- Fast full-text search with highlighted matches (Enter / Shift+Enter to step)
- Smooth on heavy files: when pages are slow to draw (e.g. scanned books), they're rendered in the background by two helper processes, so scrolling, zooming and editing never freeze. Pages near the view are prepared ahead of time, and only the pages an edit touches are redrawn.
- Clickable links, text selection and copy, and double-click to select a line
- Dark, light or system theme, plus **Night reading** (inverts pages)
- Opens PDF, EPUB books, CBZ comic books and pictures (PNG, JPEG, TIFF with all its pages, BMP, GIF, WebP; non-PDFs are converted to PDF: a book is laid out on 6 x 9 inch pages, with its contents as bookmarks and its links working); XPS too with the optional converter (`pip install pymupdf`)

**Editing (works like macOS Preview)**
- Everything you add stays a live object. **Click** to select it, **drag** to move it, pull the **handles** to resize it (Shift keeps proportions), and use the arrow keys to nudge it (Shift moves 10 pt). **Ctrl+D** duplicates and **Del** deletes.
- **Style bar**: line colour, fill, line width, text colour and size, highlighter colour, opacity. It changes the selected object, or sets the style for new ones when nothing is selected.
- **Type straight onto the page**: Add Text, click and type. Double-click a text box to change it.
- **Fonts**: pick a font, **B**old, *I*talic, size and colour in the style bar, before you type, while you type, or for a selected text box. Text boxes use Helvetica, Times, Courier or Charis. **Edit Text** can use *any* font installed on your computer, and it's embedded in the PDF so the page looks the same everywhere.
- **Edit the PDF's own text in place**: Edit Text, then click a line. It opens right there in a matching font. Press Enter to apply or Esc to cancel.
- Sticky notes typed inline, plus highlight, underline and strikethrough
- Freehand drawing, rectangles, ellipses, lines and arrows (Shift for squares, circles and 45° lines)
- Images and **signatures** are movable, resizable objects. You draw your signature once and it's reused.
- **Certificate signatures** (Document → Sign with Certificate…, or click an empty signature field): sign with your .pfx / .p12 certificate into a signed copy. Clicking a signed field, or Document → Check Signatures, shows who signed, when, and whether the document changed since.
- Fill PDF forms by typing straight into the fields; checkboxes and radio buttons toggle with a click
- **Whiteout** (cover) and **Redact** (permanently removes the content underneath)
- Undo/redo (30 steps)

**Pages & documents**
- Reorder pages by dragging thumbnails; rotate, delete, duplicate, insert blank or from another file
- Extract pages, split by ranges or every N pages, merge many files
- Page numbers, watermark, flatten annotations/forms
- Password protect (AES-256 with permissions) or remove a password
- Save a compressed copy, downsample images, export text or page images, print
- **Recognise Text (OCR)** (Document menu, Ctrl+Shift+R): scanned pages get an invisible text layer where the words appear, so the page looks the same but you can select, search, copy and highlight its text (and the library, Gisa and Hain can read it). Recognition runs in the background and is one undo step. When you open a scan, a slim bar offers it (**Recognise Text** / **Not now**, remembered per file); it never starts by itself. Needs Tesseract's language files: `sudo pacman -S tesseract tesseract-data-eng` (Filipino: `tesseract-data-fil`); on Ubuntu `sudo apt install tesseract-ocr tesseract-ocr-eng`; on Windows the [UB Mannheim installer](https://github.com/UB-Mannheim/tesseract). From a terminal: `python -m kulo ocr scan.pdf [-o out.pdf] [--lang eng+fil] [--all]`.
- Edit document properties (title, author…)

**Notes & research**
- **Export as Markdown** (File menu): the whole document as Markdown. A PDF goes by its layout (headings, columns, bold and italic, lists); a book opened from an EPUB keeps its own chapters, lists, tables and pictures (saved next to the note).
- **Export Highlights & Notes to Markdown** (File menu, Ctrl+Shift+M). Every highlight, underline and sticky note goes into a Markdown note, with the highlighted text and the printed page number. Point it at an Obsidian folder and it opens there. Re-exporting only replaces the Highlights section, so your own writing in the note is kept.
- **Copy Highlights as Markdown** puts the same list on the clipboard, to paste anywhere.
- The note's details (title, authors, year, journal, DOI) are pre-filled from the PDF, and **Look up online** fills them from Crossref. Notes follow [SOURCE_NOTES.md](SOURCE_NOTES.md), the format Hain uses to cite sources and build bibliographies, and that Gisa uses for its AI reading notes.

## Setup

### Windows 10 / 11

**1. Install Git and Python** (skip any you already have). Open **PowerShell** and run:
```powershell
winget install Git.Git
winget install Python.Python.3.12
```
Close PowerShell and open a new one, so it can find the newly installed programs.

**2. Download Kulo:**
```powershell
cd $HOME
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/kulo
```

**3. Install it:**
```powershell
powershell -ExecutionPolicy Bypass -File .\install-windows.ps1
```
This takes about 3–5 minutes the first time. It:
- builds `Kulo.exe` and installs it to `%LOCALAPPDATA%\Programs\Kulo` (no admin rights needed)
- adds **Kulo** to the Start Menu (add `-Desktop` for a desktop shortcut too)
- adds Kulo to **Open with** for PDF, XPS and EPUB files

If Kulo is open, the installer asks you to close it first (it never closes it for you). It only replaces a folder it made itself (marked by a `.kulo-install` file); with `-InstallDir`, pick a new or empty folder.

**4. Make it your default PDF app (optional):** right-click any PDF, choose **Open with**, then **Choose another app**, pick **Kulo**, and click **Always**.

**Update to the latest version:**
```powershell
cd $HOME\Adobo\kulo
git pull
powershell -ExecutionPolicy Bypass -File .\install-windows.ps1
```

**Uninstall:** `powershell -ExecutionPolicy Bypass -File .\install-windows.ps1 -Uninstall`

**Just try it without installing:** double-click `run.bat`. The first run takes a minute while it sets itself up.

---

### Arch Linux / CachyOS (and other Arch-based distros)

**1. Download Kulo:**
```zsh
sudo pacman -S --needed git
cd ~
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/kulo
```

**2. Install it:**
```zsh
./install-arch.sh
```
It asks for your password once to install `pyside6`, `python-pikepdf` and `python-pillow` from the official repos (PDFium comes from pip). Then it:
- copies Kulo to `~/.local/share/kulo`
- adds the `kulo` command (`~/.local/bin/kulo`)
- adds **Kulo** to your app menu, with PDF, CBZ and picture file associations

**3. Make it your default PDF app (optional):**
```zsh
./install-arch.sh --default
# or by hand:  xdg-mime default kulo.desktop application/pdf
```

**4. Run it:** open Kulo from the app menu, or run `kulo file.pdf`.
If the script says `~/.local/bin` isn't on your PATH, add this to `~/.zshrc`, then open a new terminal:
```zsh
export PATH="$HOME/.local/bin:$PATH"
```

**Update to the latest version:**
```zsh
cd ~/Adobo/kulo && git pull && ./install-arch.sh
```

**Uninstall:** `./install-arch.sh --uninstall`

---

### Other Linux (Ubuntu, Debian, Mint, Fedora, openSUSE…)

**1. Install Python and Git**, plus the one system library Qt needs:
```bash
sudo apt install python3 python3-venv git libxcb-cursor0     # Ubuntu / Debian / Mint
sudo dnf install python3 git xcb-util-cursor                 # Fedora
sudo zypper install python3 git libxcb-cursor0               # openSUSE
```

**2. Download and run Kulo:**
```bash
cd ~
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/kulo
./run.sh                 # first run sets up .venv (about a minute), then opens Kulo
./run.sh file.pdf        # open a file
```

**Update to the latest version:** `cd ~/Adobo && git pull`, then `./run.sh` as usual.
(If new requirements were added, run `.venv/bin/pip install -r requirements.txt` once.)

---

### Run from source (any OS, for development)
```
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip
.venv/bin/python -m kulo file.pdf               # Windows: .venv\Scripts\python -m kulo file.pdf
.venv/bin/python tests/smoke_test.py             # headless test of every tool
```

### Troubleshooting
- **Kulo won't start or crashes (Linux):** run `kulo 2>&1 | tee ~/kulo.log` in a terminal and look at `~/kulo.log`.
- **Blank or flickering window on Wayland:** try `QT_QPA_PLATFORM=xcb kulo`.
- **Linux: "Could not load the Qt platform plugin xcb":** install `libxcb-cursor0` (Ubuntu/Debian) or `xcb-util-cursor` (Fedora/Arch).
- **Windows: "running scripts is disabled":** use the `powershell -ExecutionPolicy Bypass -File …` form shown above.
- **Windows: `py` not found:** install Python with `winget install Python.Python.3.12`, then open a new PowerShell window.
- **Settings** (theme, recent files, colours) are stored in `~/.config/Folio` on Linux and the registry (`HKCU\Software\Folio`) on Windows. They keep the old name, so your settings carry over from Folio and Adobo. Your saved signature is `signature.png` in the app's config folder.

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
- Certificate signatures are added to a signed copy (sign last: any later edit shows up as "changed after signing"). A certificate made by yourself works, but other people's apps will say it isn't from a trusted authority; for that you need one from a certificate provider.
- OCR takes about 2-5 seconds per page on a desktop CPU. It recognises printed text; handwriting comes out poorly.
- Background rendering of pages while you scroll needs Kulo to run from Python (`python -m kulo`, run.bat, the ecosystem launchers). The packaged `.exe` draws pages in the main window, so very heavy scans scroll slower there; text recognition, search and printing run in the background in every build. Set `KULO_NO_WORKERS=1` to turn background rendering off.
- Undo keeps whole-file copies (up to 30 steps or 250 MB). On big scanned books each edit takes about 0.2 s to record.

## Tests
From this folder: `python tests/smoke_test.py` (every tool, headless), or run the whole suite's tests with
`python run_tests.py kulo` from the suite's folder. `ops_test.py` and `bookmarks_test.py` also need PyMuPDF, as a
reference to compare against.

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md). Free to use, study, change and share for personal, study, research and
other noncommercial purposes. Commercial use needs a written agreement with the author: open an issue at
[devyaegis/Adobo-Suite](https://github.com/devyaegis/Adobo-Suite/issues) to ask.

Dahon, the suite's PDF engine, is built on PDFium (BSD-3 / Apache-2.0) and pikepdf / qpdf (MPL-2.0 / Apache-2.0), so no part of the suite needs PyMuPDF or its AGPL licence. EPUB books are laid out by Dahon itself. Only opening XPS documents is an optional add-on: it uses PyMuPDF (AGPL-3.0) only if you install it yourself (`pip install pymupdf`).
