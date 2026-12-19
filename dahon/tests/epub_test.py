"""dahon.epub: EPUB books as PDF (laid out by Dahon) and as Markdown, on books made here (EPUB 3 with a nav, EPUB 2
with an NCX, the book's own obfuscated font). PyMuPDF only reads the PDFs back, independently.
Run from the suite folder:  python dahon/tests/epub_test.py
"""
import hashlib
import io
import os
import re
import sys
import tempfile
import zipfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "dahon", "src"))
import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402

import dahon  # noqa: E402
import dahon.epub as ep  # noqa: E402
from dahon.markdown import to_markdown  # noqa: E402

T = tempfile.mkdtemp()
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def png(color, size=(400, 200)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


CSS = """
@font-face { font-family: "BookFace"; src: url(../fonts/book.ttf); }
.it { font-style: italic }
.strong { font-weight: 700 }
.chapter-title { font-size: 1.8em; font-weight: bold; text-align: center; margin-top: 2em }
.hidden { display: none }
.newpage { page-break-before: always }
.bookface { font-family: "BookFace", serif }
p { margin: 0; text-indent: 1.5em; text-align: justify }
p.first { text-indent: 0 }
blockquote p { text-indent: 0 }
/* combinators are left out, so this must not make every paragraph tiny */
div.note p { font-size: 0.2em }
"""

LONG = ("Systems thinking is a discipline for seeing wholes. It is a framework for seeing interrelationships "
        "rather than things, for seeing patterns of change rather than static snapshots. ") * 6


def chapter(title, body):
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>{title}</title><link rel="stylesheet" type="text/css" href="../css/book.css"/></head>
<body>{body}</body></html>""".encode()


CH1 = chapter("One", f"""
<div class="chapter-title" id="top1">Chapter One</div>
<p class="first">Opening words with <span class="it">slanted words</span> and <b>heavy words</b> and a
note<sup><a href="ch2.xhtml#n1" id="r1">1</a></sup>, plus a <a href="https://example.org/page">web link</a>.</p>
<p>{LONG}</p>
<p>Soft&#173;hyphen&#173;ated and a&#160;non-breaking space; Greek: αβγ δέλτα.</p>
<p class="hidden">SECRETWORD should never show.</p>
<ul><li>apple item</li><li><p>banana in a paragraph</p></li>
  <li>cherry item<ol><li>first nested</li><li>second nested</li></ol></li></ul>
<blockquote><p>A quoted line of wisdom.</p></blockquote>
<table><tr><th>Stock</th><th>Flow</th></tr><tr><td>Water</td><td>Rain</td></tr></table>
<p class="first">Line one<br/>Line two after a break.</p>
<pre>code  keeps   its spaces</pre>
<img src="../images/pic.png" alt="A red picture"/>
<h2 class="newpage" id="sec">A Section Heading</h2>
<p class="first bookface">Written in the book's own font: Quiet Brown Foxes.</p>
<div class="note"><p>Note-sized but readable text.</p></div>
""")

CH2 = chapter("Two", """
<h1 id="ch2top">Chapter Two</h1>
<p class="first">Second chapter text, far from the first.</p>
<p id="n1" class="first">1. The note the first chapter points to.</p>
""")

COVER = chapter("Cover", '<div><svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                'viewBox="0 0 400 600"><image width="400" height="600" xlink:href="../images/cover.png"/></svg></div>')

NAV = b"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body>
<nav epub:type="toc"><ol>
<li><a href="text/ch1.xhtml">Chapter One</a><ol><li><a href="text/ch1.xhtml#sec">A Section Heading</a></li></ol></li>
<li><a href="text/ch2.xhtml">Chapter Two</a></li>
</ol></nav></body></html>"""

NCX = b"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><navMap>
<navPoint id="a" playOrder="1"><navLabel><text>Chapter One</text></navLabel><content src="text/ch1.xhtml"/>
  <navPoint id="b" playOrder="2"><navLabel><text>A Section Heading</text></navLabel>
  <content src="text/ch1.xhtml#sec"/></navPoint></navPoint>
<navPoint id="c" playOrder="3"><navLabel><text>Chapter Two</text></navLabel><content src="text/ch2.xhtml"/></navPoint>
</navMap></ncx>"""

UID = "urn:uuid:12345678-1234-1234-1234-123456789abc"


def font_file():
    """An installed TrueType font, to be the book's own (obfuscated as the EPUB spec describes)."""
    from dahon.sysfonts import index
    for want in ("georgia.ttf", "DejaVuSerif.ttf", "times.ttf", "LiberationSerif-Regular.ttf", "arial.ttf",
                 "DejaVuSans.ttf"):
        for e in index():
            if os.path.basename(e[0]).lower() == want.lower():
                return e[0]
    return next((e[0] for e in index() if e[0].lower().endswith(".ttf") and not e[4]), None)


def make_epub(version: int) -> bytes:
    font = font_file()
    raw = open(font, "rb").read() if font else None
    buf = io.BytesIO()
    z = zipfile.ZipFile(buf, "w")
    z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
    z.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""")
    nav_item = '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>' \
        if version == 3 else '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    z.writestr("OEBPS/content.opf", f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="{version}.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>The Test Book</dc:title><dc:creator>Ada Writer</dc:creator><dc:language>en</dc:language>
<dc:identifier id="uid">{UID}</dc:identifier></metadata>
<manifest>{nav_item}
<item id="cover" href="text/cover.xhtml" media-type="application/xhtml+xml"/>
<item id="c1" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>
<item id="c2" href="text/ch2.xhtml" media-type="application/xhtml+xml"/>
<item id="css" href="css/book.css" media-type="text/css"/>
<item id="pic" href="images/pic.png" media-type="image/png"/>
<item id="cov" href="images/cover.png" media-type="image/png"/>
<item id="font" href="fonts/book.ttf" media-type="font/ttf"/>
</manifest>
<spine{' toc="ncx"' if version == 2 else ''}><itemref idref="cover"/><itemref idref="c1"/><itemref idref="c2"/></spine>
</package>""")
    if version == 3:
        z.writestr("OEBPS/nav.xhtml", NAV)
    else:
        z.writestr("OEBPS/toc.ncx", NCX)
    z.writestr("OEBPS/text/cover.xhtml", COVER)
    z.writestr("OEBPS/text/ch1.xhtml", CH1)
    z.writestr("OEBPS/text/ch2.xhtml", CH2)
    z.writestr("OEBPS/css/book.css", CSS)
    z.writestr("OEBPS/images/pic.png", png((220, 30, 30)))
    z.writestr("OEBPS/images/cover.png", png((30, 60, 160), (400, 600)))
    if raw:
        key = hashlib.sha1(re.sub(r"\s", "", UID).encode()).digest()
        z.writestr("OEBPS/fonts/book.ttf", bytes(b ^ key[i % 20] for i, b in enumerate(raw[:1040])) + raw[1040:])
        z.writestr("META-INF/encryption.xml", """<?xml version="1.0"?>
<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#">
<enc:EncryptedData><enc:EncryptionMethod Algorithm="http://www.idpf.org/2008/embedding"/>
<enc:CipherData><enc:CipherReference URI="OEBPS/fonts/book.ttf"/></enc:CipherData></enc:EncryptedData>
</encryption>""")
    z.close()
    return buf.getvalue()


