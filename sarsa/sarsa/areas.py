"""Life areas: notebooks for the parts of your life that have no curriculum (health, money, people, home...).

An area is a notebook like a skill (skills/<slug>/README.md), marked `kind: area` in its frontmatter. Instead of
lessons it has trackers, a journal and a monthly review, all plain Markdown you can read and edit in Obsidian:

  kind: area
  private: "true"                     # left out of everything sent to Gisa (the default for areas)
  trackers:
    - "Workout | habit | mon wed fri"   # a yes/no habit; days are optional (every day when left out)
    - "Sleep | number h | >= 7"         # a number with an optional unit and an optional goal
    - "Mood | scale 1-5"                # a rating

  skills/<slug>/journal/2026-12.md     "## 2026-12-13" headings, then "- 14:02 what happened" lines

Tracking happens three ways, and all of them count the same:
  1. in Sarsa (the area's Today panel, or the quick log), which appends habit / metric / journal events;
  2. in an Obsidian daily note: `workout:: yes`, `sleep:: 7.5` (Dataview's inline fields) in Daily/2026-12-13.md;
  3. by writing in the journal file directly.
A day's value is the last one recorded that day, so logging the same thing twice never double-counts (see
latest_per_day). Unticking a habit in Sarsa undoes that day's events for it.
"""
from __future__ import annotations

import datetime as dt
import glob
import os
import re
from dataclasses import dataclass, field

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
KINDS = ("habit", "number", "scale")
YES = {"yes", "y", "true", "done", "x", "1", "✓", "✅"}
NO = {"no", "n", "false", "0", "skip", "skipped", "-"}


@dataclass
class Tracker:
    name: str
    kind: str = "habit"                 # habit | number | scale
    unit: str = ""                      # number: "h", "kg", "PHP"
    days: list[int] = field(default_factory=list)      # habit: weekdays it's due (0 = Monday); empty = every day
    op: str = ""                        # number/scale goal: ">=" or "<="
    target: float | None = None
    low: int = 1                        # scale range
    high: int = 5

    @property
    def id(self) -> str:
        """The key used in events and in daily notes (`sleep::`)."""
        return key_of(self.name)

    def due(self, day: dt.date) -> bool:
        return self.kind == "habit" and (not self.days or day.weekday() in self.days)

    def met(self, value: float | None) -> bool | None:
        """Whether a day's value meets the goal (None when there's no goal or no value)."""
        if value is None:
            return None
        if self.kind == "habit":
            return value > 0
        if self.target is None or not self.op:
            return None
        return value >= self.target if self.op == ">=" else value <= self.target

    @property
    def goal_text(self) -> str:
        if self.kind == "habit":
            return "every day" if not self.days else " · ".join(WEEKDAYS[d].title() for d in self.days)
        if self.target is None:
            return f"{self.low}–{self.high}" if self.kind == "scale" else ""
        word = "at least" if self.op == ">=" else "at most"
        return f"{word} {fmt(self.target)}{(' ' + self.unit) if self.unit else ''}"

    def line(self) -> str:
        """The frontmatter form; parse(line()) gives the same tracker back."""
        if self.kind == "habit":
            parts = [self.name, "habit"] + ([" ".join(WEEKDAYS[d] for d in self.days)] if self.days else [])
        elif self.kind == "scale":
            parts = [self.name, f"scale {self.low}-{self.high}"] + ([f"{self.op} {fmt(self.target)}"] if self.op else [])
        else:
            parts = [self.name, ("number " + self.unit).strip()] + ([f"{self.op} {fmt(self.target)}"] if self.op else [])
        return " | ".join(parts)


def key_of(name: str) -> str:
    """A tracker's key: lower case, words joined by "-". Letters of any script count (読書 stays 読書)."""
    return re.sub(r"[\W_]+", "-", str(name).lower()).strip("-") or "tracker"


DAY_WORDS = {w: i for i, names in enumerate([("mon", "monday", "mondays"), ("tue", "tues", "tuesday", "tuesdays"),
                                             ("wed", "weds", "wednesday", "wednesdays"),
                                             ("thu", "thur", "thurs", "thursday", "thursdays"),
                                             ("fri", "friday", "fridays"), ("sat", "saturday", "saturdays"),
                                             ("sun", "sunday", "sundays")]) for w in names}


