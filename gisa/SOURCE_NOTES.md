# Source notes (shared format)

One Markdown file per source (article, book, report…), usually kept in an Obsidian vault folder such as `Vault/Sources/`.
The apps of **Adobo** read and write these notes, and each one also works on its own:

| App | Writes | Reads |
|---|---|---|
| **Kulo** (PDF reader/editor) | `kulo:highlights` block: your highlights and notes, with page numbers | the details, to pre-fill the export |
| **Gisa** (local AI assistant) | details + `gisa:analysis` block: summary, key findings with page numbers; `gisa:claims` block: one claim per line (`- [kind] text (p. 12) ^c-1a2b3c`) with links to claims in other notes that support, contradict or relate to it | the details, the claims block (edits you make there are read back) |
| **Hain** (word processor) | details you edit in *Source details* | everything: details, PDF path, highlights |
| **Obsidian** | anything you like | everything (Properties, links, search, graph) |

## Example

```markdown
---
type: source
citekey: smith2020urban
title: Urban Heat Islands and Public Health in Southeast Asian Cities
authors:
  - Smith, Alan
  - Jones, Maria
year: 2020
item_type: article
container: Journal of Applied Urban Studies
volume: "8"
issue: "3"
pages: 201–204
doi: 10.1234/jaus.8.3
pdf: ../references/Smith_Jones_2020_urban_heat.pdf
tags:
  - source
status: reading        # your own properties are never touched
---
# Urban Heat Islands and Public Health in Southeast Asian Cities

## My notes
Anything you write here is yours. No tool rewrites it. Link freely: [[Heat justice]].

## AI analysis
<!-- gisa:analysis -->
**Summary.** …
- Night-time warming drives heat admissions (p. 202)
<!-- /gisa:analysis -->

## Highlights
<!-- kulo:highlights -->
- “the body cannot recover from daytime heat stress” (p. 202) ^h-1a2b3c
    - my comment on the highlight
- **Note (p. 203):** compare with Lee 2019 ^h-4d5e6f
<!-- /kulo:highlights -->
```

## Rules
1. **Properties** (YAML frontmatter). Known keys: `type: source`, `citekey`, `title`, `authors` (list of
   `Family, Given`), `editors` (optional, same format: the editors of the book a `chapter` appears in), `year`,
   `item_type` (`article` `book` `chapter` `conference` `report` `thesis` `webpage`),
   `container` (journal, book or site), `volume`, `issue`, `pages`, `publisher`, `doi`, `url`, `pdf` (path relative
   to the note). Apps change only the keys they set, and only those lines. Other keys, comments and order stay as
   they are. Notes without `editors` simply have none.
   A **group author** (an organization) is written as one name with no comma: `- World Health Organization`. If the
   name itself contains a comma, wrap it in braces: `- "{Johnson & Johnson, Inc.}"`.
2. **Owned blocks.** A tool replaces only the text between its own `<!-- name -->` and `<!-- /name -->` markers.
   If the block doesn't exist yet, the tool adds it at the end under a heading. Obsidian hides the markers in
   Reading view. Notes made before the apps were renamed use `pagbabasa:highlights`, `adobo:highlights` or `folio:highlights`, and `research-bot:analysis`.
   Those are still read, and updating such a block switches it to the new name.
3. **Quotes with pages** anywhere in the note are picked up by Hain as highlights:
   `- “quoted text” (p. 12)` list items, or `> quoted text (p. 12)` lines.
4. **Page numbers** are the printed page numbers (e.g. p. 203 of a journal), not the PDF page index, when the PDF
   provides them. Unnumbered pages (a book's front matter) get no page number.
5. **Block IDs** (`^h-1a2b3c`) let you link to a single highlight from any note: `[[smith2020urban#^h-1a2b3c]]`.
6. **Citekeys** match Pandoc / Zotero Better BibTeX style (`smith2020urban`). In Markdown papers, cite with
   `[@smith2020urban, p. 202]`. Hain checks these and renders them in your chosen style when you export.
7. **Importing.** Hain's Sources panel (⋯ → *Import BibTeX / CSL-JSON…*) turns a `.bib` or CSL-JSON file into one
   note per entry, named after the entry's key. Existing notes are never overwritten.

The reference implementation is `sourcenote.py`, a single file with no dependencies beyond a PDF library (Dahon in the suite; PyMuPDF also works). Each app ships
an identical copy so it works on its own.
