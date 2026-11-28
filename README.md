# Adobo Write

*Part of [Adobo Learn](https://github.com/devyaegis/researcher-tech-ecosystem). Formerly Verity Write; the code is in the `verity` Python package.*

A word processor for researchers. Write or open your paper (.docx, .md, .txt), and Adobo Write checks it as you go:

- **Citations:** every in-text citation is matched to your reference list and your sources. That covers APA/Harvard, Chicago author-date, MLA `(Smith 12)`, numeric `[1]`, and Pandoc/Obsidian `[@citekey, p. 12]`. It flags citations missing from the list, year mismatches, entries you never cite, wrong use of “et al.”, and a reference list out of alphabetical order.
- **Citation styles & bibliography:** choose APA 7, MLA 9, Chicago (author-date), Harvard or IEEE. **Update bibliography** builds the reference list from what you cite. **Convert citations** rewrites every in-text citation in the new style (one undo step).
- **Sources:** your reference PDFs plus Markdown source notes (e.g. an Obsidian vault folder), merged. Highlights come from the notes and from the PDFs themselves (made in Adobo or any viewer), with page numbers. Insert one as a quote, have Gisa, the local AI, **paraphrase** it with the citation attached, or show it in the PDF. **Details…** edits title/authors/year (with Crossref lookup), and **Note** opens the source note in Obsidian or creates one.
- **Markdown & Obsidian:** .md files are edited as source, byte-for-byte safe: frontmatter, `[[wikilinks]]` and comments are kept. **Export** renders them to Word or PDF with citations formatted and a bibliography added.
- **Jump to the exact page:** link your reference PDFs and click any citation. The PDF opens on the right at the cited page with the supporting passage highlighted. It understands printed journal page numbers (e.g. p. 203 on PDF page 3).
- **Quotes:** each quotation is looked up in the cited PDF. It tells you if the page number is wrong, missing, or the quote isn't word-for-word.
- **Plagiarism:** finds wording copied from your reference PDFs (and optionally your Adobo Write library and the web) and tells you whether it's uncited, or cited but missing quotation marks.
- **Insert as quote:** select text in a PDF and insert it as a quotation with the right citation and page number.
- **Gisa, the local AI (optional):** uses Ollama (`llama3.2`, as in [Gisa](https://github.com/devyaegis/lightweight-research-ai-bot)) to check whether a cited passage actually supports your sentence, or to critique a paragraph. Nothing leaves your computer.

The PDF pane is [Adobo](https://github.com/devyaegis/adobo). Click **Adobo ↗** to annotate a source in the full editor.

## Adobo Learn
Each app works on its own. Together they share one plain-Markdown **source note** per source ([SOURCE_NOTES.md](SOURCE_NOTES.md)), kept in your Obsidian vault:

1. **Read & highlight in Adobo.** Its *Export Highlights & Notes to Markdown* (Ctrl+Shift+M) writes the highlights, with page numbers, into the note.
2. **Analyse with Gisa.** `python research_note.py paper.pdf` adds the details and an AI reading summary, with every finding page-cited.
3. **Think in Obsidian.** Link notes and add your own thoughts. No tool overwrites your text.
4. **Write in Adobo Write.** Set the notes folder in Sources, cite with `[@citekey]` or the Insert citation dialog, pull quotes and paraphrases from highlights, check everything (F7), and build the bibliography in your style.

## Install & run
Windows: `install.ps1`, then `run.bat`. Linux: `./install.sh`, then `./run.sh`.

Or by hand: `pip install -r requirements.txt` (with `pip install -e ../adobo` for a local Adobo checkout), then `python -m verity [paper.docx]`.

The older web checker (upload papers, Turnitin-style reports) is still there: `python -m verity --web` / `run-web.bat`.

## Reference PDFs
Put them in a `references/` (or `refs/`, `sources/`, `papers/`) folder next to your document and they're picked up automatically. You can also use **References → Add PDFs**, or drag PDFs onto the window. Entries are matched to PDFs by author, year and title. Use **Link PDF…** to fix a wrong match. Links are saved in `<document>.adobo.json` beside the document (older `.verity.json` files are read and replaced).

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
