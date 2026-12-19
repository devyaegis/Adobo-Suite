"""EPUB books: read them (details, chapters, contents, styles, pictures, the book's own fonts) and turn them into a
PDF laid out by Dahon (with bookmarks and links, so Kulo can read and annotate it) or into Markdown.

    python -m dahon.epub book.epub [--pdf out.pdf] [--md out.md [--images DIR]]

Only the standard library and Dahon's own text writing: no PyMuPDF. The layout is a book's: a 6 x 9 inch page,
each chapter on a new page, the book's styles for what they say about text (italic, bold, sizes, alignment,
indents, margins, page breaks); the rest of CSS (colours, floats, positioning) is left out.
"""
from __future__ import annotations

import hashlib
import io
import os
import posixpath
import re
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote, urldefrag

# ------------------------------------------------------------------ a tolerant (X)HTML tree


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: dict, parent=None):
        self.tag, self.attrs, self.children, self.parent = tag, attrs, [], parent

    def iter(self):
        """This node and every element inside it, in document order (without recursion: deep markup is fine)."""
        stack = [self]
        while stack:
            n = stack.pop()
            yield n
            stack.extend(c for c in reversed(n.children) if isinstance(c, Node))

    def text(self) -> str:
        out, stack = [], [self]
        while stack:
            n = stack.pop()
            if isinstance(n, str):
                out.append(n)
            else:
                stack.extend(reversed(n.children))
        return "".join(out)

    def find(self, tag: str):
        return next((n for n in self.iter() if n.tag == tag), None)


P_CLOSERS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "dl", "table", "blockquote", "pre",
             "section", "article", "aside", "header", "footer", "figure", "hr", "address", "nav", "main"}
VOID = {"br", "img", "hr", "meta", "link", "input", "col", "area", "base", "wbr", "source", "image", "param",
        "embed", "track"}


def _bare(name: str) -> str:
    return name.rsplit(":", 1)[-1].lower()


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {})
        self.cur = self.root

    def _implied_ends(self, tag: str):
        """End tags HTML leaves out, as browsers supply them: a block closes an open <p>, a new <li> the last one
        (in the same list), a new cell or row the last one (in the same table). Keeps unclosed markup shallow."""
        def close_to(stop_at, wanted):
            n = self.cur
            while n is not None and n.tag not in stop_at:
                if n.tag in wanted:
                    self.cur = n.parent
                    return
                n = n.parent
        if tag in P_CLOSERS:
            close_to({"#root", "body", "div", "td", "th", "li", "blockquote", "section", "article", "aside"}, {"p"})
        if tag == "li":
            close_to({"ul", "ol", "#root", "body"}, {"li"})
        elif tag in ("dt", "dd"):
            close_to({"dl", "#root", "body"}, {"dt", "dd"})
        elif tag in ("td", "th"):
            close_to({"tr", "table", "#root"}, {"td", "th"})
        elif tag == "tr":
            close_to({"table", "#root"}, {"tr"})

    def handle_starttag(self, tag, attrs):
        self._implied_ends(_bare(tag))
        node = Node(_bare(tag), {k.lower(): (v or "") for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        if node.tag not in VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        node = Node(_bare(tag), {k.lower(): (v or "") for k, v in attrs}, self.cur)
        self.cur.children.append(node)

    def handle_endtag(self, tag):
        tag = _bare(tag)
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:      # close it (and anything left open inside it)
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append(data)


def parse_html(data: bytes | str) -> Node:
    if isinstance(data, bytes):
        m = re.search(rb'encoding=["\']([\w-]+)', data[:200])
        enc = m.group(1).decode() if m else "utf-8"
        try:
            data = data.decode(enc)
        except (LookupError, UnicodeDecodeError):
            data = data.decode("utf-8", "replace")
    if "\r" in data:                                     # line ends as XML and browsers read them
        data = data.replace("\r\n", "\n").replace("\r", "\n")
    root = _parse_xml(data)                              # XHTML, as EPUB chapters are: the fast C parser
    if root is not None:
        return root
    b = _TreeBuilder()                                   # anything else (tag soup) as HTML
    b.feed(data)
    b.close()
    return b.root


_XML_DECL = re.compile(r"^﻿?\s*<\?xml[^>]*\?>")
_ENTITY = re.compile(r"&(#[0-9]+|#[xX][0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]*);")
_XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}


def _entity(m) -> str:
    """A reference as html.parser reads it, written as XML's numeric ones: named HTML entities (expat knows only
    XML's five), and numbers as HTML takes them (&#151; is the Windows "—", not a control character). One it
    doesn't know is left: _parse_xml then hands the file to html.parser, which keeps it as written."""
    name = m.group(1)
    if name in _XML_ENTITIES:
        return m.group(0)
    import html
    ch = html.unescape(m.group(0))
    if ch == m.group(0):
        return ch
    return "".join(f"&#{ord(c)};" for c in ch)


def _parse_xml(text: str):
    """The chapter read by expat, its events fed to the same tree builder the HTML parser feeds (so the tree is
    the one html.parser would give); None when it isn't well-formed XML."""
    from xml.parsers import expat
    b = _TreeBuilder.__new__(_TreeBuilder)               # (only the tree-building half: no HTMLParser state)
    b.root = b.cur = Node("#root", {})
    p = expat.ParserCreate()
    p.buffer_text = True
    p.ordered_attributes = True
    pending = []                                         # a start tag not yet known to be <x/>

    def flush():
        if pending:
            tag, attrs, _at = pending.pop()
            b.handle_starttag(tag, attrs)

    def start(tag, attrs):
        flush()
        pending.append((tag.lower(), [(attrs[i].lower(), attrs[i + 1]) for i in range(0, len(attrs), 2)],
                        p.CurrentByteIndex))

    def end(tag):
        if pending and pending[-1][2] == p.CurrentByteIndex:              # <x/>: one tag
            tag2, attrs, _at = pending.pop()
            b.handle_startendtag(tag2, attrs)
            return
        flush()
        b.handle_endtag(tag.lower())

    def data(s):
        flush()
        b.handle_data(s)

    def other(*_a):                                      # comments, processing instructions: text ends there
        flush()

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, data
    p.CommentHandler = p.ProcessingInstructionHandler = other
    xml = _ENTITY.sub(_entity, _XML_DECL.sub("", text, count=1))
    if any(m.group(1)[0] != "#" and m.group(1) not in _XML_ENTITIES for m in _ENTITY.finditer(xml)):
        return None                                      # an unknown entity: expat might drop it silently
    if "\n" in xml and re.search(r"<[^>]*=\s*(\"[^\"]*\n|'[^']*\n)", xml):
        return None                                      # a line break inside an attribute: expat makes it a space
    try:
        p.Parse(xml.encode("utf-8"), True)
    except expat.ExpatError:
        return None
    flush()
    return b.root


def _attr(node, name):
    """An attribute by its name without a namespace prefix (xlink:href -> href)."""
    for k, v in node.attrs.items():
        if k == name or k.endswith(":" + name):
            return v
    return None


# ------------------------------------------------------------------ the book


class Book:
    """An EPUB (2 or 3): its details, the chapters in reading order, the table of contents and its files."""

    def __init__(self, data: bytes):
        from ._limits import SafeZip
        try:
            self.zip = SafeZip(data)                     # refuses zip bombs (see _limits)
        except zipfile.BadZipFile:
            raise ValueError("not an EPUB (not a zip file)") from None
        self._names = {n: n for n in self.zip.namelist()}
        self._lower = {n.lower(): n for n in self.zip.namelist()}
        container = self.read("META-INF/container.xml")
        if container is None:
            raise ValueError("not an EPUB (no META-INF/container.xml)")
        rootfile = parse_html(container).find("rootfile")
        if rootfile is None or not rootfile.attrs.get("full-path"):
            raise ValueError("not an EPUB (no package document)")
        self.opf = unquote(rootfile.attrs["full-path"])
        opf = parse_html(self.read(self.opf) or b"")
        base = posixpath.dirname(self.opf)

        meta = opf.find("metadata") or Node("metadata", {})
        first = lambda tag: next((n.text().strip() for n in meta.iter() if n.tag == tag and n.text().strip()), "")  # noqa: E731
        self.title = first("title")
        self.authors = [n.text().strip() for n in meta.iter() if n.tag == "creator" and n.text().strip()]
        self.language = first("language")
        uid_id = (opf.find("package") or Node("p", {})).attrs.get("unique-identifier", "")
        self.identifiers = [n.text().strip() for n in meta.iter() if n.tag == "identifier" and n.text().strip()]
        self.uid = next((n.text().strip() for n in meta.iter() if n.tag == "identifier"
                         and (n.attrs.get("id") == uid_id or not uid_id)), "")

        self.manifest = {}                               # id -> (path in the zip, media type, properties)
        for n in opf.iter():
            if n.tag == "item" and n.attrs.get("href"):
                path = posixpath.normpath(posixpath.join(base, unquote(n.attrs["href"])))
                self.manifest[n.attrs.get("id", path)] = (path, n.attrs.get("media-type", ""),
                                                          n.attrs.get("properties", ""))
        spine = opf.find("spine") or Node("spine", {})
        self.spine = [self.manifest[r.attrs["idref"]][0] for r in spine.iter()
                      if r.tag == "itemref" and r.attrs.get("idref") in self.manifest
                      and self.path(self.manifest[r.attrs["idref"]][0]) is not None]
        self.toc = self._nav() or self._ncx(spine.attrs.get("toc"))
        self._keys = self._font_keys()

    # -- files
    def path(self, name: str) -> str | None:
        """The zip's own name for a path (exact, else ignoring case), or None."""
        return self._names.get(name) or self._lower.get(name.lower())

    def read(self, name: str) -> bytes | None:
        p = self.path(name)
        return self.zip.read(p) if p else None

    # -- table of contents: [(level from 1, title, target "path#fragment")]
    def _nav(self):
        nav_path = next((p for p, _t, props in self.manifest.values() if "nav" in props.split()), None)
        if not nav_path:
            return []
        root = parse_html(self.read(nav_path) or b"")
        navs = [n for n in root.iter() if n.tag == "nav"]
        nav = next((n for n in navs if "toc" in (_attr(n, "type") or "").split()), navs[0] if navs else None)
        if nav is None:
            return []
        out, base = [], posixpath.dirname(nav_path)

        def walk(ol, level):
            for li in (c for c in ol.children if isinstance(c, Node) and c.tag == "li"):
                a = _first_label(li)
                if a is not None:
                    title = " ".join(a.text().split())
                    href = a.attrs.get("href")
                    if title:
                        out.append((level, title, _resolve(base, href) if href else None))
                sub = next((c for c in li.children if isinstance(c, Node) and c.tag == "ol"), None)
                if sub is not None:
                    walk(sub, level + 1)

        ol = nav.find("ol")
        if ol is not None:
            walk(ol, 1)
        return out

    def _ncx(self, toc_id):
        path = self.manifest.get(toc_id, (None,))[0] if toc_id else None
        path = path or next((p for p, t, _ in self.manifest.values() if t == "application/x-dtbncx+xml"), None)
        if not path or self.read(path) is None:
            return []
        root = parse_html(self.read(path))
        nav_map = root.find("navmap")
        out, base = [], posixpath.dirname(path)

        def walk(node, level):
            for p in (c for c in node.children if isinstance(c, Node) and c.tag == "navpoint"):
                label = p.find("text")
                content = p.find("content")
                title = " ".join(label.text().split()) if label is not None else ""
                if title:
                    src = content.attrs.get("src") if content is not None else None
                    out.append((level, title, _resolve(base, src) if src else None))
                walk(p, level + 1)

        if nav_map is not None:
            walk(nav_map, 1)
        return out

    # -- the book's own fonts (some books hide them, as the EPUB spec allows: font obfuscation)
    def _font_keys(self) -> dict:
        enc = self.read("META-INF/encryption.xml")
        if not enc:
            return {}
        keys = {}
        root = parse_html(enc)
        for data in (n for n in root.iter() if n.tag == "encrypteddata"):
            method = next((m.attrs.get("algorithm", "") for m in data.iter() if m.tag == "encryptionmethod"), "")
            ref = next((r.attrs.get("uri", "") for r in data.iter() if r.tag == "cipherreference"), "")
            if not ref:
                continue
            ident = re.sub(r"[\x20\x09\x0d\x0a]", "", self.uid)
            if method == "http://www.idpf.org/2008/embedding":
                keys[unquote(ref)] = (hashlib.sha1(ident.encode()).digest(), 1040)
            elif method == "http://ns.adobe.com/pdf/enc#RC":
                # the key is the book's UUID (often not its unique-identifier): the first identifier that is one
                for cand in [self.uid] + self.identifiers:
                    hexid = re.sub(r"[^0-9a-fA-F]", "", re.sub(r"^\s*(urn:)?uuid:", "", cand, flags=re.I))
                    if len(hexid) == 32:
                        keys[unquote(ref)] = (bytes.fromhex(hexid), 1024)
                        break
        return keys

    def font(self, path: str) -> bytes | None:
        data = self.read(path)
        if data is None:
            return None
        key = self._keys.get(path) or self._keys.get(self.path(path) or "")
        if key:
            k, n = key
            head = bytes(b ^ k[i % len(k)] for i, b in enumerate(data[:n]))
            data = head + data[n:]
        return data


def _first_label(li):
    """A contents entry's own link or label: the first <a> or <span> in it, not looking into its sublist."""
    stack = [c for c in reversed(li.children) if isinstance(c, Node)]
    while stack:
        n = stack.pop()
        if n.tag in ("a", "span"):
            return n
        if n.tag not in ("ol", "ul"):
            stack.extend(c for c in reversed(n.children) if isinstance(c, Node))
    return None


def _resolve(base: str, href: str, here: str | None = None) -> str:
    """An href in the file `here` (in the folder `base`) as "path#fragment" in the zip (fragment kept when there is
    one); "#id" alone means the file itself."""
    url, frag = urldefrag(href.strip())
    if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):      # a web address (or mailto:): left as it is
        return href.strip()
    path = posixpath.normpath(posixpath.join(base, unquote(url))) if url else (here or base)
    return path + ("#" + frag if frag else "")


