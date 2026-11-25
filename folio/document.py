"""Document model: wraps a PyMuPDF document with undo/redo and save logic."""
from __future__ import annotations

import os
import tempfile

import pymupdf
from PySide6.QtCore import QObject, Signal

OPENABLE = {"pdf", "xps", "oxps", "epub", "cbz", "fb2", "mobi", "svg",
            "png", "jpg", "jpeg", "bmp", "gif", "tif", "tiff", "webp"}
MAX_UNDO = 30


class DocModel(QObject):
    """Holds one open document. Every change goes through `edit()` so it can be undone."""

    changed = Signal(bool)      # structural: True if pages were added/removed/reordered
    dirty_changed = Signal(bool)

    def __init__(self, path: str | None = None, password: str | None = None, doc=None):
        super().__init__()
        self.path = path
        self._undo: list[bytes] = []
        self._redo: list[bytes] = []
        self._dirty = False
        self.revision = 0           # bumps on every change; used to invalidate render caches
        self.password = password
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
        doc = pymupdf.open(stream=data, filetype=ext)
        if doc.needs_pass:
            if not password or not doc.authenticate(password):
                raise PermissionError("Wrong or missing password")
        if not doc.is_pdf:
            # Convert XPS/EPUB/images etc. to PDF so every edit tool works.
            pdf_bytes = doc.convert_to_pdf()
            doc = pymupdf.open("pdf", pdf_bytes)
            self.path = os.path.splitext(path)[0] + ".pdf"
            self._dirty = True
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

    # ---------- undo / redo ----------
    def _snapshot(self) -> bytes:
        return self.doc.tobytes(garbage=0, deflate=False)

    def _restore(self, data: bytes):
        self.doc = pymupdf.open("pdf", data)

    def checkpoint(self):
        self._undo.append(self._snapshot())
        if len(self._undo) > MAX_UNDO:
            self._undo.pop(0)
        self._redo.clear()

    def edit(self, fn, structural: bool = False):
        """Run fn(doc) as one undoable step."""
        self.checkpoint()
        try:
            result = fn(self.doc)
        except Exception:
            self._restore(self._undo.pop())
            raise
        self._after_change(structural)
        return result

    def _after_change(self, structural: bool):
        self.revision += 1
        self._set_dirty(True)
        self.changed.emit(structural)

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        self._after_change(True)

    def redo(self):
        if not self._redo:
            return
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        self._after_change(True)

    # ---------- saving ----------
    def save(self, path: str | None = None, compress: bool = False, encryption: dict | None = None):
        path = path or self.path
        if not path:
            raise ValueError("No path")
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
            self.doc.save(tmp, **kwargs)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        self.path = path
        self._set_dirty(False)
