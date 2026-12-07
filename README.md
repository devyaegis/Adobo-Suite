# Adobo Suite

Free, local tools for learning and research: **plan → read → annotate → analyse → write → check → see your progress**.
Each app works on its own. Together they share one plain-Markdown **source note** per source, kept in your
[Obsidian](https://obsidian.md) vault (or any folder).

| | App | What it does | On its own |
|---|---|---|---|
| 🌱 | **[Sarsa](sarsa/)** (`sarsa/`) | Your learning hub: each skill is a repo with a goal, a curriculum and a contribution chart with streaks. Gisa drafts curricula, quizzes you and reviews your week. Reading, writing and notes in the other apps count automatically | A GitHub for learning skills |
| 📄 | **[Kulo](kulo/)** (`kulo/`) | Fast PDF reader & editor. Highlight, note and annotate, then export highlights with page numbers to Markdown | A complete Adobe Acrobat alternative |
| 🤖 | **[Gisa](gisa/)** (`gisa/`) | Local AI assistant (Ollama). Turns a PDF into a source note with a summary and page-cited key findings | Search your notes (`gisa find`), ask a source (`gisa ask`), PDF → Markdown |
| ✍️ | **[Hain](hain/)** (`hain/`) | Word processor for researchers: tables, pictures, page layout, headers/footers, TOC, footnotes, comments, spell check. Checks citations, quotes, page numbers and copied text; builds bibliographies in APA / MLA / Chicago / Harvard / IEEE | A Word alternative + Turnitin-style checker |
| 🗂️ | **Obsidian** (not included) | Link and organise your source notes | — |

Nothing is uploaded anywhere. Gisa runs on your computer, and online lookups (Crossref, the optional web
plagiarism search) only happen when you turn them on.

*Formerly Adobo Learn (and before that the Researcher Tech Ecosystem). The learning hub was Isip (now Sarsa), the
reader was Pagbabasa, Adobo and Folio (now Kulo), the writer was Sulat, Adobo Write and Verity Write (now Hain), and
the research bot is now Gisa. Notes, settings and project
files made under the old names keep working.*

## How they fit together
**Sarsa** is the front door: pick a skill, follow its curriculum, and watch the green squares fill in. The other
apps feed it as you work.

```
           PDF ──► Kulo ── highlights & notes (p. N) ──┐
            │                                           ▼
            └──► Gisa ──── details + AI summary ───────► Sources/smith2020urban.md ◄── you, in Obsidian
                                                         │
                          Hain ◄─ cites, quotes, ─┘
   (your paper .docx/.md)      paraphrases, checks pages, builds the bibliography
```
1. **Read & highlight in Kulo.** File → *Export Highlights & Notes to Markdown* (Ctrl+Shift+M) writes them into the note.
2. **Analyse with Gisa.** `gisa.bat paper.pdf` (or `./gisa.sh`) adds the paper's details and an AI reading summary. Every finding is cited to its page.
3. **Think in Obsidian.** Link notes and write your own thoughts. No tool ever overwrites your text; each one only updates its own marked section.
4. **Write in Hain.** In Sources → *Notes folder…*, pick your vault's Sources folder. Then:
   - Cite with *Insert citation* or `[@citekey]`.
   - Insert highlights as quotes or Gisa paraphrases.
   - Press **F7** to check everything: missing references, wrong page numbers, misquotes, copied text. Click a citation to open the source PDF at that exact page.
   - Click **Update bibliography** to build the reference list in your style.
5. **See your progress in Sarsa.** Pages read in Kulo, Gisa's notes, words written in Hain, study sessions
   (press **L**), finished lessons, quizzes and commits all count toward the skill they belong to. A source note's
   `tags` or a skill's folders decide which one. Anything unmatched waits in the Inbox.

The shared format is documented in [SOURCE_NOTES.md](SOURCE_NOTES.md). Each app ships the same single-file
implementation, `sourcenote.py`, and the same `activity.py` for learning events. Run `python sync_sourcenote.py` to
check the copies match, or `--fix` to copy the canonical versions to the others.

## Starting from scratch? Use Sahog

[**Sahog**](sahog/) is a ready-made Obsidian vault: Sarsa's home, a `Sources/` folder, note templates and a
guided first skill. Install the suite (below), then make your own copy, connected to every app:
```powershell
powershell -ExecutionPolicy Bypass -File new-vault.ps1 "$HOME\Documents\My Learning"     # Windows
```
```sh
./new-vault.sh ~/Documents/my-learning                                                    # Linux / macOS
```
Start Sarsa with the `start.bat` / `start.sh` in your vault, and open the vault in Obsidian. Put the vault in a private
GitHub repository and Sarsa's **Sync** keeps it backed up, so a second computer is one clone away
([details](sahog/README.md#sync-between-computers)).

Already have a vault or folders you want to use? Skip Sahog: install the suite and point Sarsa at them.

## Install

You need **Git** and **Python 3.10 or newer**. [Ollama](https://ollama.com) is only needed for the AI parts (Gisa, and
Hain's Gisa tab and Paraphrase). Everything else works without it.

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
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo
```

**3. Install** (about 3–5 minutes the first time; it creates one shared `.venv` with everything):
```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

**4. For the AI features**, download the model once: `ollama pull llama3.2`

**5. Start an app** from the Start menu: the installer adds an **Adobo Suite** folder (Sarsa, Kulo, Hain) and a Sarsa
shortcut on your desktop. Sarsa opens in its own window and stops a few minutes after you close it. To redo the
shortcuts (say, after moving the folder) run `make-shortcuts.ps1`; `make-shortcuts.ps1 -Remove` takes them away.
Or use the launchers in the `Adobo` folder, from PowerShell:
```powershell
.\sarsa.bat                          # Sarsa      (opens in your browser)
.\hain.bat                         # Hain     (or: .\hain.bat "C:\path\paper.docx")
.\kulo.bat                     # Kulo (or: .\kulo.bat "C:\path\file.pdf")
.\gisa.bat paper.pdf --notes "D:\Vault\Sources"     # Gisa reading note
```
To install Kulo as a normal Windows app (Start Menu, *Open with* for PDFs), also run `kulo\install-windows.ps1`;
see [kulo/README.md](kulo/README.md).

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
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo
```

**3. Install** (creates one shared `.venv` with everything):
```bash
./install.sh
```

**4. For the AI features**, download the model once: `ollama pull llama3.2`

**5. Start an app:**
```bash
./sarsa.sh                           # Sarsa      (opens in your browser)
./hain.sh                          # Hain     (or: ./hain.sh ~/paper.docx)
./kulo.sh                      # Kulo (or: ./kulo.sh ~/file.pdf)
./gisa.sh paper.pdf --notes ~/Vault/Sources         # Gisa reading note
```
On Arch-based distros, `kulo/install-arch.sh` also installs Kulo as a desktop app with PDF file associations;
see [kulo/README.md](kulo/README.md). `sarsa/install-desktop.sh` adds Sarsa to your app menu
(`--autostart` also starts it at login). Each skill's **Workspace** in Sarsa opens its files in Kulo, Hain and Gisa.

### Troubleshooting
- **Windows: "running scripts is disabled"**: use the `powershell -ExecutionPolicy Bypass -File …` form above.
- **Windows: `python` not found**: install it with `winget install Python.Python.3.12`, then open a new PowerShell window.
- **Linux: "Could not load the Qt platform plugin xcb"**: install `libxcb-cursor0` / `xcb-util-cursor` (step 1).
- **Linux: blank or flickering window on Wayland**: start the app with `QT_QPA_PLATFORM=xcb ./hain.sh`.
- **"Ollama isn't running"**: open the Ollama app (Windows) or run `ollama serve` (Linux), and check `ollama list`
  shows `llama3.2`.

### Use one app on its own
Every app is a folder here and has its own installer and guide: [sarsa/](sarsa/), [kulo/](kulo/), [gisa/](gisa/) and [hain/](hain/).

## Try it without your own files
```powershell
.venv\Scripts\python hain\tests\make_samples.py      # Windows: makes hain/samples (a paper + 3 journal PDFs)
.\hain.bat "hain\samples\Literature Review.docx"
```
```bash
.venv/bin/python hain/tests/make_samples.py          # Linux
./hain.sh "hain/samples/Literature Review.docx"
```

## Updating
```
git pull
```
Then run the installer again (`install.ps1` on Windows, `./install.sh` on Linux) to pick up new requirements.
That's also the fix after the rename from the old folder names (`folio`, `verity`, `research-bot`).

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md). Free to use, study, change and share for personal, study, research and
other noncommercial purposes. Commercial use needs a written agreement with the author: open an issue at
[devyaegis/Adobo-Suite](https://github.com/devyaegis/Adobo-Suite/issues) to ask.

Each app is under the same license. Dahon, the suite's PDF engine, is built on PDFium (BSD-3 / Apache-2.0) and pikepdf / qpdf (MPL-2.0 / Apache-2.0), so no part of the suite needs PyMuPDF or its AGPL licence. EPUB books are laid out by Dahon itself. Only opening XPS documents is an optional add-on: it uses PyMuPDF (AGPL-3.0) only if you install it yourself (`pip install pymupdf`).