font_path = font_file()
from dahon.fonts import font_file as load_font  # noqa: E402
book_font = load_font(font_path).ps_name if font_path else None

for version in (3, 2):
    data = make_epub(version)
    tag = f"EPUB {version}"
    book = ep.Book(data)
    check(book.title == "The Test Book" and book.authors == ["Ada Writer"] and book.language == "en",
          f"{tag}: title, author, language")
    check([t[:2] for t in book.toc] == [(1, "Chapter One"), (2, "A Section Heading"), (1, "Chapter Two")]
          and book.toc[1][2] == "OEBPS/text/ch1.xhtml#sec", f"{tag}: contents from the {'nav' if version == 3 else 'NCX'}")
    if raw_ok := bool(font_path):
        check(book.font("OEBPS/fonts/book.ttf") == open(font_path, "rb").read(), f"{tag}: the book's font, unhidden")

    pdf = ep.to_pdf(data)
    path = os.path.join(T, f"book{version}.pdf")
    with open(path, "wb") as f:
        f.write(pdf)
    m = pymupdf.open(path)
    texts = [p.get_text() for p in m]
    flat = " ".join(" ".join(t.split()) for t in texts)
    check(m.metadata["title"] == "The Test Book" and m.metadata["author"] == "Ada Writer", f"{tag}: PDF metadata")
    check(len(m[0].get_images()) == 1 and not texts[0].strip(), f"{tag}: the cover is a page of its own")
    cover = m[0].get_image_rects(m[0].get_images()[0][0])[0]
    full_w, full_h = ep.PAGE_W - 2 * ep.MARGIN_X, ep.PAGE_H - ep.MARGIN_TOP - ep.MARGIN_BOTTOM
    check(cover.width > full_w - 1 or cover.height > full_h - 1,
          f"{tag}: the cover fills the page's text area ({cover.width:.0f} x {cover.height:.0f} pt)")
    ch1 = next(i for i, t in enumerate(texts) if "Chapter One" in t)
    ch2 = next(i for i, t in enumerate(texts) if "Chapter Two" in t and "Second chapter" in t)
    sec = next(i for i, t in enumerate(texts) if "A Section Heading" in t)
    check(ch1 == 1 and sec > ch1 and ch2 > sec, f"{tag}: chapters start pages (1, {sec}, {ch2})")
    check(texts[sec].lstrip().startswith("A Section Heading"), f"{tag}: page-break-before starts a page")
    check(m.get_toc() == [[1, "Chapter One", ch1 + 1], [2, "A Section Heading", sec + 1], [1, "Chapter Two", ch2 + 1]],
          f"{tag}: bookmarks {m.get_toc()}")
    order = [flat.find(w) for w in ("Opening words", "slanted words", "heavy words", "web link", "Systems thinking",
                                    "Softhyphenated", "αβγ δέλτα", "apple item", "banana in a paragraph",
                                    "first nested", "A quoted line", "Stock", "Water", "Line one", "Line two",
                                    "code keeps", "A Section Heading", "Quiet Brown Foxes", "Note-sized")]
    check(all(i >= 0 for i in order) and order == sorted(order), f"{tag}: all text, in order {order}")
    check("SECRETWORD" not in flat, f"{tag}: display:none is left out")
    check("­" not in flat and "Soft-" not in flat, f"{tag}: soft hyphens don't show")
    check(re.search(r"•\s*apple item", flat) and re.search(r"1\.\s*first nested", flat) and
          re.search(r"2\.\s*second nested", flat) and re.search(r"•\s*banana", flat),
          f"{tag}: list markers, nested numbering, an item's paragraph keeps its marker")

    spans = {s["text"].strip(): s for p in m for b in p.get_text("dict")["blocks"] for ln in b.get("lines", [])
             for s in ln["spans"]}
    span_of = lambda word: next((s for t, s in spans.items() if word in t), None)  # noqa: E731
    it, bd, body = span_of("slanted"), span_of("heavy"), span_of("Opening")
    check(it is not None and it["flags"] & 2 and not (body["flags"] & 2), f"{tag}: italic text in an italic font")
    check(bd is not None and (bd["flags"] & 16 or "bold" in bd["font"].lower()), f"{tag}: bold text in a bold font")
    note = next((s for p in m for b in p.get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"]
                 if s["text"].strip() == "1"), None)
    line = span_of("note")                              # the word the number follows, on the same line
    check(note is not None and note["origin"][1] < line["origin"][1] - 1 and note["size"] < line["size"],
          f"{tag}: a note number is raised and smaller")
    after = span_of(", plus a")
    check(after is not None and abs(after["origin"][1] - line["origin"][1]) < 0.01,
          f"{tag}: the text after it is back on the line")
    tiny = span_of("Note-sized")
    check(tiny is not None and tiny["size"] > 8, f"{tag}: rules with combinators are left out ({tiny and tiny['size']})")
    if book_font:
        fonts = {f[3] for f in m[sec].get_fonts()}
        check(any(book_font in f for f in fonts), f"{tag}: the book's own font is used ({book_font} in {sorted(fonts)})")

    links = [ln for p in m for ln in p.get_links()]
    goto = [ln for ln in links if ln["kind"] == pymupdf.LINK_GOTO]
    uri = [ln for ln in links if ln["kind"] == pymupdf.LINK_URI]
    check(any(ln["page"] == ch2 for ln in goto), f"{tag}: the note link goes to chapter two (page {ch2})")
    check([ln["uri"] for ln in uri] == ["https://example.org/page"], f"{tag}: the web link")
    check(sum(len(p.get_images()) for p in m) == 2, f"{tag}: both pictures are in")

    d = dahon.open(stream=data)
    check(not d.is_pdf and d.page_count == m.page_count and d.get_toc() == m.get_toc(),
          f"{tag}: dahon.open reads an EPUB as this PDF")

    imgs = os.path.join(T, f"img{version}")
    md = to_markdown(data, imgs, "img")
    expect = ["# The Test Book", "*Ada Writer*", "## Chapter One", "*slanted words*", "**heavy words**",
              "[web link](https://example.org/page)", "<sup>1</sup>", "Softhyphenated", "αβγ δέλτα",
              "- apple item\n- banana in a paragraph\n- cherry item\n  1. first nested\n  2. second nested",
              "> A quoted line of wisdom.", "| Stock | Flow |\n|---|---|\n| Water | Rain |",
              "Line one  \nLine two after a break.", "```\ncode  keeps   its spaces\n```",
              "![A red picture](img/pic.png)", "### A Section Heading", "## Chapter Two"]
    missing = [e for e in expect if e not in md]
    check(not missing, f"{tag}: Markdown has {len(expect) - len(missing)}/{len(expect)} expected parts {missing}")
    check(sorted(os.listdir(imgs)) == ["cover.png", "pic.png"], f"{tag}: pictures saved beside the Markdown")
    check("SECRETWORD" not in md, f"{tag}: Markdown leaves out display:none too")


