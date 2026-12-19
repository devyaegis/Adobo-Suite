"""Web source discovery: pick distinctive sentences, search, fetch pages."""
from __future__ import annotations

import base64
import time
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import requests

from .text import Token, extract_text, html_to_text, sentences

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
SKIP_HOSTS = ("duckduckgo.", "bing.com", "google.", "youtube.", "facebook.", "instagram.", "tiktok.", "x.com",
              "twitter.com", "pinterest.", "microsoft.com/en-us/bing")
STOP = set("""a an the and or but if of to in on at by for with from as is are was were be been being it its this that
these those which who whom whose what when where why how not no so than then there their they them he she his her
we our you your i me my can could would should will may might must do does did has have had also such into about""".split())


@dataclass
class SourceDoc:
    kind: str
    title: str
    text: str
    url: str | None = None
    doc_id: int | None = None
    path: str | None = None


def pick_queries(text: str, tokens: list[Token], excluded: list[bool], n: int) -> list[str]:
    starts = [t.start for t in tokens]
    cands = []
    for s, e in sentences(text):
        a, b = bisect_left(starts, s), bisect_left(starts, e)
        words = tokens[a:b]
        if not 10 <= len(words) <= 70 or any(excluded[a:b]):
            continue
        content = [w.norm for w in words if w.norm not in STOP]
        score = sum(min(len(w), 10) for w in content) / len(words) + len(content) / 10
        mid = max(0, (len(words) - 14) // 2)
        q = " ".join(text[w.start : w.end] for w in words[mid : mid + 14])
        cands.append((s, score, q))
    if not cands or n <= 0:
        return []
    # spread queries across the document: best sentence per bucket
    out, size = [], max(1, len(cands) // n)
    for i in range(0, len(cands), size):
        out.append(max(cands[i : i + size], key=lambda c: c[1])[2])
    return out[:n]


def _ddg(q, sess):
    r = sess.post("https://html.duckduckgo.com/html/", data={"q": q}, timeout=12)
    from bs4 import BeautifulSoup

    urls = []
    for a in BeautifulSoup(r.text, "lxml").select("a.result__a"):
        href = a.get("href", "")
        if "uddg=" in href:
            href = parse_qs(urlparse(href).query).get("uddg", [""])[0]
        if href.startswith("http") and "duckduckgo.com/y.js" not in href:
            urls.append(href)
    return urls


def _bing(q, sess):
    r = sess.get("https://www.bing.com/search", params={"q": q, "setlang": "en"}, timeout=12)
    from bs4 import BeautifulSoup

    urls = []
    for a in BeautifulSoup(r.text, "lxml").select("li.b_algo h2 a"):
        href = a.get("href", "")
        if "bing.com/ck/a" in href:
            u = parse_qs(urlparse(href).query).get("u", [""])[0]
            if u.startswith("a1"):
                try:
                    href = base64.urlsafe_b64decode(u[2:] + "=" * (-len(u[2:]) % 4)).decode()
                except Exception:
                    continue
        if href.startswith("http"):
            urls.append(href)
    return urls


def search(q: str, sess) -> list[str]:
    for engine in (_ddg, _bing):
        try:
            urls = engine(q, sess)
        except requests.RequestException:
            urls = []
        urls = [u for u in urls if not any(h in u for h in SKIP_HOSTS)]
        if urls:
            return urls
    return []


def fetch(url: str, store) -> SourceDoc | None:
    """Download a page; `store` (optional) caches it. The desktop app checks the web without a store."""
    cached = store.cache_get(url) if store is not None else None
    if cached:
        title, text = cached
    else:
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=12, stream=True)
            r.raise_for_status()
            ctype = r.headers.get("content-type", "").lower()
            data = b""
            for chunk in r.iter_content(65536):
                data += chunk
                if len(data) > 5_000_000:
                    break
            if "pdf" in ctype or url.lower().endswith(".pdf"):
                title, text = url.rsplit("/", 1)[-1], extract_text(data, "x.pdf")
            elif "html" in ctype or "xml" in ctype:
                title, text = html_to_text(data)
            elif ctype.startswith("text/"):
                title, text = url, data.decode(r.encoding or "utf-8", "replace")
            else:
                return None
        except Exception:
            return None
        if store is not None:
            store.cache_put(url, title, text)
    if len(text.split()) < 30:
        return None
    return SourceDoc("web", title or url, text, url=url)


def find_sources(text, tokens, excluded, n_queries, store, progress, per_query=3, max_pages=30):
    queries = pick_queries(text, tokens, excluded, n_queries)
    sess = requests.Session()
    sess.headers["User-Agent"] = UA
    urls: list[str] = []
    for i, q in enumerate(queries):
        progress(f"Searching the web ({i + 1}/{len(queries)})", 0.15 + 0.45 * i / max(1, len(queries)))
        for u in search(q, sess)[:per_query]:
            if u not in urls:
                urls.append(u)
        time.sleep(0.7)
    urls = urls[:max_pages]
    warnings = []
    if queries and not urls:
        warnings.append("Web search returned no results (the search engine may be rate-limiting). Try again later.")
    progress(f"Downloading {len(urls)} web pages", 0.62)
    with ThreadPoolExecutor(8) as ex:
        docs = [d for d in ex.map(lambda u: fetch(u, store), urls) if d]
    return docs, warnings
