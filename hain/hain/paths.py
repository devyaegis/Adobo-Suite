"""Where Hain keeps its data: the library database, recovery files and the personal spelling dictionary."""
from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    """$HAIN_DATA, else ~/.hain. A folder from before the renames (~/.sulat, then ~/.verity) is kept in use."""
    env = os.environ.get("HAIN_DATA") or os.environ.get("SULAT_DATA") or os.environ.get("VERITY_DATA")
    if env:
        return Path(env)
    new = Path.home() / ".hain"
    if not new.exists():
        for old in (Path.home() / ".sulat", Path.home() / ".verity"):
            if old.is_dir():
                return old
    return new


def library_db() -> Path:
    d = data_dir()
    for old in (d / "sulat.db", d / "verity.db"):           # names from before the renames
        if old.exists() and not (d / "hain.db").exists():
            return old
    return d / "hain.db"
