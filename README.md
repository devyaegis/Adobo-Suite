# Verity

A local, private Turnitin alternative. It checks papers against your own library (past submissions, readings) and the web, then shows a similarity report with colored matches and a source list.

## Run
```
pip install -r requirements.txt
python -m verity        # or run.bat / ./run.sh
```
Opens http://127.0.0.1:5055. Data lives in `~/.verity/verity.db` (set `VERITY_DATA` to move it, `VERITY_PORT` to change the port).

## What it does
- **Upload** PDF, DOCX, TXT, MD, HTML files (several at once) or paste text.
- **Library matching:** each paper is saved and fingerprinted (5-word shingles + winnowing), so later papers are checked against it. A batch is also checked against itself, which catches copying between students.
- **Web matching:** it picks distinctive sentences, searches DuckDuckGo (falling back to Bing), downloads the top pages (HTML/PDF) and compares them. Pages are cached.
- **Report:** overall similarity %, sources ranked by size (each matched word counts once, credited to the biggest source), color highlights, and the paper's text next to the source text. Print/PDF export.
- **Exclusions:** quoted text, the bibliography, and matches shorter than N words (default 8).
- **Writing signals (experimental):** sentence/paragraph variation, chatbot stock phrases, em dashes. Heuristic only, not evidence.

## Limits
- Matches exact wording only (it ignores case, punctuation and accents). Heavy paraphrasing isn't detected yet.
- The web check covers what search engines return for ~8 sentences, not a full index like Turnitin's. Paywalled journals and other schools' papers aren't reachable.
- Scanned PDFs need OCR first.

## Test
`python tests/smoke_test.py`
