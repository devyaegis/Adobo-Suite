"""Per-document project file (<document>.adobo.json; formerly .verity.json): reference PDFs and links."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

REF_FOLDERS = ("references", "refs", "sources", "literature", "papers", "readings")


@dataclass
class Project:
    doc_path: str | None = None
    pdfs: list[str] = field(default_factory=list)       # absolute paths
    links: dict[str, str] = field(default_factory=dict)  # entry key -> pdf path ("" = explicitly unlinked)
    settings: dict = field(default_factory=dict)
    note_dirs: list[str] = field(default_factory=list)   # folders of Markdown source notes (e.g. Obsidian)
    meta: dict[str, dict] = field(default_factory=dict)  # pdf path -> edited details (PDFs without a note)

    @property
    def sidecar(self) -> str | None:
        return os.path.splitext(self.doc_path)[0] + ".adobo.json" if self.doc_path else None

    @property
    def legacy_sidecar(self) -> str | None:
        """The name used before Adobo Write was renamed from Verity Write."""
        return os.path.splitext(self.doc_path)[0] + ".verity.json" if self.doc_path else None

    @classmethod
    def for_document(cls, doc_path: str | None) -> "Project":
        p = cls(doc_path=os.path.abspath(doc_path) if doc_path else None)
        path = p.sidecar if p.sidecar and os.path.exists(p.sidecar) else p.legacy_sidecar
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                base = os.path.dirname(p.doc_path)
                p.pdfs = [os.path.normpath(os.path.join(base, x)) for x in data.get("pdfs", [])]
                p.links = {k: (os.path.normpath(os.path.join(base, v)) if v else "")
                           for k, v in data.get("links", {}).items()}
                p.settings = data.get("settings", {})
                p.note_dirs = [os.path.normpath(os.path.join(base, x)) for x in data.get("note_dirs", [])]
                p.meta = {os.path.normpath(os.path.join(base, k)): v for k, v in data.get("meta", {}).items()}
            except (OSError, ValueError):
                pass
        p.discover()
        return p

    def discover(self):
        """Pick up PDFs from a references/ (or refs/, sources/ …) folder next to the document."""
        if not self.doc_path:
            return
        base = os.path.dirname(self.doc_path)
        for name in os.listdir(base):
            full = os.path.join(base, name)
            if name.lower() in REF_FOLDERS and os.path.isdir(full):
                for root, _dirs, files in os.walk(full):
                    for f in sorted(files):
                        if f.lower().endswith(".pdf"):
                            self.add_pdf(os.path.join(root, f))

    def reference_dirs(self) -> list[str]:
        if not self.doc_path:
            return []
        base = os.path.dirname(self.doc_path)
        return [os.path.join(base, n) for n in os.listdir(base)
                if n.lower() in REF_FOLDERS and os.path.isdir(os.path.join(base, n))]

    def add_pdf(self, path: str) -> bool:
        path = os.path.normpath(os.path.abspath(path))
        if path in self.pdfs:
            return False
        self.pdfs.append(path)
        return True

    def remove_pdf(self, path: str):
        self.pdfs = [p for p in self.pdfs if p != path]
        self.links = {k: v for k, v in self.links.items() if v != path}

    def existing_pdfs(self) -> list[str]:
        return [p for p in self.pdfs if os.path.exists(p)]

    def save(self):
        if not self.sidecar:
            return
        base = os.path.dirname(self.doc_path)

        def rel(p):
            try:
                return os.path.relpath(p, base).replace("\\", "/")
            except ValueError:  # other drive on Windows
                return p

        data = {"pdfs": [rel(p) for p in self.pdfs],
                "links": {k: (rel(v) if v else "") for k, v in self.links.items()},
                "settings": self.settings,
                "note_dirs": [rel(p) for p in self.note_dirs],
                "meta": {rel(k): v for k, v in self.meta.items()}}
        with open(self.sidecar, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        old = self.legacy_sidecar
        if old and os.path.exists(old):
            try:
                os.remove(old)           # replaced by <document>.adobo.json
            except OSError:
                pass
