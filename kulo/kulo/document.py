"""Document model: wraps a PyMuPDF document with undo/redo and save logic.

Undo keeps whole-document snapshots (MuPDF's journal can't be used: PyMuPDF changes documents
internally while *reading* them, e.g. text extraction on rotated pages, which a journal rejects).
Each snapshot remembers which pages its edit touched, so undo/redo only redraws those pages.
The bytes of the current state are kept when known (after opening, undo and redo), so each edit
serialises the document once, and undo/redo never have to.

Listeners of `changed(structural)` can read `last_pages`: the pages the change touched
(a frozenset), or None when unknown/all. `page_version(i)` changes whenever page i's content does.
"""
from __future__ import annotations

import io
import logging
import os
import tempfile
import time

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QObject, Signal

OPENABLE = {"pdf", "xps", "oxps", "epub", "cbz", "fb2", "mobi", "svg",
            "png", "jpg", "jpeg", "bmp", "gif", "tif", "tiff", "webp"}
MAX_UNDO = 30
MAX_UNDO_BYTES = 250 * 1024 * 1024   # big scanned books: keep fewer steps instead of using GBs
COALESCE_S = 1.0                     # repeated edits with the same `coalesce` key within this many seconds
                                     # form one undo step (e.g. nudging an object with the arrow keys)


log = logging.getLogger(__name__)


class PasswordError(PermissionError):
    """The document is protected and no (or a wrong) password was given."""


def repair(data: bytes, password: str | None = None) -> bytes | None:
    """A damaged PDF (truncated, broken cross-reference table…) rebuilt by qpdf (through pikepdf), in memory, or None
    if it can't be. Protected files come back unprotected (the caller keeps the password, so saving protects them
    again). Raises PasswordError if qpdf needs a password it wasn't given."""
    import pikepdf
    try:
        with pikepdf.open(io.BytesIO(data), password=password or "") as pdf:
            if len(pdf.pages) == 0:
                return None
            buf = io.BytesIO()
            pdf.save(buf, encryption=False)
            return buf.getvalue()
    except pikepdf.PasswordError:
        raise PasswordError("Wrong or missing password") from None
    except Exception:  # noqa: BLE001 - beyond repair: the caller reports the original error
        log.info("repair failed", exc_info=True)
        return None


def count_signatures(data: bytes, password: str | None = None) -> int:
    """How many signature fields of this PDF are signed (have a value), read by pikepdf; 0 if it can't tell."""
    import pikepdf
    try:
        with pikepdf.open(io.BytesIO(data), password=password or "") as pdf:
            form = pdf.Root.get("/AcroForm")
            fields = list(form.get("/Fields", [])) if form is not None else []
            n, seen = 0, set()
            while fields:
                f = fields.pop()
                key = f.objgen
                if key != (0, 0) and key in seen:
                    continue
                seen.add(key)
                if f.get("/FT") == "/Sig" and f.get("/V") is not None:
                    n += 1
                fields.extend(f.get("/Kids", []))
            return n
    except Exception:  # noqa: BLE001 - encrypted or odd files: no warning rather than no opening
        log.debug("signatures not counted", exc_info=True)
        return 0


