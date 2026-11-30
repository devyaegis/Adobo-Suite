"""Smaller pictures (PyMuPDF's doc.rewrite_images): pictures shown at more than `dpi_threshold` dots per inch are
resampled to `dpi_target` and stored again (JPEG at `quality` when lossy, else Flate), in place: same object numbers,
transparency masks resampled with them. Needs Pillow. One-bit pictures (scans in black and white) and masks are left
as they are."""
from __future__ import annotations

import io
import math
import zlib

import pikepdf
from pikepdf import Name

from .redact import _ID, _mul


def _uses(pdf) -> dict:
    """objgen of each picture -> the largest size (points, w x h) it is shown at anywhere in the document."""
    shown: dict = {}

    def walk(instructions, resources, ctm, depth):
        if depth > 8 or resources is None:
            return
        xobjs = resources.get("/XObject")
        stack = []
        for ins in instructions:
            if isinstance(ins, pikepdf.ContentStreamInlineImage):
                continue
            op = str(ins.operator)
            if op == "q":
                stack.append(ctm)
            elif op == "Q":
                ctm = stack.pop() if stack else _ID
            elif op == "cm" and len(ins.operands) == 6:
                ctm = _mul(tuple(float(v) for v in ins.operands), ctm)
            elif op == "Do" and ins.operands and xobjs is not None:
                x = xobjs.get(str(ins.operands[0]))
                if not isinstance(x, pikepdf.Stream):
                    continue
                kind = str(x.get("/Subtype", ""))
                if kind == "/Image":
                    w, h = math.hypot(ctm[0], ctm[1]), math.hypot(ctm[2], ctm[3])
                    old = shown.get(x.objgen, (0.0, 0.0))
                    shown[x.objgen] = (max(old[0], w), max(old[1], h))
                elif kind == "/Form":
                    fm = tuple(float(v) for v in x.get("/Matrix", [1, 0, 0, 1, 0, 0]))
                    try:
                        walk(pikepdf.parse_content_stream(x), x.get("/Resources") or resources, _mul(fm, ctm),
                             depth + 1)
                    except pikepdf.PdfError:
                        pass

    for page in pdf.pages:
        try:
            instructions = pikepdf.parse_content_stream(page)
        except pikepdf.PdfError:
            continue
        res = page.obj.get("/Resources")
        node = page.obj
        while res is None and node.get("/Parent") is not None:
            node = node.Parent
            res = node.get("/Resources")
        walk(instructions, res, _ID, 0)
    return shown


def _resample(img, size, lossy: bool, quality: int, was_jpeg: bool):
    """(data, filter, colour space) for a picture resampled to `size`."""
    from PIL import Image
    try:
        pim = pikepdf.PdfImage(img).as_pil_image(apply_mask=False)
    except Exception:                                    # noqa: BLE001 - JBIG2 and friends: PDFium decodes them
        from .redact import _decode_with_pdfium
        pim = _decode_with_pdfium(img)
        if pim is None:
            raise
    if pim.mode not in ("RGB", "L", "CMYK"):
        pim = pim.convert("RGB")
    pim = pim.resize(size, Image.LANCZOS)
    cs = {"RGB": Name.DeviceRGB, "L": Name.DeviceGray, "CMYK": Name.DeviceCMYK}[pim.mode]
    if lossy or was_jpeg:
        buf = io.BytesIO()
        pim.save(buf, "JPEG", quality=int(quality), optimize=True)
        return buf.getvalue(), Name.DCTDecode, cs, pim.mode
    return zlib.compress(pim.tobytes(), 9), Name.FlateDecode, cs, pim.mode


def rewrite_images(doc, dpi_threshold=None, dpi_target=0, quality=0, lossy=True, lossless=True, bitonal=True,
                   color=True, gray=True, set_to_gray=False, options=None, **_ignored) -> int:
    """Resample pictures shown above dpi_threshold down to dpi_target. Returns how many were changed."""
    from PIL import Image  # noqa: F401 - fail early and clearly without Pillow
    pdf = doc._editable().pdf
    target = float(dpi_target or 150)
    threshold = float(dpi_threshold or target + 30)
    q = int(quality or 75)
    changed = 0
    for objgen, (sw, sh) in _uses(pdf).items():
        if sw <= 0 or sh <= 0:
            continue
        img = pdf.get_object(objgen)
        if img.get("/ImageMask") or int(img.get("/BitsPerComponent", 8)) < 8:
            continue
        w, h = int(img.get("/Width", 0)), int(img.get("/Height", 0))
        dpi = min(w / (sw / 72.0), h / (sh / 72.0))       # at its largest use: no use drops below the target
        if dpi <= threshold:
            continue
        k = target / dpi
        size = (max(1, round(w * k)), max(1, round(h * k)))
        was_jpeg = "/DCTDecode" in str(img.get("/Filter", ""))
        if (was_jpeg and not lossy) or (not was_jpeg and not lossless and not lossy):
            continue
        try:
            data, filt, cs, mode = _resample(img, size, lossy and (color or gray), q, was_jpeg)
        except Exception:                                 # noqa: BLE001 - a picture Pillow can't read stays
            continue
        smask = img.get("/SMask")
        img.write(data, filter=filt)
        for key in ("/DecodeParms", "/Decode"):
            if key in img:
                del img[key]
        img.Width, img.Height, img.ColorSpace, img.BitsPerComponent = size[0], size[1], cs, 8
        if smask is not None and isinstance(smask, pikepdf.Stream):
            try:
                from PIL import Image
                try:
                    m = pikepdf.PdfImage(smask).as_pil_image(apply_mask=False)
                except Exception:                        # noqa: BLE001
                    from .redact import _decode_with_pdfium
                    m = _decode_with_pdfium(smask)
                m = m.convert("L").resize(size, Image.LANCZOS)
                smask.write(zlib.compress(m.tobytes(), 9), filter=Name.FlateDecode)
                for key in ("/DecodeParms", "/Decode", "/Matte"):
                    if key in smask:
                        del smask[key]
                smask.Width, smask.Height = size
                smask.ColorSpace, smask.BitsPerComponent = Name.DeviceGray, 8
            except Exception:                             # noqa: BLE001 - keep the old mask (PDF viewers rescale it)
                pass
        changed += 1
    if changed:
        doc._edited()
    return changed
