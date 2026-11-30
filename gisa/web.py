"""Web pages as sources: fetch a page, split it into sections (§1, §2 …), and describe it for a source note.

Only public internet addresses are fetched (never this computer or the home network), every redirect is checked,
and the client name is honest. Sites that refuse programs are reported, not worked around.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from html.parser import HTMLParser

import sourcenote as sn

UA = "Gisa/1.0 (personal research assistant; local, single user)"
MAX_BYTES = 4_000_000


def _public(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


def check_url(url: str) -> str:
    u = urllib.parse.urlparse(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError(f"not a web address: {url}")
    if not _public(u.hostname):
        raise ValueError(f"refused: {u.hostname} is not a public internet address")
    return u.geturl()


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_Redirect)


def fetch(url: str) -> tuple[str, str, str]:
    """(html, content type, final url)."""
    req = urllib.request.Request(check_url(url), headers={"User-Agent": UA, "Accept-Language": "en"})
    with _OPENER.open(req, timeout=30) as r:
        body = r.read(MAX_BYTES)
        return body.decode(r.headers.get_content_charset() or "utf-8", errors="replace"), \
            r.headers.get("Content-Type", ""), r.geturl()


class _Page(HTMLParser):
    """Sections split at headings; scripts, menus, footers and forms dropped; <meta> details kept."""
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "aside", "button", "iframe", "template"}
    BLOCK = {"p", "div", "br", "li", "tr", "section", "article", "td", "th", "blockquote", "pre", "dd", "dt"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip, self.in_title, self.title, self.meta = 0, False, "", {}
        self.sections: list[list[str]] = [["", ""]]   # [heading, text]
        self.heading = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = (a.get("property") or a.get("name") or "").lower()
            if k and a.get("content"):
                self.meta.setdefault(k, a["content"].strip())
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif tag in ("h1", "h2", "h3") and not self.skip:
            self.heading = []
        elif tag in self.BLOCK and not self.skip:
            self.sections[-1][1] += "\n"

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in ("h1", "h2", "h3") and self.heading is not None:
            self.sections.append([" ".join("".join(self.heading).split()), ""])
            self.heading = None

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif self.skip:
            return
        elif self.heading is not None:
            self.heading.append(data)
        else:
            self.sections[-1][1] += data


def parse(html: str, url: str, min_words=25) -> tuple[sn.SourceMeta, list[tuple[str, str]]]:
    p = _Page()
    p.feed(html)
    m = p.meta
    meta = sn.SourceMeta(item_type="webpage", url=url)
    meta.title = (m.get("og:title") or m.get("twitter:title") or " ".join(p.title.split()) or url).strip()
    host = urllib.parse.urlparse(url).hostname or ""
    labels = [x for x in host.split(".") if x not in ("www", "en", "m")]
    # the site's own name, else its domain: en.wikipedia.org -> Wikipedia, news.abs-cbn.com -> Abs-cbn
    site = labels[-2] if len(labels) >= 2 and len(labels[-1]) <= 3 else (labels[0] if labels else host)
    if len(labels) >= 3 and labels[-2] in ("co", "com", "gov", "org", "edu", "net") and len(labels[-1]) == 2:
        site = labels[-3]                          # e.g. inquirer.com.ph, gov.ph sites
    meta.container = m.get("og:site_name") or site.capitalize()
    author = m.get("author") or m.get("article:author") or ""
    if author and not author.startswith("http"):
        meta.authors = [a.strip() for a in re.split(r"\s*(?:,|;| and )\s*", author) if a.strip()][:6]
    published = m.get("article:published_time") or m.get("date") or m.get("dc.date") or m.get("pubdate") or ""
    y = re.search(r"(19|20)\d{2}", published)
    meta.year = y.group(0) if y else ""
    if not meta.authors:
        meta.authors = [meta.container]          # an organisation as author, as citation styles do
    sections, n = [], 0
    for heading, text in p.sections:
        body = "\n".join(" ".join(l.split()) for l in text.splitlines() if l.strip())
        if not heading and not sections and len(body.split()) < min_words:
            continue                              # skip cookie banners etc. before the first heading
        if not body:
            continue
        n += 1
        sections.append((str(n), (f"{heading}. " if heading else "") + " ".join(body.split())))
    return meta, sections


def page(url: str) -> tuple[sn.SourceMeta, list[tuple[str, str]], str]:
    """(meta, sections, accessed date) for a web page."""
    html, ctype, final = fetch(url)
    if "pdf" in ctype.lower():
        raise ValueError("this link is a PDF: download it and use `gisa note file.pdf`")
    if "html" not in ctype.lower() and not html.lstrip().startswith("<"):
        return sn.SourceMeta(item_type="webpage", url=final, title=final), [("1", " ".join(html.split()))], \
            date.today().isoformat()
    meta, sections = parse(html, final)
    if not sections:
        raise ValueError("no readable text on this page (it may need JavaScript)")
    return meta, sections, date.today().isoformat()
