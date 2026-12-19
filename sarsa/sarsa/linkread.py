"""Read a web page (a roadmap, a "how do I start learning X" thread, a course list) as plain text for Gisa.

Headings and list items keep a Markdown marker so the model can see the page's structure. Reddit threads are read
through their JSON (the HTML is mostly script), with the most upvoted comments first: that's where the advice is.
"""
from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urlparse, urlunparse

UA = "Sarsa/1.0 (personal learning app)"
MAX_BYTES = 3_000_000
SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "button", "iframe", "template"}
BLOCK = {"p", "div", "section", "article", "main", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6",
         "blockquote", "pre", "dd", "dt", "table", "ul", "ol"}


class LinkError(RuntimeError):
    pass


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag == "title":
            self._in_title = True
        elif not self.skip and tag in BLOCK:
            self.out.append("\n")
            if tag[0] == "h" and tag[1:].isdigit():
                self.out.append("#" * min(int(tag[1]) + 1, 4) + " ")
            elif tag == "li":
                self.out.append("- ")

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skip = max(self.skip - 1, 0)
        elif tag == "title":
            self._in_title = False
        elif not self.skip and tag in BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.out.append(data)


def html_to_text(page: str) -> tuple[str, str]:
    p = _Text()
    p.feed(page)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in "".join(p.out).splitlines()]
    text = "\n".join(ln for ln in lines if ln and ln not in ("-", "#", "##", "###", "####"))
    return re.sub(r"\s+", " ", p.title).strip(), re.sub(r"\n{3,}", "\n\n", text)


def _get(url: str, timeout: int) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json,text/plain"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(MAX_BYTES + 1)
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raise LinkError(f"The site answered with an error ({e.code}). Paste the page's text instead.") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise LinkError("Couldn't open that link. Check it, or paste the page's text instead.") from e
    if len(data) > MAX_BYTES:
        data = data[:MAX_BYTES]
    return data, ctype


def _decode(data: bytes, ctype: str) -> str:
    m = re.search(r"charset=([\w-]+)", ctype)
    try:
        return data.decode(m.group(1) if m else "utf-8", errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def _reddit(url: str, timeout: int) -> tuple[str, str]:
    u = urlparse(url)
    path = u.path.rstrip("/") + "/.json"
    data, _ = _get(urlunparse(("https", "www.reddit.com", path, "", "limit=200&sort=top", "")), timeout)
    try:
        listing = json.loads(data)
        post = listing[0]["data"]["children"][0]["data"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise LinkError("Couldn't read that Reddit thread. Paste its text instead.") from e
    out = [f"# {post.get('title', '')}", html.unescape(post.get("selftext", "")), "", "## Top comments"]

    def walk(children, depth):
        for c in sorted((c for c in children if c.get("kind") == "t1"), key=lambda c: -c["data"].get("score", 0)):
            d = c["data"]
            body = html.unescape(d.get("body", "")).strip()
            if body and body not in ("[deleted]", "[removed]"):
                out.append(f"- ({d.get('score', 0)} points) " + body.replace("\n", "\n  " + "  " * depth))
            replies = d.get("replies")
            if depth < 2 and isinstance(replies, dict):
                walk(replies["data"].get("children", []), depth + 1)

    try:
        walk(listing[1]["data"]["children"], 0)
    except (KeyError, IndexError, TypeError):
        pass
    return post.get("title", ""), "\n".join(out)


def fetch(url: str, timeout: int = 25) -> tuple[str, str]:
    """(title, text) of the page at url. Raises LinkError with a message you can show."""
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        raise LinkError("That doesn't look like a web link.")
    host = u.hostname or ""
    if host == "reddit.com" or host.endswith(".reddit.com") or host == "redd.it":
        if "/comments/" in u.path:
            return _reddit(url, timeout)
    data, ctype = _get(url, timeout)
    if "pdf" in ctype or data[:5] == b"%PDF-":
        raise LinkError("That link is a PDF. Add it to a skill's Workspace and analyse it with Gisa instead.")
    text = _decode(data, ctype)
    if "html" in ctype or "<html" in text[:2000].lower():
        title, body = html_to_text(text)
    else:
        title, body = "", text
    if len(body.split()) < 40:
        raise LinkError("That page had almost no text Sarsa could read (it may need a browser to load). "
                        "Paste the page's text instead.")
    return title, body
