"""Size limits for documents that are zip files (CBZ comics, EPUB books) and the pictures in them, so a small
hostile file (a "zip bomb", or a picture that claims to be gigapixels) is refused with a clear error instead of
filling the memory."""
from __future__ import annotations

import io
import zipfile

MAX_ENTRY_BYTES = 200 * 1024 * 1024      # one file in the zip, unpacked
MAX_TOTAL_BYTES = 1024 * 1024 * 1024     # everything unpacked from one zip
MAX_PIXELS = 200_000_000                 # one picture (200 megapixels: a 14000 x 14000 scan)
_CHUNK = 1024 * 1024


def _error(msg: str):
    from . import FileDataError
    return FileDataError(msg)


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.0f} MB"


class SafeZip:
    """zipfile.ZipFile for untrusted data: read() refuses an entry over MAX_ENTRY_BYTES unpacked, and the file as a
    whole over MAX_TOTAL_BYTES (counting what is really unpacked, not only what the zip claims)."""

    def __init__(self, data: bytes):
        self.zip = zipfile.ZipFile(io.BytesIO(data))      # BadZipFile is the caller's to handle
        claimed = sum(i.file_size for i in self.zip.infolist())
        if claimed > MAX_TOTAL_BYTES:
            raise _error(f"this file unpacks to {_mb(claimed)}, more than the {_mb(MAX_TOTAL_BYTES)} allowed "
                         "(it may be a zip bomb)")
        self.used = 0
        self._cache: dict[str, bytes] = {}

    def namelist(self) -> list[str]:
        return self.zip.namelist()

    def read(self, name: str) -> bytes:
        if name in self._cache:                          # a picture used on many pages unpacks once
            return self._cache[name]
        info = self.zip.getinfo(name)
        if info.file_size > MAX_ENTRY_BYTES:
            raise _error(f"{name} unpacks to {_mb(info.file_size)}, more than the {_mb(MAX_ENTRY_BYTES)} allowed "
                         "for one file")
        buf = bytearray()
        with self.zip.open(info) as f:                   # the claimed size can lie: count what comes out
            while True:
                chunk = f.read(_CHUNK)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > MAX_ENTRY_BYTES:
                    raise _error(f"{name} unpacks to more than the {_mb(MAX_ENTRY_BYTES)} allowed for one file "
                                 "(it may be a zip bomb)")
                if self.used + len(buf) > MAX_TOTAL_BYTES:
                    raise _error(f"this file unpacks to more than the {_mb(MAX_TOTAL_BYTES)} allowed "
                                 "(it may be a zip bomb)")
        self.used += len(buf)                            # big entries read again count again: no endless unpacking
        data = bytes(buf)
        if len(data) <= CACHE_MAX_BYTES:
            self._cache[name] = data
        return data


CACHE_MAX_BYTES = 16 * 1024 * 1024     # entries up to this size are kept after the first read


def check_picture(data: bytes, name: str = "a picture") -> None:
    """Refuse a picture with more than MAX_PIXELS pixels (read from its header: nothing is decoded)."""
    try:
        from PIL import Image
    except ImportError:
        return
    old = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = None                        # our limit decides here (Pillow's own is lower)
    try:
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
    except Exception:  # noqa: BLE001 - not a picture Pillow knows: whoever uses it reports that
        return
    finally:
        Image.MAX_IMAGE_PIXELS = old
    if w * h > MAX_PIXELS:
        raise _error(f"{name} is {w} x {h} pixels ({w * h / 1e6:.0f} megapixels), more than the "
                     f"{MAX_PIXELS / 1e6:.0f} megapixels allowed")
