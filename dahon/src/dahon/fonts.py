"""Fonts for writing text onto pages: the 14 standard PDF fonts, and installed TrueType / OpenType fonts embedded in
the document (whole, as PyMuPDF's insert_text does, shared by every page that uses them).

An embedded font is a Type0 font with Identity-H encoding: two bytes per glyph, its widths (/W) and a ToUnicode map
growing as more characters are written, so the text copies, searches and selects as what was typed.
Also here: PyMuPDF's Font (measuring) and TextWriter (many words in one go: Kulo's OCR text layer).
"""
from __future__ import annotations

import os
import re
import struct

import pikepdf
from pikepdf import Array, Dictionary, Name

from .edit import _f, _pdf_text, _rgb_ops, Geometry, text_width


# ------------------------------------------------------------------ reading a TrueType / OpenType file
class FontFile:
    """What Dahon needs from a .ttf / .otf / .ttc (its first face): glyph for each character, advance widths,
    metrics and names."""

    def __init__(self, path: str, data: bytes | None = None):
        self.path = path
        raw = data if data is not None else open(path, "rb").read()
        if raw[:4] == b"ttcf":                           # a collection: its first face, as a font of its own
            raw = _first_face(raw)
        self.data = raw
        self.tables = _tables(raw)
        head = self._t("head")
        self.upm = struct.unpack(">H", head[18:20])[0] or 1000
        self.bbox = struct.unpack(">hhhh", head[36:44])
        hhea = self._t("hhea")
        self.ascent, self.descent = struct.unpack(">hh", hhea[4:8])
        n_hm = struct.unpack(">H", hhea[34:36])[0]
        n_glyphs = struct.unpack(">H", self._t("maxp")[4:6])[0]
        hmtx = self._t("hmtx")
        adv = [struct.unpack(">H", hmtx[i * 4:i * 4 + 2])[0] for i in range(n_hm)]
        self.advances = adv + [adv[-1] if adv else 0] * max(0, n_glyphs - n_hm)
        self.cmap = _cmap(self._t("cmap"))
        self.cff = "CFF " in self.tables or "CFF2" in self.tables
        post = self.tables.get("post")
        self.italic_angle = struct.unpack(">i", post[4:8])[0] / 65536 if post else 0.0
        self.fixed = bool(struct.unpack(">I", post[12:16])[0]) if post else False
        os2 = self.tables.get("OS/2")
        self.weight = struct.unpack(">H", os2[4:6])[0] if os2 and len(os2) > 6 else 400
        self.cap_height = struct.unpack(">h", os2[88:90])[0] if os2 and len(os2) >= 90 else self.ascent
        self.serif = bool(os2 and len(os2) > 33 and os2[32] in range(1, 8))   # sFamilyClass: the serif classes
        self.ps_name = _ps_name(self.tables.get("name")) or os.path.splitext(os.path.basename(path))[0]
        self.ps_name = "".join(c for c in self.ps_name if 33 <= ord(c) <= 126 and c not in "()<>[]{}/%#") or "Font"

    def _t(self, tag):
        t = self.tables.get(tag)
        if t is None:
            raise ValueError(f"{os.path.basename(self.path)}: not a usable font (no {tag} table)")
        return t

    def glyph(self, ch: str) -> int:
        return self.cmap.get(ord(ch), 0)

    def char_of(self, gid: int) -> str:
        """The character a glyph is drawn for (the lowest one, if several), or "" for glyphs that stand for none."""
        rev = getattr(self, "_rev", None)
        if rev is None:
            rev = self._rev = {}
            for cp, g in sorted(self.cmap.items(), reverse=True):
                rev[g] = cp
        cp = rev.get(gid)
        return chr(cp) if cp is not None else ""

    # -- subsets: the same glyph numbers, outlines only for the glyphs used (TrueType outlines only)
    def _glyphs(self):
        if getattr(self, "_loca", None) is None:
            head = self.tables["head"]
            n = len(self.advances)
            loca = self.tables["loca"]
            if struct.unpack(">h", head[50:52])[0]:      # long offsets
                self._loca = list(struct.unpack(f">{n + 1}I", loca[:4 * (n + 1)]))
            else:
                self._loca = [v * 2 for v in struct.unpack(f">{n + 1}H", loca[:2 * (n + 1)])]
        return self._loca

    def _components(self, gid: int) -> list:
        loca, glyf = self._glyphs(), self.tables["glyf"]
        a, b = loca[gid], loca[gid + 1]
        if b - a < 10 or struct.unpack(">h", glyf[a:a + 2])[0] >= 0:
            return []
        out, p = [], a + 10
        while p + 4 <= b:
            flags, comp = struct.unpack(">HH", glyf[p:p + 4])
            out.append(comp)
            p += 4 + (4 if flags & 1 else 2)
            p += 8 if flags & 0x80 else 4 if flags & 0x40 else 2 if flags & 0x08 else 0
            if not flags & 0x20:
                break
        return out

    def subset(self, gids) -> bytes:
        """The font with outlines only for `gids` (and the parts composite glyphs are made of); glyph numbers
        unchanged, so the PDF's glyph codes stay valid. CFF fonts are returned whole."""
        if self.cff or "glyf" not in self.tables or "loca" not in self.tables:
            return self.data
        loca, glyf = self._glyphs(), self.tables["glyf"]
        keep, todo = {0}, list(gids)
        while todo:
            g = todo.pop()
            if g in keep or g >= len(loca) - 1:
                continue
            keep.add(g)
            todo += self._components(g)
        new_glyf, new_loca = bytearray(), []
        for g in range(len(loca) - 1):
            new_loca.append(len(new_glyf))
            if g in keep:
                new_glyf += glyf[loca[g]:loca[g + 1]]
                new_glyf += b"\0" * (-len(new_glyf) % 4)
        new_loca.append(len(new_glyf))
        head = bytearray(self.tables["head"])
        head[8:12] = b"\0\0\0\0"                          # checkSumAdjustment: worked out below
        head[50:52] = struct.pack(">h", 1)               # long loca offsets
        tables = {"head": bytes(head), "loca": struct.pack(f">{len(new_loca)}I", *new_loca),
                  "glyf": bytes(new_glyf)}
        for tag in ("hhea", "hmtx", "maxp", "cvt ", "fpgm", "prep", "OS/2", "name", "post"):
            if tag in self.tables:
                tables[tag] = self.tables[tag]
        if len(self.tables.get("cmap", b"")) < 65536:     # small enough to keep (helps other readers)
            tables["cmap"] = self.tables["cmap"]
        if "post" in tables:                              # glyph names aren't needed: version 3
            tables["post"] = b"\x00\x03\x00\x00" + tables["post"][4:32]
        out = _sfnt(tables)
        total = sum(struct.unpack(f">{len(out) // 4}I", out + b"\0" * (-len(out) % 4))) & 0xFFFFFFFF
        pos = out.index(b"head")                          # the directory entry, then the table itself
        off = struct.unpack(">I", out[pos + 8:pos + 12])[0]
        return out[:off + 8] + struct.pack(">I", (0xB1B0AFBA - total) & 0xFFFFFFFF) + out[off + 12:]

    def width(self, gid: int) -> float:
        """Advance of a glyph in 1/1000 of the size."""
        return self.advances[gid] * 1000.0 / self.upm if gid < len(self.advances) else 0.0

    def text_length(self, text: str, fontsize: float) -> float:
        cw = self.__dict__.get("_cw")
        if cw is None:
            cw = self._cw = {}                           # character -> width (1/1000 of the size)
        total = 0.0
        for c in text:
            w = cw.get(c)
            if w is None:
                w = cw[c] = self.width(self.glyph(c))
            total += w
        return total * fontsize / 1000.0


