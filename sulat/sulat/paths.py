"""Where Sulat keeps its data: the library database, recovery files and the personal spelling dictionary."""
from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    """$SULAT_DATA, else ~/.sulat. An existing ~/.verity (the folder from before the rename) is kept in use."""
    env = os.environ.get("SULAT_DATA") or os.environ.get("VERITY_DATA")
    if env:
        return Path(env)
    new, old = Path.home() / ".sulat", Path.home() / ".verity"
    return old if old.is_dir() and not new.exists() else new


def library_db() -> Path:
    d = data_dir()
    old = d / "verity.db"
    return old if old.exists() else d / "sulat.db"
