"""Gisa: convert a PDF or an EPUB book to Markdown with its layout (headings, columns, bold/italic, lists), using
Dahon (dahon.markdown).

    python convert_pdf_advanced.py paper.pdf
    python convert_pdf_advanced.py book.epub

The file can be a path, or just a file name inside the workspace's PDF/ folder.
The Markdown is written to 2-research-writer/<name>.md (a book's pictures to 2-research-writer/<name>_images/).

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
    a = ap.parse_args(argv)

    pdf_path = find_pdf(a.pdf)
    if pdf_path is None:
        print(f"[!] Error: couldn't find '{a.pdf}' (as a path or inside the PDF folder).")
        return 1

    title = os.path.splitext(os.path.basename(pdf_path))[0]
    clean_title = title.replace(" ", "_")
    output_dir = os.path.join(WORKSPACE, "2-research-writer")
    output_path = os.path.join(output_dir, f"{clean_title}.md")
    images = os.path.join(output_dir, f"{clean_title}_images")
    book = pdf_path.lower().endswith(".epub")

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
    print(f"[✔] Successfully mapped and saved to: ./2-research-writer/{clean_title}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
