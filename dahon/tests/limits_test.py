"""Size limits for zip documents (CBZ, EPUB) and pictures: zip bombs and gigapixel pictures are refused with a clear
error, quickly and without filling the memory; ordinary books and comics still open.
Run from the suite folder:  python dahon/tests/limits_test.py
"""
import io
import os
import struct
import sys
import time
import tracemalloc
import zipfile
import zlib

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "dahon", "src"))
from PIL import Image  # noqa: E402

import dahon  # noqa: E402
from dahon import _limits  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def refused(data, filetype, words):
    """Opening fails with FileDataError naming the limit; returns (refused?, seconds, peak MB)."""
    tracemalloc.start()
    t0 = time.perf_counter()
    try:
        dahon.open(stream=data, filetype=filetype)
        ok, msg = False, "opened"
    except dahon.FileDataError as e:
        msg = str(e)
        ok = all(w in msg for w in words)
    except Exception as e:  # noqa: BLE001
        ok, msg = False, f"{type(e).__name__}: {e}"
    peak = tracemalloc.get_traced_memory()[1] / 1e6
    tracemalloc.stop()
    print("     ", msg)
    return ok, time.perf_counter() - t0, peak


def zipped(entries, method=zipfile.ZIP_DEFLATED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as z:
        for name, data in entries:
            z.writestr(name, data)
    return buf.getvalue()


def png(size=(300, 200)):
    buf = io.BytesIO()
    Image.new("RGB", size, "teal").save(buf, "PNG")
    return buf.getvalue()


def huge_png(w, h):
    """A PNG header claiming w x h pixels (with a little data): what a picture bomb looks like to a reader."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0" * 1024)) + chunk(b"IEND", b""))


# ---- a real zip bomb: one 300 MB page that packs to a few hundred KB
bomb = zipped([("001.png", b"\0" * (300 * 1024 * 1024))])
check(len(bomb) < 2_000_000, f"the bomb is small packed ({len(bomb) // 1024} KB)")
ok, s, peak = refused(bomb, "cbz", ["allowed", "001.png"])
check(ok, "CBZ with a 300 MB entry is refused, naming the entry and the limit")
check(s < 3.0 and peak < 50, f"refused before unpacking ({s:.2f} s, peak {peak:.0f} MB)")

# many entries: the total is capped (claimed, and really unpacked)
old = _limits.MAX_TOTAL_BYTES
_limits.MAX_TOTAL_BYTES = 4 * 1024 * 1024
many = zipped([(f"{i:03}.png", b"\0" * (1024 * 1024)) for i in range(8)])
ok, _s, _p = refused(many, "cbz", ["unpacks to", "allowed"])
check(ok, "a zip whose entries add up past the total is refused")
cached = _limits.SafeZip(zipped([(f"{i}.bin", b"\0" * (1024 * 1024)) for i in range(3)]))
for _ in range(10):
    for i in range(3):
        cached.read(f"{i}.bin")                      # small entries read again come from memory: a book reusing
check(cached.used == 3 * 1024 * 1024, "re-reading a small entry unpacks it only once")   # a picture is fine
_limits.CACHE_MAX_BYTES, old_cache = 0, _limits.CACHE_MAX_BYTES
z = _limits.SafeZip(zipped([(f"{i}.bin", b"\0" * (1024 * 1024)) for i in range(3)]))
try:
    for _ in range(3):
        for i in range(3):
            z.read(f"{i}.bin")                   # re-reading counts too: no unpacking without end
    check(False, "the total counts every byte unpacked")
except dahon.FileDataError:
    check(True, "the total counts every byte unpacked")
_limits.CACHE_MAX_BYTES = old_cache
_limits.MAX_TOTAL_BYTES = old

# ---- picture bombs: 400 megapixels in a few bytes
giga = huge_png(20000, 20000)
ok, s, peak = refused(zipped([("001.png", png()), ("002.png", giga)]), "cbz", ["002.png", "megapixels", "allowed"])
check(ok and s < 3.0, f"CBZ with a 400-megapixel page is refused ({s:.2f} s)")
ok, s, _p = refused(giga, "png", ["megapixels"])
check(ok, "a 400-megapixel picture file is refused")

OPF = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Bomb</dc:title><dc:identifier id="id">x</dc:identifier>
</metadata><manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>
<item id="p" href="big.png" media-type="image/png"/></manifest><spine><itemref idref="c1"/></spine></package>"""
CONTAINER = """<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""


def epub(picture):
    page = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>A picture:</p><img src="big.png"/></body></html>'
    return zipped([("mimetype", "application/epub+zip"), ("META-INF/container.xml", CONTAINER),
                   ("OEBPS/content.opf", OPF), ("OEBPS/c1.xhtml", page), ("OEBPS/big.png", picture)])


ok, s, _p = refused(epub(giga), "epub", ["big.png", "megapixels", "allowed"])
check(ok, "EPUB with a 400-megapixel picture is refused")
ok, s, peak = refused(epub(b"\0" * (300 * 1024 * 1024)), "epub", ["allowed"])
check(ok and peak < 50, f"EPUB with a 300 MB entry is refused (peak {peak:.0f} MB)")

# ---- ordinary files are unaffected
with dahon.open(stream=epub(png()), filetype="epub") as d:
    check(d.page_count >= 1 and "A picture" in d[0].get_text(), "an ordinary EPUB still opens")
with dahon.open(stream=zipped([("001.png", png()), ("002.png", png((200, 300)))]), filetype="cbz") as d:
    check(d.page_count == 2, "an ordinary CBZ still opens")

print("\nlimits_test:", "ALL OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
