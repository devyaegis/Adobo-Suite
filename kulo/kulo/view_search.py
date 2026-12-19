"""DocView's incremental search and hit navigation."""
from __future__ import annotations

import re
import time
from bisect import bisect_right


class SearchMixin:
    """Search for DocView."""

    def search(self, text: str, case=False, whole=False):
        """Start searching; returns the number of hits if it finished at once, else None (see search_finished)."""
        self._search_timer.stop()
        self.hits, self.hit_idx = [], -1
        self._search_q = (text, bool(case), bool(whole)) if text else None
        self.searching = bool(text)
        if not text:
            self._search_todo = []
            self.canvas.update()
            return 0
        n, cur = self.model.page_count, min(self._current, max(self.model.page_count - 1, 0))
        self._search_todo = list(range(cur, n)) + list(range(0, cur))
        self._search_pattern = re.compile(r"(?<!\w)" + re.escape(text) + r"(?!\w)", 0 if case else re.IGNORECASE)
        self.search_started.emit(text)
        return len(self.hits) if self._search_step(first=True) else None

    def _search_step(self, first: bool = False) -> bool:
        if self._search_q is None:
            return True
        t0 = time.perf_counter()
        whole = first and len(self._search_todo) <= self.SEARCH_SYNC_PAGES
        while self._search_todo and (whole or time.perf_counter() - t0 < self.SEARCH_SLICE_S):
            i = self._search_todo.pop(0)
            found = self._search_page(i)
            if not found:
                continue
            pos = bisect_right(self.hits, i, key=lambda h: h[0])
            self.hits[pos:pos] = [(i, r) for r, _ in found]
            if self.hit_idx >= pos:
                self.hit_idx += len(found)
            elif self.hit_idx < 0:            # the first page with hits from here on: show its first one
                self.hit_idx = pos
                self.go_to_page(i, found[0][0])
            self.search_found.emit(pos, [(i, snip) for _, snip in found])
            self.canvas.update()
        n = self.model.page_count
        if self._search_todo:
            self.search_progress.emit(n - len(self._search_todo), n)
            self._search_timer.start(0)
            return False
        self.searching = False
        self.search_progress.emit(n, n)
        if self.hits:
            self.search_current.emit(self.hit_idx)
            self.message.emit(f"Match {self.hit_idx + 1} of {len(self.hits)}")
        self.search_finished.emit(len(self.hits))
        return True

    def _search_page(self, i: int) -> list:
        """[(rect, snippet)] for the query on page i."""
        text, case, whole = self._search_q
        page = self._page(i)
        rects = []
        for r in page.search_for(text):
            if case and text not in page.get_textbox(r + (-1, -1, 1, 1)):
                continue
            if whole:
                pad = max(r.height * 0.5, 2)          # about one character either side
                if not self._search_pattern.search(page.get_textbox(r + (-pad, -1, pad, 1))):
                    continue
            rects.append(r)
        if not rects:
            return []
        words = page.get_text("words")
        return [(r, self._snippet(words, r)) for r in rects]

    @staticmethod
    def _snippet(words, r, reach: float = 160) -> str:
        """The words on the hit's line, from a little before it to a little after it."""
        mid = (r.y0 + r.y1) / 2
        line = sorted((w for w in words if w[1] <= mid <= w[3] and r.x0 - reach <= w[2] and w[0] <= r.x1 + reach),
                      key=lambda w: w[0])
        return " ".join(w[4] for w in line)

    def next_hit(self, step=1):
        if not self.hits:
            return
        self.hit_idx = (self.hit_idx + step) % len(self.hits)
        pno, rect = self.hits[self.hit_idx]
        self.go_to_page(pno, rect)
        self.canvas.update()
        self.search_current.emit(self.hit_idx)
        self.message.emit(f"Match {self.hit_idx + 1} of {len(self.hits)}" + (" so far" if self.searching else ""))

    def go_to_hit(self, k: int):
        if 0 <= k < len(self.hits):
            self.hit_idx = k - 1
            self.next_hit()

    def clear_search(self):
        self._search_timer.stop()
        self._search_todo, self._search_q, self.searching = [], None, False
        self.hits, self.hit_idx = [], -1
        self.canvas.update()
        self.search_cleared.emit()
