"""Recall: spaced review of what you highlighted, so reading turns into remembering.

Every highlight in your source notes (Kulo's exported highlights, or "> quote (p. 5)" lines you write yourself) is a
card. The card hides one key word of the passage; you recall it, reveal the passage, and say how it went:
Again, Hard, Good or Easy. Good cards come back after longer and longer gaps (1 day, 3, about a week, a few
weeks...), cards you forget come back tomorrow. This is the SM-2 schedule that Anki and SuperMemo popularised.

Nothing is stored per card: each answer is an append-only "recall" event (card id + grade) in the activity log, so two
computers never conflict and the schedule is rebuilt from history. A card's id comes from its note and the
highlight's own id (page + text), so editing elsewhere in the note doesn't reset it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
from dataclasses import dataclass, field

from . import sourcenote as sn

GRADES = {0: "Again", 1: "Hard", 2: "Good", 3: "Easy"}
NEW_PER_DAY = 10
MIN_CHARS = 40          # shorter highlights ("Keynes", "p-values") make poor cards
_STOP = set("""about above after again against because before being below between could doing during every
further having itself might other ought should their theirs there these those through under until where which while
would yourself people however therefore although whether within without another really things""".split())


@dataclass
class Card:
    id: str
    text: str
    page: str
    comment: str
    note: str                  # the source note's path
    title: str                 # the source's title
    skill: str = ""
    answer: str = ""           # the hidden word
    front: str = ""            # the text with the word hidden
    reviews: list = field(default_factory=list)       # [(date, grade)] oldest first

    @property
    def is_new(self) -> bool:
        return not self.reviews


def _hide(text: str) -> tuple[str, str]:
    """Hide the most telling word: the longest uncommon word (ties: the first). Short of one, hide nothing."""
    words = [(m.start(), m.group()) for m in re.finditer(r"[^\W\d_][\w'’\-]*", text)]
    best = None
    for pos, w in words:
        low = w.lower().strip("'’-")
        if len(low) < 6 or low in _STOP:
            continue
        if best is None or len(w) > len(best[1]):
            best = (pos, w)
    if not best:
        return text, ""
    pos, w = best
    return text[:pos] + "_" * min(max(len(w), 5), 12) + text[pos + len(w):], w


def card_id(note_path: str, h: sn.Highlight) -> str:
    base = os.path.splitext(os.path.basename(note_path))[0].lower()
    return "c-" + hashlib.blake2b(f"{base}|{h.id}".encode(), digest_size=5).hexdigest()


def cards_in(note_path: str) -> list[Card]:
    try:
        text = open(note_path, encoding="utf-8").read()
    except OSError:
        return []
    fm = sn.read_frontmatter(text)
    title = str(fm.get("title") or os.path.splitext(os.path.basename(note_path))[0])
    out = []
    for h in sn.parse_highlights(text):
        if h.kind == "strike" or len(h.text.strip()) < MIN_CHARS:
            continue
        c = Card(card_id(note_path, h), h.text.strip(), h.page, h.comment, note_path, title)
        c.front, c.answer = _hide(c.text)
        out.append(c)
    return out


def collect(folders: list[str], skill_for=None, limit: int = 3000) -> list[Card]:
    """Cards from every source note in these folders (each note once). `skill_for(path)` names a card's skill."""
    seen, out = set(), []
    for d in folders:
        if not d or not os.path.isdir(d):
            continue
        for path in sn.find_notes(d):
            key = os.path.normcase(os.path.abspath(path))
            if key in seen:
                continue
            seen.add(key)
            for c in cards_in(path):
                c.skill = skill_for(path) if skill_for else ""
                out.append(c)
                if len(out) >= limit:
                    return out
    return out


def attach_history(cards: list[Card], events: list[dict]) -> None:
    by_id = {c.id: c for c in cards}
    for e in events:
        if e.get("kind") == "recall" and e.get("card") in by_id:
            try:
                g = int(e.get("amount"))
            except (TypeError, ValueError):
                continue
            if g in GRADES:
                by_id[e["card"]].reviews.append((e["ts"][:10], g))


def schedule(reviews: list[tuple[str, int]]) -> tuple[str, int, float]:
    """(due date, interval in days, ease) after these reviews. SM-2 with four buttons."""
    interval, ease, reps, last = 0, 2.5, 0, None
    for day, g in reviews:
        last = day
        if g == 0:
            reps, interval, ease = 0, 1, max(1.3, ease - 0.2)
            continue
        reps += 1
        if reps == 1:
            interval = {1: 1, 2: 2, 3: 4}[g]
        elif reps == 2:
            interval = 3 if g == 1 else 6 if g == 2 else 8
        else:
            interval = max(interval + 1, round(interval * (1.2 if g == 1 else ease * (1.3 if g == 3 else 1))))
        ease = max(1.3, ease + {1: -0.15, 2: 0.0, 3: 0.15}[g])
    if last is None:
        return "", 0, ease
    due = dt.date.fromisoformat(last) + dt.timedelta(days=interval)
    return due.isoformat(), interval, ease


def queue(cards: list[Card], today: dt.date, events: list[dict], new_per_day: int = NEW_PER_DAY) -> dict:
    """Today's work: cards due (oldest due first), then up to `new_per_day` new ones minus those already started
    today. Returns {"due": [...], "new": [...], "done_today": n, "total": n, "learned": n}."""
    t = today.isoformat()
    due, new = [], []
    for c in cards:
        if c.is_new:
            new.append(c)
            continue
        when, _, _ = schedule(c.reviews)
        if when <= t:
            due.append((when, c))
    due.sort(key=lambda x: x[0])
    today_events = [e for e in events if e.get("kind") == "recall" and e["ts"][:10] == t]
    started_today = {e.get("card") for e in today_events
                     if not any(d < t for d, _ in next((c.reviews for c in cards if c.id == e.get("card")), []))}
    room = max(0, new_per_day - len(started_today))
    new.sort(key=lambda c: (c.title.lower(), c.page, c.id))
    return {"due": [c for _, c in due], "new": new[:room], "done_today": len(today_events), "total": len(cards),
            "learned": sum(1 for c in cards if not c.is_new)}
