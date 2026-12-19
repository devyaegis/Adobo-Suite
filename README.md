# Adobo Suite

Local desktop apps for reading, writing and learning, connected through plain Markdown notes in an Obsidian vault.

![Sarsa, the suite's learning hub: life areas, guided sessions and a year of contributions](docs/screenshots/sarsa-profile.png)

## Why it exists

Studying and research usually happen in tools that don't talk to each other: a PDF reader, a word processor, a notes
app, maybe an AI chat in the browser. Highlights get stuck in one place, citations get checked by hand, and there is
no honest picture of how much learning actually happened. The Adobo Suite connects those steps on your own computer.
Every app reads and writes the same plain-Markdown source notes, so your work stays in files you own, and nothing is
uploaded.

## The apps

| App | Folder | What it is |
|---|---|---|
| **Sarsa** | [`sarsa/`](sarsa/) | Learning hub. Each skill gets a goal, a curriculum and a GitHub-style contribution chart. Reading, writing and study sessions in the other apps count toward it. Flask app that runs in its own window or your browser. |
| **Kulo** | [`kulo/`](kulo/) | PDF reader and editor (PySide6). Highlights, notes, forms, signatures, page tools, redaction and OCR. Exports highlights with page numbers to Markdown. |
| **Hain** | [`hain/`](hain/) | Word processor for research writing (.docx, .md). Checks citations, quotes, page numbers and copied text against your reference PDFs, and builds bibliographies in APA, MLA, Chicago, Harvard or IEEE. |
| **Gisa** | [`gisa/`](gisa/) | Local AI assistant on [Ollama](https://ollama.com) (command line). Turns a PDF into a source note with a summary and page-cited findings, searches your notes, and answers questions from one source. |
| **Dahon** | [`dahon/`](dahon/) | The suite's PDF engine. A PyMuPDF-compatible API built on PDFium (pypdfium2) and qpdf (pikepdf). Every app reads PDFs through it. |
| **Sahog** | [`sahog/`](sahog/) | A starter Obsidian vault that the installer connects to every app. |

<table>
  <tr>
    <td><img src="docs/screenshots/kulo.png" alt="Kulo showing a paper with two highlights, a sticky note and the Notes sidebar"></td>
    <td><img src="docs/screenshots/hain.png" alt="Hain checking a literature review: a wrong page number is flagged and the cited PDF opens at the right page"></td>
  </tr>
  <tr>
    <td align="center">Kulo: highlights and notes, listed by page</td>
    <td align="center">Hain: a wrong page number, with the source open at the right page</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/sarsa-skill.png" alt="A Sarsa skill page with the next lesson, curriculum progress and contribution chart"></td>
    <td><img src="docs/screenshots/sarsa-life-area.png" alt="A Sarsa life area with habit and number trackers over the last four weeks"></td>
  </tr>
  <tr>
    <td align="center">Sarsa: a skill with its curriculum and history</td>
    <td align="center">Sarsa: a life area with habits and trackers</td>
  </tr>
</table>

The screenshots use generated sample papers and a demo vault.

## Features

- **One shared note per source.** Kulo writes highlights, Gisa writes a summary and claims, Hain reads both to cite
  and quote. Each app only rewrites its own marked block, so your own writing in a note is never touched. The format
  is documented in [SOURCE_NOTES.md](SOURCE_NOTES.md).
- **Citation checking.** Hain matches every in-text citation to the reference list and the PDFs. It flags missing
  references, year mismatches, misquotes, wrong page numbers (including printed journal page numbers) and text copied
  without quotation marks.
- **A full PDF editor.** Kulo edits text in place, fills forms, signs with images or certificates, redacts (the text
  is removed from the file), manages pages and bookmarks, and adds an OCR text layer to scans with Tesseract.
- **Learning you can see.** Sarsa turns pages read, words written, lessons, quizzes and commits into a contribution
  chart with streaks. It also has spaced-repetition review of your highlights and life-area notebooks for habits.
- **Local AI, optional.** Gisa uses Ollama on your machine. Answers cite pages, and page numbers that do not exist in
  the PDF are marked `(p. ?)`. Everything except the AI features works without Ollama.
- **Sync through git.** Sarsa's Sync button commits, pulls and pushes your vault. Activity is stored as one file per
  computer, so two computers never conflict.

## Install

You need **Git** and **Python 3.10 or newer**. [Ollama](https://ollama.com) is only needed for the AI features (Gisa,
and Hain's Gisa tab and Paraphrase).

### Windows 10 / 11

1. Install Git and Python (skip what you already have), then open a new PowerShell window:
   ```powershell
   winget install Git.Git
   winget install Python.Python.3.12
   winget install Ollama.Ollama        # optional, for the AI features
   ```
2. Download the suite and run the installer. It creates one shared `.venv`, installs Tesseract with winget if it is
   missing, and adds an **Adobo Suite** Start menu folder (Sarsa, Kulo, Hain) and a Sarsa desktop shortcut.
   ```powershell
   cd $HOME
   git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
   cd Adobo
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
3. For the AI features, download the model once: `ollama pull llama3.2`.

To install Kulo as a standalone Windows app with **Open with** for PDFs, also run `kulo\install-windows.ps1`
(see [kulo/README.md](kulo/README.md)).

### Linux

1. Install Git, Python and the one system library Qt needs:
   ```bash
   sudo apt install git python3 python3-venv libxcb-cursor0      # Ubuntu / Debian / Mint / Pop!_OS
   sudo dnf install git python3 xcb-util-cursor                  # Fedora
   sudo pacman -S --needed git python xcb-util-cursor            # Arch / CachyOS / EndeavourOS / Manjaro
   sudo zypper install git python3 libxcb-cursor0                # openSUSE
   ```
   For the AI features: `curl -fsSL https://ollama.com/install.sh | sh`. For scanned PDFs, install Tesseract
   (`tesseract-ocr` on Debian/Ubuntu, `tesseract tesseract-data-eng` on Arch).
2. Download the suite and run the installer. It creates one shared `.venv`, adds Sarsa, Kulo and Hain to your app
   menu, and puts the `sarsa`, `kulo`, `hain` and `gisa` commands in `~/.local/bin`.
   ```bash
   cd ~
   git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
   cd Adobo
   ./install.sh
   ```
3. For the AI features, download the model once: `ollama pull llama3.2`.

On Arch-based distros, `kulo/install-arch.sh` also installs Kulo as a desktop app with PDF file associations.

### Updating

Run `git pull` in the suite's folder, then run the installer again.

### Troubleshooting

- **Windows: "running scripts is disabled".** Use the `powershell -ExecutionPolicy Bypass -File ...` form above.
- **Windows: `python` not found.** Install it with winget, then open a new PowerShell window.
- **Linux: "Could not load the Qt platform plugin xcb".** Install `libxcb-cursor0` or `xcb-util-cursor` (step 1).
- **Linux: blank or flickering window on Wayland.** Start the app with `QT_QPA_PLATFORM=xcb ./hain.sh`.
- **"Ollama isn't running".** Open the Ollama app (Windows) or run `ollama serve` (Linux), and check that
  `ollama list` shows `llama3.2`.

## Usage

Start the apps from the Start menu or app menu, or with the launchers in the suite's folder:

| Windows (PowerShell) | Linux | |
|---|---|---|
| `.\sarsa.bat` | `./sarsa.sh` | Sarsa, in your browser at http://127.0.0.1:5077 |
| `.\kulo.bat file.pdf` | `./kulo.sh file.pdf` | Kulo |
| `.\hain.bat paper.docx` | `./hain.sh paper.docx` | Hain |
| `.\gisa.bat paper.pdf --notes D:\Vault\Sources` | `./gisa.sh paper.pdf --notes ~/Vault/Sources` | Gisa: a source note for a PDF |

A typical loop:

1. **Read in Kulo.** Highlight, then *File > Export Highlights & Notes to Markdown* (Ctrl+Shift+M).
2. **Analyse with Gisa.** It adds the paper's details and an AI summary to the same note, each finding with its page.
3. **Think in Obsidian.** Link notes and add your own thoughts.
4. **Write in Hain.** Point *Sources > Notes folder* at your vault's `Sources/` folder, cite with `[@citekey]` or
   *Insert citation*, press **F7** to check the document, and click **Update bibliography**.
5. **See your progress in Sarsa.** Activity is matched to a skill by its folders or by a note's `tags`.

### Start from the starter vault

[Sahog](sahog/) is a ready-made vault with Sarsa's data folder, a `Sources/` folder, templates and a guided first
skill. After installing, make your own copy, connected to every app:

```powershell
powershell -ExecutionPolicy Bypass -File new-vault.ps1 "$HOME\Documents\My Learning"     # Windows
```
```bash
./new-vault.sh ~/Documents/my-learning                                                    # Linux
```

### Try it with sample files

```powershell
.venv\Scripts\python hain\tests\make_samples.py      # Windows: writes hain/samples (a paper and 3 reference PDFs)
.\hain.bat "hain\samples\Literature Review.docx"
```
```bash
.venv/bin/python hain/tests/make_samples.py          # Linux
./hain.sh "hain/samples/Literature Review.docx"
```

## How it works

```
adobo-suite/
  dahon/    PDF engine: PyMuPDF-style API on pypdfium2 (reading, drawing) and pikepdf (editing)
  kulo/     PySide6 PDF editor                       ┐
  hain/     PySide6 word processor (python-docx)     ├─ all read PDFs through Dahon
  gisa/     command-line AI assistant (Ollama)       ┘
  sarsa/    Flask learning hub, shown in a Qt WebEngine window or the browser
  sahog/    starter Obsidian vault
```

- **Shared files, not a shared server.** The apps talk through the file system. `sourcenote.py` (the source-note
  format) and `activity.py` (learning events) are shipped as identical copies in each app, so every app also works on
  its own. `python sync_sourcenote.py` checks that the copies match; CI runs it.
- **Activity log.** Each app appends events to `activity/<computer>.jsonl` in Sarsa's home. Sarsa scores them, assigns
  them to skills by folder or tag, and draws the chart. One file per computer keeps git sync conflict-free.
- **Responsive on large files.** Kulo draws slow pages in helper processes and runs OCR, search and printing in the
  background, so large scanned books scroll and edit without freezing the window. Dahon shares long documents across
  worker processes for whole-document jobs such as text extraction.
- **Permissive PDF stack.** Dahon reimplements the parts of PyMuPDF's API the suite uses on PDFium and qpdf.
  `dahon/tests/compat_test.py` runs the suite's PDF code against both libraries and compares the results.

## Tests

The tests are plain Python scripts, one folder per app (52 scripts). Qt runs offscreen and nothing touches your real
Sarsa home or settings.

```bash
python run_tests.py                 # everything
python run_tests.py sarsa kulo      # some apps
python run_tests.py -k area         # test files whose name contains "area"
```

Several Dahon and Kulo tests compare results against PyMuPDF, so install it in the test environment
(`pip install pymupdf`). The OCR tests need Tesseract. GitHub Actions runs the whole suite on Windows and Ubuntu
([tests.yml](.github/workflows/tests.yml)). A second workflow ([release.yml](.github/workflows/release.yml)) builds a
Kulo installer for Windows and an AppImage for Linux when a version tag is pushed.

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md). Free to use, study, change and share for personal, study, research and
other noncommercial purposes. Commercial use needs a written agreement with the author: open an issue at
[devyaegis/Adobo-Suite](https://github.com/devyaegis/Adobo-Suite/issues) to ask. Each app folder carries the same
license.

**About PyMuPDF.** No app in the suite imports PyMuPDF, and no installer or requirements file installs it. Dahon has
one optional code path: opening XPS files (and comic-book archives whose pages are not PNG or JPEG) converts them
with PyMuPDF if you have installed it yourself, and otherwise shows a message asking for it. PyMuPDF is AGPL-3.0, so
installing it for that purpose brings its license terms with it. The test suite also uses PyMuPDF as a reference to
compare against.

## Credits

Built on [PDFium](https://pdfium.googlesource.com/pdfium/) through [pypdfium2](https://github.com/pypdfium2-team/pypdfium2),
[qpdf](https://github.com/qpdf/qpdf) through [pikepdf](https://github.com/pikepdf/pikepdf),
[Qt for Python (PySide6)](https://doc.qt.io/qtforpython-6/), [Flask](https://flask.palletsprojects.com),
[python-docx](https://github.com/python-openxml/python-docx), [pyHanko](https://github.com/MatthiasValvekens/pyHanko),
[HarfBuzz](https://harfbuzz.github.io) (uharfbuzz), [Pillow](https://python-pillow.org),
[Tesseract](https://github.com/tesseract-ocr/tesseract), [Ollama](https://ollama.com),
[yt-dlp](https://github.com/yt-dlp/yt-dlp) and [faster-whisper](https://github.com/SYSTRAN/faster-whisper).
Sarsa uses the [Manrope](https://github.com/sharanda/manrope) font under the SIL Open Font License
([OFL.txt](sarsa/sarsa/static/fonts/OFL.txt)). Designed to work alongside [Obsidian](https://obsidian.md).

The names are Filipino: *adobo* is the national dish, *sarsa* is sauce, *kulo* is the boil, *hain* is serving the
meal, *gisa* is sautéing, *sahog* is the ingredients, and *dahon* is a leaf, as in a page.
