# Hain

*Part of the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite). Formerly Sulat, before that Adobo Write, and before that Verity Write; the code is in the `hain` Python package.*

A word processor for researchers. Write or open your paper (.docx, .md, .txt) in a Word-style editor, and Hain
checks it as you go.

![Hain flags a citation with the wrong page number and opens the cited PDF at the right page](../docs/screenshots/hain.png)

## The editor
Laid out like Word and ONLYOFFICE: **File**, **Home**, **Insert**, **Layout**, **References**, **Review**, **View** and **Gisa** tabs.

- **Home:** cut/copy/paste (Ctrl+Shift+V pastes plain text), styles (Normal, Title, Subtitle, Heading 1–4, Quote), fonts,
  grow/shrink (Ctrl+] / Ctrl+[), change case (Shift+F3), format painter, text colour and highlight, alignment, lists,
  line spacing (Ctrl+1 / 5 / 2), space before/after, a Paragraph dialog (indents, hanging indent, page break before),
  show ¶ (Ctrl+Shift+8), Find and Replace (Ctrl+F / Ctrl+H).
- **Insert:** tables (grid picker or dialog; right-click to add/delete rows and columns, merge or split cells), pictures
  (from a file, drag-and-drop or paste), page break (Ctrl+Enter), hyperlinks (Ctrl+K; Ctrl+click to open), symbols,
  date and time, horizontal line, comments, footnotes, endnotes.
- **Layout:** page size (Letter, A4, Legal, A5, custom), orientation, margins, header and footer, page numbers
  ("1", "Page 1", "Page 1 of N").
- **References:** table of contents (Ctrl+click an entry to jump), footnotes (Ctrl+Alt+F) at the foot of their page,
  endnotes (Ctrl+Alt+D, numbered i, ii, iii) at the end, plus the research tools below.
- **Review:** word count (Ctrl+Shift+G), comments (Ctrl+Alt+M) in a side pane, spell check with suggestions, and
  tracked changes from Word: a supervisor's insertions show underlined and deletions struck through, in one colour per
  author (the status bar names the author and date). Accept or reject the change at the cursor (or every change in the
  selection), Accept/Reject all, Previous/Next change, or right-click a change.
- **View:** print layout with real pages ("Page X of Y") or one continuous page, zoom (Ctrl+wheel, slider, page width,
  one page), navigation pane of headings, focus mode (F11).
- **File:** print (Ctrl+P), print preview (Ctrl+F2), export to Word or PDF, document properties, recent files.
  Your work is autosaved every 3 minutes, and a crash recovery copy is offered on the next start.

Everything above is saved as real Word features in .docx: tables, pictures, hyperlinks, page breaks, page setup,
headers/footers with page-number fields, TOC field, footnotes, endnotes, comments and tracked changes (with their
original author and date). Files open in Word, LibreOffice and ONLYOFFICE.

## The research tools

- **Citations:** every in-text citation is matched to your reference list and your sources. That covers APA/Harvard, Chicago author-date, MLA `(Smith 12)`, numeric `[1]`, and Pandoc/Obsidian `[@citekey, p. 12]`. It flags citations missing from the list, year mismatches, entries you never cite, wrong use of “et al.”, and a reference list out of alphabetical order.
- **Citation styles & bibliography:** choose APA 7, MLA 9, Chicago (author-date), Harvard or IEEE. **Update bibliography** builds the reference list from what you cite. **Convert citations** rewrites every in-text citation in the new style (one undo step).
- **Sources:** your reference PDFs plus Markdown source notes (e.g. an Obsidian vault folder), merged. Highlights come from the notes and from the PDFs themselves (made in Kulo or any viewer), with page numbers. Insert one as a quote, have Gisa, the local AI, **paraphrase** it with the citation attached, or show it in the PDF. **Details…** edits title/authors/year (with Crossref lookup), and **Note** opens the source note in Obsidian or creates one.
- **Markdown & Obsidian:** .md files are edited as source, byte-for-byte safe: frontmatter, `[[wikilinks]]` and comments are kept. **Export** renders them to Word or PDF with citations formatted and a bibliography added.
- **Jump to the exact page:** link your reference PDFs and click any citation. The PDF opens on the right at the cited page with the supporting passage highlighted. It understands printed journal page numbers (e.g. p. 203 on PDF page 3).
- **Quotes:** each quotation is looked up in the cited PDF. It tells you if the page number is wrong, missing, or the quote isn't word-for-word.
- **Plagiarism:** finds wording copied from your reference PDFs (and optionally your Hain library and the web) and tells you whether it's uncited, or cited but missing quotation marks.
- **Insert as quote:** select text in a PDF and insert it as a quotation with the right citation and page number.
- **Gisa, the local AI (optional):** uses Ollama (`llama3.2`, as in [Gisa](../gisa)) to check whether a cited passage actually supports your sentence, or to critique a paragraph. Nothing leaves your computer.

The PDF pane is [Kulo](../kulo). Click **Kulo ↗** to annotate a source in the full editor.

