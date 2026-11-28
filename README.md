# Gisa

*Your local research AI. Part of [Adobo Learn](https://github.com/devyaegis/researcher-tech-ecosystem). Formerly the Lightweight Research AI Bot.*

Gisa is a local AI workspace on Ollama (`llama3.2`): chat agents with memory, PDF → Markdown conversion, document analysis,
and **research source notes**. Nothing leaves your computer.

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
- Needs Python 3.10+ with `pymupdf` (`pip install pymupdf`) and Ollama on `localhost:11434` (Docker or native;
  set `OLLAMA_HOST` otherwise). From the launcher: `launch_agent.ps1 -Mode note`.

The notes follow [SOURCE_NOTES.md](SOURCE_NOTES.md), the format shared with
[Adobo](https://github.com/devyaegis/adobo), which adds your PDF highlights, and Adobo Write,
which cites the sources, checks quotes and pages, and builds the bibliography.

## Chat agents & pipelines
`launch_agent.ps1 -Mode coder|writer|organizer|pdf2md|analyze|note`. The models are defined in the
`*/Modelfile.txt` files. The Node scripts use `$OLLAMA_HOST` (default `http://ollama-backend:11434`, the Docker
network name) so they also run outside Docker.
