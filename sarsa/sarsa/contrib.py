"""Turning events into contributions: scores, skill attribution, levels, streaks and the year grid."""
from __future__ import annotations

import datetime as dt
import fnmatch
import os
from collections import Counter, defaultdict
from dataclasses import dataclass

from . import sourcenote as sn

KIND_LABEL = {"log": "Study sessions", "lesson": "Lessons", "quiz": "Quizzes", "read": "Reading",
              "highlight": "Highlights", "write": "Writing", "source-note": "Source notes", "commit": "Commits",
              "habit": "Habits", "metric": "Tracking", "journal": "Journal",
              "recall": "Recall"}
INBOX = ""      # skill slug for unattributed events


def score(ev: dict) -> float:
    """How much one event counts. All weights live here."""
    k, a = ev.get("kind"), ev.get("amount") or 0
    try:
        a = float(a)
    except (TypeError, ValueError):
        a = 0.0
    if k == "log":
        return max(a, 0) / 15                    # minutes
    if k == "lesson":
        return 3.0
    if k == "quiz":
        return 1 + 3 * min(max(a, 0), 1)         # amount = score 0..1
    if k == "read":
        return max(a, 0) / 10                    # pages
    if k == "highlight":
        return 0.25 * max(a, 0)
    if k == "write":
        return max(a, 0) / 250                   # words added
    if k == "source-note":
        return 2.0
    if k == "commit":
        return 1.0
    if k == "habit":                             # life areas: a habit done, a number logged, a journal entry
        return 1.0 if a > 0 else 0.0
    if k == "metric":
        return 0.5
    if k == "journal":
        return 1.0
    if k == "recall":                            # a highlight reviewed
        return 0.25
    return 0.0


def day_of(ev: dict) -> str:
    return str(ev.get("ts", ""))[:10]           # the local date where it happened


# ------------------------------------------------------------------ attribution
def _norm(p: str) -> str:
    p = os.path.expanduser(str(p)).replace("\\", "/").rstrip("/")
    return p.lower() if os.name == "nt" else p


def path_matches(ref: str, pattern: str) -> bool:
    r, p = _norm(ref), _norm(pattern)
    if any(c in p for c in "*?["):
        return fnmatch.fnmatch(r, p) or fnmatch.fnmatch(r, p.replace("**/", ""))
    return r == p or r.startswith(p + "/")


class Attributor:
    """Decides which skill an event belongs to: named skill > path rule > source-note tags > Inbox."""

    def __init__(self, skills, notes_dirs: list[str] | None = None):
        self.skills = {s.slug: s for s in skills}
        self.notes_dirs = [d for d in (notes_dirs or []) if os.path.isdir(os.path.expanduser(d))]
        self._tags_cache: dict[str, set[str]] = {}

    def _note_tags(self, ref: str) -> set[str]:
        if ref in self._tags_cache:
            return self._tags_cache[ref]
        tags: set[str] = set()
        note = None
        if ref.lower().endswith(".md") and os.path.isfile(ref):
            note = ref
        elif ref.lower().endswith(".pdf"):
            for d in self.notes_dirs:
                note = sn.find_note_for_pdf(os.path.expanduser(d), ref)
                if note:
                    break
        if note:
            try:
                fm = sn.read_frontmatter(open(note, encoding="utf-8").read())
                for key in ("skills", "tags", "skill"):
                    v = fm.get(key)
                    vals = v if isinstance(v, list) else [v] if v else []
                    tags.update(str(x).strip().lstrip("#").lower() for x in vals if str(x).strip())
            except OSError:
                pass
        self._tags_cache[ref] = tags
        return tags

    def skill_for(self, ev: dict) -> str:
        if ev.get("skill") in self.skills:
            return ev["skill"]
        ref = ev.get("ref")
        if ref:
            for s in self.skills.values():
                if any(path_matches(ref, p) for p in getattr(s, "workdirs", s.paths)):
                    return s.slug
            tags = self._note_tags(ref) - {"source"}
            if tags:
                for s in self.skills.values():
                    if tags & ({t.lower() for t in s.tags} | {s.slug}):
                        return s.slug
        return INBOX


def effective(events: list[dict], attributor: Attributor) -> list[dict]:
    """Apply the append-only edits (assign, undo) and attribute every remaining event to a skill."""
    assigned, undone = {}, set()
    for ev in events:
        if ev.get("kind") == "assign" and ev.get("target"):
            assigned[ev["target"]] = ev.get("skill") or ""
        elif ev.get("kind") == "undo" and ev.get("target"):
            undone.add(ev["target"])
    out = []
    for ev in events:
        if ev.get("kind") in ("assign", "undo") or ev.get("id") in undone:
            continue
        e = dict(ev)
        e["skill"] = assigned.get(ev.get("id")) or attributor.skill_for(ev)
        e["score"] = score(e)
        if e["score"] > 0:
            out.append(e)
    out.sort(key=lambda e: e["ts"])
    return out


