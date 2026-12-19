"""PyMuPDF's module-level helpers: TOOLS, get_tessdata, get_text_length, paper_rect, get_pdf_str."""
from __future__ import annotations


class _Tools:
    """PyMuPDF's TOOLS, for the settings code may change: nothing to set for PDFium (accepted and ignored).
    Only the names below exist; anything else raises AttributeError, as a misspelt name should."""
    store_maxsize = 0

    def mupdf_display_errors(self, *_a, **_k):
        return False

    def mupdf_warnings(self, *_a, **_k) -> str:
        return ""

    def reset_mupdf_warnings(self, *_a, **_k):
        return None

    set_icc = set_aa_level = set_small_glyph_heights = set_subset_fontnames = unset_quad_corrections = \
        store_shrink = reset_mupdf_warnings


TOOLS = _Tools()


def get_tessdata(*_a, **_k) -> str | None:
    """Tesseract's language folder (Dahon runs the Tesseract program; see dahon.ocr)."""
    from .ocr import tessdata_dir
    return tessdata_dir()

def get_text_length(text: str, fontname: str = "helv", fontsize: float = 11, **_ignored) -> float:
    """Width in points of `text` in a standard font (PyMuPDF's call)."""
    from .pages import text_length
    return text_length(text, fontname, fontsize)


def paper_rect(name: str = "a4") -> "Rect":
    from .pages import paper_rect as _paper
    return _paper(name)


def get_pdf_str(s: str) -> str:
    """`s` as PDF string source (for xref_set_key): (literal) when it fits Latin-1, else <FEFF...> UTF-16 hex."""
    try:
        s.encode("latin-1")
    except UnicodeEncodeError:
        return "<FEFF" + s.encode("utf-16-be").hex().upper() + ">"
    out = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    out = out.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return "(" + out + ")"