def fmt(n) -> str:
    try:
        f = float(n)
    except (TypeError, ValueError):
        return str(n)
    return str(int(f)) if f == int(f) else f"{f:g}"


GOAL = re.compile(r"^(>=|<=|≥|≤|>|<|at least|at most|min|max)\s*(-?\d+(?:\.\d+)?)\s*(.*)$", re.I)


def parse(line: str) -> Tracker | None:
    """"Name | habit | mon wed fri", "Name | number kg | <= 80", "Name | scale 1-10". Unknown kinds become habits."""
    parts = [p.strip() for p in str(line).split("|")]
    if not parts or not parts[0]:
        return None
    t = Tracker(name=parts[0][:60])
    spec = (parts[1] if len(parts) > 1 else "habit").split()
    kind = spec[0].lower() if spec else "habit"
    if kind in ("number", "num", "count", "amount"):
        t.kind, t.unit = "number", " ".join(spec[1:])[:16]
    elif kind in ("scale", "rating"):
        t.kind = "scale"
        m = re.match(r"(\d+)\s*[-–]\s*(\d+)", " ".join(spec[1:]))
        if m and int(m.group(1)) < int(m.group(2)):
            t.low, t.high = int(m.group(1)), int(m.group(2))
    else:
        t.kind = "habit"
    for rule in parts[2:]:
        g = GOAL.match(rule)
        if g and t.kind != "habit":
            op = g.group(1).lower()
            t.op = ">=" if op in (">=", "≥", ">", "at least", "min") else "<="
            t.target = float(g.group(2))
            continue
        days = [DAY_WORDS[w] for w in re.findall(r"[a-z]+", rule.lower()) if w in DAY_WORDS]   # whole words: not "monthly"
        if t.kind == "habit" and days:
            t.days = sorted(set(days))
    return t


def trackers_of(skill) -> list[Tracker]:
    out, seen = [], set()
    for line in getattr(skill, "trackers", []) or []:
        t = parse(line)
        if t and t.id not in seen:
            seen.add(t.id)
            out.append(t)
    return out


# ------------------------------------------------------------------ starter areas
TEMPLATES = {
    "health": ("Health", "Sleep well, move often, and feel good in my body.",
               ["Workout | habit | mon wed fri", "Sleep | number h | >= 7", "Water | number glasses | >= 8",
                "Energy | scale 1-5"]),
    "money": ("Money", "Know where my money goes and save every month.",
              ["Spending | number PHP", "Logged expenses | habit", "No-spend day | habit"]),
    "people": ("Relationships", "Stay close to the people who matter.",
               ["Reached out to someone | habit", "Quality time | number h"]),
    "career": ("Career", "Grow at work on purpose, not by accident.",
               ["Deep work | number h | >= 2", "Shipped something | habit | mon tue wed thu fri"]),
    "home": ("Home", "A home that's easy to live in.",
             ["Tidy up | habit", "Chores done | number"]),
    "mind": ("Mind", "Rest, reflect and stay curious.",
             ["Meditate | habit", "Journal | habit", "Mood | scale 1-5"]),
}


# ------------------------------------------------------------------ journal
def journal_dir(skill) -> str:
    return os.path.join(skill.folder, "journal")


