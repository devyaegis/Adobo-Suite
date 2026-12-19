# Gisa

*Your local research AI. Part of the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite). Formerly the Lightweight Research AI Bot.*

Gisa is a local research AI on Ollama (`llama3.2` by default): **research source notes**, a search across them,
questions answered from one source with page numbers, and PDF → Markdown conversion. Nothing leaves your computer.

## Install

Gisa needs **Python 3.10+**, **Git** and **[Ollama](https://ollama.com)** (the local AI engine).
If you use the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite), its installer sets Gisa up for you. These steps are for Gisa on its own.

### Windows 10 / 11
Open **PowerShell**:
```powershell
winget install Git.Git
winget install Python.Python.3.12
winget install Ollama.Ollama
```
Close PowerShell and open a new one, then:
```powershell
ollama pull llama3.2
cd $HOME
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/gisa
python -m venv .venv
.venv\Scripts\pip install -e ..\dahon -r requirements.txt
.venv\Scripts\python research_note.py --help
```

### Linux
Install Python, Git and Ollama:
```bash
sudo apt install python3 python3-venv git          # Ubuntu / Debian / Mint
sudo dnf install python3 git                        # Fedora
sudo pacman -S --needed python git                  # Arch / CachyOS / Manjaro
curl -fsSL https://ollama.com/install.sh | sh       # Ollama (any distro)
```
Then:
```bash
ollama pull llama3.2
cd ~
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/gisa
python3 -m venv .venv
.venv/bin/pip install -e ../dahon -r requirements.txt
.venv/bin/python research_note.py --help
```

**Update:** `git pull`, then run the `pip install -r requirements.txt` line again.
**Check Ollama:** `ollama list` should show `llama3.2`. If Gisa says Ollama isn't running, start the Ollama app (Windows)
or run `ollama serve` (Linux). Use `--no-ai` to make a note with the paper's details only.
`convert_pdf_advanced.py` turns a PDF into Markdown with its layout (headings, columns, bold and italic, lists), or an EPUB book with its own structure, using Dahon. It writes `<name>.md` next to the input (a book's pictures to `<name>_images/`), or where `--out` says, and never replaces an existing file unless you add `--force`.

## Research notes
Turn papers into Obsidian-ready notes with an AI reading summary. Every finding cites its page.

```
python research_note.py paper.pdf                    # or a folder of PDFs
python research_note.py paper.pdf --notes "D:/Vault/Sources" --online --fulltext
```

- **Scanned PDFs**: Gisa recognises their text first with Kulo's OCR (when Kulo sits next to it, as in the Adobo suite, and Tesseract's language files are installed). That happens in memory, so your PDF isn't changed, and the recognised text is kept as `<citekey>.fulltext.md` for `ask` and `brief --deep`.
- **Details**: title, authors, year and DOI come from the PDF. `--online` fills gaps from Crossref, sending only
  the DOI or title.
- **AI analysis**: summary, key findings with page numbers, methods, limitations, key terms. The model reads the
  paper part by part, and page numbers that don't exist in the PDF are marked `(p. ?)`.
- `--fulltext` also writes `<citekey>.fulltext.md` with one section per page, which is handy for Obsidian search.
- The notes folder and model are remembered (`~/.gisa.json`; settings from the older `~/.research-bot.json` are picked up). Re-running only replaces the AI analysis
  block of the note; your own writing stays.
- Needs Ollama on `localhost:11434` (native or Docker; set `OLLAMA_HOST` otherwise). See [Install](#install).
  From the launcher: `launch_agent.ps1 -Mode note`.

The notes follow [SOURCE_NOTES.md](SOURCE_NOTES.md), the format shared with
[Kulo](../kulo), which adds your PDF highlights, and Hain,
which cites the sources, checks quotes and pages, and builds the bibliography.

## Search and ask
```
python gisa.py find "transit frequency"                   # which of my sources mention this? (no AI, instant)
python gisa.py ask smith2020transit "what did they measure?"
```
`find` searches Gisa's notes folder, any folders in `$ADOBO_NOTES_DIRS`, and every Sarsa skill's notes folder
(titles, authors, tags, highlights, analysis, your own notes). `--notes DIR` searches only that folder. With no notes
folder chosen yet, new notes go to your Sarsa home's `Sources/`. `ask` answers from
one source: its note plus the PDF pages that match your question, and every claim ends with its page. Pages the model
makes up are marked `(p. ?)`. `gisa.py paper.pdf` (or `gisa.py note paper.pdf`) makes notes as above.

## Knowledge pool
Every source Gisa analyses is broken into **claims** (findings, statistics, definitions, methods), each with its page
or section. Claims from different sources are **cross-referenced**: the model marks each pair of similar claims as
*supports*, *contradicts* or *related*. Your own notes count too.

```
python gisa.py web https://example.org/report            # a web page becomes a source (sections §1, §2 …)
python gisa.py add "Operators in Laguna pay drivers per trip"   # your own thought, kept in Knowledge/Inbox.md
python gisa.py brief "does frequency raise ridership?"   # answer from the pool: evidence, disagreements, gaps
python gisa.py brief "…" --deep --save                   # re-read the best sources first; the pool grows
python gisa.py kb                                         # what's in the pool (kb reindex | link | ingest)
```

- **In your notes:** each source note gets a `gisa:claims` block, one claim per line with an Obsidian block id
  (`^c-1a2b3c`) and its links (`- contradicts [[cruz2021operators#^c-9f8e7d]]`), so Obsidian's graph shows how
  sources relate. Edit claims there freely; `gisa kb reindex` reads them back.
- **Your knowledge:** every note in the `Knowledge/` folder next to your notes folder (or `"knowledge"` in
  `~/.gisa.json`) is part of the pool; each bullet or short paragraph is one claim, marked as yours.
- **Two depths:** `brief` answers from the claims (fast). `--deep` re-reads the full text of the best sources for
  the question (PDF pages, saved web text, your notes), adds the new claims to the pool, cross-references them, and
  answers again. Each deep question leaves the pool richer.
- **Index:** `~/.local/share/gisa/knowledge.db` (SQLite with full-text search). It's rebuilt from your notes with
  `gisa kb reindex`, so it's never the only copy. Search by meaning uses `ollama pull nomic-embed-text`; without it,
  search uses words.

## Sharing a model with other apps
On a small GPU, run one model for everything. In `~/.gisa.json`, set the same model and context size as the other
app (for example `{"model": "qwen3.5:4b", "num_ctx": 12288, "host": "http://127.0.0.1:11434"}`); Ollama reloads the
model whenever either changes. `$OLLAMA_HOST`, `$RESEARCH_MODEL` and `$GISA_NUM_CTX` override the file.

## Launcher (Windows)
`launch_agent.ps1 -Mode note|find|ask|pdf2md`. PDF or EPUB → Markdown (`convert_pdf_advanced.py`) writes next to the input file.

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md). Free to use, study, change and share for personal, study, research and
other noncommercial purposes. Commercial use needs a written agreement with the author: open an issue at
[devyaegis/Adobo-Suite](https://github.com/devyaegis/Adobo-Suite/issues) to ask.

Gisa reads PDFs with Dahon, the suite's PDF engine (PDFium and pikepdf, under permissive licences). That includes the layout-aware converter (`convert_pdf_advanced.py`), so nothing in Gisa needs PyMuPDF.