def _tables(raw: bytes, base: int = 0) -> dict:
    n = struct.unpack(">H", raw[base + 4:base + 6])[0]
    out = {}
    for i in range(n):
        tag, _sum, off, length = struct.unpack(">4sIII", raw[base + 12 + 16 * i:base + 28 + 16 * i])
        out[tag.decode("latin-1")] = raw[off:off + length]
    return out


def _sfnt(tables: dict) -> bytes:
    """A TrueType file from its tables (with their checksums)."""
    tags = sorted(tables)
    n = len(tags)
    es = max(k for k in range(16) if (1 << k) <= n)
    head = b"\x00\x01\x00\x00" + struct.pack(">HHHH", n, (1 << es) * 16, es, n * 16 - (1 << es) * 16)
    pos = 12 + 16 * n
    entries, body = b"", b""
    for t in tags:
        d = tables[t]
        padded = d + b"\0" * (-len(d) % 4)
        csum = sum(struct.unpack(f">{len(padded) // 4}I", padded)) & 0xFFFFFFFF if padded else 0
        entries += struct.pack(">4sIII", t.encode("latin-1"), csum, pos + len(body), len(d))
        body += padded
    return head + entries + body


def _first_face(raw: bytes) -> bytes:
    """Face 0 of a font collection, rebuilt as a standalone sfnt."""
    off0 = struct.unpack(">I", raw[12:16])[0]
    version = raw[off0:off0 + 4]
    tables = _tables(raw, off0)
    tags = sorted(tables)
    n = len(tags)
    es = max(k for k in range(16) if (1 << k) <= n)
    head = version + struct.pack(">HHHH", n, (1 << es) * 16, es, n * 16 - (1 << es) * 16)
    pos = 12 + 16 * n
    entries, body, size = [], [], 0                      # (joined once: collections run to tens of MB)
    for t in tags:
        d = tables[t]
        entries.append(struct.pack(">4sIII", t.encode("latin-1"), 0, pos + size, len(d)))
        body += [d, b"\0" * (-len(d) % 4)]
        size += len(d) + (-len(d) % 4)
    return b"".join([head] + entries + body)


