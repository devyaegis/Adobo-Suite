"""Text recognition (OCR) for scanned pages.

Recognised words are added as an invisible text layer at the positions where they appear, the way scanners and
OCR tools do it: the page looks exactly the same, but its text can be selected, searched, copied, highlighted and
indexed (the library, Gisa, Hain). It runs the Tesseract program (through Dahon, the suite's PDF engine):

    Arch / CachyOS:   sudo pacman -S tesseract tesseract-data-eng      (Filipino: tesseract-data-fil)
    Ubuntu / Debian:  sudo apt install tesseract-ocr tesseract-ocr-eng  (tesseract-ocr-fil)
    Windows:          the Tesseract installer from UB Mannheim, then restart Kulo

From a terminal:  kulo ocr scan.pdf [-o out.pdf] [--lang eng+fil] [--all] [--dpi 300]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names

DPI = 300
MIN_TEXT = 30     # a page with fewer characters than this is treated as a scan
INSTALL_HELP = ("Text recognition needs Tesseract's language files. Install them, then try again:\n"
                "  Arch / CachyOS:  sudo pacman -S tesseract tesseract-data-eng   (Filipino: tesseract-data-fil)\n"
                "  Ubuntu / Debian: sudo apt install tesseract-ocr tesseract-ocr-eng\n"
                "  Windows:         the Tesseract installer from UB Mannheim (github.com/UB-Mannheim/tesseract)")


# ------------------------------------------------------------------ setup
def tessdata() -> str | None:
    """Tesseract's language folder, or None if it isn't installed."""
    try:
        d = pymupdf.get_tessdata()
        if d and os.path.isdir(d):
            return d
    except (RuntimeError, OSError):
        pass
    for pattern in ("/usr/share/tessdata", "/usr/share/tesseract-ocr/*/tessdata", "/usr/local/share/tessdata",
                    "/opt/homebrew/share/tessdata", r"C:\Program Files\Tesseract-OCR\tessdata"):
        for d in glob.glob(pattern):
            if os.path.isdir(d) and glob.glob(os.path.join(d, "*.traineddata")):
                return d
    return None


def languages(td: str | None = None) -> list[str]:
    td = td or tessdata()
    if not td:
        return []
    return sorted(os.path.basename(p)[:-len(".traineddata")] for p in glob.glob(os.path.join(td, "*.traineddata"))
                  if not os.path.basename(p).startswith("osd"))


def default_language(langs: list[str]) -> str:
    """English, plus Filipino when it's installed (Philippine documents mix both)."""
    pick = [l for l in ("eng", "fil") if l in langs]
    return "+".join(pick) or (langs[0] if langs else "eng")


def check_language(lang: str, langs: list[str]) -> str | None:
    """An error message if a requested language isn't installed."""
    missing = [l for l in lang.split("+") if l not in langs]
    if missing:
        return (f"Language data not installed: {', '.join(missing)} (installed: {', '.join(langs) or 'none'}). "
                f"On Arch: sudo pacman -S {' '.join('tesseract-data-' + m for m in missing)}")
    return None


# ------------------------------------------------------------------ recognising
def needs_ocr(page) -> bool:
    """A page that shows images but has (almost) no text: a scan."""
    return len("".join(page.get_text("text").split())) < MIN_TEXT and bool(page.get_images(full=False))


def scanned_pages(doc) -> list[int]:
    return [i for i in range(doc.page_count) if needs_ocr(doc[i])]


def recognise(page, lang: str, dpi: int = DPI, td: str | None = None) -> list[tuple]:
    """The words on a page as [(x0, y0, x1, y1, word)], in the page's own coordinates."""
    tp = page.get_textpage_ocr(language=lang, dpi=dpi, full=True, tessdata=td or tessdata())
    return [(round(w[0], 2), round(w[1], 2), round(w[2], 2), round(w[3], 2), w[4])
            for w in page.get_text("words", textpage=tp) if w[4].strip()]


