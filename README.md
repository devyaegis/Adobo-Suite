# Gisa

*Your local research AI. Part of [Adobo](https://github.com/devyaegis/Adobo). Formerly the Lightweight Research AI Bot.*

Gisa is a local research AI on Ollama (`llama3.2` by default): **research source notes**, a search across them,
questions answered from one source with page numbers, and PDF → Markdown conversion. Nothing leaves your computer.

## Install

Gisa needs **Python 3.10+**, **Git** and **[Ollama](https://ollama.com)** (the local AI engine).
If you use [Adobo](https://github.com/devyaegis/Adobo), its installer sets Gisa up for you. These steps are for Gisa on its own.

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
git clone https://github.com/devyaegis/gisa.git
cd gisa
py -3 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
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
git clone https://github.com/devyaegis/gisa.git
cd gisa
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python research_note.py --help
```

**Update:** `git pull`, then run the `pip install -r requirements.txt` line again.
**Check Ollama:** `ollama list` should show `llama3.2`. If Gisa says Ollama isn't running, start the Ollama app (Windows)
or run `ollama serve` (Linux). Use `--no-ai` to make a note with the paper's details only.
For layout-aware PDF → Markdown (`convert_pdf_advanced.py`), also `pip install pymupdf4llm`.

## Research notes (new)
Turn papers into Obsidian-ready notes with an AI reading summary. Every finding cites its page.

```
python research_note.py paper.pdf                    # or a folder of PDFs
python research_note.py paper.pdf --notes "D:/Vault/Sources" --online --fulltext
```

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
[Pagbabasa](https://github.com/devyaegis/Pagbabasa), which adds your PDF highlights, and Sulat,
which cites the sources, checks quotes and pages, and builds the bibliography.

## Search and ask
```
python gisa.py find "transit frequency"                   # which of my sources mention this? (no AI, instant)
python gisa.py ask smith2020transit "what did they measure?"
```
`find` searches Gisa's notes folder, any folders in `$ADOBO_NOTES_DIRS`, and every Isip skill's notes folder
(titles, authors, tags, highlights, analysis, your own notes). `--notes DIR` searches only that folder. With no notes
folder chosen yet, new notes go to your Isip home's `Sources/`. `ask` answers from
one source: its note plus the PDF pages that match your question, and every claim ends with its page. Pages the model
makes up are marked `(p. ?)`. `gisa.py paper.pdf` (or `gisa.py note paper.pdf`) makes notes as above.

## Sharing a model with other apps
On a small GPU, run one model for everything. In `~/.gisa.json`, set the same model and context size as the other
app (e.g. Jarvis: `{"model": "qwen3.5:4b", "num_ctx": 12288, "host": "http://127.0.0.1:11434"}`); Ollama reloads the
model whenever either changes. `$OLLAMA_HOST`, `$RESEARCH_MODEL` and `$GISA_NUM_CTX` override the file.

## Launcher (Windows)
`launch_agent.ps1 -Mode note|find|ask|pdf2md`. PDF → Markdown (`convert_pdf_advanced.py`) writes to `2-research-writer/`.
