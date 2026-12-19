"""Text recognition (OCR) for scanned pages, with the Tesseract program (Apache-2.0), on Dahon's page drawing.

    from dahon import ocr
    if ocr.available():
        words = ocr.recognise(page, ocr.default_language())      # like page.get_text("words")

Tesseract has to be installed (the suite's installers do it):
    Windows:          winget install UB-Mannheim.TesseractOCR
    Arch / CachyOS:   sudo pacman -S tesseract tesseract-data-eng      (Filipino: tesseract-data-fil)
    Ubuntu / Debian:  sudo apt install tesseract-ocr tesseract-ocr-eng  (tesseract-ocr-fil)
$TESSERACT can point at the program if it's somewhere unusual.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

DPI = 300
INSTALL_HELP = ("Text recognition needs Tesseract. Install it, then try again:\n"
                "  Windows:         winget install UB-Mannheim.TesseractOCR\n"
                "  Arch / CachyOS:  sudo pacman -S tesseract tesseract-data-eng   (Filipino: tesseract-data-fil)\n"
                "  Ubuntu / Debian: sudo apt install tesseract-ocr tesseract-ocr-eng")
_EXE = None


def tesseract() -> str | None:
    """The Tesseract program, or None if it isn't installed."""
    global _EXE
    if _EXE is not None:
        return _EXE or None
    cands = [os.environ.get("TESSERACT", ""), shutil.which("tesseract") or ""]
    if os.name == "nt":
        for base in (os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""),
                     os.environ.get("LOCALAPPDATA", "") + os.sep + "Programs"):
            if base:
                cands.append(os.path.join(base, "Tesseract-OCR", "tesseract.exe"))
    _EXE = next((c for c in cands if c and os.path.isfile(c)), "")
    return _EXE or None


def _run(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    return subprocess.run([tesseract()] + args, capture_output=True, timeout=timeout, creationflags=flags)


def languages() -> list[str]:
    """Installed recognition languages, e.g. ["eng", "fil"] (empty if Tesseract isn't installed)."""
    if not tesseract():
        return []
    try:
        r = _run(["--list-langs"], timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    out = (r.stdout or b"").decode("utf-8", "replace").splitlines()
    return [ln.strip() for ln in out if ln.strip() and not ln.lower().startswith("list of") and ln.strip() != "osd"]


def tessdata_dir() -> str | None:
    """Tesseract's language folder (as Tesseract reports it), or None if Tesseract isn't installed."""
    env = os.environ.get("TESSDATA_PREFIX")
    if env and os.path.isdir(env):
        return env
    if not tesseract():
        return None
    try:
        r = _run(["--list-langs"], timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    first = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace")
    import re
    m = re.search(r'"([^"]+)"', first)
    if m and os.path.isdir(m.group(1)):
        return os.path.normpath(m.group(1))
    guess = os.path.join(os.path.dirname(tesseract()), "tessdata")
    return guess if os.path.isdir(guess) else None


def available() -> bool:
    return bool(languages())


def default_language(langs: list[str] | None = None) -> str:
    """English plus Filipino when both are installed, else English, else the first one."""
    langs = languages() if langs is None else langs
    if "eng" in langs and "fil" in langs:
        return "eng+fil"
    if "eng" in langs:
        return "eng"
    return langs[0] if langs else "eng"


def recognise(page, lang: str | None = None, dpi: int = DPI) -> list[tuple]:
    """The page's words, read from its picture: (x0, y0, x1, y1, word, block, line, word_no) like
    page.get_text("words"), in the same coordinates (the unrotated page). `page` is a dahon Page."""
    if not tesseract():
        raise RuntimeError(INSTALL_HELP)
    lang = lang or default_language()
    s = dpi / 72.0
    pix = page.get_pixmap(dpi=dpi)
    fd, png = tempfile.mkstemp(prefix="dahon-ocr-", suffix=".png")
    os.close(fd)
    try:
        pix.save(png)
        r = _run([png, "stdout", "-l", lang, "--dpi", str(dpi), "--psm", "3", "tsv"])
    finally:
        try:
            os.remove(png)
        except OSError:
            pass
    if r.returncode != 0:
        raise RuntimeError("Tesseract failed: " + (r.stderr or b"").decode("utf-8", "replace").strip()[-300:])
    words = []
    lines = (r.stdout or b"").decode("utf-8", "replace").splitlines()
    for ln in lines[1:]:                                       # level page block par line word l t w h conf text
        f = ln.split("\t")
        if len(f) < 12 or f[0] != "5" or not f[11].strip():
            continue
        try:
            left, top, w, h, conf = int(f[6]), int(f[7]), int(f[8]), int(f[9]), float(f[10])
        except ValueError:
            continue
        if conf < 0:
            continue
        x0, y0, x1, y1 = left / s, top / s, (left + w) / s, (top + h) / s       # on the page as shown
        (ax, ay), (bx, by) = _unshow(page, x0, y0), _unshow(page, x1, y1)        # -> the unrotated page
        words.append((min(ax, bx), min(ay, by), max(ax, bx), max(ay, by), f[11].strip(),
                      int(f[2]) * 1000 + int(f[3]), int(f[4]), int(f[5])))
    # number blocks, lines and words 0.. in reading order, as get_text("words") does
    out, blk, ln_no, last_b, last_l, wn = [], -1, -1, None, None, 0
    for w in words:
        if w[5] != last_b:
            blk, last_b, last_l, ln_no = blk + 1, w[5], None, -1
        if w[6] != last_l:
            ln_no, last_l, wn = ln_no + 1, w[6], 0
        out.append(w[:5] + (blk, ln_no, wn))
        wn += 1
    return out


def _unshow(page, x: float, y: float) -> tuple[float, float]:
    """A point on the page as shown (rotation applied) -> the unrotated page's coordinates."""
    rot = page.rotation
    if not rot:
        return x, y
    w, h = page.rect.width, page.rect.height                  # as shown
    uw, uh = (h, w) if rot in (90, 270) else (w, h)
    if rot == 90:                                              # shown = (uh - y, x)
        return y, uh - x
    if rot == 180:
        return uw - x, uh - y
    return uw - y, x                                           # 270: shown = (y, uw - x)


if __name__ == "__main__":                                     # python -m dahon.ocr file.pdf [page]
    import dahon
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    with dahon.open(sys.argv[1]) as d:
        p = d[int(sys.argv[2]) - 1 if len(sys.argv) > 2 else 0]
        print(" ".join(w[4] for w in recognise(p)))