# ------------------------------------------------------------------ styles


INHERITED = ("italic", "bold", "size", "family", "align", "indent", "transform", "pre", "smallcaps")
BLOCK_TAGS = {"address", "article", "aside", "blockquote", "body", "center", "dd", "details", "div", "dl", "dt",
              "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
              "hgroup", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table", "tr", "ul", "caption",
              "summary", "html"}
HIDDEN = {"head", "script", "style", "title", "template", "meta", "link", "noscript"}
HEADINGS = {"h1": 2.0, "h2": 1.5, "h3": 1.17, "h4": 1.0, "h5": 0.83, "h6": 0.75}
UA = {                                                   # a browser's own styles, the parts that matter here
    "b": {"bold": True}, "strong": {"bold": True}, "th": {"bold": True},
    "i": {"italic": True}, "em": {"italic": True}, "cite": {"italic": True}, "var": {"italic": True},
    "dfn": {"italic": True}, "address": {"italic": True},
    "code": {"family": "monospace"}, "kbd": {"family": "monospace"}, "samp": {"family": "monospace"},
    "tt": {"family": "monospace"}, "pre": {"family": "monospace", "pre": True, "mt": 1.0, "mb": 1.0},
    "sup": {"valign": "super", "rel": 0.75}, "sub": {"valign": "sub", "rel": 0.75},
    "small": {"rel": 0.85}, "big": {"rel": 1.2},
    "p": {"mt": 1.0, "mb": 1.0}, "blockquote": {"ml": 2.0, "mt": 1.0, "mb": 1.0},
    "ul": {"ml": 1.6, "mt": 0.5, "mb": 0.5}, "ol": {"ml": 1.6, "mt": 0.5, "mb": 0.5},
    "dd": {"ml": 2.0}, "dt": {"bold": True}, "figure": {"mt": 1.0, "mb": 1.0},
    "center": {"align": "center"}, "caption": {"align": "center"}, "figcaption": {"align": "center"},
    "hr": {"mt": 0.5, "mb": 0.5},
}
for _h, _s in HEADINGS.items():
    UA[_h] = {"bold": True, "rel": _s, "mt": 0.83, "mb": 0.6, "keep": True}
SIZE_WORDS = {"xx-small": 0.6, "x-small": 0.75, "small": 0.89, "medium": 1.0, "large": 1.2, "x-large": 1.5,
              "xx-large": 2.0}


NUMBER = r"^(-?(?:\d+(?:\.\d*)?|\.\d+))\s*(em|rem|ex|%|px|pt|pc|in|cm|mm)?$"


def _length(v: str, em: float = 1.0) -> float | None:
    """A CSS length in ems (of the element's own font size, `em`)."""
    v = v.strip().lower()
    m = re.match(NUMBER, v)
    if not m:
        return 0.0 if v in ("0", "auto") else None
    n = float(m.group(1))
    unit = m.group(2) or ("px" if n else "em")
    return {"em": n, "rem": n / em, "ex": n / 2, "%": n / 100, "px": n / 16 / em, "pt": n / 12 / em,
            "pc": n / em, "in": n * 6 / em, "cm": n * 6 / 2.54 / em, "mm": n * 0.6 / 2.54 / em}[unit]