def add_text_layer(page, words) -> int:
    """Write the words invisibly (render mode 3) where they appear, each sized to its box so selection lines up."""
    if not words:
        return 0
    font = pymupdf.Font("helv")
    tw = pymupdf.TextWriter(page.rect)
    n = 0
    for x0, y0, x1, y1, word in words:
        w, h = x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            continue
        unit = font.text_length(word, fontsize=1) or 0.5
        size = max(h * 0.5, min(w / unit, h * 1.6))      # fit the width; keep the height sensible
        try:
            tw.append((x0, y1 - h * 0.2), word, font=font, fontsize=size)
            n += 1
        except (ValueError, RuntimeError):
            continue
    if n:
        tw.write_text(page, render_mode=3)
    return n


def apply(doc, results: dict[int, list]) -> int:
    """Add the recognised words to their pages. Returns the number of words added."""
    return sum(add_text_layer(doc[p], words) for p, words in results.items())


# ------------------------------------------------------------------ background worker (the app runs this)
def worker(argv=None) -> int:
    """Reads a PDF from stdin, recognises the given pages, and writes one JSON line per page:
    {"page": n, "words": [...]} (or {"page": n, "error": "..."}), then {"done": true}."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="eng")
    ap.add_argument("--dpi", type=int, default=DPI)
    ap.add_argument("pages", nargs="*", type=int)
    a = ap.parse_args(argv)
    data = sys.stdin.buffer.read()
    out = sys.stdout
    with pymupdf.open("pdf", data) as doc:
        td = tessdata()
        for p in a.pages:
            try:
                words = recognise(doc[p], a.lang, a.dpi, td)
                out.write(json.dumps({"page": p, "words": words}) + "\n")
            except Exception as e:  # noqa: BLE001 - one bad page never stops the run
                out.write(json.dumps({"page": p, "error": str(e)}) + "\n")
            out.flush()
    out.write(json.dumps({"done": True}) + "\n")
    out.flush()
    return 0


# ------------------------------------------------------------------ command line
def cli(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):        # "→" and "…" must not crash a redirected Windows console
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="kulo ocr", description="Add a searchable text layer to scanned PDF pages.",
                                 epilog=INSTALL_HELP.split("\n", 1)[1])
    ap.add_argument("pdf")
    ap.add_argument("-o", "--output", help="write here instead of replacing the file")
    ap.add_argument("--lang", help="Tesseract language(s), e.g. eng or eng+fil (default: eng, plus fil if installed)")
    ap.add_argument("--all", action="store_true", help="recognise every page, not only pages without text")
    ap.add_argument("--dpi", type=int, default=DPI, help=f"scan resolution for recognition (default {DPI})")
    a = ap.parse_args(argv)
    td = tessdata()
    if not td:
        print(INSTALL_HELP, file=sys.stderr)
        return 2
    langs = languages(td)
    lang = a.lang or default_language(langs)
    err = check_language(lang, langs)
    if err:
        print(err, file=sys.stderr)
        return 2
    try:
        doc = pymupdf.open(a.pdf)
    except Exception as e:  # noqa: BLE001
        print(f"Can't open {a.pdf}: {e}", file=sys.stderr)
        return 1
    if doc.needs_pass:
        print("This PDF is password-protected: open it in Kulo, remove the password, then run OCR.", file=sys.stderr)
        return 1
    pages = list(range(doc.page_count)) if a.all else scanned_pages(doc)
    if not pages:
        print("Every page already has text: nothing to recognise (use --all to redo every page).")
        return 0
    print(f"Recognising text on {len(pages)} of {doc.page_count} pages ({lang}, {a.dpi} dpi) …")
    t0, total = time.time(), 0
    for i, p in enumerate(pages, 1):
        try:
            total += add_text_layer(doc[p], recognise(doc[p], lang, a.dpi, td))
        except Exception as e:  # noqa: BLE001
            print(f"  page {p + 1}: failed ({e})")
        print(f"  {i}/{len(pages)} pages", end="\r", flush=True)
    out = os.path.abspath(a.output or a.pdf)
    tmp = out + ".ocr-tmp"
    doc.save(tmp, garbage=3, deflate=True)
    doc.close()
    os.replace(tmp, out)            # the original is only replaced once the new file is complete
    print(f"\nAdded {total} words of text to {len(pages)} pages in {time.time() - t0:.0f}s → {out}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        sys.exit(worker(sys.argv[2:]))
    sys.exit(cli())