def add_journal(skill, text: str, when: dt.datetime | None = None) -> str:
    """Append an entry to this month's journal file. Returns the file."""
    when = when or dt.datetime.now()
    text = " ".join(str(text).split())          # one entry is one line, so the file stays easy to read and parse
    if not text:
        return ""
    os.makedirs(journal_dir(skill), exist_ok=True)
    path = os.path.join(journal_dir(skill), when.strftime("%Y-%m") + ".md")
    day = when.strftime("%Y-%m-%d")
    existing = open(path, encoding="utf-8").read() if os.path.exists(path) else f"# {skill.title}: {when:%B %Y}\n"
    lines = existing.rstrip("\n").splitlines()
    heading = re.compile(rf"^##\s+{day}(?!\d)")            # "## 2026-12-13" or "## 2026-12-13 Sunday" (from Obsidian)
    start = next((i for i, line in enumerate(lines) if heading.match(line)), None)
    if start is None:
        lines += ["", f"## {day}"]
        start = len(lines) - 1
    # insert at the end of that day's section (days are written in order, but a past day may be edited later)
    at = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            at = i
            while at > start + 1 and not lines[at - 1].strip():
                at -= 1
            break
    lines.insert(at, f"- {when:%H:%M} {text}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


ENTRY = re.compile(r"^- (?:(\d{1,2}:\d{2})\s+)?(.+)$")


def journal(skill, limit: int = 200) -> list[dict]:
    """Entries, newest first: {"day", "time", "text"}. Everything under a "## YYYY-MM-DD" heading counts, so
    entries you write in Obsidian show up too (a plain paragraph is one entry)."""
    out = []
    for path in sorted(glob.glob(os.path.join(journal_dir(skill), "*.md"))):
        day = ""
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
        except OSError:
            continue
        gap = True
        for line in lines:
            h = re.match(r"^##\s+(\d{4}-\d{2}-\d{2})", line)
            if h:
                day, gap = h.group(1), True
                continue
            if not line.strip():
                gap = True
                continue
            if not day or line.startswith("#"):
                continue
            m = ENTRY.match(line.strip())
            if m:
                out.append({"day": day, "time": m.group(1) or "", "text": m.group(2).strip()})
            elif not gap and out and out[-1]["day"] == day:
                out[-1]["text"] += " " + line.strip()       # a line right below continues the entry (as in Markdown)
            else:
                out.append({"day": day, "time": "", "text": line.strip()})
            gap = False
    out.sort(key=lambda e: (e["day"], e["time"]), reverse=True)
    return out[:limit]


# ------------------------------------------------------------------ daily notes (Obsidian)
FIELD = re.compile(r"^\s*(?:[-*]\s+)?([^\W\d_][\w \-]*?)::\s*(.*?)\s*$")


def daily_values(folder: str, trackers: dict[str, list], since: str = "") -> list[dict]:
    """Inline fields from Obsidian daily notes named YYYY-MM-DD.md: `sleep:: 7.5`, `workout:: yes`. `trackers` maps
    a field key to [(area slug, Tracker)]. Returned as events (app "obsidian"), so the rest of Sarsa treats them like
    anything logged in the app."""
    out = []
    if not folder or not os.path.isdir(folder) or not trackers:
        return out
    for path in glob.glob(os.path.join(folder, "**", "*.md"), recursive=True):
        day = os.path.splitext(os.path.basename(path))[0]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or day < since:
            continue
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
        except OSError:
            continue
        for line in lines:
            m = FIELD.match(line)
            if not m:
                continue
            key = key_of(m.group(1))
            for slug, t in trackers.get(key, []):
                v = value_of(t, m.group(2))
                if v is None or (t.kind == "habit" and not v):      # "workout:: no" just means not done
                    continue
                out.append({"id": f"daily-{day}-{slug}-{key}", "ts": f"{day}T00:00:01", "app": "obsidian",
                            "kind": "habit" if t.kind == "habit" else "metric", "amount": v, "unit": t.unit,
                            "tracker": key, "skill": slug, "note": f"{t.name}: {m.group(2)}"})
    return out


def value_of(t: Tracker, raw) -> float | None:
    s = str(raw).strip().lower()
    if t.kind == "habit":
        if s in YES:
            return 1.0
        if s in NO:
            return 0.0
        return None
    m = re.match(r"^-?\d[\d,.]*", s.replace(" ", ""))
    if not m:
        return None
    num = m.group(0).rstrip(",.")
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", num):      # 1,500 or 12,000.50: commas group thousands
        num = num.replace(",", "")
    elif "," in num and "." not in num and num.count(",") == 1:  # 7,5: a decimal comma
        num = num.replace(",", ".")
    try:
        v = float(num)
    except ValueError:
        return None
    if t.kind == "scale" and not t.low <= v <= t.high:
        return None
    return v


# ------------------------------------------------------------------ per-day values and stats
def latest_per_day(events: list[dict]) -> list[dict]:
    """Keep one habit / metric event per area, tracker and day (the last), so a value logged twice, or in both
    Sarsa and a daily note, counts once. Other events pass through. Expects events oldest first."""
    last = {}
    for i, e in enumerate(events):
        if e.get("kind") in ("habit", "metric") and e.get("tracker"):
            last[(e.get("skill"), e["tracker"], e["ts"][:10])] = i
    keep = set(last.values())
    return [e for i, e in enumerate(events)
            if not (e.get("kind") in ("habit", "metric") and e.get("tracker")) or i in keep]



def day_values(events: list[dict], slug: str, tracker: str) -> dict[str, float]:
    """The value of one tracker per day: the last one recorded that day wins (so re-logging corrects, never adds).
    Expects effective events (undone ones already removed), oldest first."""
    out: dict[str, float] = {}
    for e in events:
        if e.get("skill") == slug and e.get("tracker") == tracker and e.get("kind") in ("habit", "metric"):
            try:
                out[e["ts"][:10]] = float(e.get("amount") or 0)
            except (TypeError, ValueError):
                continue
    return out


def habit_streak(t: Tracker, values: dict[str, float], today: dt.date) -> int:
    """Due days in a row that were done, counting back from today (today only counts once it's done; days the
    habit isn't due are skipped)."""
    n, d = 0, today
    for _ in range(800):
        key = d.isoformat()
        if t.due(d):
            if values.get(key, 0) > 0:
                n += 1
            elif d != today:
                break
        d -= dt.timedelta(days=1)
    return n


def summary(t: Tracker, values: dict[str, float], today: dt.date, days: int = 28) -> dict:
    """What an area page shows for one tracker over the last `days` days."""
    span = [today - dt.timedelta(days=i) for i in range(days - 1, -1, -1)]
    cells = []
    for d in span:
        v = values.get(d.isoformat())
        cells.append({"day": d.isoformat(), "value": v, "due": t.due(d) if t.kind == "habit" else True,
                      "met": t.met(v), "label": d.strftime("%a %d %b")})
    out = {"t": t, "cells": cells, "today": values.get(today.isoformat())}
    if t.kind == "habit":
        due = [c for c in cells if c["due"] and c["day"] != today.isoformat()] + \
              ([cells[-1]] if cells[-1]["due"] and cells[-1]["value"] else [])
        done = sum(1 for c in due if (c["value"] or 0) > 0)
        out.update(streak=habit_streak(t, values, today), rate=round(100 * done / len(due)) if due else None,
                   done=done, due=len(due))
    else:
        vals = [c["value"] for c in cells if c["value"] is not None]
        out.update(n=len(vals), avg=round(sum(vals) / len(vals), 1) if vals else None,
                   last=vals[-1] if vals else None, lo=min(vals) if vals else None, hi=max(vals) if vals else None,
                   hit=sum(1 for c in cells if c["met"]), goal_days=sum(1 for c in cells if c["met"] is not None))
        out["spark"] = spark_points(cells, t)
    return out


def spark_points(cells: list[dict], t: Tracker, w: int = 280, h: int = 56, pad: int = 4) -> dict:
    """SVG polyline points for a number tracker (gaps where nothing was logged), plus the goal line's y."""
    vals = [c["value"] for c in cells if c["value"] is not None]
    lo, hi = (t.low, t.high) if t.kind == "scale" else ((min(vals + ([t.target] if t.target is not None else [])),
                                                          max(vals + ([t.target] if t.target is not None else [])))
                                                         if vals else (0, 1))
    if hi == lo:
        lo, hi = lo - 1, hi + 1
    step = (w - 2 * pad) / max(len(cells) - 1, 1)

    def y(v):
        return round(h - pad - (v - lo) / (hi - lo) * (h - 2 * pad), 1)
    segs, cur, dots = [], [], []
    for i, c in enumerate(cells):
        if c["value"] is None:
            if cur:
                segs.append(cur)
            cur = []
            continue
        pt = (round(pad + i * step, 1), y(c["value"]))
        cur.append(pt)
        dots.append({"x": pt[0], "y": pt[1], "met": c["met"], "label": f"{c['label']}: {fmt(c['value'])}"})
    if cur:
        segs.append(cur)
    return {"w": w, "h": h, "segs": [" ".join(f"{x},{yy}" for x, yy in s) for s in segs], "dots": dots,
            "goal_y": y(t.target) if t.target is not None and vals else None}