# ------------------------------------------------------------------ aggregation
def daily(events: list[dict], skill: str | None = None) -> dict[str, float]:
    d: dict[str, float] = defaultdict(float)
    for e in events:
        if skill is None or e["skill"] == skill:
            d[day_of(e)] += e["score"]
    return dict(d)


def thresholds(days: dict[str, float], end: dt.date) -> tuple[float, float, float, float]:
    """Quartiles of the non-zero days in the year before `end` (GitHub's way of picking the 4 greens), plus the
    busiest day, which always gets the darkest green (with few distinct values the quartiles collapse)."""
    start = (end - dt.timedelta(days=365)).isoformat()
    return quartiles([v for k, v in days.items() if start < k <= end.isoformat()])


def quartiles(values) -> tuple[float, float, float, float]:
    """(q1, q2, q3, max) of the non-zero values: the cut-offs for the four shades of a contribution grid."""
    vals = sorted(v for v in values if v > 0)
    if not vals:
        return (1, 2, 3, float("inf"))

    def q(p):
        return vals[min(len(vals) - 1, int(p * (len(vals) - 1) + 0.5))]
    return (q(0.25), q(0.5), q(0.75), vals[-1])


def level(v: float, t: tuple) -> int:
    if v <= 0:
        return 0
    if v >= t[3]:
        return 4
    return 1 if v <= t[0] else 2 if v <= t[1] else 3 if v <= t[2] else 4


def streaks(days: dict[str, float], today: dt.date) -> tuple[int, int]:
    """(current, longest). The current streak survives a quiet today: it counts back from yesterday."""
    active = {k for k, v in days.items() if v > 0}
    cur = 0
    d = today if today.isoformat() in active else today - dt.timedelta(days=1)
    while d.isoformat() in active:
        cur += 1
        d -= dt.timedelta(days=1)
    longest = run = 0
    prev = None
    for k in sorted(active):
        day = dt.date.fromisoformat(k)
        run = run + 1 if prev and (day - prev).days == 1 else 1
        longest = max(longest, run)
        prev = day
    return cur, longest


@dataclass
class Cell:
    date: str
    value: float
    level: int
    count: int
    inside: bool


def year_grid(days: dict[str, float], counts: dict[str, int], end: dt.date, start: dt.date | None = None):
    """Columns of 7 cells (Sun..Sat) from `start` (default: a year before `end`) to `end`, plus month labels."""
    start = start or end - dt.timedelta(days=364)
    first = start - dt.timedelta(days=(start.weekday() + 1) % 7)      # back to Sunday
    t = thresholds(days, end)
    weeks, months, d = [], [], first
    while d <= end:
        col = []
        for _ in range(7):
            k = d.isoformat()
            inside = start <= d <= end
            v = days.get(k, 0.0) if inside else 0.0
            col.append(Cell(k, round(v, 2), level(v, t) if inside else 0, counts.get(k, 0) if inside else 0, inside))
            d += dt.timedelta(days=1)
        first_in = next((c for c in col if c.inside and c.date[8:] <= "07"), None)
        if first_in and (not months or months[-1][1] != first_in.date[:7]):
            months.append((len(weeks), first_in.date[:7]))
        weeks.append(col)
    return weeks, months


def counts_by_day(events: list[dict], skill: str | None = None) -> dict[str, int]:
    c: Counter = Counter()
    for e in events:
        if skill is None or e["skill"] == skill:
            c[day_of(e)] += 1
    return dict(c)


def share(events: list[dict], key: str, since: str = "") -> list[tuple[str, float]]:
    """Total score grouped by `key` ("skill" or "kind"), largest first."""
    c: dict[str, float] = defaultdict(float)
    for e in events:
        if e["ts"][:10] >= since:
            c[e.get(key) or ""] += e["score"]
    return sorted(c.items(), key=lambda kv: -kv[1])


def weekly(days: dict[str, float], end: dt.date, weeks: int = 12) -> list[tuple[str, float]]:
    """Score per week (weeks start on Monday) for the last `weeks` weeks, oldest first."""
    monday = end - dt.timedelta(days=end.weekday())
    out = []
    for i in range(weeks - 1, -1, -1):
        ws = monday - dt.timedelta(weeks=i)
        total = sum(days.get((ws + dt.timedelta(days=j)).isoformat(), 0) for j in range(7))
        out.append((ws.isoformat(), round(total, 2)))
    return out