def _cmap(t: bytes) -> dict:
    n = struct.unpack(">H", t[2:4])[0]
    subs = {}
    for i in range(n):
        pid, eid, off = struct.unpack(">HHI", t[4 + 8 * i:12 + 8 * i])
        subs[(pid, eid)] = off
    for key in ((3, 10), (0, 6), (0, 4), (3, 1), (0, 3), (0, 1), (0, 0), (3, 0)):
        if key in subs:
            m = _cmap_sub(t, subs[key])
            if m:
                return m
    return {}


def _cmap_sub(t: bytes, off: int) -> dict:
    fmt = struct.unpack(">H", t[off:off + 2])[0]
    out = {}
    if fmt == 4:
        seg2 = struct.unpack(">H", t[off + 6:off + 8])[0]
        n = seg2 // 2
        ends = struct.unpack(f">{n}H", t[off + 14:off + 14 + seg2])
        starts = struct.unpack(f">{n}H", t[off + 16 + seg2:off + 16 + 2 * seg2])
        deltas = struct.unpack(f">{n}h", t[off + 16 + 2 * seg2:off + 16 + 3 * seg2])
        ro_pos = off + 16 + 3 * seg2
        ranges = struct.unpack(f">{n}H", t[ro_pos:ro_pos + seg2])
        for i in range(n):
            for c in range(starts[i], ends[i] + 1):
                if c == 0xFFFF:
                    continue
                if ranges[i] == 0:
                    g = (c + deltas[i]) & 0xFFFF
                else:
                    p = ro_pos + 2 * i + ranges[i] + 2 * (c - starts[i])
                    g = struct.unpack(">H", t[p:p + 2])[0] if p + 2 <= len(t) else 0
                    if g:
                        g = (g + deltas[i]) & 0xFFFF
                if g:
                    out[c] = g
    elif fmt == 12:
        n = struct.unpack(">I", t[off + 12:off + 16])[0]
        for i in range(n):
            s, e, g = struct.unpack(">III", t[off + 16 + 12 * i:off + 28 + 12 * i])
            for c in range(s, min(e, s + 0x30000) + 1):
                out[c] = g + (c - s)
    elif fmt == 0:
        for c in range(256):
            g = t[off + 6 + c]
            if g:
                out[c] = g
    elif fmt == 6:
        first, count = struct.unpack(">HH", t[off + 6:off + 10])
        for i in range(count):
            g = struct.unpack(">H", t[off + 10 + 2 * i:off + 12 + 2 * i])[0]
            if g:
                out[first + i] = g
    return out


def _ps_name(t: bytes | None) -> str | None:
    if not t:
        return None
    count, strings = struct.unpack(">HH", t[2:6])
    best = None
    for i in range(count):
        pid, eid, lid, nid, length, off = struct.unpack(">HHHHHH", t[6 + 12 * i:18 + 12 * i])
        if nid != 6:
            continue
        s = t[strings + off:strings + off + length]
        try:
            name = s.decode("utf-16-be") if pid in (0, 3) else s.decode("latin-1")
        except UnicodeDecodeError:
            continue
        if pid == 3 or best is None:
            best = name
    return best