def one(body, files=()):
    """A one-chapter EPUB 3 with this body (and extra files)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="c.opf"/></rootfiles>'
                                             '</container>')
        z.writestr("c.opf", '<package version="3.0"><metadata><dc:title>T</dc:title></metadata><manifest>'
                            '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest>'
                            '<spine><itemref idref="a"/></spine></package>')
        z.writestr("a.xhtml", f"<html><body>{body}</body></html>")
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


md = to_markdown(one("<p><b>foo<i>bar</i></b> and <b>bold </b>plain <i>it</i><b>bo</b></p>"))
check("**foo*bar***" in md and "**bold** plain" in md, f"emphasis markers nest and close cleanly: {md!r}")
md = to_markdown(one('<ol start="10"><li>ten<ol><li>inner</li></ol></li></ol>'
                     '<blockquote><ul><li>quoted item</li></ul></blockquote>'))
check("10. ten\n    1. inner" in md, f"a nested item starts under its parent's text: {md!r}")
check("> - quoted item" in md, "a list inside a quote keeps the quote")
pics = os.path.join(T, "spaced")
md = to_markdown(one('<img src="p.png" alt="x"/>', [("p.png", png((0, 0, 255)))]), pics, "my pics (1)")
check("![x](<my pics (1)/p.png>)" in md, f"an image link with spaces is kept whole: {md!r}")

words = " ".join(f"w{i}" for i in range(2500))
pdf = pymupdf.open(stream=ep.to_pdf(one(f'<table><tr><td>left</td><td>{words} LASTWORD</td></tr>'
                                        '<tr><td>after</td><td>row</td></tr></table>')), filetype="pdf")
alltext = "".join(p.get_text() for p in pdf)
check(pdf.page_count > 2 and "LASTWORD" in alltext and "after" in alltext,
      f"a table row longer than a page goes on over pages ({pdf.page_count} pages)")
check(all(w.y1 <= ep.PAGE_H for p in pdf for w in [pymupdf.Rect(b[:4]) for b in p.get_text("words")]),
      "and never runs off the page")

deep = "<blockquote>" * 40 + "<p>deep words here</p>" + "</blockquote>" * 40
pdf = pymupdf.open(stream=ep.to_pdf(one(deep)), filetype="pdf")
ws = pdf[0].get_text("words")
check(ws and all(w[2] <= ep.PAGE_W for w in ws), "a very deep indent still leaves room for the text")

pdf = pymupdf.open(stream=ep.to_pdf(one("<pre>a\n    four\n\tTab</pre>")), filetype="pdf")
xs = {w[4]: w[0] for w in pdf[0].get_text("words")}
check(xs["four"] > xs["a"] + 10 and abs(xs["Tab"] - xs["four"]) < 1, f"preformatted text keeps its indents: {xs}")

pdf = pymupdf.open(stream=ep.to_pdf(one('<p><a href="#gone">to the missing picture</a></p>'
                                        '<p style="page-break-before:always">next</p><img id="gone" src="nope.png"/>')),
                   filetype="pdf")
links = [lk for p in pdf for lk in p.get_links() if lk.get("kind") == pymupdf.LINK_GOTO]
check(links and links[0]["page"] == 1, f"a link to a picture that can't be drawn lands where it was: {links}")

pdf = dahon.open(stream=one("<div>" * 3000 + "deep" + "</div>" * 3000), filetype="epub")
check("deep" in pdf[0].get_text(), "very deep nesting still opens")

for body in ("<p>a&#151;b &#x93;q&#x94; &nbsp;&eacute;</p>", "<p>keep &foo; as written</p>",
             '<p title="two\nlines">x</p>', "<sup>the Tsar</sup> rules"):
    xml_tree = ep.parse_html(body)
    html_b = ep._TreeBuilder()
    html_b.feed(body)
    html_b.close()

    def tree(n):
        return n if isinstance(n, str) else (n.tag, sorted(n.attrs.items()), [tree(c) for c in n.children])
    check(tree(xml_tree) == tree(html_b.root), f"the fast parser reads {body!r} as html.parser does")
atom = ep._Atom("Tsar", ep._StdFace("helv"), 11.0, 3.85, None, True)   # a standard font: "( Tsar) Tj"
check(atom.make_ops(True)[0] == "( Tsar)" and ep._Atom("a(b)", ep._StdFace("helv"), 11.0, 0.0, None, False)
      .make_ops(False)[0] == "(a\\(b\\))", "a word that reads like an operator is still one string")

from dahon.sysfonts import find_covering  # noqa: E402

wide = "\U0001F624\U0001D465"                           # an emoji and a math letter: beyond U+FFFF
if find_covering(wide[0]) and find_covering(wide[1]):
    page = dahon.open(stream=ep.to_pdf(one(f"<p>mood {wide[0]} and x {wide[1]} here</p>")), filetype="pdf")[0]
    texts = [page.get_text("text"), page.get_text("dict"), [w[4] for w in page.get_text("words")]]
    flat = repr(texts)
    check(all(c in flat for c in wide) and not re.search("[\ud800-\udfff]", str(texts[0]) + "".join(
        s["text"] for b in texts[1]["blocks"] for ln in b["lines"] for s in ln["spans"])),
        "characters beyond U+FFFF read back whole (no UTF-16 halves)")
else:
    print("skip characters beyond U+FFFF: no installed font has them")

check(not ep.is_epub(b"%PDF-1.7") and ep.is_epub(make_epub(3)), "is_epub")
try:
    ep.Book(b"PK\x03\x04 broken")
    check(False, "a broken file is refused")
except ValueError:
    check(True, "a broken file is refused")

if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL DAHON EPUB TESTS PASSED")
