"""Autosave to a recovery file every few minutes; offer it back after a crash.

Files live in <data dir>/recovery (the same data dir as the library, ~/.verity or $VERITY_DATA). Each running window
owns one pair: <id>.docx|.md (the content) and <id>.json (original path, mode, time). A clean save, close or new
document deletes them; a pair whose heartbeat is stale belonged to a session that died.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

INTERVAL_MS = 3 * 60 * 1000


def recovery_dir() -> Path:
    return Path(os.environ.get("VERITY_DATA", Path.home() / ".verity")) / "recovery"


class Recovery:
    def __init__(self):
        self.id = uuid.uuid4().hex[:12]
        self.dir = recovery_dir()

    def _paths(self, md: bool):
        return self.dir / f"{self.id}{'.md' if md else '.docx'}", self.dir / f"{self.id}.json"

    def save(self, doc, path: str | None, md: bool) -> Path | None:
        """Write the document (rich text as .docx, Markdown as its source)."""
        from . import docio
        if not doc.toPlainText().strip():
            return None
        self.dir.mkdir(parents=True, exist_ok=True)
        data, meta = self._paths(md)
        other = self._paths(not md)[0]
        tmp = data.with_name(data.stem + ".tmp" + data.suffix)
        docio.save(str(tmp), doc, source_mode=md)
        os.replace(tmp, data)
        if other.exists():
            other.unlink()
        meta.write_text(json.dumps({"path": path or "", "md": md, "time": time.time(), "file": data.name}),
                        encoding="utf-8")
        return data

    def heartbeat(self):
        meta = self._paths(False)[1]
        if meta.exists():
            os.utime(meta)

    def clear(self):
        for p in (*self._paths(False), *self._paths(True)):
            try:
                p.unlink()
            except OSError:
                pass

    @staticmethod
    def pending(stale_after: float = INTERVAL_MS / 1000 * 2 + 60) -> list[dict]:
        """Recovery files left by sessions that stopped without cleaning up, newest first."""
        d = recovery_dir()
        out = []
        if not d.is_dir():
            return out
        now = time.time()
        for meta in d.glob("*.json"):
            try:
                info = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            data = d / info.get("file", "")
            if not data.is_file() or now - meta.stat().st_mtime < stale_after:
                continue
            info["data"], info["meta"] = str(data), str(meta)
            out.append(info)
        return sorted(out, key=lambda i: -i.get("time", 0))

    @staticmethod
    def discard(info: dict):
        for k in ("data", "meta"):
            try:
                os.unlink(info[k])
            except (OSError, KeyError):
                pass
