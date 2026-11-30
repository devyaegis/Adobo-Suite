"""Pure document operations (no UI). All coordinates are PyMuPDF unrotated page coordinates."""
from __future__ import annotations

import os

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names


# ---------------- text ----------------
def page_words(page):
    """Words in reading order: (x0, y0, x1, y1, text, block, line, wordno)."""
    return page.get_text("words", sort=True)


def selection_text(words) -> str:
    out, last = [], None
    for w in words:
        key = (w[5], w[6])
        if last is not None:
            out.append("\n" if key != last else " ")
        out.append(w[4])
        last = key
    return "".join(out)


def merge_line_rects(words):
    """Merge word boxes on the same line into one rect each (for highlights / selection drawing)."""
    lines: dict = {}
    for w in words:
        key = (w[5], w[6])
        r = pymupdf.Rect(w[:4])
        lines[key] = lines[key] | r if key in lines else r
    return list(lines.values())


def line_at(page, point):
    """Return the text line under point as dict(bbox, text, size, color, font, origin, flags) or None."""
    p = pymupdf.Point(point)
    info = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
    best = None
    for block in info["blocks"]:
        for line in block.get("lines", []):
            bbox = pymupdf.Rect(line["bbox"])
            if not line["spans"]:
                continue
            if bbox.contains(p):
                best = line
                break
        if best:
            break
    if not best:
        return None
    spans = best["spans"]
    s0 = max(spans, key=lambda s: len(s["text"].strip()))
    return {
        "bbox": pymupdf.Rect(best["bbox"]),
        "text": "".join(s["text"] for s in spans),
        "size": round(s0["size"], 1),
        "color": s0["color"],
        "font": s0["font"],
        "flags": s0["flags"],
        "origin": pymupdf.Point(spans[0]["origin"]),
        "dir": best.get("dir", (1, 0)),
    }


def base14_for(fontname: str, flags: int = 0) -> str:
    """Pick the closest built-in font for a font name found in a PDF."""
    n = fontname.lower()
    bold = "bold" in n or "black" in n or "heavy" in n or bool(flags & 16)
    italic = "italic" in n or "oblique" in n or bool(flags & 2)
    if "courier" in n or "mono" in n or "consol" in n or bool(flags & 8):
        fam = ("cour", "cobo", "coit", "cobi")
    elif "sans" not in n and (any(k in n for k in ("times", "serif", "georgia", "garamond",
                                                    "cambria", "roman", "minion")) or flags & 4):
        fam = ("tiro", "tibo", "tiit", "tibi")
    else:
        fam = ("helv", "hebo", "heit", "hebi")
    return fam[(1 if bold else 0) + (2 if italic else 0)]


