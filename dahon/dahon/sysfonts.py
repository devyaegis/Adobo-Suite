"""Installed fonts: finding one by family (a text box in Charis SIL, say), or one that has every character of a text
(Chinese, Thai, Greek ... written where the 14 standard PDF fonts only cover Western European letters).

The font folders are read once, lazily: only each file's table directory and name table. TrueType outlines are
preferred (they embed as subsets); CFF (.otf) fonts are used only when nothing else covers the text."""
from __future__ import annotations

import os
import struct
import sys

# fonts tried first for text the standard fonts can't write, in order (file names, any case)
PREFERRED = [
    "arial.ttf", "segoeui.ttf", "DejaVuSans.ttf", "NotoSans-Regular.ttf", "LiberationSans-Regular.ttf",
    "Arial Unicode.ttf", "msyh.ttc", "msyh.ttf", "simsun.ttc", "msgothic.ttc", "YuGothR.ttc", "malgun.ttf",
    "LeelawUI.ttf", "leelawui.ttf", "tahoma.ttf", "Nirmala.ttc", "Nirmala.ttf", "NirmalaUI.ttf", "ebrima.ttf",
    "seguisym.ttf", "seguiemj.ttf", "NotoSansCJK-Regular.ttc", "NotoSansThai-Regular.ttf",
    "NotoSansDevanagari-Regular.ttf", "NotoSansArabic-Regular.ttf", "wqy-microhei.ttc", "wqy-zenhei.ttc",
    "Arial Unicode MS.ttf", "PingFang.ttc", "Hiragino Sans GB.ttc", "AppleSDGothicNeo.ttc", "Thonburi.ttf",
]
_INDEX: list | None = None
_COVER: dict = {}


def font_dirs() -> list[str]:
    if os.name == "nt":
        dirs = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    elif sys.platform == "darwin":
        dirs = ["/System/Library/Fonts", "/Library/Fonts", os.path.expanduser("~/Library/Fonts")]
    else:
        dirs = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.local/share/fonts"),
                os.path.expanduser("~/.fonts")]
    return [d for d in dirs if d and os.path.isdir(d)]


def _names(path: str) -> tuple | None:
    """(family, subfamily, is_cff) of a font file's first face, read from its name table only."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            base = 0
            if head[:4] == b"ttcf":
                f.seek(12)
                base = struct.unpack(">I", f.read(4))[0]
                f.seek(base)
                head = f.read(12)
            n = struct.unpack(">H", head[4:6])[0]
            entries = f.read(16 * n)
            tables = {}
            for i in range(n):
                tag, _s, off, length = struct.unpack(">4sIII", entries[16 * i:16 * i + 16])
                tables[tag] = (off, length)
            if b"name" not in tables:
                return None
            off, length = tables[b"name"]
            f.seek(off)
            t = f.read(length)
    except (OSError, struct.error):
        return None
    try:
        count, strings = struct.unpack(">HH", t[2:6])
        got = {}
        for i in range(count):
            pid, eid, lid, nid, ln, so = struct.unpack(">HHHHHH", t[6 + 12 * i:18 + 12 * i])
            if nid not in (1, 2, 16, 17) or (pid == 3 and lid not in (0x409, 0)):
                continue
            raw = t[strings + so:strings + so + ln]
            s = raw.decode("utf-16-be", "replace") if pid in (0, 3) else raw.decode("latin-1")
            if nid not in got or pid == 3:
                got[nid] = s
    except struct.error:
        return None
    fam = got.get(16) or got.get(1)
    sub = got.get(17) or got.get(2) or "Regular"
    return (fam, sub, b"CFF " in tables or b"CFF2" in tables) if fam else None


def index() -> list:
    """[(path, family (lower case), bold, italic, is_cff)] of the installed fonts (built once)."""
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    out = []
    for d in font_dirs():
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if not fn.lower().endswith((".ttf", ".otf", ".ttc")):
                    continue
                path = os.path.join(root, fn)
                nm = _names(path)
                if nm is None:
                    continue
                fam, sub, cff = nm
                low = sub.lower()
                out.append((path, fam.lower(), "bold" in low or "black" in low or "heavy" in low,
                            "italic" in low or "oblique" in low, cff))
    _INDEX = out
    return out


def find_family(family: str, bold: bool = False, italic: bool = False) -> str | None:
    """The file of an installed font family in the closest style, or None."""
    fam = (family or "").strip().lower()
    if not fam:
        return None
    cands = [e for e in index() if e[1] == fam]
    if not cands:
        return None
    best = min(cands, key=lambda e: (e[2] != bool(bold)) * 2 + (e[3] != bool(italic)) + (0.5 if e[4] else 0))
    return best[0]


_CMAPS: dict = {}


def _cmap_only(path: str) -> dict:
    """A font file's character map (its first face), read from its cmap table alone: telling whether a font has
    some characters needn't load a 20 MB collection."""
    got = _CMAPS.get(path)
    if got is not None:
        return got
    from .fonts import _cmap
    cmap = {}
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] == b"ttcf":
                f.seek(12)
                f.seek(struct.unpack(">I", f.read(4))[0])
                head = f.read(12)
            n = struct.unpack(">H", head[4:6])[0]
            entries = f.read(16 * n)
            for i in range(n):
                tag, _s, off, length = struct.unpack(">4sIII", entries[16 * i:16 * i + 16])
                if tag == b"cmap":
                    f.seek(off)
                    cmap = _cmap(f.read(length))
                    break
    except Exception:                                    # noqa: BLE001 - an unreadable font: not this one
        cmap = {}
    _CMAPS[path] = cmap
    return cmap


def _covers(path: str, needed: set) -> bool:
    cmap = _cmap_only(path)
    if not cmap or not all(c in cmap for c in needed):
        return False
    from .fonts import font_file                         # (only a font that has them is loaded: it must be usable)
    try:
        font_file(path)
    except Exception:                                    # noqa: BLE001 - broken: the next font is tried
        return False
    return True


def needed_chars(text: str) -> set:
    return {ord(c) for c in text if not c.isspace() and ord(c) >= 32}


def find_covering(text: str, bold: bool = False) -> str | None:
    """An installed font that has every character of `text` (bold if there's one), or None."""
    need = needed_chars(text)
    if not need:
        return None
    key = (frozenset(need), bool(bold))
    if key in _COVER:
        return _COVER[key]
    by_name = {}
    for e in index():
        by_name.setdefault(os.path.basename(e[0]).lower(), e)
    ordered = []
    for fn in PREFERRED:
        e = by_name.get(fn.lower())
        if e is not None:
            ordered.append(e)
    rest = sorted((e for e in index() if e not in ordered), key=lambda e: (e[4], e[2] != bool(bold), e[3]))
    found = None
    for e in ordered + rest:
        if e[3]:                                         # never fall back to an italic face
            continue
        if _covers(e[0], need):
            found = e[0]
            if not bold or e[2]:
                break
            bold_twin = find_family(e[1], True, False)   # the same family's bold, if it covers the text too
            if bold_twin and _covers(bold_twin, need):
                found = bold_twin
            break
    _COVER[key] = found
    return found


def standard_ok(text: str) -> bool:
    """Can the standard fonts (WinAnsi) write this text?"""
    try:
        text.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False
