# Adobo

Free, local tools for doing research: **read → annotate → analyse → think → write → check**.
Each app works on its own. Together they share one plain-Markdown **source note** per source, kept in your
[Obsidian](https://obsidian.md) vault (or any folder).

| | App | What it does | On its own |
|---|---|---|---|
| 📄 | **[Pagbabasa](https://github.com/devyaegis/Pagbabasa)** (`pagbabasa/`) | Fast PDF reader & editor. Highlight, note and annotate, then export highlights with page numbers to Markdown | A complete Adobe Acrobat alternative |
| 🤖 | **[Gisa](https://github.com/devyaegis/gisa)** (`gisa/`) | Local AI assistant (Ollama). Turns a PDF into a source note with a summary and page-cited key findings | Chat agents with memory, PDF → Markdown |
| ✍️ | **[Sulat](https://github.com/devyaegis/Sulat)** (`sulat/`) | Word processor for researchers: tables, pictures, page layout, headers/footers, TOC, footnotes, comments, spell check. Checks citations, quotes, page numbers and copied text; builds bibliographies in APA / MLA / Chicago / Harvard / IEEE | A Word alternative + Turnitin-style checker |
| 🗂️ | **Obsidian** (not included) | Link and organise your source notes | — |

Nothing is uploaded anywhere. Gisa runs on your computer, and online lookups (Crossref, the optional web
plagiarism search) only happen when you turn them on.

*Formerly Adobo Learn (and before that the Researcher Tech Ecosystem). The reader was Adobo and Folio (now Pagbabasa),
the writer was Adobo Write and Verity Write (now Sulat), and the research bot is now Gisa. Notes, settings and project
files made under the old names keep working.*

## How they fit together
```
           PDF ──► Pagbabasa ── highlights & notes (p. N) ──┐
            │                                           ▼
            └──► Gisa ──── details + AI summary ───────► Sources/smith2020urban.md ◄── you, in Obsidian
                                                         │
                          Sulat ◄─ cites, quotes, ─┘
   (your paper .docx/.md)      paraphrases, checks pages, builds the bibliography
```
1. **Read & highlight in Pagbabasa.** File → *Export Highlights & Notes to Markdown* (Ctrl+Shift+M) writes them into the note.
2. **Analyse with Gisa.** `gisa.bat paper.pdf` (or `./gisa.sh`) adds the paper's details and an AI reading summary. Every finding is cited to its page.
3. **Think in Obsidian.** Link notes and write your own thoughts. No tool ever overwrites your text; each one only updates its own marked section.
4. **Write in Sulat.** In Sources → *Notes folder…*, pick your vault's Sources folder. Then:
   - Cite with *Insert citation* or `[@citekey]`.
   - Insert highlights as quotes or Gisa paraphrases.
   - Press **F7** to check everything: missing references, wrong page numbers, misquotes, copied text. Click a citation to open the source PDF at that exact page.
   - Click **Update bibliography** to build the reference list in your style.

The shared format is documented in [SOURCE_NOTES.md](SOURCE_NOTES.md). Each app ships the same single-file
implementation, `sourcenote.py`. Run `python sync_sourcenote.py` to check the copies match, or `--fix` to copy
Sulat's version to the others.

## Install

You need **Git** and **Python 3.10 or newer**. [Ollama](https://ollama.com) is only needed for the AI parts (Gisa, and
Sulat's Gisa tab and Paraphrase). Everything else works without it.

### Windows 10 / 11

**1. Install Git and Python** (skip what you already have). Open **PowerShell** and run:
```powershell
winget install Git.Git
winget install Python.Python.3.12
winget install Ollama.Ollama        # optional, for the AI features
```
Close PowerShell and open a new one so it finds the new programs.

**2. Download Adobo:**
```powershell
cd $HOME
git clone --recurse-submodules https://github.com/devyaegis/Adobo.git
cd Adobo
```

**3. Install** (about 3–5 minutes the first time; it creates one shared `.venv` with everything):
```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

**4. For the AI features**, download the model once: `ollama pull llama3.2`

**5. Start an app** by double-clicking its launcher in the `Adobo` folder, or from PowerShell:
```powershell
.\sulat.bat                         # Sulat     (or: .\sulat.bat "C:\path\paper.docx")
.\pagbabasa.bat                     # Pagbabasa (or: .\pagbabasa.bat "C:\path\file.pdf")
.\gisa.bat paper.pdf --notes "D:\Vault\Sources"     # Gisa reading note
```
To install Pagbabasa as a normal Windows app (Start Menu, *Open with* for PDFs), also run `pagbabasa\install-windows.ps1`;
see [pagbabasa/README.md](pagbabasa/README.md).

### Linux

**1. Install Git, Python and Qt's one extra system library** for your distro:
```bash
sudo apt install git python3 python3-venv libxcb-cursor0      # Ubuntu / Debian / Mint / Pop!_OS
sudo dnf install git python3 xcb-util-cursor                  # Fedora
sudo pacman -S --needed git python xcb-util-cursor            # Arch / CachyOS / EndeavourOS / Manjaro
sudo zypper install git python3 libxcb-cursor0                # openSUSE
```
Optional, for the AI features:
```bash
curl -fsSL https://ollama.com/install.sh | sh
```

**2. Download Adobo:**
```bash
cd ~
git clone --recurse-submodules https://github.com/devyaegis/Adobo.git
cd Adobo
```

**3. Install** (creates one shared `.venv` with everything):
```bash
./install.sh
```

**4. For the AI features**, download the model once: `ollama pull llama3.2`

**5. Start an app:**
```bash
./sulat.sh                          # Sulat     (or: ./sulat.sh ~/paper.docx)
./pagbabasa.sh                      # Pagbabasa (or: ./pagbabasa.sh ~/file.pdf)
./gisa.sh paper.pdf --notes ~/Vault/Sources         # Gisa reading note
```
On Arch-based distros, `pagbabasa/install-arch.sh` also installs Pagbabasa as a desktop app with PDF file associations;
see [pagbabasa/README.md](pagbabasa/README.md).

### Troubleshooting
- **Windows: "running scripts is disabled"**: use the `powershell -ExecutionPolicy Bypass -File …` form above.
- **Windows: `python` not found**: install it with `winget install Python.Python.3.12`, then open a new PowerShell window.
- **Linux: "Could not load the Qt platform plugin xcb"**: install `libxcb-cursor0` / `xcb-util-cursor` (step 1).
- **Linux: blank or flickering window on Wayland**: start the app with `QT_QPA_PLATFORM=xcb ./sulat.sh`.
- **"Ollama isn't running"**: open the Ollama app (Windows) or run `ollama serve` (Linux), and check `ollama list`
  shows `llama3.2`.
- **`pagbabasa/` or `gisa/` is empty**: you cloned without `--recurse-submodules`. Run `git submodule update --init`.

### Use one app on its own
| App | Repository | Guide |
|---|---|---|
| Pagbabasa | [devyaegis/Pagbabasa](https://github.com/devyaegis/Pagbabasa) | Windows installer, Arch installer, any Linux via `run.sh` |
| Gisa | [devyaegis/gisa](https://github.com/devyaegis/gisa) | Windows and Linux, Python + Ollama |
| Sulat | [devyaegis/Sulat](https://github.com/devyaegis/Sulat) | Windows and Linux, Python (Pagbabasa installed automatically) |

## Try it without your own files
```powershell
.venv\Scripts\python sulat\tests\make_samples.py      # Windows: makes sulat/samples (a paper + 3 journal PDFs)
.\sulat.bat "sulat\samples\Literature Review.docx"
```
```bash
.venv/bin/python sulat/tests/make_samples.py          # Linux
./sulat.sh "sulat/samples/Literature Review.docx"
```

## Updating
```
git pull
git submodule sync
git submodule update --init --remote --merge     # newest Pagbabasa and Gisa
```
Then run the installer again (`install.ps1` on Windows, `./install.sh` on Linux) to pick up new requirements.
That's also the fix after the rename from the old folder names (`folio`, `verity`, `research-bot`).