class DocModel(QObject):
    """Holds one open document. Every change goes through `edit()` so it can be undone."""

    changed = Signal(bool)      # structural: True if pages were added/removed/reordered/resized
    dirty_changed = Signal(bool)

    def __init__(self, path: str | None = None, password: str | None = None, doc=None):
        super().__init__()
        self.path = path
        self._undo: list[tuple[bytes, dict]] = []   # (state before the edit, what the edit changed)
        self._redo: list[tuple[bytes, dict]] = []
        self._dirty = False
        self.revision = 0           # bumps on every change
        self.marks_made = 0         # highlights/underlines since the last save (Sarsa counts them)
        self.epoch = 0              # bumps when every page must be redrawn
        self._page_rev: dict[int, int] = {}
        self.last_pages: frozenset | None = None
        self.last_structural = False
        self.password = password
        self.converted = False      # opened from XPS/EPUB/an image: `path` is a suggested .pdf name, not a file
        self.source_book: bytes | None = None   # opened from an EPUB: the book itself (for Export as Markdown)
        self._state: bytes | None = None      # bytes of the current state, if known
        self._file_bytes: bytes | None = None  # the file as opened, until the first change (see _load)
        self._renderer = None
        self.repaired = False       # the file was damaged and opened from a repaired copy (the file is untouched)
        self.signed = 0             # signatures in the file as opened: saving a changed copy invalidates them
        if doc is not None:
            self.doc = doc
        else:
            self.doc = self._load(path, password)

    # ---------- loading ----------
    @staticmethod
    def needs_password(path: str) -> bool:
        with open(path, "rb") as f:
            data = f.read()
        ext = os.path.splitext(path)[1].lstrip(".").lower() or "pdf"
        d = pymupdf.open(stream=data, filetype=ext)
        return d.needs_pass

    def _load(self, path: str, password: str | None):
        # Read into memory so the file is never locked (lets us overwrite it on save, esp. on Windows).
        with open(path, "rb") as f:
            data = f.read()
        ext = os.path.splitext(path)[1].lstrip(".").lower() or "pdf"
        try:
            doc = pymupdf.open(stream=data, filetype=ext)
        except Exception:
            if b"%PDF" not in data[:1024]:
                raise
            fixed = repair(data, password)     # damaged: open a repaired copy; the file itself is only written on save
            if fixed is None:
                raise
            log.info("opened %s from a repaired copy", path)
            data, self.repaired = fixed, True
            doc = pymupdf.open(stream=data, filetype="pdf")
        encrypted = bool(doc.needs_pass)
        if encrypted:
            if not password or not doc.authenticate(password):
                raise PasswordError("Wrong or missing password")
        if not doc.is_pdf:
            if ext == "epub" or data[:4] == b"PK":
                from dahon.epub import is_epub
                self.source_book = data if is_epub(data) else None
            # Convert XPS/EPUB/images etc. to PDF so every edit tool works.
            data = doc.convert_to_pdf()
            doc = pymupdf.open("pdf", data)
            self.path = os.path.splitext(path)[0] + ".pdf"
            self.converted = True
            self._dirty = True
        # The file's bytes are the current state, so the first edit needn't serialise the document.
        # Protected files are re-serialised (unencrypted, in memory) on first use instead, so undo never
        # re-opens encrypted bytes.
        self._state = None if encrypted else data
        # the file exactly as opened, until the first change: saving it unchanged writes these bytes back, so a
        # signed file stays signed and a protected one keeps its protection as it was
        self._file_bytes = data if doc.is_pdf and not self.converted and not self.repaired else None
        if self._file_bytes is not None:
            self.signed = count_signatures(data, password if encrypted else None)
        return doc

    # ---------- properties ----------
    @property
    def title(self) -> str:
        return os.path.basename(self.path) if self.path else "Untitled.pdf"

    @property
    def dirty(self) -> bool:
        return self._dirty

    def _set_dirty(self, v: bool):
        if v != self._dirty:
            self._dirty = v
            self.dirty_changed.emit(v)

    @property
    def page_count(self) -> int:
        return self.doc.page_count

    def page_version(self, i: int) -> tuple:
        return self.epoch, self._page_rev.get(i, 0)

    @property
    def renderer(self):
        """Background page renderer (created on first use, idle until a page renders slowly; see render.py)."""
        if self._renderer is None:
            from .render import RenderService
            self._renderer = RenderService(self)
        return self._renderer

    def close(self):
        if self._renderer is not None:
            self._renderer.shutdown()

    # ---------- undo / redo ----------
    def _snapshot(self) -> bytes:
        # no_new_id: don't touch the document while copying it (a plain tobytes() rewrites its file ID)
        return self.doc.tobytes(garbage=0, deflate=False, no_new_id=True)

    def _restore(self, data: bytes):
        doc = pymupdf.open("pdf", data)
        if doc.needs_pass and not doc.authenticate(self.password or ""):
            raise PermissionError("Can't reopen the protected document")
        self.doc = doc
        self._state = data

    def detached_copy(self):
        """A throwaway copy of the document as it is now, for writing files.

        Saving with garbage collection (or tobytes with garbage/clean) renumbers and rewrites the
        objects of the document it runs on, so annotation xrefs held by views (the selection) and the
        cached bytes would no longer match. Writing from a copy leaves the open document untouched.
        """
        return pymupdf.open("pdf", self._snapshot())

    def has_current_bytes(self) -> bool:
        return self._state is not None

    def signatures_broken_by_saving(self) -> int:
        """How many signatures saving now would invalidate: saving rewrites the file (a full rewrite, not an
        incremental update), so any change does; an unchanged file is written back as it was and stays signed."""
        return self.signed if self._file_bytes is None else 0

    def unchanged_bytes(self) -> bytes | None:
        """The file's own bytes (as opened, protection and all) while nothing has been changed, else None."""
        return self._file_bytes

    def signature_bytes(self) -> tuple[bytes, str | None]:
        """The bytes to check signatures on, and the password they need: the file as opened when it's unchanged
        (a rewrite, even an unchanged one, no longer matches what was signed), else the current state."""
        if self._file_bytes is not None:
            return self._file_bytes, self.password
        return self.current_bytes(), None

    def current_bytes(self) -> bytes:
        """The document as it is now, serialised (cached until the next edit)."""
        if self._state is None:
            self._state = self._snapshot()
        return self._state

    @staticmethod
    def _trim(stack: list):
        while len(stack) > MAX_UNDO or (len(stack) > 1 and sum(len(b) for b, _ in stack) > MAX_UNDO_BYTES):
            stack.pop(0)

    def edit(self, fn, structural: bool = False, pages=None, coalesce=None):
        """Run fn(doc) as one undoable step.

        pages: the page indices fn changes, so views redraw only those; None = unknown/all.
        coalesce: a key; an edit with the same key right after the previous one joins its undo step.
        That also skips serialising the document (~150 ms for a big scanned book) between them.
        """
        pages = None if pages is None else frozenset(int(p) for p in pages)
        now = time.monotonic()
        last = self._undo[-1][1] if self._undo else None
        if (coalesce is not None and last is not None and last.get("coalesce") == coalesce
                and now - last.get("t", 0.0) < COALESCE_S and not structural and pages is not None
                and last.get("pages") is not None and self._state is None and not self._redo):
            before, meta = self._undo[-1]
            try:
                result = fn(self.doc)
            except Exception:
                # back to the state before the whole burst (its undo step goes away with it)
                self._undo.pop()
                self._restore(before)
                self._after_change(False, meta["pages"] | pages)
                raise
            self._undo[-1] = (before, dict(meta, pages=meta["pages"] | pages, t=now))
            self._after_change(structural, pages)
            return result
        meta = {"structural": structural, "pages": pages, "coalesce": coalesce, "t": now}
        before = self.current_bytes()
        try:
            result = fn(self.doc)
        except Exception:
            self._restore(before)
            raise
        self._state = None
        self._undo.append((before, meta))
        self._trim(self._undo)
        self._redo.clear()
        self._after_change(structural, pages)
        return result

    def _after_change(self, structural: bool, pages):
        self.revision += 1
        self._file_bytes = None
        if structural or pages is None:
            self.epoch += 1
            self._page_rev.clear()
        else:
            for p in pages:
                self._page_rev[p] = self._page_rev.get(p, 0) + 1
        self.last_structural = structural
        self.last_pages = None if structural else pages
        self._set_dirty(True)
        self.changed.emit(structural)

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return
        data, meta = self._undo.pop()
        self._redo.append((self.current_bytes(), meta))
        self._restore(data)
        self._after_change(meta["structural"], meta["pages"])

    def redo(self):
        if not self._redo:
            return
        data, meta = self._redo.pop()
        self._undo.append((self.current_bytes(), meta))
        self._restore(data)
        self._after_change(meta["structural"], meta["pages"])

    # ---------- saving ----------
    def save(self, path: str | None = None, compress: bool = False, encryption: dict | None = None):
        path = path or self.path
        if not path:
            raise ValueError("No path")
        encryption_asked = encryption is not None
        kwargs = dict(garbage=4 if compress else 3, deflate=True, clean=compress)
        if compress:
            kwargs.update(deflate_images=True, deflate_fonts=True)
        if encryption is None and self.password:
            # Opened with a password: keep it protected with the same password.
            encryption = {"user": self.password}
        if encryption:
            kwargs.update(encryption=pymupdf.PDF_ENCRYPT_AES_256,
                          user_pw=encryption.get("user", ""),
                          owner_pw=encryption.get("owner") or encryption.get("user", ""),
                          permissions=encryption.get("permissions", -1))
        # Write to a temp file in the same folder, then swap it in atomically.
        folder = os.path.dirname(os.path.abspath(path)) or "."
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=folder)
        os.close(fd)
        try:
            if self._file_bytes is not None and not compress and not encryption_asked:
                # unchanged since opening: write the file's own bytes back (a signed file stays signed)
                with open(tmp, "wb") as f:
                    f.write(self._file_bytes)
            else:
                copy = self.detached_copy()
                try:
                    copy.save(tmp, **kwargs)
                finally:
                    copy.close()
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        self.path = path
        self.converted = False
        if self._undo:
            self._undo[-1][1]["coalesce"] = None      # an edit after saving starts a new undo step
        self._set_dirty(False)