# ------------------------------------------------------------------ shaping (HarfBuzz, when uharfbuzz is installed)
# scripts whose letters change shape, join, reorder or stack: written as HarfBuzz lays them out (Thai and Lao fonts
# place their marks themselves, and readers keep their lines whole when they aren't repositioned, so they stay plain)
_COMPLEX = ((0x0300, 0x036F), (0x0591, 0x05FF), (0x0600, 0x06FF), (0x0700, 0x08FF), (0x0900, 0x0DFF),
            (0x0F00, 0x0FFF), (0x1000, 0x109F), (0x1780, 0x17FF), (0x1A00, 0x1AFF),
            (0x1CD0, 0x1CFF), (0x200C, 0x200F), (0xA8E0, 0xA8FF), (0xFB1D, 0xFDFF), (0xFE70, 0xFEFF))
_RTL = ((0x0590, 0x08FF), (0xFB1D, 0xFDFF), (0xFE70, 0xFEFF), (0x10800, 0x10FFF), (0x1E800, 0x1EFFF))


_COMPLEX_RE = re.compile("[" + "".join(f"\\U{lo:08X}-\\U{hi:08X}" for lo, hi in _COMPLEX) + "]")


def needs_shaping(text: str) -> bool:
    return _COMPLEX_RE.search(text) is not None


def _is_rtl(c: str) -> bool:
    o = ord(c)
    return not c.isdigit() and any(lo <= o <= hi for lo, hi in _RTL)    # (Arabic-Indic digits run left to right)


def _strong(c: str):
    if c.isdigit():
        return "E"                                       # a number: drawn left to right, but sides with RTL text
    if _is_rtl(c):
        return "R"
    return "L" if c.isalnum() else None


def visual_runs(text: str) -> list[tuple[str, bool]]:
    """A line split into runs of one direction, in the order they're drawn left to right: [(text, rtl)]. A line with
    right-to-left letters reads right to left; numbers run left to right; spaces and punctuation take the direction
    of the text on both sides when it agrees, else the line's (right to left) - a light take on the Unicode bidi rules
    (W/N1/N2), enough for a line of Arabic or Hebrew with numbers or Latin words in it."""
    if not any(_is_rtl(c) for c in text):
        return [(text, False)]
    kinds = [_strong(c) for c in text]
    side = ["R" if k == "E" else k for k in kinds]       # numbers count as right to left for the neutrals (N1)
    dirs, k, n = list(kinds), 0, len(text)
    while k < n:
        if kinds[k] is not None:
            k += 1
            continue
        e = k
        while e < n and kinds[e] is None:
            e += 1
        before = side[k - 1] if k else "R"
        after = side[e] if e < n else "R"
        for m in range(k, e):
            dirs[m] = before if before == after else "R"
        k = e
    runs, cur, cur_rtl = [], "", None
    for c, d in zip(text, dirs):
        rtl = d == "R"
        if cur and rtl != cur_rtl:
            runs.append((cur, cur_rtl))
            cur = ""
        cur += c
        cur_rtl = rtl
    if cur:
        runs.append((cur, cur_rtl))
    return list(reversed(runs))                          # base direction right to left


def shaper(ff):
    """HarfBuzz's font for a FontFile (cached), or None without uharfbuzz."""
    hbf = getattr(ff, "_hb", False)
    if hbf is False:
        try:
            import uharfbuzz as hb
            hbf = hb.Font(hb.Face(hb.Blob(ff.data)))
        except Exception:                                # noqa: BLE001 - not installed, or a font it can't read
            hbf = None
        ff._hb = hbf
    return hbf


def shape(ff, text: str, rtl: bool | None = None) -> list | None:
    """[(glyph, cluster text, x advance, x offset, y offset)] in font units, in drawing order, or None if shaping
    isn't available."""
    hbf = shaper(ff)
    if hbf is None:
        return None
    import uharfbuzz as hb
    buf = hb.Buffer()
    buf.add_codepoints([ord(c) for c in text])
    buf.guess_segment_properties()
    if rtl is not None:
        buf.direction = "rtl" if rtl else "ltr"
    hb.shape(hbf, buf, {})
    starts = sorted({i.cluster for i in buf.glyph_infos})
    end_of = {c: (starts[k + 1] if k + 1 < len(starts) else len(text)) for k, c in enumerate(starts)}
    out, seen = [], set()
    for i, p in zip(buf.glyph_infos, buf.glyph_positions):
        cl = text[i.cluster:end_of[i.cluster]]
        out.append((i.codepoint, cl if i.cluster not in seen else "", p.x_advance, p.x_offset, p.y_offset))
        seen.add(i.cluster)                              # (only a cluster's first glyph carries its text)
    return out


