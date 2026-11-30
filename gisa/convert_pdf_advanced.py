"""Gisa: convert a PDF to Markdown with layout (tables, columns, headings) using PyMuPDF4LLM.

    python convert_pdf_advanced.py paper.pdf

The PDF can be a path, or just a file name inside the workspace's PDF/ folder.
The Markdown is written to 2-research-writer/<name>.md.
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
        import pymupdf4llm
    except ImportError:
        print("[!] Error: pymupdf4llm isn't installed. Run: pip install pymupdf4llm")
        return 1

    title = os.path.splitext(os.path.basename(pdf_path))[0]
    clean_title = title.replace(" ", "_")
    output_dir = os.path.join(WORKSPACE, "2-research-writer")
    output_path = os.path.join(output_dir, f"{clean_title}.md")

    print("[*] Initializing PyMuPDF4LLM engine...")
    print(f"[*] Extracting advanced layout from {os.path.basename(pdf_path)} (This may take a moment)...")
    try:
        # This single line handles tables, columns, and formatting
        md_text = pymupdf4llm.to_markdown(pdf_path)
        frontmatter = (f"---\ntitle: \"{title}\"\ntype: literature_note\n"
                       f"tags: [research, pdf_import, advanced_extract]\n---\n\n# {title}\n\n")
        os.makedirs(output_dir, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(frontmatter + md_text)
    except Exception as e:  # noqa: BLE001 - report any engine failure plainly
        print(f"[!] Conversion failed: {e}")
        return 1
    print(f"[✔] Successfully mapped and saved to: ./2-research-writer/{clean_title}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
