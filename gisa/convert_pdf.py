"""Gisa: fast PDF to Markdown (plain text, page by page) using PyMuPDF.

    python convert_pdf.py paper.pdf

The PDF can be a path, or just a file name inside the workspace's PDF/ folder.
The Markdown is written to 2-research-writer/<name>.md. For tables and columns use convert_pdf_advanced.py.
(The Node version of this script is convert_pdf.js.)
"""
from __future__ import annotations

import argparse
import os
import sys

WORKSPACE = os.path.dirname(os.path.abspath(__file__))


def find_pdf(name: str) -> str | None:
    for path in (name, os.path.join(WORKSPACE, "PDF", name)):
        if os.path.isfile(path):
            return path
    return None


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")   # "✔" on a redirected Windows console
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 epilog="The PDF can be a path, or a file name inside the PDF/ folder.")
    ap.add_argument("pdf", help="PDF file to convert")
    a = ap.parse_args(argv)

    pdf_path = find_pdf(a.pdf)
    if pdf_path is None:
        print(f"[!] Error: couldn't find '{a.pdf}' (as a path or inside the PDF folder).")
        return 1
    try:
        from sourcenote import _pdf_lib
        pymupdf = _pdf_lib()
    except ImportError:
        print("[!] Error: Dahon (the Adobo Suite's PDF engine) isn't installed. Run: pip install -e ../dahon")
        return 1

    title = os.path.splitext(os.path.basename(pdf_path))[0]
    clean_title = title.replace(" ", "_")
    output_dir = os.path.join(WORKSPACE, "2-research-writer")
    output_path = os.path.join(output_dir, f"{clean_title}.md")

    print(f"[*] Extracting text from {os.path.basename(pdf_path)}...")
    try:
        with pymupdf.open(pdf_path) as doc:
            text = "\n\n".join(page.get_text("text", flags=pymupdf.TEXT_DEHYPHENATE).strip() for page in doc)
        frontmatter = f"---\ntitle: \"{title}\"\ntype: literature_note\ntags: [research, pdf_import]\n---\n\n# {title}\n\n"
        os.makedirs(output_dir, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(frontmatter + text + "\n")
    except Exception as e:  # noqa: BLE001 - report a damaged PDF plainly
        print(f"[!] Conversion failed: {e}")
        return 1
    print(f"[✔] Successfully converted and saved to: ./2-research-writer/{clean_title}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