_FILES: dict = {}


def font_file(path: str) -> FontFile:
    key = os.path.abspath(path)
    f = _FILES.get(key)
    if f is None:
        f = _FILES[key] = FontFile(key)
    return f


# ------------------------------------------------------------------ embedding in a document
class Embedded:
    """A font file embedded in one document: its Type0 font object and the glyphs written with it so far."""

    def __init__(self, pdf, ff: FontFile):
        self.pdf, self.ff = pdf, ff
        self.used: dict[int, str] = {}                  # glyph -> the text it stands for
        self.defer = False        # True while a writer lays out much text: finish() then updates the font once
        self.subsetting = not ff.cff and "glyf" in ff.tables
        import random
        import string
        tag = "".join(random.choice(string.ascii_uppercase) for _ in range(6))
        name = (tag + "+" if self.subsetting else "") + ff.ps_name    # a subset's name, as the PDF spec asks
        data = ff.subset([]) if self.subsetting else ff.data
        stream = pikepdf.Stream(pdf, data)
        if ff.cff:
            stream.Subtype = Name.OpenType
        else:
            stream.Length1 = len(data)
        self.stream = stream
        k = 1000.0 / ff.upm
        flags = 32 | (1 if ff.fixed else 0) | (2 if ff.serif else 0) | (64 if ff.italic_angle else 0)
        desc = Dictionary(Type=Name.FontDescriptor, FontName=Name("/" + name), Flags=flags,
                          FontBBox=Array([round(v * k) for v in ff.bbox]), ItalicAngle=round(ff.italic_angle, 2),
                          Ascent=round(ff.ascent * k), Descent=round(ff.descent * k),
                          CapHeight=round(ff.cap_height * k), StemV=140 if ff.weight >= 600 else 80)
        self.stream = pdf.make_indirect(stream)
        desc["/FontFile3" if ff.cff else "/FontFile2"] = self.stream
        cid = Dictionary(Type=Name.Font, Subtype=Name.CIDFontType0 if ff.cff else Name.CIDFontType2,
                         BaseFont=Name("/" + name),
                         CIDSystemInfo=Dictionary(Registry=pikepdf.String("Adobe"),
                                                  Ordering=pikepdf.String("Identity"), Supplement=0),
                         FontDescriptor=pdf.make_indirect(desc), DW=1000, W=Array([]))
        if not ff.cff:
            cid.CIDToGIDMap = Name.Identity
        self.cid = pdf.make_indirect(cid)
        self.tounicode = pdf.make_indirect(pikepdf.Stream(pdf, b""))
        self.font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type0,
                                                 BaseFont=Name("/" + name), Encoding=Name("/Identity-H"),
                                                 DescendantFonts=Array([self.cid]), ToUnicode=self.tounicode))

    def _shaped(self, text: str):
        """The line laid out by HarfBuzz: ([(glyph, cluster text, x, y offset)] in drawing order, x in font units;
        the line's width), or None when plain glyphs do. Right-to-left text is written in drawing order, glyph by
        glyph, as other PDF writers do: readers (PDFium, MuPDF) turn such lines back into reading order."""
        if not needs_shaping(text):
            return None
        runs = visual_runs(text)                         # drawing order, left to right
        placed, pen = [], 0.0
        for run, rtl in runs:
            g = shape(self.ff, run, rtl)
            if g is None:
                return None
            here = []
            for gid, cl, xadv, xoff, yoff in g:
                here.append((gid, cl, pen + xoff, yoff))
                pen += xadv
            placed.append(here)
        return [g for run in placed for g in run], pen

    def measure(self, text: str, size: float) -> float:
        """Width of a line in points, as it will be drawn."""
        shaped = self._shaped(text)
        if shaped is None:
            return self.ff.text_length(text, size)
        return shaped[1] * size / self.ff.upm

    def show(self, text: str, size: float) -> str:
        """The operators that draw a line (current text matrix, this font at `size`): "<...> Tj", or for text that
        needs shaping, positioned glyphs with its real text attached (ActualText) for copying and searching."""
        shaped = self._shaped(text)
        if shaped is None:
            return self.encode(text) + " Tj"
        glyphs = shaped[0]
        upm = float(self.ff.upm)
        new = False
        for g, cl, *_ in glyphs:
            if g not in self.used:
                # what each glyph stands for: its own character when it has one (so plain lines that use the glyph
                # later read right), else - a ligature or conjunct form - its cluster's text on the cluster's first
                # glyph; the line's ActualText carries the exact words for left-to-right text
                self.used[g] = self.ff.char_of(g) or cl
                new = True
        if new and not self.defer:
            self._update()
        parts, arr, rise = [], [], 0.0
        cur = 0.0                                        # font units: where PDF would draw the next glyph
        for g, _cl, want, yoff in glyphs:
            if abs(want - cur) > 0.5:
                arr.append(_f(-(want - cur) * 1000.0 / upm))
                cur = want
            r = yoff * size / upm
            if abs(r - rise) > 1e-3:                     # a mark raised or lowered: a new piece with its own rise
                if arr:
                    parts.append("[" + " ".join(arr) + "] TJ")
                    arr = []
                parts.append(f"{_f(r)} Ts")
                rise = r
            arr.append(f"<{g:04X}>")
            cur += self.ff.advances[g] if g < len(self.ff.advances) else 0
        if arr:
            parts.append("[" + " ".join(arr) + "] TJ")
        if rise:
            parts.append("0 Ts")
        if any(_is_rtl(c) for c in text):
            # (no ActualText here: PDFium would read it and then turn the line round once more)
            return " ".join(parts)
        actual = "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"
        return f"/Span <</ActualText {actual}>> BDC " + " ".join(parts) + " EMC"

    def encode(self, text: str) -> str:
        """`text` as a hex string of glyph numbers, remembering each glyph's width and meaning."""
        cmap, used, new = self.ff.cmap, self.used, False
        gids = [cmap.get(ord(ch), 0) for ch in text]
        seen = self.__dict__.setdefault("_seen", set())  # characters whose glyphs are recorded already
        if not seen.issuperset(text):
            for g, ch in zip(gids, text):
                if g not in used:
                    used[g] = ch
                    new = True
            seen.update(text)
        if new and not self.defer:
            self._update()
        return "<" + struct.pack(f">{len(gids)}H", *gids).hex().upper() + ">"

    def finish(self):
        """After deferred writing: the font's glyphs, widths and text meanings for everything written."""
        self.defer = False
        self._update()

    def _update(self):
        gids = sorted(self.used)
        if self.subsetting:                              # outlines for the glyphs used so far
            data = self.ff.subset(gids)
            self.stream.write(data)
            self.stream.Length1 = len(data)
        w = Array()
        for g in gids:
            w.append(g)
            w.append(Array([round(self.ff.width(g), 1)]))
        self.cid.W = w
        lines = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
                 "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
                 "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
                 "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange"]
        pairs = [(g, self.used[g]) for g in gids if g and self.used[g]]
        for i in range(0, len(pairs), 100):
            chunk = pairs[i:i + 100]
            lines.append(f"{len(chunk)} beginbfchar")
            lines += [f"<{g:04X}> <{ch.encode('utf-16-be').hex().upper()}>" for g, ch in chunk]
            lines.append("endbfchar")
        lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
        self.tounicode.write("\n".join(lines).encode("ascii"))


