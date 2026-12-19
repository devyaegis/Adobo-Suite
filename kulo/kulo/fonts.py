"""Fonts: built-in PDF families plus the fonts installed on this computer.

Text boxes (annotations) can use the built-in families only: they're the PDF standard fonts every reader has,
so Dahon (the suite's PDF engine) needn't embed anything for them.
Edited page text can use any installed font (the font file gets embedded in the PDF).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import zlib

# name shown -> (CSS family for text boxes, base-14 prefix for page text, Qt family for on-screen editing)
BUILTIN = {
    "Helvetica": ("Helvetica", "he", "Helvetica"),
    "Times": ("Times", "ti", "Times New Roman"),
    "Courier": ("Courier", "co", "Courier New"),
    "Charis": ("Charis SIL", "ti", "Georgia"),
}
ORIGINAL = "Original font"

_cache: dict | None = None


def _variant_key(style: str) -> str | None:
    s = style.lower()
    b = "bold" in s or "black" in s or "heavy" in s
    i = "italic" in s or "oblique" in s
    if not b and not i:
        if s.strip() in ("", "regular", "normal", "book", "roman", "medium", "plain"):
            return "regular"
        return None  # light, condensed, etc. are listed as their own family names
    return "bolditalic" if b and i else "bold" if b else "italic"


def _windows_fonts() -> dict:
    import winreg
    out: dict = {}
    roots = [(winreg.HKEY_LOCAL_MACHINE, os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")),
             (winreg.HKEY_CURRENT_USER, os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"))]
    for hive, folder in roots:
        try:
            key = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        except OSError:
            continue
        n = 0
        while True:
            try:
                name, file, _ = winreg.EnumValue(key, n)
            except OSError:
                break
            n += 1
            if not isinstance(file, str) or not file.lower().endswith((".ttf", ".otf", ".ttc")):
                continue
            path = file if os.path.isabs(file) else os.path.join(folder, file)
            name = re.sub(r"\s*\((TrueType|OpenType)\)\s*$", "", name)
            name = name.split(" & ")[0]  # "Cambria & Cambria Math" -> first face of the collection
            m = re.match(r"^(.*?)\s+(Bold Italic|Bold Oblique|Bold|Italic|Oblique)$", name)
            fam, style = (m.group(1), m.group(2)) if m else (name, "Regular")
            key_ = _variant_key(style)
            if key_:
                out.setdefault(fam, {}).setdefault(key_, path)
    return out


def _fontconfig_fonts() -> dict:
    out: dict = {}
    try:
        res = subprocess.run(["fc-list", "--format", "%{family[0]}|%{style[0]}|%{file}\n"],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return out
    for row in res.stdout.splitlines():
        parts = row.split("|")
        if len(parts) != 3:
            continue
        fam, style, path = parts
        if not path.lower().endswith((".ttf", ".otf", ".ttc")):
            continue
        key_ = _variant_key(style)
        if key_:
            out.setdefault(fam, {}).setdefault(key_, path)
    return out


def system_fonts() -> dict:
    """{family: {"regular"|"bold"|"italic"|"bolditalic": path}} for installed fonts with a regular face."""
    global _cache
    if _cache is None:
        try:
            raw = _windows_fonts() if sys.platform == "win32" else _fontconfig_fonts()
        except Exception:  # noqa: BLE001
            raw = {}
        _cache = {f: v for f, v in raw.items() if "regular" in v and not f.startswith("@")}
    return _cache


def families() -> list[str]:
    return sorted(system_fonts(), key=str.lower)


def is_builtin(name) -> bool:
    return name in BUILTIN


def nearest_builtin(name: str | None) -> str:
    """Closest built-in family for any font name (used for text boxes)."""
    if not name or name == ORIGINAL:
        return "Helvetica"
    if name in BUILTIN:
        return name
    n = name.lower()
    if any(k in n for k in ("mono", "courier", "consol", "code", "typewriter")):
        return "Courier"
    if "sans" not in n and any(k in n for k in ("serif", "times", "georgia", "garamond", "cambria", "book",
                                                 "roman", "baskerville", "palatino", "minion", "constantia")):
        return "Times"
    return "Helvetica"


def base14(name: str, bold: bool, italic: bool) -> str:
    prefix = BUILTIN.get(nearest_builtin(name))[1]
    table = {"he": ("helv", "hebo", "heit", "hebi"), "ti": ("tiro", "tibo", "tiit", "tibi"),
             "co": ("cour", "cobo", "coit", "cobi")}[prefix]
    return table[(1 if bold else 0) + (2 if italic else 0)]


def page_font(name: str | None, bold: bool, italic: bool, original_base14: str | None = None):
    """(fontname, fontfile or None) to use with page.insert_text."""
    if name in (None, ORIGINAL):
        prefix = (original_base14 or "helv")[:2]
        fam = {"he": "Helvetica", "ti": "Times", "co": "Courier"}[prefix]
        return base14(fam, bold, italic), None
    if name in BUILTIN:
        return base14(name, bold, italic), None
    faces = system_fonts().get(name)
    if not faces:
        return base14(nearest_builtin(name), bold, italic), None
    key_ = "bolditalic" if bold and italic else "bold" if bold else "italic" if italic else "regular"
    path = faces.get(key_) or faces.get("bold" if bold else "italic" if italic else "regular") or faces["regular"]
    return f"F{zlib.crc32(path.encode()) & 0xFFFFFF:x}", path


def qt_family(name: str | None) -> str:
    if name in BUILTIN:
        return BUILTIN[name][2]
    return name or "Helvetica"
