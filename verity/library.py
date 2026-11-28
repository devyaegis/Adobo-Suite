"""The document's sources: Markdown source notes + reference PDFs, merged."""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field

from . import sourcenote as sn
from .citations import fold

_GUESS: dict = {}
_ANNOTS: dict = {}


@dataclass
class Source:
    meta: sn.SourceMeta
    note: str | None = None
    highlights: list[sn.Highlight] = field(default_factory=list)
    guessed: bool = False          # details were guessed from the PDF and not confirmed

    @property
    def key(self) -> str:
        return self.meta.citekey or sn.make_citekey(self.meta)

    @property
    def pdf(self) -> str | None:
        p = self.meta.pdf
        return p if p and os.path.exists(p) else None

    @property
    def surname(self) -> str:
        return fold(self.meta.family())

    @property
    def label(self) -> str:
        fams = [a.split(",")[0].strip() for a in self.meta.authors]
        who = fams[0] if len(fams) == 1 else " & ".join(fams) if len(fams) == 2 else \
            f"{fams[0]} et al." if fams else (self.meta.title[:40] or "Untitled")
        return f"{who} ({self.meta.year or 'n.d.'})"


def _cached(cache, fn, path):
    try:
        k = (path, os.path.getmtime(path))
    except OSError:
        return fn(path)
    if k not in cache:
        cache[k] = fn(path)
    return cache[k]


def _is_source_note(d: dict) -> bool:
    return str(d.get("type", "")).lower() == "source" or bool(d.get("citekey")) or bool(
        (d.get("authors") or d.get("author")) and d.get("year") and d.get("title"))


def load_sources(project, note_dirs=()) -> list[Source]:
    notes: list[str] = []
    for d in list(project.note_dirs) + list(note_dirs) + project.reference_dirs():
        if d and os.path.isdir(d):
            notes += sn.find_notes(d)
    sources: list[Source] = []
    by_pdf: dict[str, Source] = {}
    seen = set()
    for p in notes:
        np = os.path.normcase(os.path.abspath(p))
        if np in seen or (project.doc_path and np == os.path.normcase(os.path.abspath(project.doc_path))):
            continue
        seen.add(np)
        try:
            with open(p, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        d = sn.read_frontmatter(text)
        if not _is_source_note(d):
            continue
        meta = sn.meta_from_frontmatter(d, p)
        s = Source(meta, p, sn.parse_highlights(text))
        sources.append(s)
        if s.pdf:
            by_pdf[os.path.normcase(s.pdf)] = s
            project.add_pdf(s.pdf)
    for pdf in project.existing_pdfs():
        s = by_pdf.get(os.path.normcase(pdf))
        if s is None:
            saved = project.meta.get(pdf)
            if saved:
                meta = sn.SourceMeta(**{k: v for k, v in saved.items() if k in sn.SourceMeta.__dataclass_fields__})
                meta.pdf = pdf
                s = Source(meta)
            else:
                g = _cached(_GUESS, sn.guess_from_pdf, pdf)
                s = Source(sn.SourceMeta(**asdict(g)), guessed=True)
            sources.append(s)
        try:
            annots = _cached(_ANNOTS, sn.pdf_annotations, pdf)
        except Exception:  # noqa: BLE001 - damaged PDF
            annots = []
        have = {" ".join(h.text.lower().split()) for h in s.highlights if h.text}
        for h in annots:
            if not h.text or " ".join(h.text.lower().split()) not in have:
                s.highlights.append(h)
    return sources


def save_source(project, s: Source):
    """Write edited details: into the note if there is one, else into the document's project file."""
    if s.note:
        sn.write_note(s.note, s.meta)
    elif s.meta.pdf:
        project.meta[s.meta.pdf] = {k: v for k, v in asdict(s.meta).items() if k != "pdf"}
        project.save()
    s.guessed = False


def create_note(project, s: Source, folder: str) -> str:
    path = os.path.join(folder, sn.note_filename(s.meta))
    blocks = {}
    if s.highlights:
        blocks[sn.HIGHLIGHTS_BLOCK] = ("Highlights", sn.format_highlights(s.highlights))
    sn.write_note(path, s.meta, blocks)
    s.note = path
    if s.meta.pdf in project.meta:
        project.meta.pop(s.meta.pdf)
    if folder not in project.note_dirs:
        project.note_dirs.append(folder)
    project.save()
    return path


def match(entry, sources: list[Source]) -> Source | None:
    """Source for a reference-list entry: DOI, then author + year, then title words."""
    if entry.doi:
        for s in sources:
            if s.meta.doi and s.meta.doi.lower().rstrip(".") == entry.doi.lower().rstrip("."):
                return s
    cands = [s for s in sources if s.surname and s.surname == entry.surname and
             (s.meta.year or "")[:4] == (entry.year or "")[:4]]
    if len(cands) == 1:
        return cands[0]
    words = set(w for w in fold(entry.title).split() if len(w) > 3)
    if words:
        best = max(sources, key=lambda s: len(words & set(fold(s.meta.title).split())), default=None)
        if best and len(words & set(fold(best.meta.title).split())) >= max(2, 0.6 * len(words)):
            if not cands or best in cands:
                return best
    return cands[0] if cands else None