def embedded(doc, path: str) -> Embedded:
    ed = doc._editable()
    reg = getattr(ed, "_fonts", None)
    if reg is None:
        reg = ed._fonts = {}
    key = os.path.abspath(path)
    e = reg.get(key)
    if e is None:
        e = reg[key] = Embedded(ed.pdf, font_file(key))
    return e


# ------------------------------------------------------------------ PyMuPDF's Font and TextWriter
class Font:
    """Font(fontname="helv") for a standard font, or Font(fontfile=path): measuring, and writing with TextWriter."""

    def __init__(self, fontname: str | None = None, fontfile: str | None = None, **_ignored):
        from .pages import METRICS, font_of
        self.file = font_file(fontfile) if fontfile else None
        if self.file:
            ff = self.file
            self.name = ff.ps_name
            self.ascender, self.descender = ff.ascent / ff.upm, ff.descent / ff.upm
            self.is_bold = ff.weight >= 600
            self.is_italic = bool(ff.italic_angle)
        else:
            self.short, self.name = font_of(fontname or "helv")
            self.ascender, self.descender = METRICS[self.name]
            self.is_bold = "Bold" in self.name
            self.is_italic = "Italic" in self.name or "Oblique" in self.name

    def text_length(self, text: str, fontsize: float = 11, **_ignored) -> float:
        if self.file:
            return self.file.text_length(text, fontsize)
        return text_width(text, self.name, fontsize)

    def has_glyph(self, c: int, **_ignored) -> int:
        if self.file:
            return self.file.cmap.get(c, 0)
        return 1 if c < 256 or chr(c).encode("cp1252", errors="ignore") else 0

    def __repr__(self):
        return f"Font('{self.name}')"


