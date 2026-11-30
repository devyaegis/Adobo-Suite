"""Reference PDFs: text with word positions, printed page numbers and passage search.

Every word keeps its page and bounding box, so any character range in `RefDoc.text`
can be turned into highlight rectangles on the exact PDF page.
"""
from __future__ import annotations

import math
import os
import re
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field

try:
    import dahon as pymupdf   # the suite's lean PDF reader (pypdfium2, BSD/Apache); PyMuPDF if it isn't installed
except ImportError:
    import pymupdf

from .fingerprint import K, position_index, shingle_hashes
from .text import normalize_word, tokenize
from .web import STOP

ROMAN = re.compile(r"^(?=[ivxlc]+$)c{0,3}(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$", re.I)


@dataclass
class Word:
    start: int
    end: int
    page: int
    rect: tuple  # x0, y0, x1, y1 (unrotated PDF coords)
    line: tuple  # (block, line) for merging rects per line


@dataclass
class RefDoc:
    path: str
    text: str = ""
    words: list[Word] = field(default_factory=list)
    page_starts: list[int] = field(default_factory=list)  # char offset where each page starts
    labels: list[str] = field(default_factory=list)       # printed page number per PDF page
    meta: dict = field(default_factory=dict)
    first_pages: str = ""

    @property
    def name(self):
        return os.path.basename(self.path)

    @property
    def page_count(self):
        return len(self.page_starts)

    # ---------- positions ----------
    def page_of(self, char: int) -> int:
        return max(0, bisect_right(self.page_starts, char) - 1)

    def label(self, page: int) -> str:
        return self.labels[page] if 0 <= page < len(self.labels) else str(page + 1)

    def page_for_label(self, label: str) -> int | None:
        label = str(label).strip().lower()
        for i, l in enumerate(self.labels):
            if l.lower() == label:
                return i
        return None

    def rects(self, start: int, end: int) -> list[tuple[int, tuple]]:
        """(page, rect) per text line covering chars [start, end)."""
        starts = [w.start for w in self.words]
        i = max(0, bisect_right(starts, start) - 1)
        out: dict[tuple, list] = {}
        order = []
        while i < len(self.words) and self.words[i].start < end:
            w = self.words[i]
            if w.end > start:
                key = (w.page, w.line)
                if key not in out:
                    out[key] = list(w.rect)
                    order.append(key)
                else:
                    r = out[key]
                    out[key] = [min(r[0], w.rect[0]), min(r[1], w.rect[1]), max(r[2], w.rect[2]), max(r[3], w.rect[3])]
            i += 1
        return [(k[0], tuple(out[k])) for k in order]

    def snippet(self, start: int, end: int, pad: int = 0) -> str:
        return self.text[max(0, start - pad): end + pad]

    # ---------- search ----------
    def find_quote(self, quote: str) -> tuple[int, int, float] | None:
        """Locate a quotation (exact words, ignoring case/punctuation). Returns (start, end, coverage)."""
        q = [t.norm for t in tokenize(quote)]
        if not q:
            return None
        toks = self._tokens()
        norms = [t.norm for t in toks]
        # exact contiguous match
        n = len(q)
        first = q[0]
        for i, w in enumerate(norms):
            if w == first and norms[i:i + n] == q:
                return toks[i].start, toks[i + n - 1].end, 1.0
        # fuzzy: longest shared shingle run (handles small changes / ellipses)
        if n < K:
            return None
        idx = position_index(shingle_hashes(norms))
        best = None
        hs = shingle_hashes(q)
        hits = [(i, idx[h][0]) for i, h in enumerate(hs) if h in idx]
        if not hits:
            return None
        # cluster hits that fall near each other in the source
        hits.sort(key=lambda x: x[1])
        cluster = [hits[0]]
        for h in hits[1:]:
            if h[1] - cluster[-1][1] <= 3 * n:
                cluster.append(h)
            else:
                if best is None or len(cluster) > len(best):
                    best = cluster
                cluster = [h]
        if best is None or len(cluster) > len(best):
            best = cluster
        covered = len({i + d for i, _ in best for d in range(K)} & set(range(n))) / n
        if covered < 0.5:
            return None
        a, b = best[0][1], best[-1][1] + K - 1
        return toks[a].start, toks[min(b, len(toks) - 1)].end, covered

    def best_passage(self, claim: str, pages: list[int] | None = None, window: int = 45) -> tuple[int, int, float] | None:
        """Find the passage that best matches a paraphrased claim (BM25 over sliding word windows)."""
        q = [stem(w) for w in (t.norm for t in tokenize(claim)) if w not in STOP and len(w) > 2]
        if not q:
            return None
        toks = self._tokens()
        if not toks:
            return None
        stems = self._stems()
        df = self._df(window)
        nwin = max(1, len(self._windows(window)))
        idf = {w: math.log(1 + (nwin - df.get(w, 0) + 0.5) / (df.get(w, 0) + 0.5)) for w in set(q)}

        def score(a, b):
            tf = Counter(stems[a:b])
            s = sum(idf[w] * tf[w] * 2.2 / (tf[w] + 1.2) for w in idf if tf[w])
            grams = {f"{stems[i]} {stems[i + 1]}" for i in range(a, b - 1)}
            return s + 0.5 * sum(1 for x, y in zip(q, q[1:]) if f"{x} {y}" in grams)

        best = None
        for (a, b) in self._windows(window):
            if pages is not None and self.page_of(toks[a].start) not in pages \
                    and self.page_of(toks[b - 1].start) not in pages:
                continue
            sc = score(a, b)
            if best is None or sc > best[2]:
                best = (a, b, sc)
        if best is None:
            return None
        # refine to the best one or two sentences inside the winning window
        a, b, _ = best
        sents = self._sentences(a, b)
        if pages is not None:
            sents = [x for x in sents if self.page_of(toks[x[0]].start) in pages] or sents
        cands = sents + [(sents[i][0], sents[i + 1][1]) for i in range(len(sents) - 1)
                         if self.page_of(toks[sents[i][0]].start) == self.page_of(toks[sents[i + 1][0]].start)]
        a, b = max(cands, key=lambda x: score(*x) / (1 + 0.04 * (x[1] - x[0]))) if cands else (a, b)
        sc = score(a, b)
        maxs = sum(idf.values()) + 0.5 * max(0, len(q) - 1)
        return toks[a].start, toks[b - 1].end, min(1.0, sc / maxs * 1.6) if maxs else 0.0

    def top_passages(self, query: str, k: int = 5, window: int = 80) -> list[tuple[str, str]]:
        """(page label, text) of the k windows that best match a question."""
        q = [stem(w) for w in (t.norm for t in tokenize(query)) if w not in STOP and len(w) > 2]
        toks = self._tokens()
        if not toks:
            return []
        stems = self._stems()
        df = self._df(window)
        nwin = max(1, len(self._windows(window)))
        idf = {w: math.log(1 + (nwin - df.get(w, 0) + 0.5) / (df.get(w, 0) + 0.5)) for w in set(q)}
        scored = []
        for a, b in self._windows(window):
            tf = Counter(stems[a:b])
            scored.append((sum(idf[w] * tf[w] * 2.2 / (tf[w] + 1.2) for w in idf if tf[w]), a, b))
        scored.sort(reverse=True)
        out, used = [], []
        for sc, a, b in scored:
            if len(out) >= k:
                break
            if any(a < ub and b > ua for ua, ub in used):
                continue
            used.append((a, b))
            out.append((a, b))
        if not q:  # no keywords: give the opening of the source
            out = self._windows(window)[:k]
        out.sort()
        return [(self.label(self.page_of(toks[a].start)), " ".join(self.text[toks[a].start: toks[b - 1].end].split()))
                for a, b in out]

    def passage_around(self, start: int, end: int, words: int = 120) -> str:
        """Context for the AI support check."""
        toks = self._tokens()
        starts = [t.start for t in toks]
        i = bisect_right(starts, start)
        j = bisect_right(starts, end)
        a = max(0, i - words // 2)
        b = min(len(toks) - 1, j + words // 2)
        return self.text[toks[a].start: toks[b].end] if toks else ""

    # ---------- caches ----------
    def _tokens(self):
        if not hasattr(self, "_tok"):
            self._tok = tokenize(self.text)
        return self._tok

    def _stems(self):
        if not hasattr(self, "_stem"):
            self._stem = [stem(t.norm) for t in self._tokens()]
        return self._stem

    def _sentences(self, a, b):
        """Token ranges of sentences overlapping tokens [a, b)."""
        toks = self._tokens()
        out, s = [], a
        # back up to the sentence start
        while s > 0 and not re.search(r"[.!?]\s*$|\n\n", self.text[toks[s - 1].end: toks[s].start]):
            s -= 1
            if a - s > 80:
                break
        cur = s
        for i in range(s, min(len(toks), b + 60)):
            gap = self.text[toks[i].end: toks[i + 1].start] if i + 1 < len(toks) else "."
            if re.search(r"[.!?]", gap) or "\n\n" in gap:
                out.append((cur, i + 1))
                cur = i + 1
                if i + 1 >= b:
                    break
        return [x for x in out if x[1] > a] or [(a, b)]

    def _windows(self, size):
        key = f"_win{size}"
        if not hasattr(self, key):
            n = len(self._tokens())
            step = max(1, size // 3)
            setattr(self, key, [(a, min(n, a + size)) for a in range(0, max(1, n - size // 2), step)])
        return getattr(self, key)

    def _df(self, size):
        key = f"_df{size}"
        if not hasattr(self, key):
            stems = self._stems()
            df = Counter()
            for a, b in self._windows(size):
                df.update(set(stems[a:b]))
            setattr(self, key, df)
        return getattr(self, key)


def stem(w: str) -> str:
    """Very light English stemmer so 'volunteers'/'volunteer' and 'mapped'/'maps' meet."""
    for suf in ("ings", "ing", "ly", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4 and not w.endswith("ss"):
            return w[: -len(suf)]
    return w


def _detect_labels(doc, page_words) -> list[str]:
    """Printed page numbers: PDF page labels if present, else numbers found in headers/footers."""
    n = doc.page_count
    try:
        labels = [doc[i].get_label() for i in range(n)]
        given = [x for x in labels if x]
        if given and len(set(given)) == len(given):
            return labels
    except Exception:
        pass
    offsets = Counter()
    for i, words in enumerate(page_words):
        if not words:
            continue
        lines: dict[tuple, list] = {}
        for w in words:
            lines.setdefault((w[5], w[6]), []).append(w)
        ordered = sorted(lines.values(), key=lambda ws: min(x[1] for x in ws))
        edge = ordered[:2] + ordered[-2:]
        for ln in edge:
            for w in ln:
                if w[4].isdigit() and len(w[4]) <= 5:
                    offsets[int(w[4]) - i] += 1
    if offsets:
        off, cnt = offsets.most_common(1)[0]
        if cnt >= max(2, 0.3 * n):
            return [str(i + off) if i + off >= 1 else "" for i in range(n)]
    return [str(i + 1) for i in range(n)]


def _margin_lines(doc, page_words) -> set[tuple]:
    """(page, block, line) keys of running headers/footers and page numbers."""
    n = doc.page_count
    cand = []  # (page, key, signature)
    for pno, ws in enumerate(page_words):
        h = doc.page_size(pno)[1] if hasattr(doc, "page_size") else doc[pno].rect.height
        lines: dict[tuple, list] = {}
        for w in ws:
            lines.setdefault((w[5], w[6]), []).append(w)
        for key, lw in lines.items():
            y0, y1 = min(w[1] for w in lw), max(w[3] for w in lw)
            if y1 < 0.08 * h or y0 > 0.92 * h:
                txt = " ".join(w[4] for w in lw)
                sig = re.sub(r"\d+", "#", txt.lower())
                cand.append((pno, key, sig, txt))
    counts = Counter(sig for _, _, sig, _ in cand)
    out = set()
    for pno, key, sig, txt in cand:
        if re.fullmatch(r"[\divxlc\s\-–|.]+", txt, re.I) or (n >= 3 and counts[sig] >= max(2, 0.5 * n)):
            out.add((pno,) + key)
    return out


def load_refdoc(path: str) -> RefDoc:
    doc = pymupdf.open(path)
    flags = pymupdf.TEXT_DEHYPHENATE | pymupdf.TEXT_MEDIABOX_CLIP
    # Dahon reads every page in one go (shared with worker processes for long PDFs); PyMuPDF page by page
    page_words = (doc.get_texts("words", flags=flags, sort=True) if hasattr(doc, "get_texts")
                  else [page.get_text("words", flags=flags, sort=True) for page in doc])
    skip = _margin_lines(doc, page_words)
    parts, words, page_starts = [], [], []
    pos = 0
    for pno, ws in enumerate(page_words):
        page_starts.append(pos)
        last_line = None
        for w in ws:
            if (pno, w[5], w[6]) in skip:
                continue
            line = (w[5], w[6])
            sep = "" if last_line is None else (" " if line == last_line else "\n")
            parts.append(sep)
            pos += len(sep)
            words.append(Word(pos, pos + len(w[4]), pno, tuple(w[:4]), line))
            parts.append(w[4])
            pos += len(w[4])
            last_line = line
        parts.append("\n\n")
        pos += 2
    text = "".join(parts)
    rd = RefDoc(path=path, text=text, words=words, page_starts=page_starts,
                labels=_detect_labels(doc, page_words),
                meta={k: v for k, v in (doc.metadata or {}).items() if v})
    rd.first_pages = text[: page_starts[2] if len(page_starts) > 2 else len(text)]
    doc.close()
    return rd


_CACHE: dict[str, tuple[float, RefDoc]] = {}


def get_refdoc(path: str) -> RefDoc:
    path = os.path.abspath(path)
    mtime = os.path.getmtime(path)
    hit = _CACHE.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    rd = load_refdoc(path)
    _CACHE[path] = (mtime, rd)
    return rd


def norm_words(s: str) -> list[str]:
    return [normalize_word(m) for m in re.findall(r"[^\W_]+", s)]
