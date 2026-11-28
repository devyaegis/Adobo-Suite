# Adobo Learn

Free, local tools for doing research: **read → annotate → analyse → think → write → check**.
Each app works on its own. Together they share one plain-Markdown **source note** per source, kept in your
[Obsidian](https://obsidian.md) vault (or any folder).

| | App | What it does | On its own |
|---|---|---|---|
| 📄 | **[Adobo](https://github.com/devyaegis/adobo)** (`adobo/`) | Fast PDF reader & editor. Highlight, note and annotate, then export highlights with page numbers to Markdown | A complete Adobe Acrobat alternative |
| 🤖 | **[Gisa](https://github.com/devyaegis/gisa)** (`gisa/`) | Local AI assistant (Ollama). Turns a PDF into a source note with a summary and page-cited key findings | Chat agents with memory, PDF → Markdown |
| ✍️ | **Adobo Write** (`adobo-write/`) | Word processor for researchers. Checks citations, quotes, page numbers and copied text; builds bibliographies in APA / MLA / Chicago / Harvard / IEEE | Word-style editor + Turnitin-style checker |
| 🗂️ | **Obsidian** (not included) | Link and organise your source notes | — |

Nothing is uploaded anywhere. Gisa runs on your computer, and online lookups (Crossref, the optional web
plagiarism search) only happen when you turn them on.

*Formerly the Researcher Tech Ecosystem, with Folio (now Adobo), Verity Write (now Adobo Write) and the research
bot (now Gisa). Notes, settings and project files made under the old names keep working.*

## How they fit together
```
           PDF ──► Adobo ── highlights & notes (p. N) ──┐
            │                                           ▼
            └──► Gisa ──── details + AI summary ───────► Sources/smith2020urban.md ◄── you, in Obsidian
                                                         │
                          Adobo Write ◄─ cites, quotes, ─┘
   (your paper .docx/.md)      paraphrases, checks pages, builds the bibliography
```
1. **Read & highlight in Adobo.** File → *Export Highlights & Notes to Markdown* (Ctrl+Shift+M) writes them into the note.
2. **Analyse with Gisa.** `gisa.bat paper.pdf` (or `./gisa.sh`) adds the paper's details and an AI reading summary. Every finding is cited to its page.
3. **Think in Obsidian.** Link notes and write your own thoughts. No tool ever overwrites your text; each one only updates its own marked section.
4. **Write in Adobo Write.** In Sources → *Notes folder…*, pick your vault's Sources folder. Then:
   - Cite with *Insert citation* or `[@citekey]`.
   - Insert highlights as quotes or Gisa paraphrases.
   - Press **F7** to check everything: missing references, wrong page numbers, misquotes, copied text. Click a citation to open the source PDF at that exact page.
   - Click **Update bibliography** to build the reference list in your style.

The shared format is documented in [SOURCE_NOTES.md](SOURCE_NOTES.md). Each app ships the same single-file
implementation, `sourcenote.py`. Run `python sync_sourcenote.py` to check the copies match, or `--fix` to copy
Adobo Write's version to the others.

## Install
Requires Python 3.10+ and git. Gisa needs [Ollama](https://ollama.com) with `ollama pull llama3.2`.

```
git clone --recurse-submodules https://github.com/devyaegis/adobo-learn.git
cd adobo-learn
install.ps1          # Windows (PowerShell)
./install.sh         # Linux / macOS
```
This creates one shared `.venv` with everything.

| Launch | Windows | Linux / macOS |
|---|---|---|
| Adobo Write | `write.bat [paper.docx]` | `./write.sh [paper.docx]` |
| Adobo | `adobo.bat [file.pdf]` | `./adobo.sh [file.pdf]` |
| Gisa (reading note) | `gisa.bat paper.pdf --notes <vault>/Sources` | `./gisa.sh paper.pdf --notes <vault>/Sources` |

Each app can also be installed and used separately. See the README in its folder.

## Try it without your own files
```
.venv\Scripts\python adobo-write\tests\make_samples.py     # makes adobo-write/samples: a paper + 3 journal PDFs
write.bat "adobo-write\samples\Literature Review.docx"
```

## Updating
```
git pull
git submodule sync
git submodule update --remote --merge     # newest Adobo and Gisa
```
After the rename from the old folder names (`folio`, `verity`, `research-bot`), run the installer again.
