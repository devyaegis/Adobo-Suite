# Verity Write

A word processor for researchers. Write or open your paper (.docx, .md, .txt), and Verity checks it as you go:

- **Citations:** every in-text citation (APA/Harvard author–date, or numeric `[1]`) is matched to your reference list. It flags citations missing from the list, year mismatches, entries you never cite, wrong use of “et al.”, and a reference list out of alphabetical order.
- **Jump to the exact page:** link your reference PDFs and click any citation. The PDF opens on the right at the cited page with the supporting passage highlighted. It understands printed journal page numbers (e.g. p. 203 on PDF page 3).
- **Quotes:** each quotation is looked up in the cited PDF. It tells you if the page number is wrong, missing, or the quote isn't word-for-word.
- **Plagiarism:** finds wording copied from your reference PDFs (and optionally your Verity library and the web) and tells you whether it's uncited, or cited but missing quotation marks.
- **Insert as quote:** select text in a PDF and insert it as a quotation with the right citation and page number.
- **Local AI (optional):** uses Ollama (`llama3.2`, as in [lightweight-research-ai-bot](https://github.com/devyaegis/lightweight-research-ai-bot)) to check whether a cited passage actually supports your sentence, or to critique a paragraph. Nothing leaves your computer.

The PDF pane is [Folio](https://github.com/devyaegis/better-adobe-acrobat). Click **Folio ↗** to annotate a source in the full editor.

## Install & run
Windows: `install.ps1`, then `run.bat`. Linux: `./install.sh`, then `./run.sh`.

Or by hand: `pip install -r requirements.txt` (with `pip install -e ../folio` for a local Folio checkout), then `python -m verity [paper.docx]`.

The older web checker (upload papers, Turnitin-style reports) is still there: `python -m verity --web` / `run-web.bat`.

## Reference PDFs
Put them in a `references/` (or `refs/`, `sources/`, `papers/`) folder next to your document and they're picked up automatically. You can also use **References → Add PDFs**, or drag PDFs onto the window. Entries are matched to PDFs by author, year and title. Use **Link PDF…** to fix a wrong match. Links are saved in `<document>.verity.json` beside the document.

## Try it
```
python tests/make_samples.py         # creates samples/ with a paper + 3 reference PDFs
python -m verity "samples/Literature Review.docx"
```

## Limits
- Saving .docx keeps headings, paragraphs, lists, bold/italic/underline, fonts, colours and alignment. Tables, images, footnotes, comments and headers aren't kept. You're warned on open, and overwriting makes `<name>.original.docx` first.
- Citation parsing covers APA/Harvard and numeric styles; footnote styles (Chicago notes) aren't parsed yet.
- Finding the supporting passage for a paraphrase is a best match. Low-confidence matches say “closest match, please check”.
- Copied-text detection catches exact wording (8+ words by default), not heavy paraphrase.

## Tests
`python tests/smoke_test.py` (engine + web app) · `python tests/gui_test.py` (headless desktop app)
