# Researcher Tech Ecosystem

Free, local tools for doing research: **read → annotate → analyse → think → write → check**.
Each app works on its own. Together they share one plain-Markdown **source note** per source, kept in your
[Obsidian](https://obsidian.md) vault (or any folder).

| | App | What it does | On its own |
|---|---|---|---|
| 📄 | **[Folio](https://github.com/devyaegis/better-adobe-acrobat)** (`folio/`) | Fast PDF reader & editor. Highlight, note and annotate, then export highlights with page numbers to Markdown | A complete Adobe Acrobat alternative |
| 🤖 | **[Research bot](https://github.com/devyaegis/lightweight-research-ai-bot)** (`research-bot/`) | Local AI (Ollama). Turns a PDF into a source note with a summary and page-cited key findings | Chat agents with memory, PDF → Markdown |
| ✍️ | **Verity Write** (`verity/`) | Word processor for researchers. Checks citations, quotes, page numbers and copied text; builds bibliographies in APA / MLA / Chicago / Harvard / IEEE | Word-style editor + Turnitin-style checker |
| 🗂️ | **Obsidian** (not included) | Link and organise your source notes | — |

Nothing is uploaded anywhere. The AI runs on your computer, and online lookups (Crossref, the optional web
plagiarism search) only happen when you turn them on.

## How they fit together
```
           PDF ──► Folio ── highlights & notes (p. N) ──┐
            │                                           ▼
            └──► research bot ── details + AI summary ──► Sources/smith2020urban.md ◄── you, in Obsidian
                                                         │
                         Verity Write ◄─ cites, quotes, ─┘
   (your paper .docx/.md)      paraphrases, checks pages, builds the bibliography
```
1. **Read & highlight in Folio.** File → *Export Highlights & Notes to Markdown* (Ctrl+Shift+M) writes them into the note.
2. **Analyse.** `note.bat paper.pdf` (or `./note.sh`) adds the paper's details and an AI reading summary. Every finding is cited to its page.
3. **Think in Obsidian.** Link notes and write your own thoughts. No tool ever overwrites your text; each one only updates its own marked section.
4. **Write in Verity Write.** In Sources → *Notes folder…*, pick your vault's Sources folder. Then:
   - Cite with *Insert citation* or `[@citekey]`.
   - Insert highlights as quotes or AI paraphrases.
   - Press **F7** to check everything: missing references, wrong page numbers, misquotes, copied text. Click a citation to open the source PDF at that exact page.
   - Click **Update bibliography** to build the reference list in your style.

The shared format is documented in [SOURCE_NOTES.md](SOURCE_NOTES.md). Each app ships the same single-file
implementation, `sourcenote.py`. Run `python sync_sourcenote.py` to check the copies match, or `--fix` to copy
Verity's version to the others.

## Install
Requires Python 3.10+ and git. The AI features need [Ollama](https://ollama.com) with `ollama pull llama3.2`.

```
git clone --recurse-submodules https://github.com/devyaegis/researcher-tech-ecosystem.git
cd researcher-tech-ecosystem
install.ps1          # Windows (PowerShell)
./install.sh         # Linux / macOS
```
This creates one shared `.venv` with everything.

| Launch | Windows | Linux / macOS |
|---|---|---|
| Verity Write | `write.bat [paper.docx]` | `./write.sh [paper.docx]` |
| Folio | `folio.bat [file.pdf]` | `./folio.sh [file.pdf]` |
| Research note | `note.bat paper.pdf --notes <vault>/Sources` | `./note.sh paper.pdf --notes <vault>/Sources` |

Each app can also be installed and used separately. See the README in its folder.

## Try it without your own files
```
.venv\Scripts\python verity\tests\make_samples.py          # makes verity/samples: a paper + 3 journal PDFs
write.bat "verity\samples\Literature Review.docx"
```

## Updating
```
git pull
git submodule update --remote --merge     # newest Folio and research bot
```
