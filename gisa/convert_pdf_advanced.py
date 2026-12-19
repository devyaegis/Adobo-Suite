"""Gisa: convert a PDF or an EPUB book to Markdown with its layout (headings, columns, bold/italic, lists), using
Dahon (dahon.markdown).

    python convert_pdf_advanced.py paper.pdf
    python convert_pdf_advanced.py book.epub --out notes/          (a folder, or a .md file)
    python convert_pdf_advanced.py paper.pdf --force               (replace an earlier conversion)

The file can be a path, or just a file name inside the workspace's PDF/ folder.
The Markdown is written next to the input as <name>.md (a book's pictures to <name>_images/), or where --out says.
An existing file is never replaced unless you add --force.

PDFs: headings come from font sizes larger than the body text, two-column pages are read column by column, and
lines repeated at the top or bottom of most pages (running heads, page numbers) are left out. Tables come through
as plain lines of text. EPUBs: the book's own structure (chapters, headings, lists, quotes, tables, pictures).
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys

WORKSPACE = os.path.dirname(os.path.abspath(__file__))


def find_pdf(name: str) -> str | None:
    for path in (name, os.path.join(WORKSPACE, "PDF", name)):
        if os.path.isfile(path):
            return path
    return None


def out_path(src: str, out: str | None, name: str) -> str:
    """Where the Markdown goes: --out (a .md file, or a folder), else next to the input."""
    if not out:
        return os.path.join(os.path.dirname(os.path.abspath(src)), f"{name}.md")
    out = os.path.abspath(os.path.expanduser(out))
    if os.path.isdir(out) or out.endswith(("/", os.sep)) or not out.lower().endswith(".md"):
        return os.path.join(out, f"{name}.md")
    return out


def to_markdown(path: str, images_dir: str | None = None, images_link: str | None = None) -> str:
    try:
        from dahon.markdown import to_markdown as convert
    except ImportError:
        raise ImportError("Dahon (the Adobo Suite's PDF engine) isn't installed. Run: pip install -e ../dahon") from None
    return convert(path, images_dir, images_link)


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")   # "✔" on a redirected Windows console
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 epilog="The file can be a path, or a file name inside the PDF/ folder.")
    ap.add_argument("pdf", help="PDF or EPUB file to convert")
    ap.add_argument("--out", metavar="PATH", help="the Markdown file to write, or a folder for it "
                    "(default: next to the input)")
    ap.add_argument("--force", action="store_true", help="replace the Markdown file if it already exists")
    a = ap.parse_args(argv)

    pdf_path = find_pdf(a.pdf)
    if pdf_path is None:
        print(f"[!] Error: couldn't find '{a.pdf}' (as a path or inside the PDF folder).")
        return 1

    title = os.path.splitext(os.path.basename(pdf_path))[0]
    clean_title = title.replace(" ", "_")
    output_path = out_path(pdf_path, a.out, clean_title)
    output_dir = os.path.dirname(output_path)
    images = os.path.join(output_dir, f"{clean_title}_images")
    book = pdf_path.lower().endswith(".epub")
    if os.path.exists(output_path) and not a.force:
        print(f"[!] {output_path} already exists. Add --force to replace it, or choose another file with --out.")
        return 1

    print(f"[*] Extracting layout from {os.path.basename(pdf_path)} with Dahon...")
    try:
        md_text = to_markdown(pdf_path, images if book else None, f"{clean_title}_images")
    except ImportError as e:
        print(f"[!] Error: {e}")
        return 1
    except Exception as e:  # noqa: BLE001 - report any engine failure plainly
        print(f"[!] Conversion failed: {e}")
        return 1
    if os.path.isdir(images) and not os.listdir(images):
        shutil.rmtree(images, ignore_errors=True)
    if not md_text.strip():
        print("[!] No text found: if this PDF is a scan, give it a text layer first (kulo ocr <file>), then convert.")
        return 1
    # (a book's Markdown starts with its own title)
    frontmatter = (f"---\ntitle: \"{title}\"\ntype: literature_note\n"
                   f"tags: [research, {'epub_import' if book else 'pdf_import'}, advanced_extract]\n---\n\n"
                   + ("" if book else f"# {title}\n\n"))
    os.makedirs(output_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(frontmatter + md_text)
    print(f"[✔] Successfully mapped and saved to: {output_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
