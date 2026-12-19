"""Save a paper as .md and .docx together: Markdown for Obsidian, Word for sharing.

The file you save is the original; the other format is a copy that Hain rewrites on every save. A copy carries a
marker (a hidden comment at the top of the .md, a note in the .docx's properties), and Hain only ever rewrites a
file that has that marker and hasn't been edited since the last save. A real document that happens to share the
name is never touched.
"""
from __future__ import annotations

import os

MARK = "Hain copy of"
OLD_MARKS = ("Sulat copy of",)          # copies made before the rename
PAIRS = {".md": ".docx", ".markdown": ".docx", ".docx": ".md"}


def other_path(path: str) -> str | None:
    stem, ext = os.path.splitext(path)
    other = PAIRS.get(ext.lower())
    return stem + other if other else None


def is_copy(path: str) -> bool:
    try:
        if path.lower().endswith(".docx"):
            import docx
            return (docx.Document(path).core_properties.comments or "").startswith((MARK, *OLD_MARKS))
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.read(400)
            return any(m in head for m in (MARK, *OLD_MARKS))
    except Exception:  # noqa: BLE001 - unreadable: treat as yours, never overwrite
        return False


def _mark_docx(path: str, source: str):
    import docx
    d = docx.Document(path)
    d.core_properties.comments = f"{MARK} {source}. Edit {source}; this copy is rewritten when it's saved."
    d.save(path)


def write(path: str, before_mtime: float, doc, export_doc, source_mode: bool) -> str:
    """Write the companion of `path` (just saved). Returns a message if it was skipped, else ""."""
    from . import docio
    other = other_path(path)
    if not other:
        return ""
    name, src = os.path.basename(other), os.path.basename(path)
    if os.path.exists(other):
        if not is_copy(other):
            return f"Kept {name}: it's a separate document, not a copy Hain made"
        if before_mtime and os.path.getmtime(other) > before_mtime + 2:
            return f"Kept {name}: it was edited after the last save"
    if other.lower().endswith(".docx"):
        docio.save(other, export_doc() if source_mode else doc)       # Markdown is rendered (citations too)
        _mark_docx(other, src)
    else:
        docio.save(other, doc, source_mode=source_mode)
        with open(other, encoding="utf-8") as f:
            text = f.read()
        with open(other, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"<!-- {MARK} {src}. Edit {src}; this copy is rewritten when it's saved. -->\n\n{text}")
    return ""