class Styles:
    """The rules of a chapter's style sheets that this layout uses, by simple selectors (tag, .class, #id)."""

    SIMPLE = re.compile(r"^([a-z][a-z0-9]*|\*)?((?:[.#][\w-]+)*)$", re.I)

    def __init__(self):
        self.rules = []                                  # (specificity, order, tag, id, classes, declarations)
        self.fonts = {}                                  # family (lower case) -> {(bold, italic): zip path}

    def add(self, css: str, base: str = ""):
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        css = re.sub(r"@(charset|import|namespace)\b[^;{]*;", "", css, flags=re.I)   # statements, no block
        i = 0
        while i < len(css):
            j = css.find("{", i)
            if j < 0:
                break
            head = css[i:j].strip()
            depth, k = 1, j + 1
            while k < len(css) and depth:
                depth += {"{": 1, "}": -1}.get(css[k], 0)
                k += 1
            body = css[j + 1:k - 1]
            i = k
            if head.startswith("@media"):
                self.add(body, base)                     # screen or not: the rules inside count
            elif head.startswith("@font-face"):
                self._font_face(_decls(body), base)
            elif not head.startswith("@"):
                decls = _decls(body)
                for sel in head.split(","):
                    m = self.SIMPLE.match(sel.strip())
                    if not m or not sel.strip():
                        continue                         # combinators, pseudo-classes, attributes: left out
                    tag = (m.group(1) or "*").lower()
                    parts = re.findall(r"[.#][\w-]+", m.group(2) or "")
                    ids = [p[1:] for p in parts if p[0] == "#"]
                    classes = frozenset(p[1:] for p in parts if p[0] == ".")
                    spec = (len(ids), len(classes), 0 if tag == "*" else 1)
                    self.rules.append((spec, len(self.rules), tag, ids[0] if ids else None, classes, decls))
        self.rules.sort(key=lambda r: (r[0], r[1]))

    def extend(self, other: "Styles"):
        """Another sheet's rules after this one's (they come later, so they win ties)."""
        n = len(self.rules)
        self.rules += [(spec, n + order, *rest) for spec, order, *rest in other.rules]
        self.rules.sort(key=lambda r: (r[0], r[1]))
        for fam, faces in other.fonts.items():
            self.fonts.setdefault(fam, {}).update(faces)

    def _font_face(self, d: dict, base: str):
        fam = d.get("font-family", "").strip().strip("'\"").lower()
        m = re.search(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", d.get("src", ""))
        if not fam or not m:
            return
        bold = _is_bold(d.get("font-weight", "normal"))
        italic = d.get("font-style", "normal").strip().lower() in ("italic", "oblique")
        self.fonts.setdefault(fam, {})[(bold, italic)] = _resolve(base, m.group(1)).split("#")[0]

    def match(self, node: Node) -> dict:
        """The declarations for the element (callers only read them). Elements alike in tag, classes and (when
        some rule names it) id get the same ones, so they're worked out once."""
        attrs = node.attrs
        memo = self.__dict__.get("_memo")
        if memo is None or self._memo_n != len(self.rules):         # (new rules: start again)
            memo = self._memo = {}
            self._memo_n = len(self.rules)
            self._ids = {r[3] for r in self.rules if r[3] is not None}
        nid = attrs.get("id")
        key = (node.tag, attrs.get("class", ""), nid if nid in self._ids else None)
        out = memo.get(key)
        if out is None:
            classes = set(key[1].split())
            out = {}
            for _spec, _o, tag, rid, rcls, decls in self.rules:
                if (tag == "*" or tag == node.tag) and (rid is None or rid == nid) and rcls <= classes:
                    out.update(decls)
            memo[key] = out
        style = attrs.get("style")
        if style:
            out = dict(out)
            out.update(_decls(style))
        return out


def _decls(body: str) -> dict:
    """Declarations in order, so a later one wins; the margin shorthand sets its four sides where it stands."""
    out = {}
    for part in body.split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        k, v = k.strip().lower(), re.sub(r"\s*!important\s*$", "", v.strip(), flags=re.I)
        out[k] = v
        if k == "margin":                                # top right bottom left
            vals = v.split()
            if vals:
                t, r, b, lft = (vals * 4)[:4] if len(vals) == 1 else \
                    (vals[0], vals[1], vals[0], vals[1]) if len(vals) == 2 else \
                    (vals[0], vals[1], vals[2], vals[1]) if len(vals) == 3 else vals[:4]
                out.update({"margin-top": t, "margin-right": r, "margin-bottom": b, "margin-left": lft})
    return out


def _is_bold(v: str) -> bool:
    v = v.strip().lower()
    return v in ("bold", "bolder") or (v.isdigit() and int(v) >= 600)


def compute(node: Node, parent: dict, styles: Styles) -> dict:
    """The element's style: inherited parts from its parent, then the browser's defaults, then the book's CSS.
    (Worked out once for elements alike: the same tag and declarations under the same inherited style.)"""
    css = styles.match(node)
    key = None
    if not node.attrs.get("style"):                      # (then `css` is the sheet's own, kept, dict)
        key = (node.tag, id(css), tuple(parent[k] for k in INHERITED), parent.get("liststyle"))
        memo = styles.__dict__.setdefault("_computed", {})
        hit = memo.get(key)
        if hit is not None and hit[0] is css:
            return dict(hit[1])
    st = _compute(node, parent, css)
    if key is not None:
        memo[key] = (css, dict(st))
    return st


def _compute(node: Node, parent: dict, css: dict) -> dict:
    st = {k: parent[k] for k in INHERITED}
    st.update(display="block" if node.tag in BLOCK_TAGS else "inline", ml=0.0, mt=0.0, mb=0.0,
              brk=False, valign=None, keep=False, liststyle=parent.get("liststyle"))
    ua = UA.get(node.tag, {})
    for k, v in ua.items():
        if k == "rel":
            st["size"] = parent["size"] * v
        elif k not in ("keep",):
            st[k] = v
    st["keep"] = ua.get("keep", False)
    if not css:
        return st
    if "font-size" in css:
        v = css["font-size"].strip().lower()
        m = re.match(NUMBER, v)
        if v in SIZE_WORDS:
            st["size"] = SIZE_WORDS[v]
        elif v == "smaller":
            st["size"] = parent["size"] / 1.2
        elif v == "larger":
            st["size"] = parent["size"] * 1.2
        elif m:
            n, unit = float(m.group(1)), m.group(2) or "px"
            size = {"em": n * parent["size"], "%": n / 100 * parent["size"], "ex": n / 2 * parent["size"],
                    "rem": n, "px": n / 16, "pt": n / 12, "pc": n, "in": n * 6, "cm": n * 6 / 2.54,
                    "mm": n * 0.6 / 2.54}[unit]
            st["size"] = max(0.3, min(4.0, size))
    em = st["size"]
    fs = css.get("font-style", "").strip().lower()
    if fs:
        st["italic"] = fs in ("italic", "oblique")
    if "font-weight" in css:
        st["bold"] = _is_bold(css["font-weight"])
    if "font-family" in css:
        st["family"] = css["font-family"]
    if "font-variant" in css:
        st["smallcaps"] = "small-caps" in css["font-variant"].lower()
    if "text-align" in css:
        a = css["text-align"].strip().lower()
        st["align"] = {"start": "left", "end": "right"}.get(a, a)
    if "text-transform" in css:
        st["transform"] = css["text-transform"].strip().lower()
    if "white-space" in css:
        st["pre"] = css["white-space"].strip().lower() in ("pre", "pre-wrap", "pre-line", "break-spaces")
    if "text-indent" in css:
        n = _length(css["text-indent"], em)
        if n is not None:
            st["indent"] = n * em
    for k, key in (("margin-left", "ml"), ("margin-top", "mt"), ("margin-bottom", "mb")):
        if k in css:
            n = _length(css[k], em)
            if n is not None:
                st[key] = n
    if "padding-left" in css:
        n = _length(css["padding-left"], em)
        if n:
            st["ml"] += n
    d = css.get("display", "").strip().lower()
    if d:
        st["display"] = "none" if d == "none" else "inline" if d.startswith("inline") else \
            "list-item" if d == "list-item" else "block" if d in ("block", "flex", "grid", "table", "table-row",
                                                                  "table-cell", "flow-root") else st["display"]
    brk = (css.get("page-break-before", "") + css.get("break-before", "")).lower()
    st["brk"] = any(w in brk for w in ("always", "page", "left", "right", "recto", "verso"))
    va = css.get("vertical-align", "").strip().lower()
    if va in ("super", "sub"):
        st["valign"] = va
    if "list-style-type" in css or "list-style" in css:
        st["liststyle"] = (css.get("list-style-type") or css.get("list-style", "")).split()[0].lower() \
            if (css.get("list-style-type") or css.get("list-style", "")).split() else None
    return st


ROOT_STYLE = {"italic": False, "bold": False, "size": 1.0, "family": "", "align": "left", "indent": 0.0,
              "transform": "none", "pre": False, "smallcaps": False, "liststyle": None}


# ------------------------------------------------------------------ the book as blocks of styled text


class Run:
    __slots__ = ("text", "bold", "italic", "family", "size", "valign", "href")

    def __init__(self, text, st, href=None):
        self.text, self.href = text, href
        self.bold, self.italic, self.family = st["bold"], st["italic"], st["family"]
        self.size, self.valign = st["size"], st.get("valign_run")

    def same_look(self, o) -> bool:
        return (self.bold, self.italic, self.family, self.size, self.valign, self.href) == \
            (o.bold, o.italic, o.family, o.size, o.valign, o.href)


class Block:
    """A paragraph-like piece: kind "text" (runs), "image" (src), "hr", or "table" (rows of cells of runs)."""

    def __init__(self, kind, st=None, **kw):
        self.kind, self.anchors = kind, []
        st = st or ROOT_STYLE
        self.align, self.indent, self.size = st.get("align", "left"), st.get("indent", 0.0), st.get("size", 1.0)
        self.ml, self.mt, self.mb = 0.0, 0.0, 0.0
        self.brk, self.keep, self.pre = False, False, st.get("pre", False)
        self.tag, self.marker, self.depth, self.quote, self.list_kind = "", "", 0, 0, ""
        self.runs, self.src, self.alt, self.rows, self.chapter = [], None, "", [], False
        self.__dict__.update(kw)


class _Builder:
    """Walks a chapter's tree into blocks."""

    def __init__(self, book: Book, path: str, styles: Styles):
        self.book, self.path, self.base, self.styles = book, path, posixpath.dirname(path), styles
        self.blocks: list[Block] = []
        self.cur: Block | None = None
        self.pending: list[str] = [path]                 # anchors for the next block (the chapter's start)
        self.margin_ml = 0.0                             # left margin from enclosing blocks (ems of the body)
        self.depth = self.quote = 0
        self.lists: list[list] = []                      # [kind, counter]
        self.pending_brk = True
        self.pending_marker = None
        self.href = None

    # -- blocks
    def _open(self, st, tag):
        self._flush()
        b = Block("text", st, tag=tag, ml=self.margin_ml, depth=self.depth, quote=self.quote)
        b.anchors, self.pending = self.pending, []
        if self.pending_marker:                          # a list item whose text sits in a block inside it
            b.marker, b.list_kind = self.pending_marker
            self.pending_marker = None
        b.brk, self.pending_brk = st.get("brk", False) or self.pending_brk, False
        b.chapter = b.brk
        self.cur = b
        return b

    def _flush(self):
        b = self.cur
        self.cur = None
        if b is None:
            return
        if not b.pre:
            while b.runs and not b.runs[0].text.strip(" ") and b.runs[0].text != "\n":
                b.runs.pop(0)
            if b.runs:
                b.runs[0].text = b.runs[0].text.lstrip(" ")
            while b.runs and not b.runs[-1].text.strip():
                b.runs.pop()
            if b.runs:
                b.runs[-1].text = b.runs[-1].text.rstrip()
        if b.runs:
            self.blocks.append(b)
        else:                                            # nothing in it: its anchors, break, marker go on
            self.pending = b.anchors + self.pending
            self.pending_brk = self.pending_brk or b.brk
            if b.marker and not self.pending_marker:
                self.pending_marker = (b.marker, b.list_kind)

    def _add_block(self, b: Block):
        self._flush()
        b.anchors, self.pending = self.pending + b.anchors, []
        b.brk, self.pending_brk = b.brk or self.pending_brk, False
        b.chapter = b.brk
        self.blocks.append(b)

    def _text(self, text, st):
        text = text.replace("\xad", "").replace("\u200b", "").replace("\ufeff", "")
        if self.cur is None:                             # an anonymous block, styled like the text's block
            self._open(st.get("_block", st), "")
        if not st["pre"]:
            text = re.sub(r"[ \t\r\n\f]+", " ", text)
            if self.cur.runs and self.cur.runs[-1].text.endswith((" ", "\n")) and text.startswith(" "):
                text = text[1:]
            elif not self.cur.runs and text.startswith(" "):
                text = text[1:]
        if not text:
            return
        if st["transform"] == "uppercase":
            text = text.upper()
        elif st["transform"] == "lowercase":
            text = text.lower()
        elif st["transform"] == "capitalize":
            text = re.sub(r"\b(\w)", lambda m: m.group(1).upper(), text)
        r = Run(text, st, self.href)
        if self.cur.runs and self.cur.runs[-1].same_look(r):
            self.cur.runs[-1].text += text
        else:
            self.cur.runs.append(r)

    # -- the walk
    MAX_NEST = 120                                       # deeper than any real book: its text is set as is

    def walk(self, node: Node, st: dict):
        self.nest = getattr(self, "nest", 0) + 1
        try:
            for child in node.children:
                if isinstance(child, str):
                    if child.strip() or st["pre"] or (self.cur is not None and self.cur.runs):
                        self._text(child, st)
                elif self.nest > self.MAX_NEST:
                    if child.tag not in HIDDEN:
                        self._text(" " + child.text() + " ", st)
                else:
                    self.element(child, st)
        finally:
            self.nest -= 1

    def element(self, node: Node, parent_st: dict):
        tag = node.tag
        if tag in HIDDEN:
            return
        st = compute(node, parent_st, self.styles)
        if st["display"] == "none":
            return
        st["valign_run"] = st["valign"] or parent_st.get("valign_run")
        st["_block"] = parent_st.get("_block", parent_st)
        anchor = node.attrs.get("id") or (node.attrs.get("name") if tag == "a" else None)
        if anchor:
            target = self.path + "#" + anchor
            block_like = st["display"] in ("block", "list-item") or tag in ("li", "table", "img", "image", "hr")
            if self.cur is not None and self.cur.runs and not block_like:
                self.cur.anchors.append(target)          # a word inside the paragraph being read
            else:
                self.pending.append(target)              # the block it starts (laid out wherever that lands)
        if tag == "br":
            if self.cur is None:
                self._open(parent_st.get("_block", parent_st), "")
            self.cur.runs.append(Run("\n", parent_st, self.href))
            return
        if tag in ("img", "image"):
            src = _attr(node, "src") or _attr(node, "href")
            if src:
                b = Block("image", st, src=_resolve(self.base, src).split("#")[0], alt=node.attrs.get("alt", ""),
                          ml=self.margin_ml)
                b.brk = st["brk"]
                self._add_block(b)
            return
        if tag == "hr":
            b = Block("hr", st, ml=self.margin_ml, mt=st["mt"], mb=st["mb"])
            b.brk = st["brk"]
            self._add_block(b)
            return
        if tag == "table":
            self._table(node, st)
            return
        if tag == "svg":                                 # a cover drawn as SVG: only its picture
            for n in node.iter():
                if n.tag == "image":
                    self.element(n, st)
            return
        if tag == "a" and node.attrs.get("href"):
            old = self.href
            self.href = _resolve(self.base, node.attrs["href"], self.path)
            self.walk(node, st)
            self.href = old
            return
        if st["display"] in ("block", "list-item") or tag == "li":
            self._block_element(node, st, parent_st)
        else:
            self.walk(node, st)

    def _block_element(self, node, st, parent_st):
        tag = node.tag
        is_list = tag in ("ul", "ol")
        is_li = tag == "li" or st["display"] == "list-item"
        ml_add = st["ml"] * st["size"]
        self.margin_ml += ml_add
        if is_list:
            start = node.attrs.get("start", "1")
            self.lists.append([tag, int(start) if start.lstrip("-").isdigit() else 1, st.get("liststyle")])
            self.depth += 1
        if tag == "blockquote":
            self.quote += 1
        inner = dict(st)
        inner["_block"] = st
        b = self._open(st, tag)
        b.mt, b.mb, b.keep = st["mt"] * st["size"], st["mb"] * st["size"], st["keep"]
        if is_li:
            kind, n, ls = self.lists[-1] if self.lists else ("ul", 1, None)
            ls = st.get("liststyle") or ls
            if ls == "none":
                b.marker = ""
            elif kind == "ol" or ls in ("decimal", "lower-alpha", "upper-alpha", "lower-roman", "upper-roman"):
                b.marker = _counter(n, ls) + "."
                b.list_kind = "ol"
            else:
                b.marker = "•"
                b.list_kind = "ul"
            if self.lists:
                self.lists[-1][1] += 1
        self.walk(node, inner)
        self._flush()
        self.pending_marker = None                       # an item with nothing in it: no marker carried on
        if self.blocks:
            last = self.blocks[-1]
            last.mb = max(last.mb, st["mb"] * st["size"])
        if tag == "blockquote":
            self.quote -= 1
        if is_list:
            self.lists.pop()
            self.depth -= 1
        self.margin_ml -= ml_add

    def _table(self, node, st):
        """A table of its own rows (not a nested table's), its caption above it. A one-column table is only
        layout (some books put whole chapters in one): its cells are read as ordinary text."""
        kids = [c for c in node.children if isinstance(c, Node)]
        trs = [c for c in kids if c.tag == "tr"]
        for group in (c for c in kids if c.tag in ("thead", "tbody", "tfoot")):
            trs += [c for c in group.children if isinstance(c, Node) and c.tag == "tr"]
        caption = next((c for c in kids if c.tag == "caption"), None)
        cells_of = [[c for c in tr.children if isinstance(c, Node) and c.tag in ("td", "th")] for tr in trs]
        if caption is not None:
            self.element(caption, st)
        if max((len(c) for c in cells_of), default=0) <= 1:
            for tds in cells_of:
                for td in tds:
                    cst = compute(td, st, self.styles)
                    cst["valign_run"], cst["display"], cst["_block"] = None, "block", st
                    self._block_element(td, cst, st)
            return
        rows, anchors = [], []
        for tds in cells_of:
            cells = []
            for td in tds:
                sub = _Builder(self.book, self.path, self.styles)
                sub.pending, sub.pending_brk = [], False
                cst = compute(td, st, self.styles)
                cst["valign_run"], cst["display"] = None, "block"
                sub._block_element(td, cst, st)
                runs = []

                def add(more):
                    if runs and more:
                        runs.append(Run(" ", cst))
                    runs.extend(more)
                for blk in sub.blocks:
                    anchors.extend(blk.anchors)
                    if blk.kind == "text":
                        add(blk.runs)
                    elif blk.kind == "table":           # a table in a cell: its text, row by row
                        for row in blk.rows:
                            for c in row:
                                add(c)
                    elif blk.kind == "image" and blk.alt.strip():
                        add([Run(f"[{blk.alt.strip()}]", cst)])
                anchors.extend(sub.pending)
                cells.append(runs)
            if cells:
                rows.append(cells)
        if rows:
            b = Block("table", st, rows=rows, ml=self.margin_ml, mt=0.5, mb=0.5)
            b.anchors = anchors
            b.brk = st["brk"]
            self._add_block(b)


def _counter(n: int, style: str | None) -> str:
    if style in ("lower-alpha", "lower-latin", "upper-alpha", "upper-latin"):
        s, k = "", n
        while k > 0:
            k, r = divmod(k - 1, 26)
            s = chr(97 + r) + s
        return s.upper() if style.startswith("upper") else s
    if style in ("lower-roman", "upper-roman"):
        vals = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
                (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]
        s, k = "", n
        for v, r in vals:
            while k >= v:
                s, k = s + r, k - v
        return s.upper() if style.startswith("upper") else s
    return str(n)


def chapters(book: Book):
    """(path, blocks, styles) for each chapter in reading order."""
    sheets, combined = {}, {}
    for path in book.spine:
        root = parse_html(book.read(path))
        base = posixpath.dirname(path)
        parts = []                                       # the chapter's style sheets and <style>s, in order
        for n in root.iter():
            if n.tag == "link" and "stylesheet" in n.attrs.get("rel", "").lower() and n.attrs.get("href"):
                parts.append(("sheet", _resolve(base, n.attrs["href"]).split("#")[0]))
            elif n.tag == "style":
                parts.append(("style", base, n.text()))
        styles = combined.get(tuple(parts))
        if styles is None:                               # chapters styled alike share one (and what it has matched)
            styles = combined[tuple(parts)] = Styles()
            for part in parts:
                if part[0] == "style":
                    styles.add(part[2], part[1])
                    continue
                sheet = sheets.get(part[1])
                if sheet is None:                        # each style sheet is read once for the whole book
                    sheet = sheets[part[1]] = Styles()
                    css = book.read(part[1])
                    if css:
                        sheet.add(css.decode("utf-8", "replace"), posixpath.dirname(part[1]))
                styles.extend(sheet)
        body = root.find("body") or root
        b = _Builder(book, path, styles)
        st = compute(body, ROOT_STYLE, styles)
        st["valign_run"] = None
        html = root.find("html")
        if html is not None:                              # styles set on <html> reach the body too
            hs = compute(html, ROOT_STYLE, styles)
            for k in INHERITED:
                if hs[k] != ROOT_STYLE[k] and st[k] == ROOT_STYLE[k]:
                    st[k] = hs[k]
        st["_block"] = st
        b.walk(body, st)
        b._flush()
        if b.pending and b.blocks:                       # anchors at the very end: the last block
            b.blocks[-1].anchors += b.pending
        yield path, b.blocks, styles


# ------------------------------------------------------------------ Markdown


def _md_escape(text: str) -> str:
    return re.sub(r"([\\`*_\[\]])", r"\\\1", text)


def _md_runs(runs, external_only=True) -> str:
    merged = []                                          # runs that look the same in Markdown (size aside) join
    for r in runs:
        key = (r.bold, r.italic, "mono" in r.family.lower() or "courier" in r.family.lower(), r.valign, r.href)
        if merged and merged[-1][0] == key and r.text != "\n" and merged[-1][1].text != "\n":
            merged[-1][1].text += r.text
        else:
            c = Run(r.text, {"bold": r.bold, "italic": r.italic, "family": r.family, "size": r.size,
                             "valign_run": r.valign}, r.href)
            merged.append((key, c))
    runs = [c for _k, c in merged]
    if any(r.href for r in runs):                        # links: runs with the same address make one link
        return re.sub(r"[ \t]+\n", "  \n", _md_links(runs, external_only)).strip()
    out, opened, space = [], [], ""                      # open emphasis markers; a space not yet written

    def emphasis(want):
        """Close the markers not wanted (and any opened after them), then open the missing ones: a closing marker
        always follows text, an opening one always precedes it, and spaces stay outside both."""
        keep = 0
        while keep < len(opened) and opened[keep] in want:
            keep += 1
        out.extend(reversed(opened[keep:]))
        del opened[keep:]
        out.append(space)
        for m in ("**", "*"):
            if m in want and m not in opened:
                opened.append(m)
                out.append(m)

    def gap(space, ws):
        """The space to write between two pieces: a line break (from <br/>) wins over a plain space."""
        if "\n" in space or "\n" in ws:
            return "  \n"
        return space or (" " if ws else "")

    for r in runs:
        t = r.text
        if t == "\n":
            emphasis(())
            out.append("  \n")
            space = ""
            continue
        core = t.strip()
        if not core:
            space = gap(space, t)
            continue
        lead, trail = t[:len(t) - len(t.lstrip())], t[len(t.rstrip()):]
        space = gap(space, lead)
        mono = "mono" in r.family.lower() or "courier" in r.family.lower()
        if mono or r.valign == "super":
            emphasis(())
            s = "`" + core.replace("`", "'") + "`" if mono else _md_escape(core).replace("\n", "  \n")
            if r.valign == "super":
                s = "^" + s + "^" if not s.isdigit() else "<sup>" + s + "</sup>"
            out.append(s)
        else:
            emphasis(tuple(m for m, on in (("**", r.bold), ("*", r.italic)) if on))
            out.append(_md_escape(core).replace("\n", "  \n"))
        space = gap("", trail)
    space = ""
    emphasis(())
    text = "".join(out)
    return re.sub(r"[ \t]+\n", "  \n", text).strip()


def _md_links(runs, external_only):
    groups, cur = [], []
    for r in runs:
        if cur and cur[-1].href == r.href:
            cur.append(r)
        else:
            if cur:
                groups.append(cur)
            cur = [r]
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        inner = _md_runs([Run(r.text, {"bold": r.bold, "italic": r.italic, "family": r.family, "size": r.size,
                                       "valign_run": r.valign}) for r in g])
        href = g[0].href
        lead = " " if g[0].text[:1].isspace() else ""
        trail = " " if g[-1].text[-1:].isspace() else ""
        if href and re.match(r"^(https?|mailto|ftp):", href, re.I):
            out.append(f"{lead}[{inner}]({href}){trail}")
        else:
            out.append(lead + inner + trail)
    return "".join(out)


def _heading_level(b: Block) -> int:
    if b.tag in HEADINGS:
        return int(b.tag[1])
    text = "".join(r.text for r in b.runs).strip()
    if not text or len(text) > 120 or "\n" in text.strip():
        return 0
    size = max((r.size for r in b.runs if r.text.strip()), default=1.0)
    bold = all(r.bold for r in b.runs if r.text.strip())
    if size >= 1.7:
        return 1
    if size >= 1.35:
        return 2
    if size >= 1.15 and bold:
        return 3
    return 0


def to_markdown(data: bytes, images_dir: str | None = None, images_link: str | None = None) -> str:
    """The book as Markdown: its title and author, then each chapter (headings, paragraphs, emphasis, lists,
    quotes, tables, web links). With `images_dir` the pictures are saved there and linked (as `images_link`/name,
    default the folder's own name); otherwise each picture is mentioned by its description, if it has one."""
    book = Book(data)
    out = []
    if book.title:
        out.append("# " + book.title)
    if book.authors:
        out.append("*" + ", ".join(book.authors) + "*")
    saved = {}
    if images_dir:
        os.makedirs(images_dir, exist_ok=True)
    link = (images_link if images_link is not None else os.path.basename(os.path.normpath(images_dir or "")))
    cols: dict[int, int] = {}                            # where each list depth's text starts
    for _path, blocks, _styles in chapters(book):
        tight_prev = False
        for b in blocks:
            if b.kind == "hr":
                out.append("---")
                tight_prev = False
                continue
            if b.kind == "image":
                if images_dir:
                    name = saved.get(b.src)
                    if name is None:
                        pic = book.read(b.src)
                        if pic is None:
                            continue
                        name = re.sub(r"[^\w.-]", "_", posixpath.basename(b.src)) or "picture"
                        stem, ext = os.path.splitext(name)
                        k = 1
                        while name in saved.values():
                            k += 1
                            name = f"{stem}_{k}{ext}"
                        with open(os.path.join(images_dir, name), "wb") as f:
                            f.write(pic)
                        saved[b.src] = name
                    dest = ((link + "/") if link else "") + name
                    if re.search(r"[\s()<>]", dest):         # a destination Markdown would cut short
                        dest = "<" + dest.replace("<", "%3C").replace(">", "%3E") + ">"
                    out.append(f"![{_md_escape(b.alt)}]({dest})")
                elif b.alt.strip():
                    out.append(f"*[Picture: {_md_escape(b.alt.strip())}]*")
                tight_prev = False
                continue
            if b.kind == "table":
                def cell(runs, header):
                    if header:                           # a header row is bold already
                        runs = [Run(r.text, {"bold": False, "italic": r.italic, "family": r.family,
                                             "size": r.size, "valign_run": r.valign}, r.href) for r in runs]
                    return _md_runs(runs).replace("|", "\\|").replace("  \n", " ") or " "
                rows = [[cell(c, k == 0) for c in r] for k, r in enumerate(b.rows)]
                width = max(len(r) for r in rows)
                rows = [r + [" "] * (width - len(r)) for r in rows]
                lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
                lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
                out.append("\n".join(lines))
                tight_prev = False
                continue
            if b.pre:
                code = "".join(r.text for r in b.runs).strip("\n")
                out.append("```\n" + code + "\n```")
                tight_prev = False
                continue
            text = _md_runs(b.runs)
            if not text:
                continue
            level = _heading_level(b) if not b.marker else 0
            if level:
                plain = " ".join("".join(r.text for r in b.runs).split())
                out.append("#" * min(6, level + 1) + " " + _md_escape(plain))   # the book's title is "#"
                tight_prev = False
                continue
            if b.marker:
                # a nested item starts where its parent's text does (past "- " or "12. ")
                pad = " " * (cols.get(b.depth - 1, 2 * (b.depth - 1)) if b.depth > 1 else 0)
                mark = "- " if b.list_kind != "ol" else b.marker + " "
                cols[b.depth] = len(pad) + len(mark)
                item = pad + mark + text.replace("\n", "\n" + " " * cols[b.depth])
                if b.quote:
                    item = "\n".join("> " + ln for ln in item.split("\n"))
                if tight_prev:
                    out[-1] += "\n" + item
                else:
                    out.append(item)
                tight_prev = True
                continue
            if b.quote:
                text = "\n".join("> " + ln for ln in text.split("\n"))
            out.append(text)
            tight_prev = False
    return "\n\n".join(out).strip() + "\n"


# ------------------------------------------------------------------ PDF

PAGE_W, PAGE_H = 432.0, 648.0                            # 6 x 9 inches
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 54.0, 54.0, 58.0
BASE_SIZE, LEADING = 11.0, 1.38

SERIF = ["Georgia", "Cambria", "Palatino Linotype", "Book Antiqua", "Times New Roman", "Noto Serif",
         "DejaVu Serif", "Liberation Serif", "FreeSerif", "Charis SIL", "Gentium Plus"]
SANS = ["Segoe UI", "Calibri", "Arial", "Noto Sans", "DejaVu Sans", "Liberation Sans", "FreeSans", "Helvetica"]
MONO = ["Consolas", "Cascadia Mono", "Courier New", "DejaVu Sans Mono", "Noto Sans Mono", "Liberation Mono",
        "FreeMono"]
STD = {"serif": ("tiro", "tibo", "tiit", "tibi"), "sans": ("helv", "hebo", "heit", "hebi"),
       "mono": ("cour", "cobo", "coit", "cobi")}


def _kind(family: str) -> str:
    """serif, sans or mono, for the first family named that says which."""
    for name in (f.strip().strip("'\"").lower() for f in family.split(",")):
        if any(k in name for k in ("mono", "courier", "consolas", "menlo", "code")):
            return "mono"
        if any(k in name for k in ("sans", "arial", "helvetica", "verdana", "calibri", "segoe", "tahoma",
                                   "futura", "gill", "myriad", "frutiger", "avenir", "acumin")):
            return "sans"
        if "serif" in name or name in ("times", "times new roman", "georgia", "garamond"):
            return "serif"
    return "serif"


class _StdFace:
    """A standard PDF font (always there; WinAnsi characters only)."""

    def __init__(self, short: str):
        from .pages import font_of
        self.short, self.font = font_of(short)
        self.key = "std:" + self.short

    def covers(self, text: str) -> bool:
        from .sysfonts import standard_ok
        return standard_ok(text)

    def measure(self, text: str, size: float) -> float:
        from .edit import text_width
        return text_width(text, self.font, size)

    def show(self, text: str, size: float) -> str:
        from .edit import _pdf_text
        return _pdf_text(text) + " Tj"

    def ascent(self) -> float:
        return 0.75

    def name_on(self, page) -> str:
        from .pages import _font_ref
        return _font_ref(page, self.short)[0]


class _FileFace:
    """A font file (installed, or the book's own), embedded in the PDF. Words come back again and again in a
    book, so their widths (at size 1: widths scale with size) and drawing operators are kept."""

    def __init__(self, e, key: str):
        self.e, self.key = e, key
        e.defer = True
        self._widths, self._shown, self._covers, self._good = {}, {}, {}, set()   # (_good: characters it has)

    def covers(self, text: str) -> bool:
        ok = self._covers.get(text)
        if ok is None:
            chars = set(text)
            good = self._good
            if chars <= good:
                ok = True
            else:
                cmap = self.e.ff.cmap
                ok = True
                for c in chars - good:
                    if c.isspace() or ord(c) in cmap:
                        good.add(c)
                    else:
                        ok = False
            self._covers[text] = ok
        return ok

    def measure(self, text: str, size: float) -> float:
        w = self._widths.get(text)
        if w is None:
            w = self._widths[text] = self.e.measure(text, 1.0)
        return w * size

    def show(self, text: str, size: float) -> str:
        k = (text, size)
        op = self._shown.get(k)
        if op is None:                                   # (the first time also records the glyphs it uses)
            op = self._shown[k] = self.e.show(text, size)
        return op

    def ascent(self) -> float:
        return min(1.0, max(0.6, self.e.ff.ascent / self.e.ff.upm))

    def name_on(self, page) -> str:
        from .pages import _file_font_name
        return _file_font_name(page, self.e, "F")


class _Fonts:
    """Picks a font for each piece of text: the book's own (from its CSS), else an installed one of the same kind
    (serif, sans, mono), else a standard PDF font; text a font can't write goes to one that can (other scripts)."""

    def __init__(self, doc, book: Book):
        self.doc, self.book = doc, book
        self.cache, self.files, self.fast = {}, {}, {}

    def _file(self, key: str, path: str | None = None, data: bytes | None = None):
        if key in self.files:
            return self.files[key]
        face = None
        try:
            from .fonts import Embedded, FontFile, embedded
            if data is not None:
                ff = FontFile(key, data)
                ed = self.doc._editable()
                reg = ed.__dict__.setdefault("_fonts", {})
                e = reg.get(key) or reg.setdefault(key, Embedded(ed.pdf, ff))
            else:
                e = embedded(self.doc, path)
            if not e.ff.cmap:
                raise ValueError("no character map")
            face = _FileFace(e, key)
        except Exception:                                # noqa: BLE001 - an unusable font: another is used
            face = None
        self.files[key] = face
        return face

    def face(self, family: str, bold: bool, italic: bool, styles: Styles | None):
        fast = self.fast.get((family, bold, italic, id(styles)))
        if fast is not None and fast[0] is styles:       # (the very same style sheet: the id isn't reused)
            return fast[1]
        face = self._face(family, bold, italic, styles)
        self.fast[(family, bold, italic, id(styles))] = (styles, face)
        return face

    def _face(self, family: str, bold: bool, italic: bool, styles: Styles | None):
        names = [f.strip().strip("'\"").lower() for f in family.split(",") if f.strip()]
        fonts = styles.fonts if styles is not None else {}
        key = (family, bold, italic, tuple(tuple(sorted(fonts[n].items())) if n in fonts else None for n in names))
        if key in self.cache:
            return self.cache[key]
        face = None
        for name in names:                               # the book's own fonts first
            faces = styles.fonts.get(name) if styles is not None else None
            if faces:
                path = faces.get((bold, italic)) or faces.get((bold, False)) or faces.get((False, italic)) \
                    or faces.get((False, False)) or next(iter(faces.values()))
                data = self.book.font(path)
                if data:
                    face = self._file("book:" + path, data=data)
                    if face is not None:
                        break
        kind = _kind(family) if names else "serif"
        if face is None:
            # an installed family: the one the book names, else the usual ones of its kind; one that has this
            # very style (bold, italic) first, so italic text is never set upright when another family has it
            from .sysfonts import find_family, index
            styles_of = {e[0]: (bool(e[2]), bool(e[3])) for e in index()}
            fams = [n for n in names if n not in ("serif", "sans-serif", "monospace")] + \
                {"serif": SERIF, "sans": SANS, "mono": MONO}[kind]
            found = [(fam, find_family(fam, bold, italic)) for fam in fams]
            found = [(fam, path) for fam, path in found if path]
            exact = [path for _fam, path in found if styles_of.get(path) == (bold, italic)]
            for path in exact + [path for _fam, path in found]:
                face = self._file("sys:" + path, path=path)
                if face is not None:
                    break
        if face is None:
            face = _StdFace(STD[kind][(2 if italic else 0) + (1 if bold else 0)])
        self.cache[key] = face
        return face

    def pieces(self, text: str, face):
        """[(text, face)]: the text split where `face` lacks characters, those parts in a font that has them."""
        if face.covers(text):
            return [(text, face)]
        out, buf, buf_ok = [], "", None
        for ch in text:
            ok = ch.isspace() or face.covers(ch)
            if buf and ok != buf_ok:
                out.append((buf, buf_ok))
                buf = ""
            buf += ch
            buf_ok = ok
        if buf:
            out.append((buf, buf_ok))
        res = []
        for t, ok in out:
            if ok:
                res.append((t, face))
                continue
            from .sysfonts import find_covering
            path = find_covering(t)
            other = self._file("sys:" + path, path=path) if path else None
            res.append((t, other or face))
        return res

    def finish(self):
        for f in self.files.values():
            if f is not None:
                f.e.finish()


class _Page:
    """A page of the PDF being made, as Dahon's page functions need it: the document and the page's number.
    (Dahon's own Page would bring PDFium up to date after every change: far too slow for a whole book.)"""
    __slots__ = ("parent", "number")

    def __init__(self, doc, number: int):
        self.parent, self.number = doc, number

    def _edit_obj(self):
        return self.parent._editable().page(self.number)


# exactly one string and Tj: "<hex> Tj", or "(literal) Tj" (escaped as edit._pdf_text escapes: \ ( ) \r).
# Text that is shaped is more (TJ arrays, Ts rises, marked content), and a word can't pass for it.
_ONE_STRING = re.compile(r"(?:<[0-9A-Fa-f]*>|\((?:[^\\()]|\\.)*\)) Tj", re.S)


class _Atom:
    __slots__ = ("text", "face", "size", "rise", "w", "href", "space", "space_w", "asc", "ops", "ops_sp")

    def __init__(self, text, face, size, rise, href, space):
        self.text, self.face, self.size, self.rise, self.href, self.space = text, face, size, rise, href, space
        self.w = face.measure(text, size)
        self.space_w = face.measure(" ", size) if space else 0.0
        self.asc = face.ascent() * size
        self.ops = self.ops_sp = None

    def make_ops(self, spaced: bool):
        """(the string operand when drawing it is one string and Tj, else None; the drawing operators), the word
        drawn alone or after its space. Kept: atoms are shared by every place a word comes back."""
        op = self.face.show((" " + self.text) if spaced else self.text, self.size)
        plain = _ONE_STRING.fullmatch(op) is not None
        got = (op[:-3] if plain else None, op)
        if spaced:
            self.ops_sp = got
        else:
            self.ops = got
        return got


class _Layout:
    def __init__(self, book: Book):
        from . import open as dahon_open
        self.book = book
        self.doc = dahon_open()
        self.fonts = _Fonts(self.doc, book)
        self.page = None
        self.ops: list[str] = []
        self.y = MARGIN_TOP
        self.anchors = {}                                # "path#id" / "path" -> (page index, y)
        self.links = []                                  # (page index, rect, href)
        self.prev_mb = 0.0
        self.pages_ops = {}
        self.n = -1
        self.names = {}
        self.atom_cache = {}

    # -- pages
    def new_page(self):
        from .pages import new_page
        self._end_page()
        self.n = new_page(self.doc, -1, PAGE_W, PAGE_H)
        self.page = _Page(self.doc, self.n)
        self.ops, self.names = [], {}
        self.y = MARGIN_TOP
        self.prev_mb = 0.0

    def _end_page(self):
        if self.page is not None and self.ops:
            from .pages import _add
            _add(self.page, "\n".join(self.ops))
        self.ops = []

    def empty(self) -> bool:
        return self.page is None or (self.y <= MARGIN_TOP + 0.01 and not self.ops)

    def room(self) -> float:
        return PAGE_H - MARGIN_BOTTOM - self.y

    def name(self, face) -> str:
        n = self.names.get(face.key)
        if n is None:
            n = self.names[face.key] = face.name_on(self.page)
        return n

    # -- text
    def atoms(self, runs, styles, pre: bool = False) -> list:
        """The runs as pieces to set: words (a space before them flagged), or in preformatted text whole lines with
        their spaces (tabs every 4 columns), "\n" where a line must end."""
        out, space, cache = [], False, self.atom_cache
        for r in runs:
            if r.text == "\n":
                out.append("\n")
                space = False
                continue
            size = BASE_SIZE * r.size
            rise = 0.0
            if r.valign == "super":
                rise = size * 0.35
            elif r.valign == "sub":
                rise = -size * 0.15
            face = self.fonts.face(r.family, r.bold, r.italic, styles)
            if pre:
                for k, line in enumerate(r.text.split("\n")):
                    if k:
                        out.append("\n")
                    if line:
                        out += [_Atom(t, f, size, rise, r.href, False)
                                for t, f in self.fonts.pieces(line.expandtabs(4), face)]
                continue
            for part in re.split(r"( +|\n)", r.text):
                if not part:
                    continue
                if part == "\n":
                    out.append("\n")
                    space = False
                elif part.startswith(" "):
                    space = True
                else:
                    key = (part, face, size, rise, r.href, space)
                    got = cache.get(key)                 # (words come back again and again; atoms aren't changed)
                    if got is None:
                        got = cache[key] = [_Atom(t, f, size, rise, r.href, space and k == 0)
                                            for k, (t, f) in enumerate(self.fonts.pieces(part, face))]
                    out += got
                    space = False
        return out

    def lines(self, atoms, width, first_indent):
        """Words kept whole (a word's atoms only break where there was a space), greedy line filling."""
        words, cur = [], []
        for a in atoms:
            if a == "\n":
                if cur:
                    words.append(cur)
                    cur = []
                words.append("\n")
            elif a.space and cur:
                words.append(cur)
                cur = [a]
            else:
                cur.append(a)
        if cur:
            words.append(cur)
        lines, line, used = [], [], 0.0
        avail = width - first_indent
        for w in words:
            if w == "\n":
                lines.append((line, True))
                line, used, avail = [], 0.0, width
                continue
            bare = w[0].w if len(w) == 1 else sum(a.w for a in w)
            ww = bare + (w[0].space_w if line else 0.0)
            if line and used + ww > avail:
                lines.append((line, False))
                line, used, avail = [], 0.0, width
                ww = bare
            if not line and ww > avail:                  # a word longer than the line: split it
                for piece in self._split(w, avail):
                    if line:
                        lines.append((line, False))
                        avail = width
                    line, used = piece, sum(a.w for a in piece)
                continue
            line.extend(w)
            used += ww
        if line:
            lines.append((line, True))
        return lines

    def _split(self, word, avail):
        pieces, cur, used = [], [], 0.0
        for a in word:
            for ch in a.text:
                w = a.face.measure(ch, a.size)
                if cur and used + w > avail:
                    pieces.append(cur)
                    cur, used = [], 0.0
                if cur and cur[-1].face is a.face and cur[-1].size == a.size and cur[-1].href == a.href:
                    last = cur[-1]
                    last.text += ch
                    last.w += w
                else:
                    cur.append(_Atom(ch, a.face, a.size, a.rise, a.href, False))
                used += w
        if cur:
            pieces.append(cur)
        return pieces

    @staticmethod
    def _x0(ml: float) -> float:
        """Where a block's text starts: its left margin, but never leaving less than 40% of the page's width."""
        return MARGIN_X + min(max(0.0, ml) * BASE_SIZE, (PAGE_W - 2 * MARGIN_X) * 0.6)

    def _mark(self, anchors):
        """Anchors of something that couldn't be drawn: here, so links and bookmarks still land nearby."""
        if self.page is None:
            self.new_page()
        for a in anchors:
            self.anchors.setdefault(a, (self.n, self.y))

    def text_block(self, b: Block, styles):
        atoms = self.atoms(b.runs, styles, b.pre)
        if not any(a != "\n" for a in atoms):
            self._mark(b.anchors)
            return
        x0 = self._x0(b.ml)
        width = PAGE_W - MARGIN_X - x0
        indent = b.indent * BASE_SIZE if not b.marker else 0.0
        if b.align == "center":
            indent = 0.0
        indent = max(indent, MARGIN_X * 0.5 - x0)        # a hanging indent stops short of the page edge
        lines = self.lines(atoms, width, indent)
        size = BASE_SIZE * b.size
        gap = max(self.prev_mb, b.mt) * BASE_SIZE
        heights = [max((a.size for a in ln), default=size) * LEADING for ln, _ in lines]
        keep = b.keep or (not b.marker and _heading_level(b) > 0)
        if keep and self.room() < gap + sum(heights[:2]) + 3 * BASE_SIZE * LEADING and not self.empty():
            self.new_page()
            gap = 0.0
        if not self.empty():
            self.y += gap
        for k, ((line, last), h) in enumerate(zip(lines, heights)):
            if self.y + h > PAGE_H - MARGIN_BOTTOM and not self.empty():
                self.new_page()
            if k == 0:
                for a in b.anchors:
                    self.anchors.setdefault(a, (self.n, self.y))
            self._draw_line(line, last, x0, width, indent if k == 0 else 0.0, h, b, k == 0)
            self.y += h
        self.prev_mb = b.mb

    def _draw_line(self, line, last, x0, width, indent, h, b, first):
        if not line:
            return
        from .edit import _f
        natural, spaces, asc, big = 0.0, 0, 0.0, 0.0
        for i, a in enumerate(line):
            natural += a.w
            if i and a.space:
                natural += a.space_w
                spaces += 1
            if a.size > big:
                big = a.size
            if a.asc > asc:
                asc = a.asc
        avail = width - indent
        extra = 0.0
        x = x0 + indent
        if b.align == "center":
            x += max(0.0, (avail - natural) / 2)
        elif b.align == "right":
            x += max(0.0, avail - natural)
        elif b.align == "justify" and not last and spaces:
            extra = max(0.0, (avail - natural) / spaces)
            if extra > BASE_SIZE * 0.9:                  # too loose: leave it ragged
                extra = 0.0
        base = self.y + (h - big) / 2 + asc
        if first and b.marker:
            mface = line[0].face
            msize = line[0].size
            mw = mface.measure(b.marker, msize)
            self._show(b.marker, mface, msize, x0 - mw - msize * 0.45, base, 0.0)
        # One text object for the line. A run of plain strings ("<...>" or "(...)" and Tj) in one font goes in one
        # TJ array: within it the pen is where the last word ended, so only the justifying space between words
        # (the same all along the line) needs an adjustment. Anything else (shaped text) is placed on its own.
        ops, arr = ["BT"], []
        font = rise = None
        run = False                                      # in a TJ array the pen can be followed in
        adj = {}                                         # size -> the adjustment string for `extra`
        y = _f(PAGE_H - base)
        link_start = None
        for i, a in enumerate(line):
            sp = i and a.space                           # the space drawn too, so copied text has it
            if sp:
                at = x + extra
                start = at + a.space_w
                operand, op = a.ops_sp or a.make_ops(True)
            else:
                at = start = x
                operand, op = a.ops or a.make_ops(False)
            x = start + a.w
            if a.face is not (font and font[0]) or a.size != font[1]:
                if arr:
                    ops.append("[" + " ".join(arr) + "] TJ")
                    arr = []
                ops.append(f"/{self.name(a.face)} {_f(a.size)} Tf")
                font, run = (a.face, a.size), False
            if a.rise != (rise or 0.0):
                if arr:
                    ops.append("[" + " ".join(arr) + "] TJ")
                    arr = []
                ops.append(f"{_f(a.rise)} Ts")
                rise, run = a.rise, False
            if operand is not None and run:
                if sp and extra:
                    k = adj.get(a.size)
                    if k is None:
                        k = adj[a.size] = _f(-extra * 1000.0 / a.size)
                    arr.append(k)
                arr.append(operand)
            else:
                if arr:
                    ops.append("[" + " ".join(arr) + "] TJ")
                    arr = []
                ops.append(f"1 0 0 1 {_f(at)} {y} Tm")
                if operand is not None:
                    arr.append(operand)
                    run = True
                else:                                    # drawn on its own: the pen isn't followed past it
                    ops.append(op)
                    run = False
                    if " Ts" in op:                      # (it leaves the rise at 0)
                        rise = None
            if a.href:
                top, bottom = base - a.size * 0.85 - a.rise, base + a.size * 0.25 - a.rise
                if link_start and link_start[0] == a.href:
                    link_start[2] = x
                else:
                    if link_start:
                        self.links.append((self.n, (link_start[1], link_start[3], link_start[2], link_start[4]),
                                           link_start[0]))
                    link_start = [a.href, start, x, top, bottom]
            elif link_start:
                self.links.append((self.n, (link_start[1], link_start[3], link_start[2], link_start[4]),
                                   link_start[0]))
                link_start = None
        if link_start:
            self.links.append((self.n, (link_start[1], link_start[3], link_start[2], link_start[4]), link_start[0]))
        if arr:
            ops.append("[" + " ".join(arr) + "] TJ")
        if rise:                                         # (the rise is text state, which outlasts ET)
            ops.append("0 Ts")
        ops.append("ET")
        self.ops.append(" ".join(ops))

    def _show(self, text, face, size, x, base, rise):
        from .edit import _f
        y = PAGE_H - base
        # (the rise is text state, which outlasts ET: set back to 0 straight after)
        ts, back = (f" {_f(rise)} Ts", " 0 Ts") if rise else ("", "")
        self.ops.append(f"BT /{self.name(face)} {_f(size)} Tf{ts} 1 0 0 1 {_f(x)} {_f(y)} Tm "
                        f"{face.show(text, size)}{back} ET")

    # -- other blocks
    def image(self, b: Block, alone: bool = False):
        """A picture at its own size (96 dpi unless it says), never wider than the text; a chapter that is only a
        picture (a cover, a full-page plate) gets the whole page."""
        data = self.book.read(b.src)
        if not data:
            self._mark(b.anchors)
            return
        from ._limits import check_picture
        check_picture(data, b.src)                       # a gigapixel picture: the book is refused, clearly
        try:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as im:
                pw, ph = im.size
                dpi = im.info.get("dpi")
        except Exception:                                # noqa: BLE001 - SVG or broken: left out
            self._mark(b.anchors)
            return
        if not pw or not ph:
            self._mark(b.anchors)
            return
        scale = 72.0 / float(dpi[0]) if dpi and dpi[0] and 60 <= float(dpi[0]) <= 600 else 0.75
        w, h = pw * scale, ph * scale
        x0 = self._x0(b.ml)
        avail_w = PAGE_W - MARGIN_X - x0
        full_h = PAGE_H - MARGIN_TOP - MARGIN_BOTTOM
        s = min(avail_w / w, full_h / h) if alone else min(1.0, avail_w / w, full_h / h)
        w, h = w * s, h * s
        gap = max(self.prev_mb, 0.5) * BASE_SIZE if not self.empty() else 0.0
        if self.page is None or h + gap > self.room():
            self.new_page()
            gap = 0.0
        self.y += gap
        for a in b.anchors:
            self.anchors.setdefault(a, (self.n, self.y))
        x = x0 + (avail_w - w) / 2
        self._end_page_text_first()
        try:
            from .pages import insert_image
            insert_image(self.page, (x, self.y, x + w, self.y + h), stream=data)
        except Exception:                                # noqa: BLE001 - a picture format Dahon can't embed
            return
        self.y += h
        self.prev_mb = 0.5

    def _end_page_text_first(self):
        """Text drawn so far on this page goes in before a picture (keeps the drawing order as read)."""
        if self.ops:
            from .pages import _add
            _add(self.page, "\n".join(self.ops))
            self.ops = []

    def rule(self, b: Block):
        gap = max(self.prev_mb, b.mt) * BASE_SIZE
        if self.room() < gap + 8:
            self.new_page()
            gap = 0
        self.y += gap
        for a in b.anchors:
            self.anchors.setdefault(a, (self.n, self.y))
        from .edit import _f
        y = PAGE_H - self.y - 4
        x0 = MARGIN_X + PAGE_W * 0.3
        self.ops.append(f"q 0.5 w 0.4 G {_f(x0)} {_f(y)} m {_f(PAGE_W - x0)} {_f(y)} l S Q")
        self.y += 8
        self.prev_mb = b.mb

    def table(self, b: Block, styles):
        cols = max(len(r) for r in b.rows)
        x0 = self._x0(b.ml)
        width = PAGE_W - MARGIN_X - x0
        pad = 3.0
        cw = width / cols
        gap = max(self.prev_mb, b.mt) * BASE_SIZE
        if not self.empty():
            self.y += gap
        from .edit import _f
        bottom = PAGE_H - MARGIN_BOTTOM
        full = bottom - MARGIN_TOP
        fake = Block("text", align="left")
        for ri, row in enumerate(b.rows):
            cells = []
            for runs in row:
                small = [Run(r.text, {"bold": r.bold, "italic": r.italic, "family": r.family,
                                      "size": r.size * 0.9, "valign_run": r.valign}, r.href) for r in runs]
                atoms = self.atoms(small, styles)
                lines = self.lines(atoms, cw - 2 * pad, 0.0) if any(a != "\n" for a in atoms) else []
                cells.append([(ln, last, max((a.size for a in ln), default=BASE_SIZE) * LEADING)
                              for ln, last in lines])
            rh = max([sum(h for *_x, h in c) for c in cells] + [BASE_SIZE * LEADING]) + 2 * pad
            first_h = max([c[0][2] for c in cells if c] + [BASE_SIZE * LEADING]) + 2 * pad
            # a row that fits on a page starts on one; a longer row goes on from here, page after page
            if not self.empty() and (self.y + rh > bottom and (rh <= full or self.y + first_h > bottom)):
                self.new_page()
            if ri == 0:
                for a in b.anchors:
                    self.anchors.setdefault(a, (self.n, self.y))
            done = [0] * len(cells)
            while True:
                top, used = self.y, 2 * pad + BASE_SIZE * LEADING
                for ci, c in enumerate(cells):
                    y = top + pad
                    while done[ci] < len(c) and (y + c[done[ci]][2] <= bottom - pad or y == top + pad):
                        ln, last, h = c[done[ci]]          # (at least one line a page: always moves on)
                        self.y = y
                        self._draw_line(ln, last, x0 + ci * cw + pad, cw - 2 * pad, 0.0, h, fake, False)
                        y += h
                        done[ci] += 1
                    used = max(used, y - top + pad)
                self.y = top + used
                if all(done[ci] >= len(c) for ci, c in enumerate(cells)):
                    break
                self.new_page()
            yb = PAGE_H - self.y
            self.ops.append(f"q 0.4 w 0.6 G {_f(x0)} {_f(yb)} m {_f(x0 + width)} {_f(yb)} l S Q")
        self.prev_mb = b.mb

    # -- the book
    def run(self) -> bytes:
        for path, blocks, styles in chapters(self.book):
            if not self.empty() or self.page is None:
                self.new_page()
            self.anchors.setdefault(path, (self.n, MARGIN_TOP))   # each chapter starts a page
            alone = len(blocks) == 1 and blocks[0].kind == "image"
            for b in blocks:
                if b.brk and not self.empty():
                    self.new_page()
                if self.page is None:
                    self.new_page()
                if b.kind == "text":
                    self.text_block(b, styles)
                elif b.kind == "image":
                    self.image(b, alone)
                elif b.kind == "hr":
                    self.rule(b)
                elif b.kind == "table":
                    self.table(b, styles)
            if self.page is not None:
                self.anchors.setdefault(path, (self.n, MARGIN_TOP))
        if self.page is None:
            self.new_page()
        self._end_page()
        self.fonts.finish()
        self._links()
        self._toc()
        from .pages import set_metadata
        set_metadata(self.doc, {"title": self.book.title, "author": ", ".join(self.book.authors),
                                "creator": "Dahon (EPUB)", "producer": "Dahon"})
        return self.doc.tobytes()

    def _target(self, href):
        if href in self.anchors:
            return self.anchors[href]
        return self.anchors.get(href.split("#")[0])

    def _links(self):
        """The links as annotations, written straight in (what pages.insert_link does for one link, here for
        thousands: every page is PAGE_W x PAGE_H at the origin, so no page geometry need be looked up)."""
        if not self.links:
            return
        import pikepdf
        from pikepdf import Array, Dictionary, Name
        from .edit import annots_array
        pdf = self.doc._editable().pdf
        objs = [p.obj for p in pdf.pages]
        web = re.compile(r"^(https?|mailto|ftp):", re.I)
        for n, (x0, y0, x1, y1), href in self.links:
            annot = Dictionary(Type=Name.Annot, Subtype=Name.Link, Border=Array([0, 0, 0]),
                               Rect=Array([x0, PAGE_H - y1, x1, PAGE_H - y0]))
            if web.match(href):
                annot.A = Dictionary(S=Name.URI, URI=pikepdf.String(href))
            else:
                t = self._target(href)
                if t is None:
                    continue
                annot.Dest = Array([objs[t[0]], Name.XYZ, 0.0, PAGE_H - t[1], 0.0])
            annot.P = objs[n]
            annots_array(pdf, objs[n], make=True).append(pdf.make_indirect(annot))
        self.doc._edited()

    def _toc(self):
        from . import Point
        rows, prev = [], 0
        for level, title, target in self.book.toc:
            level = max(1, min(level, prev + 1))
            t = self._target(target) if target else None
            rows.append([level, title, t[0] + 1 if t else -1, {"to": Point(0, t[1])} if t else {}])
            prev = level
        if rows:
            self.doc.set_toc(rows)


def to_pdf(data: bytes) -> bytes:
    """The book laid out as a PDF (6 x 9 inch pages), with its contents as bookmarks and its links working."""
    return _Layout(Book(data)).run()


def is_epub(data: bytes) -> bool:
    if data[:4] != b"PK\x03\x04":
        return False
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        return ("mimetype" in names and z.getinfo("mimetype").file_size < 1024 and b"epub" in z.read("mimetype")) or \
            ("META-INF/container.xml" in names and any(n.endswith(".opf") for n in names))
    except zipfile.BadZipFile:
        return False


def main(argv=None) -> int:
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="python -m dahon.epub", description="An EPUB book as PDF and/or Markdown.")
    ap.add_argument("epub")
    ap.add_argument("--pdf", help="write the PDF here (default: next to the book, if --md isn't given)")
    ap.add_argument("--md", help="write Markdown here")
    ap.add_argument("--images", help="with --md: save the pictures in this folder and link them")
    a = ap.parse_args(argv)
    with open(a.epub, "rb") as f:
        data = f.read()
    try:
        if a.md:
            link = os.path.relpath(a.images, os.path.dirname(os.path.abspath(a.md))).replace(os.sep, "/") \
                if a.images else None
            with open(a.md, "w", encoding="utf-8") as f:
                f.write(to_markdown(data, a.images, link))
            print(f"Markdown: {a.md}")
        if a.pdf or not a.md:
            out = a.pdf or os.path.splitext(a.epub)[0] + ".pdf"
            with open(out, "wb") as f:
                f.write(to_pdf(data))
            print(f"PDF: {out}")
    except ValueError as e:
        print(f"Can't convert {a.epub}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