class TextWriter:
    """Words collected with append(), then written onto a page in one go with write_text()."""

    def __init__(self, page_rect=None, opacity: float = 1, color=None):
        self.items: list[tuple] = []
        self.opacity, self.color = opacity, color

    def append(self, pos, text, font=None, fontsize=11, **_ignored):
        from . import Point, Rect
        font = font or Font("helv")
        p = Point(pos)
        self.items.append((p, text, font, float(fontsize)))
        w = font.text_length(text, fontsize)
        return Rect(p.x, p.y - fontsize * font.ascender, p.x + w, p.y - fontsize * font.descender), Point(p.x + w, p.y)

    def write_text(self, page, color=None, opacity: float = -1, overlay: bool = True, render_mode: int = 0,
                   **_ignored):
        from .pages import _add, _gs_name, _font_ref
        if not self.items:
            return
        g = Geometry(page._edit_obj())
        op = self.opacity if opacity is None or opacity < 0 else opacity
        gs = _gs_name(page, op, op) if op < 1 else None
        ops = [f"/{gs} gs" if gs else "", "BT", f"{int(render_mode)} Tr", _rgb_ops(color or self.color or (0, 0, 0),
                                                                                   False)]
        names: dict = {}
        from .sysfonts import find_covering, standard_ok
        for p, text, font, size in self.items:
            if not font.file and not standard_ok(text):  # another script: an installed font that has it
                path = find_covering(text, font.is_bold)
                if path:
                    font = Font(fontfile=path)
            if font.file:
                e = embedded(page.parent, font.file.path)
                name = names.get(id(e)) or _resource_font(page, e)
                names[id(e)] = name
                shown = e.show(text, size)
            else:
                name = names.get(font.name)
                if name is None:
                    name = names[font.name] = _font_ref(page, font.short)[0]
                shown = _pdf_text(text) + " Tj"
            x, y = g.pdf(p.x, p.y)
            ops.append(f"/{name} {_f(size)} Tf 1 0 0 1 {_f(x)} {_f(y)} Tm {shown}")
        ops.append("ET")
        _add(page, "\n".join(o for o in ops if o), overlay)


def _resource_font(page, e: Embedded) -> str:
    from .pages import _resource
    obj = page._edit_obj()
    res = obj.get("/Resources")
    fonts = res.get("/Font") if res is not None else None
    if fonts is not None:                                # already on this page
        for k in fonts.keys():
            v = fonts[k]
            if v.is_indirect and v.objgen == e.font.objgen:
                return k[1:]
    prefix = "F" + format(abs(hash(e.ff.path)) & 0xFFFFFF, "x")
    return _resource(obj, "Font", prefix, e.font)


def get_fonts(page, full: bool = False) -> list:
    """The page's fonts, PyMuPDF's way: (xref, ext, type, basefont, name, encoding[, referencer])."""
    obj = page._edit_obj()
    res = obj.get("/Resources")
    fonts = res.get("/Font") if res is not None else None
    out = []
    for k in (fonts.keys() if fonts is not None else []):
        f = fonts[k]
        xref = f.objgen[0] if f.is_indirect else 0
        sub = str(f.get("/Subtype", ""))[1:]
        base = str(f.get("/BaseFont", ""))[1:]
        enc = f.get("/Encoding")
        enc = str(enc)[1:] if isinstance(enc, Name) else ""
        ext = "n/a"
        desc = f.get("/FontDescriptor")
        if sub == "Type0":
            kids = f.get("/DescendantFonts")
            if kids is not None and len(kids):
                desc = kids[0].get("/FontDescriptor")
        if desc is not None:
            ext = "ttf" if "/FontFile2" in desc else "cff" if "/FontFile3" in desc else "pfa" if "/FontFile" in desc \
                else "n/a"
        row = (xref, ext, sub, base, k[1:], enc)
        out.append(row + (0,) if full else row)
    return out
