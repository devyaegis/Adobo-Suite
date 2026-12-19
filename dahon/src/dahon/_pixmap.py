"""Pixmap: a drawn page."""
from __future__ import annotations

import builtins


class Pixmap:
    """A drawn page: `samples` (RGB, or RGBA with straight alpha), width, height, stride, n (3 or 4), and
    x, y: where it sits on the whole-page image (non-zero for a clip). Like PyMuPDF's Pixmap, for those parts."""

    def __init__(self, width, height, stride, n, samples, x=0, y=0, alpha=False):
        self.width, self.height, self.stride, self.n = width, height, stride, n
        self.samples, self.x, self.y, self.alpha = samples, x, y, bool(alpha)
        self.premultiplied = False                     # PyMuPDF's are; Dahon's alpha is straight

    w = property(lambda s: s.width)
    h = property(lambda s: s.height)
    irect = property(lambda s: (s.x, s.y, s.x + s.width, s.y + s.height))
    samples_mv = property(lambda s: memoryview(s.samples))

    def pixel(self, x: int, y: int) -> tuple:
        o = y * self.stride + x * self.n
        return tuple(self.samples[o:o + self.n])

    def tobytes(self, output: str = "png") -> bytes:
        """The image as a PNG (the only format Dahon writes)."""
        import struct
        import zlib
        if output.lower() != "png":
            raise ValueError("Dahon writes PNG only")
        row = self.width * self.n
        raw = b"".join(b"\x00" + self.samples[y * self.stride:y * self.stride + row] for y in range(self.height))

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        head = struct.pack(">IIBBBBB", self.width, self.height, 8, 6 if self.alpha else 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")

    def save(self, path: str, output: str = "png"):
        with builtins.open(path, "wb") as f:
            f.write(self.tobytes(output))

    def __repr__(self):
        return f"Pixmap({self.width} x {self.height}, {'RGBA' if self.alpha else 'RGB'})"