## Adobo
Each app works on its own. Together they share one plain-Markdown **source note** per source ([SOURCE_NOTES.md](SOURCE_NOTES.md)), kept in your Obsidian vault:

1. **Read & highlight in Kulo.** Its *Export Highlights & Notes to Markdown* (Ctrl+Shift+M) writes the highlights, with page numbers, into the note.
2. **Analyse with Gisa.** `python research_note.py paper.pdf` adds the details and an AI reading summary, with every finding page-cited.
3. **Think in Obsidian.** Link notes and add your own thoughts. No tool overwrites your text.
4. **Write in Hain.** Set the notes folder in Sources, cite with `[@citekey]` or the Insert citation dialog, pull quotes and paraphrases from highlights, check everything (F7), and build the bibliography in your style.

## Install & run
Hain runs on its own. To get Kulo and Gisa set up alongside it in one go, install
the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite) instead (Hain is included).

### Windows 10 / 11
In **PowerShell** (install Git and Python first if needed: `winget install Git.Git` and `winget install Python.Python.3.12`,
then open a new PowerShell):
```powershell
cd $HOME
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/hain
powershell -ExecutionPolicy Bypass -File .\install.ps1
.\run.bat                     # or: .\run.bat "C:\path\to\paper.docx"
```

### Linux
```bash
sudo apt install python3 python3-venv git libxcb-cursor0     # Ubuntu / Debian / Mint
sudo dnf install python3 git xcb-util-cursor                 # Fedora
sudo pacman -S --needed python git xcb-util-cursor           # Arch / CachyOS / Manjaro
cd ~
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/hain
./install.sh
./run.sh                      # or: ./run.sh ~/paper.docx
```

The installers create a `.venv` in the folder and install Hain's requirements plus Dahon, the suite's PDF engine
(`../dahon`), which draws the reference-PDF pane. For the AI features, install
[Ollama](https://ollama.com) and run `ollama pull llama3.2`. Everything else works without it.

**Updating:** `git pull`, then run the installer again.

By hand: `pip install -r requirements.txt`, then `python -m hain [paper.docx]`.

The older web checker (upload papers, Turnitin-style reports) is still there: `python -m hain --web` / `run-web.bat`.

## Reference PDFs
Put them in a `references/` (or `refs/`, `sources/`, `papers/`) folder next to your document and they're picked up automatically. You can also use **References → Add PDFs**, or drag PDFs onto the window. Entries are matched to PDFs by author, year and title. Use **Link PDF…** to fix a wrong match. Links are saved in `<document>.hain.json` beside the document (older `.adobo.json` and `.verity.json` files are read and replaced).

## Try it
```
python tests/make_samples.py         # creates samples/ with a paper + 3 reference PDFs
python -m hain "samples/Literature Review.docx"
```

## Limits
- .docx: text formatting, styles, lists, tables, pictures, hyperlinks, page setup, headers/footers, TOC, footnotes,
  endnotes, comments and tracked insertions/deletions are kept. Hain shows, accepts and rejects tracked changes but
  doesn't record new ones (there is no Track Changes switch); your own edits are saved as plain text. Changes to
  paragraph marks and formatting-only changes are kept as they appear, and changes inside footnotes are accepted on
  open. Saving as Markdown, text or HTML asks nothing: it writes the text as changed (deletions left out, insertions
  kept); the .docx keeps the changes. Text boxes,
  charts and equations aren't supported, and only the first section's page setup is used. When Hain notices
  content it can't keep, it says so on open, and saving over that file first makes `<name>.original.docx`.
- Footnotes print and export to PDF at the foot of the page their number is on, under a separator, with the text
  moved to the next page to make room. Qt's page layout can't shorten one page on screen, so Print layout paints each
  page's footnotes in that page's bottom margin (over the last lines if they don't fit) and page breaks on screen can
  differ slightly from the PDF. Edit a footnote by right-clicking its number, or in the Continuous view, where the
  footnotes are listed at the end as before. Footnotes split across pages and changes to the separator aren't supported.
- At zoom levels other than 100%, paragraph indents are drawn slightly off-scale on screen; saved files, PDF and print are exact.
- Citation parsing covers APA/Harvard and numeric styles; footnote styles (Chicago notes) aren't parsed yet.
- Finding the supporting passage for a paraphrase is a best match. Low-confidence matches say “closest match, please check”.
- Copied-text detection catches exact wording (8+ words by default), not heavy paraphrase.

## Tests
`python tests/smoke_test.py` (engine + web app) · `python tests/gui_test.py` (headless desktop app) ·
`python tests/research_test.py` · `python tests/regression_test.py` · `python tests/word_features_test.py` (Word features and .docx round trips)

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md). Free to use, study, change and share for personal, study, research and
other noncommercial purposes. Commercial use needs a written agreement with the author: open an issue at
[devyaegis/Adobo-Suite](https://github.com/devyaegis/Adobo-Suite/issues) to ask.

Hain reads PDFs with Dahon, the suite's PDF engine (PDFium and pikepdf, under permissive licences).