def int_to_rgb(c: int):
    return ((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255


def line_style(line):
    """Bold/italic of a line as found in the PDF."""
    b14 = base14_for(line["font"], line["flags"])
    return b14 in ("hebo", "hebi", "tibo", "tibi", "cobo", "cobi"), b14 in ("heit", "hebi", "tiit", "tibi", "coit", "cobi")


def replace_line(page, line: dict, new_text: str, size: float | None = None, color=None,
                 font: str | None = None, bold: bool | None = None, italic: bool | None = None):
    """Remove an existing text line and write new text in its place (same baseline).
    font: None/"Original font" keeps a matching built-in font; a built-in or installed family name changes it."""
    from . import fonts
    """Remove an existing text line and write new text in its place (same baseline)."""
    bbox = pymupdf.Rect(line["bbox"])
    # Shrink vertically a little so neighbouring lines are not touched.
    h = bbox.height
    shrink = pymupdf.Rect(bbox.x0, bbox.y0 + h * 0.15, bbox.x1, bbox.y1 - h * 0.15)
    page.add_redact_annot(shrink, fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    if new_text:
        ob, oi = line_style(line)
        fontname, fontfile = fonts.page_font(font, ob if bold is None else bold, oi if italic is None else italic,
                                             base14_for(line["font"], line["flags"]))
        page.insert_text(line["origin"], new_text,
                         fontsize=size or line["size"],
                         fontname=fontname, fontfile=fontfile,
                         color=color if color is not None else int_to_rgb(line["color"]))
        if fontfile:
            fix_space_mapping(page, fontname)


def fix_space_mapping(page, fontname):
    """Embedded fonts often map the space glyph to U+00A0, which breaks search and copy. Point it at U+0020."""
    import re
    doc = page.parent
    for xref, _ext, _type, _base, name, *_ in page.get_fonts(full=False):
        if name != fontname:
            continue
        kind, val = doc.xref_get_key(xref, "ToUnicode")
        if kind != "xref":
            continue
        tu = int(val.split()[0])
        cmap = doc.xref_stream(tu).decode("latin-1")
        fixed = re.sub(r"(<[0-9A-Fa-f]{2,4}>\s*)<00[aA]0>", lambda mm: mm.group(1) + "<0020>", cmap)
        if fixed != cmap:
            doc.update_stream(tu, fixed.encode("latin-1"))


# ---------------- annotations ----------------
def annot_at(page, point):
    p = pymupdf.Point(point)
    hits = [a for a in page.annots() if pymupdf.Rect(a.rect).contains(p)]
    if not hits:
        return None
    return min(hits, key=lambda a: a.rect.width * a.rect.height)  # smallest = most specific


def style(annot, color, width=None, fill=None, opacity=None):
    annot.set_colors(stroke=color, fill=fill)
    if width is not None:
        annot.set_border(width=width)
    if opacity is not None:
        annot.set_opacity(opacity)
    annot.update()
    return annot


def add_markup(page, kind: str, rects, color):
    fn = {"highlight": page.add_highlight_annot,
          "underline": page.add_underline_annot,
          "strike": page.add_strikeout_annot,
          "squiggly": page.add_squiggly_annot}[kind]
    a = fn(rects)
    a.set_colors(stroke=color)
    a.update()
    return a


def whiteout(page, rect):
    page.draw_rect(rect, color=None, fill=(1, 1, 1), overlay=True)


def redact(page, rect):
    page.add_redact_annot(rect, fill=(0, 0, 0))
    page.apply_redactions()


# ---------------- pages ----------------
def rotate_pages(doc, pages, delta):
    for p in pages:
        pg = doc[p]
        pg.set_rotation((pg.rotation + delta) % 360)


def delete_pages(doc, pages):
    doc.delete_pages(sorted(set(pages)))


def duplicate_pages(doc, pages):
    for p in sorted(pages, reverse=True):
        doc.fullcopy_page(p, p + 1)


def insert_blank(doc, after):
    ref = doc[min(after, doc.page_count - 1)].rect if doc.page_count else pymupdf.paper_rect("a4")
    doc.new_page(after + 1, width=ref.width, height=ref.height)


def insert_file(doc, path, after):
    src = pymupdf.open(path)
    if not src.is_pdf:
        src = pymupdf.open("pdf", src.convert_to_pdf())
    doc.insert_pdf(src, start_at=after + 1)


def extract_pages(doc, pages, out_path):
    new = pymupdf.open()
    for p in sorted(pages):
        new.insert_pdf(doc, from_page=p, to_page=p)
    new.save(out_path, garbage=3, deflate=True)


def parse_ranges(text: str, count: int):
    """'1-3, 5, 8-' -> list of lists of 0-based page numbers (one list per range)."""
    groups = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            a = int(a) if a.strip() else 1
            b = int(b) if b.strip() else count
        else:
            a = b = int(part)
        a, b = max(1, a), min(count, b)
        if a <= b:
            groups.append(list(range(a - 1, b)))
    return groups


def split_doc(doc, groups, folder, stem):
    paths = []
    for i, g in enumerate(groups, 1):
        out = os.path.join(folder, f"{stem}_part{i}_p{g[0] + 1}-{g[-1] + 1}.pdf")
        extract_pages(doc, g, out)
        paths.append(out)
    return paths


def merge_files(paths, out_path):
    out = pymupdf.open()
    for p in paths:
        src = pymupdf.open(p)
        if not src.is_pdf:
            src = pymupdf.open("pdf", src.convert_to_pdf())
        out.insert_pdf(src)
    out.save(out_path, garbage=3, deflate=True)


def compress_images(doc, dpi=150, quality=70):
    """Downsample big images. Returns False if it can't be done here (no Pillow)."""
    if not hasattr(doc, "rewrite_images"):
        return False
    try:
        doc.rewrite_images(dpi_threshold=dpi + 30, dpi_target=dpi, quality=quality, lossy=True, lossless=True)
    except ImportError:
        return False
    return True


def export_images(doc, pages, folder, stem, dpi=150, fmt="png"):
    paths = []
    for p in pages:
        pix = doc[p].get_pixmap(dpi=dpi)
        out = os.path.join(folder, f"{stem}_p{p + 1}.{fmt}")
        pix.save(out)
        paths.append(out)
    return paths


def export_text(doc, out_path):
    with open(out_path, "w", encoding="utf-8") as f:
        for i, page in enumerate(doc):
            f.write(f"===== Page {i + 1} =====\n")
            f.write(page.get_text())
            f.write("\n")


def add_page_numbers(doc, fmt="{n} / {total}", size=10, position="bottom-center"):
    total = doc.page_count
    for i, page in enumerate(doc):
        text = fmt.format(n=i + 1, total=total)
        r = page.rect
        w = pymupdf.get_text_length(text, fontname="helv", fontsize=size)
        y = r.height - 24 if position.startswith("bottom") else 24 + size
        if position.endswith("center"):
            x = (r.width - w) / 2
        elif position.endswith("right"):
            x = r.width - w - 36
        else:
            x = 36
        pt = pymupdf.Point(x, y) * page.derotation_matrix
        page.insert_text(pt, text, fontsize=size, fontname="helv", color=(0.25, 0.25, 0.25),
                         rotate=page.rotation)


def add_watermark(doc, text, size=60, opacity=0.15):
    for page in doc:
        rot = page.rotation
        r = page.rect * page.derotation_matrix  # visual page rect in unrotated coordinates
        r.normalize()
        vis_h = page.rect.height
        pad = "\n" * max(int(vis_h / size / 2.5), 0)
        page.insert_textbox(r, pad + text, fontsize=size, fontname="hebo", color=(0.5, 0.5, 0.5),
                            align=pymupdf.TEXT_ALIGN_CENTER, rotate=rot,
                            fill_opacity=opacity, stroke_opacity=opacity, overlay=True)
