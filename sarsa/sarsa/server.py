"""Sarsa's local web app: profile, skills, curriculum, insights, quizzes, inbox and weekly reviews."""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import quote, urlparse

import markdown as md
from flask import Flask, abort, jsonify, redirect, render_template, request, url_for
from markupsafe import Markup

from . import ai, areas, contrib, recall, gitsrc, graph, linkread, store, sync, tools, vault, videoread
from . import goals as gl
from . import activity as act
from . import sourcenote as sn
from .contrib import KIND_LABEL

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, template_folder=os.path.join(HERE, "templates"), static_folder=os.path.join(HERE, "static"))
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024      # uploads to a skill's files/ folder


# ------------------------------------------------------------------ app window: stop after it's closed
LAST_SEEN = time.time()      # last request from any Sarsa page
IDLE_EXIT = 0                # seconds; set by `python -m sarsa --app` (0: run until stopped)


@app.get("/alive")
def alive():
    """Open pages ping this, so a Sarsa started as an app window knows when its last window has closed."""
    return "", 204


# ------------------------------------------------------------------ safety: only this computer's browser
@app.before_request
def same_origin_only():
    global LAST_SEEN
    LAST_SEEN = time.time()                            # a Sarsa window is still open (see /alive)
    host = (request.host or "").split(":")[0]
    if host not in ("127.0.0.1", "localhost") and not app.testing:
        abort(403)                                     # blocks DNS-rebinding pages
    if request.method == "POST":
        src = request.headers.get("Origin") or request.headers.get("Referer")
        if src and urlparse(src).netloc != request.host:
            abort(403)                                 # blocks other websites posting to Sarsa


# ------------------------------------------------------------------ state
@dataclass
class State:
    skills: list
    by_slug: dict
    events: list
    git_errors: dict
    cfg: dict
    today: dt.date
    checkins: dict          # day -> mood 1..5 (the last check-in of that day)


def today() -> dt.date:
    fixed = os.environ.get("SARSA_TODAY")              # tests pin the date
    return dt.date.fromisoformat(fixed) if fixed else dt.date.today()


_NAME = None


def user_name() -> str:
    global _NAME
    if _NAME is None:
        import subprocess
        try:
            _NAME = subprocess.run(["git", "config", "--global", "user.name"], capture_output=True, text=True,
                                   timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            _NAME = ""
    return _NAME or "You"


def load() -> State:
    home = store.home()
    skills = store.skills()
    for s in skills:
        store.ensure_dirs(s)                 # every skill's folders exist (and so show in Obsidian)
    cfg = store.settings()
    commits, errors = gitsrc.commit_events(skills, home, cfg.get("git_email", ""), cfg.get("github_user", ""))
    attributor = contrib.Attributor(skills, cfg.get("notes_dirs", []))
    raw = act.read_events(home)
    events = areas.latest_per_day(contrib.effective(raw + commits + daily_note_events(skills, cfg), attributor))
    return State(skills, {s.slug: s for s in skills}, events, errors, cfg, today(), checkins_from(raw))


def daily_dir(cfg: dict) -> str:
    """Obsidian daily notes: sarsa.json "daily_dir" (relative to the vault), else the vault's Daily/ folder."""
    return store.resolve_dir(cfg.get("daily_dir") or "Daily")


def daily_note_events(skills, cfg: dict) -> list[dict]:
    """`sleep:: 7.5` lines in daily notes, for every life area with a tracker of that name."""
    keys: dict[str, list] = defaultdict(list)
    for s in skills:
        if s.is_area:
            for t in areas.trackers_of(s):
                keys[t.id].append((s.slug, t))
    if not keys:
        return []
    return sorted(areas.daily_values(daily_dir(cfg), keys), key=lambda e: e["ts"])


MOODS = ["Drained", "Tired", "Neutral", "Focused", "Energized"]


def _dial():
    """Where each mood sits on the check-in dial (0 deg = top, clockwise), for the SVG."""
    import math
    out = []
    for i, name in enumerate(MOODS):
        a = math.radians(-120 + 60 * i)
        out.append({"m": i + 1, "name": name, "deg": -120 + 60 * i,
                    "tx": round(105 + 92 * math.sin(a), 1), "ty": round(105 - 92 * math.cos(a), 1),
                    "kx": round(105 + 64 * math.sin(a), 1), "ky": round(105 - 64 * math.cos(a), 1)})
    return out


DIAL = _dial()


def checkins_from(raw: list[dict]) -> dict[str, int]:
    """How you felt each day: the day's last check-in (1 drained .. 5 energized). Check-ins aren't scored."""
    undone = {e.get("target") for e in raw if e.get("kind") == "undo"}
    out = {}
    for e in raw:
        if e.get("kind") == "checkin" and e.get("id") not in undone:
            try:
                out[contrib.day_of(e)] = min(max(int(float(e.get("amount") or 3)), 1), 5)
            except (TypeError, ValueError):
                continue
    return out


def mood_stats(st: State) -> dict:
    """Average points on days you felt each way, and the last 14 days of check-ins."""
    days = contrib.daily(st.events)
    by = {m: [] for m in range(1, 6)}
    for d, m in st.checkins.items():
        by[m].append(days.get(d, 0.0))
    avg = [(MOODS[m - 1], round(sum(v) / len(v), 1) if v else 0.0, len(v)) for m, v in by.items()]
    recent = []
    for i in range(13, -1, -1):
        d = (st.today - dt.timedelta(days=i)).isoformat()
        recent.append((d, st.checkins.get(d), round(days.get(d, 0.0), 1)))
    best = max((a for a in avg if a[2] >= 2), key=lambda a: a[1], default=None)
    return {"avg": avg, "recent": recent, "best": best, "count": len(st.checkins)}


def guided(st: State, limit: int = 3) -> list[dict]:
    """The next lesson of each skill (pinned first, then most recently active), as session cards."""
    order = sorted(st.skills, key=lambda s: (s.pinned, last_active(st, s.slug)), reverse=True)
    out = []
    for s in order:
        lsn = next_up(s)
        if lsn:
            out.append({"skill": s, "lesson": lsn, "minutes": lsn.minutes or 25})
        if len(out) >= limit:
            break
    return out


def record(kind: str, **kw):
    return act.record("sarsa", kind, home=store.home(), **kw)


# ------------------------------------------------------------------ formatting
def fmt_minutes(m) -> str:
    m = int(round(float(m or 0)))
    h, mm = divmod(m, 60)
    return (f"{h}h {mm:02d}m" if mm else f"{h}h") if h else f"{mm}m"


def fmt_num(n) -> str:
    n = float(n or 0)
    return f"{n:,.0f}" if n >= 10 or n == int(n) else f"{n:.1f}"


def base(ref: str) -> str:
    return os.path.basename(str(ref).rstrip("/\\")) or str(ref)


def describe(e: dict) -> str:
    k, a, note, ref = e["kind"], e.get("amount") or 0, e.get("note") or "", e.get("ref") or ""
    if k == "log":
        return f"Studied for {fmt_minutes(a)}" + (f": {note}" if note else "")
    if k == "lesson":
        return f"Completed “{note}”"
    if k == "quiz":
        return f"Quiz on “{note}”: {round(float(a) * 100)}%"
    if k == "read":
        return f"Read {fmt_num(a)} pages of {base(ref)}"
    if k == "highlight":
        return f"Made {fmt_num(a)} highlight{'s' if a != 1 else ''} in {base(ref)}"
    if k == "write":
        return f"Wrote {fmt_num(a)} words in {base(ref)}"
    if k == "source-note":
        return f"Source note for {base(ref)}" + (f" ({note})" if note else "")
    if k == "commit":
        return f"{note}"
    if k == "habit":
        return f"Did {note or e.get('tracker', 'a habit')}"
    if k == "metric":
        return note or f"Logged {fmt_num(a)}"
    if k == "journal":
        return f"Journal: {note}" if note else "Wrote in the journal"
    if k == "recall":
        return f"Recalled a passage from {note}" if note else "Recalled a passage"
    return note or k


def summarize(events: list[dict], st: State) -> list[str]:
    """GitHub-style lines for a month: 'Studied Statistics for 3h 20m in 5 sessions'."""
    groups: dict[tuple, list] = defaultdict(list)
    for e in events:
        groups[(e["skill"], e["kind"])].append(e)
    lines = []
    for (slug, kind), evs in sorted(groups.items(), key=lambda kv: -sum(x["score"] for x in kv[1])):
        name = st.by_slug[slug].title if slug in st.by_slug else "Unsorted"
        n, amt = len(evs), sum(float(x.get("amount") or 0) for x in evs)
        s = "s" if n != 1 else ""
        text = {
            "log": f"Studied {name} for {fmt_minutes(amt)} in {n} session{s}",
            "lesson": f"Completed {n} lesson{s} in {name}",
            "quiz": f"Took {n} quiz{'zes' if n != 1 else ''} in {name}, averaging {round(amt / n * 100)}%",
            "read": f"Read {fmt_num(amt)} pages for {name}",
            "highlight": f"Made {fmt_num(amt)} highlights for {name}",
            "write": f"Wrote {fmt_num(amt)} words for {name}",
            "source-note": f"Created {n} source note{s} for {name}",
            "commit": f"Made {n} commit{s} in {name}'s repos",
            "habit": f"Kept {n} habit{s} in {name}",
            "metric": f"Tracked {n} number{s} in {name}",
            "journal": f"Wrote {n} journal entr{'ies' if n != 1 else 'y'} in {name}",
            "recall": f"Recalled {n} passage{s} for {name}",
        }.get(kind, f"{n} × {kind} in {name}")
        if slug not in st.by_slug:
            text = text.replace(f" for {name}", " (in Inbox)").replace(f" in {name}'s repos", "").replace(f" in {name}", " (in Inbox)")
        lines.append({"text": text, "slug": slug, "kind": kind,
                      "color": st.by_slug[slug].color if slug in st.by_slug else "var(--muted)"})
    return lines


def render_md(text: str) -> Markup:
    return Markup(md.markdown(text or "", extensions=["extra", "sane_lists"]))


def nice_path(path) -> str:
    """A path as the person thinks of it: inside the vault that holds Sarsa's folder (vault-relative), else ~/…,
    never the machine's full C:\\Users\\… form. The full path still goes in a title attribute where it helps."""
    if not path:
        return ""
    p = os.path.abspath(os.path.expanduser(str(path)))
    vault = os.path.dirname(os.path.abspath(store.home()))
    for root, prefix in ((vault, ""), (os.path.expanduser("~"), "~/")):
        try:
            rel = os.path.relpath(p, root)
        except ValueError:                       # another drive on Windows
            continue
        if not rel.startswith(".."):
            rel = "" if rel == "." else rel.replace(os.sep, "/")
            return (prefix + rel) if prefix else (os.path.basename(vault) + "/" + rel).rstrip("/")
    return p


app.jinja_env.filters.update(minutes=fmt_minutes, num=fmt_num, md=render_md, base=base, fmtv=areas.fmt, where=nice_path)
APP_NAMES = {"sarsa": "Sarsa", "kulo": "Kulo", "hain": "Hain", "gisa": "Gisa", "git": "Git commits",
             "isip": "Sarsa", "pagbabasa": "Kulo", "sulat": "Hain"}          # events recorded before the rename
app.jinja_env.globals.update(KIND_LABEL=KIND_LABEL, describe=describe, APP_NAMES=APP_NAMES)


@app.context_processor
def common():
    try:
        st = _cached_state()
        inbox, sk = sum(1 for e in st.events if not e["skill"]), st.skills
        lessons = {s.slug: [{"id": lsn.id, "title": lsn.title, "module": m.title}
                            for m in store.curriculum(s) for lsn in m.lessons if not lsn.done] for s in sk}
        life = [(s, area_view(st, s)) for s in sk if s.is_area]
    except Exception:  # noqa: BLE001
        inbox, sk, lessons, life = 0, [], {}, []
    shown = sync.last(store.home()) if request.args.get("sync") else {}
    try:
        goal_list = gl.goals()
    except OSError:
        goal_list = []
    return {"nav_inbox": inbox, "nav_skills": sk, "nav_lessons": lessons, "nav_life": life, "st_today": today(), "path": request.path, "sync_shown": shown,
            "import_goals": goal_list}


def _cached_state() -> State:
    from flask import g
    if "state" not in g:
        g.state = load()
    return g.state


# ------------------------------------------------------------------ pieces shared by pages
def totals(events: list[dict], since: str = "") -> dict:
    t = defaultdict(float)
    for e in events:
        if e["ts"][:10] >= since:
            t[e["kind"]] += float(e.get("amount") or 0) if e["kind"] in ("log", "read", "write", "highlight") else 1
    return t


def grid_for(st: State, skill: str | None, year: int | None):
    days = contrib.daily(st.events, skill)
    counts = contrib.counts_by_day(st.events, skill)
    if year:
        start, end = dt.date(year, 1, 1), min(dt.date(year, 12, 31), st.today)
    else:
        start, end = st.today - dt.timedelta(days=364), st.today
    weeks, months = contrib.year_grid(days, counts, end, start)
    total = sum(c.count for w in weeks for c in w)
    return {"weeks": weeks, "months": months, "total": total, "days": days}


def next_up(s) -> store.Lesson | None:
    for mod in store.curriculum(s):
        for lsn in mod.lessons:
            if not lsn.done:
                return lsn
    return None


def progress(s) -> tuple[int, int]:
    mods = store.curriculum(s)
    return sum(m.done for m in mods), sum(len(m.lessons) for m in mods)


def last_active(st: State, slug: str) -> str:
    for e in reversed(st.events):
        if e["skill"] == slug:
            return e["ts"][:10]
    return ""


def ago(day: str, ref: dt.date) -> str:
    if not day:
        return "no activity yet"
    n = (ref - dt.date.fromisoformat(day)).days
    return "today" if n <= 0 else "yesterday" if n == 1 else f"{n} days ago" if n < 30 else f"on {day}"


app.jinja_env.globals.update(ago=ago, user_name=user_name, raw_curriculum=lambda s: store.strip_ids(store.read_curriculum(s)),
                             MOODS=MOODS, DIAL=DIAL)


TRACK_WEEKS = 26


def skill_rows(st: State):
    rows = []
    for s in st.skills:
        days = contrib.daily(st.events, s.slug)
        lessons = [{"title": lsn.title, "done": lsn.done, "module": m.title}
                   for m in store.curriculum(s) for lsn in m.lessons]
        rows.append({"s": s, "done": sum(x["done"] for x in lessons), "total": len(lessons), "lessons": lessons,
                     "next": next((x for x in lessons if not x["done"]), None),
                     "spark": contrib.weekly(days, st.today, 12), "weeks": contrib.weekly(days, st.today, TRACK_WEEKS),
                     "last": last_active(st, s.slug), "score": sum(days.values()),
                     "streak": contrib.streaks(days, st.today)[0],
                     "area": area_view(st, s) if s.is_area else None})
    return rows


def tracker(st: State, rows: list[dict]) -> dict:
    """Every skill's last weeks side by side: one square per skill per week, shaded against all of them."""
    t = contrib.quartiles([v for r in rows for _, v in r["weeks"]])
    for r in rows:
        r["week_levels"] = [(w, v, contrib.level(v, t)) for w, v in r["weeks"]]
    since = (st.today - dt.timedelta(days=27)).isoformat()
    active = {e["skill"] for e in st.events if e["ts"][:10] >= since and e["skill"]}
    months = []
    for i, (w, _) in enumerate(rows[0]["weeks"] if rows else []):
        if not months or months[-1][1] != w[:7]:
            months.append((i, w[:7]))
    return {"active": len(active & {r["s"].slug for r in rows}), "skills": len(rows),
            "done": sum(r["done"] for r in rows), "total": sum(r["total"] for r in rows),
            "month_pts": round(sum(e["score"] for e in st.events if e["ts"][:10] >= since), 1),
            "months": months, "weeks": TRACK_WEEKS}


def share_bars(st: State, since: str):
    by_skill = [(st.by_slug[k].title if k in st.by_slug else "Unsorted",
                 st.by_slug[k].color if k in st.by_slug else "var(--heat-1)", v, k)
                for k, v in contrib.share(st.events, "skill", since)]
    by_kind = [(KIND_LABEL.get(k, k), v, k) for k, v in contrib.share(st.events, "kind", since)]
    total = sum(v for _, _, v, _ in by_skill) or 1
    return {"skills": [(n, c, v, v / total * 100, k) for n, c, v, k in by_skill],
            "kinds": [(n, v, v / total * 100, k) for n, v, k in by_kind], "total": total}


# ------------------------------------------------------------------ pages
@app.get("/")
def profile():
    st = _cached_state()
    year = request.args.get("year", type=int)
    day = request.args.get("day", "")
    grid = grid_for(st, None, year)
    days = grid["days"]
    cur, longest = contrib.streaks(days, st.today)
    since = (st.today - dt.timedelta(days=364)).isoformat()
    years = sorted({int(e["ts"][:4]) for e in st.events} | {st.today.year}, reverse=True)
    rows = skill_rows(st)
    pinned = [r for r in rows if r["s"].pinned] or sorted(rows, key=lambda r: -r["score"])[:6]
    months = []
    shown = [e for e in st.events if not day or e["ts"][:10] == day]
    by_month: dict[str, list] = defaultdict(list)
    for e in shown:
        by_month[e["ts"][:7]].append(e)
    for m in sorted(by_month, reverse=True)[:4]:
        lines = summarize(by_month[m], st)
        months.append((dt.date.fromisoformat(m + "-01").strftime("%B %Y"), lines[:6], len(lines) - 6))
    return render_template("profile.html", st=st, grid=grid, year=year, years=years, cur=cur, longest=longest,
                           mood=st.checkins.get(st.today.isoformat()), moods=mood_stats(st), sessions=guided(st),
                           totals=totals(st.events, since), pinned=pinned[:6], share=share_bars(st, since),
                           months=months, day=day, day_events=[e for e in shown][::-1][:50] if day else [],
                           life=[(x, area_view(st, x)) for x in st.skills if x.is_area], recall_left=_recall_left(st))


def _recall_left(st: State) -> int:
    try:
        q = recall.queue(recall_cards(st), st.today, st.events)
    except Exception:  # noqa: BLE001 - a broken note must never break the profile
        return 0
    return len(q["due"]) + len(q["new"])


@app.get("/skills")
def skills_page():
    st = _cached_state()
    q = request.args.get("q", "").strip().lower()
    sort = request.args.get("sort", "recent")
    kind = request.args.get("kind", "")
    rows = [r for r in skill_rows(st) if (not q or q in (r["s"].title + " " + " ".join(r["s"].tags)).lower())
            and (kind not in ("skill", "area") or r["s"].kind == kind)]
    key = {"recent": lambda r: r["last"] or "", "name": lambda r: r["s"].title.lower(),
           "progress": lambda r: r["done"] / r["total"] if r["total"] else 0, "effort": lambda r: r["score"]}
    rows.sort(key=key.get(sort, key["recent"]), reverse=sort != "name")
    view = "tracker" if request.args.get("view") == "tracker" else "list"
    if view == "tracker":
        rows = [r for r in rows if not r["s"].is_area]
    return render_template("skills.html", st=st, rows=rows, q=q, sort=sort, view=view, kind=kind,
                           templates=areas.TEMPLATES, n_areas=sum(1 for x in st.skills if x.is_area),
                           track=tracker(st, rows) if view == "tracker" else None)


@app.post("/skills/new")
def new_skill():
    title = request.form.get("title", "").strip()
    if not title:
        return redirect(url_for("skills_page"))
    s = store.create_skill(title, request.form.get("goal", ""), request.form.get("level", "new"),
                           request.form.get("tags", ""))
    return redirect(url_for("skill_page", slug=s.slug, tab="curriculum"))


TABS = ["overview", "workspace", "curriculum", "projects", "activity", "insights", "evaluate", "settings"]


def get_skill(st: State, slug: str):
    s = st.by_slug.get(slug)
    if not s:
        abort(404)
    return s


@app.get("/s/<slug>")
def skill_page(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    tab = request.args.get("tab", "overview")
    tabs = AREA_TABS if s.is_area else TABS
    if tab not in tabs:
        tab = "overview"
    if s.is_area and tab in ("overview", "journal"):
        return area_page(st, s, tab)
    days = contrib.daily(st.events, slug)
    evs = [e for e in st.events if e["skill"] == slug]
    mods = store.curriculum(s)
    done, total = progress(s)
    ctx = dict(st=st, s=s, tab=tab, tabs=tabs, mods=mods, done=done, total=total, nxt=next_up(s),
               streak=contrib.streaks(days, st.today), evs=evs, t=totals(evs),
               skill_goals=gl.goals_for(slug, gl.goals(), st.by_slug), n_projects=len(gl.projects(slug)))
    if tab == "projects":
        ctx["projects"] = gl.projects(slug)
        ctx["used_in"] = gl.projects_using(slug, st.skills)
        ctx["statuses"] = gl.STATUSES
    if tab == "overview":
        ctx["grid"] = grid_for(st, slug, None)
        ctx["recent"] = evs[::-1][:8]
    elif tab == "activity":
        ctx["recent"] = evs[::-1][:300]
    elif tab == "insights":
        ctx["weeks"] = contrib.weekly(days, st.today, 26)
        ctx["kinds"] = [(KIND_LABEL.get(k, k), v) for k, v in contrib.share(evs, "kind")]
        by_app = defaultdict(float)
        for e in evs:
            by_app[APP_NAMES.get(e.get("app", ""), e.get("app", ""))] += e["score"]
        ctx["apps"] = sorted(by_app.items(), key=lambda kv: -kv[1])
        ctx["modtime"] = module_time(s, mods, evs)
    elif tab == "evaluate":
        ctx["mastery"] = mastery(mods, evs)
        ctx["attempts"] = sorted(glob.glob(os.path.join(s.folder, "quizzes", "*.md")), reverse=True)[:12]
    elif tab == "workspace":
        ctx["ws"] = workspace(st, s)
        ctx["tools"] = tools.find()
        ctx["jobs"] = tools.jobs_for(slug)
        ctx["notes_target"] = gisa_notes_dir(st, s)
    elif tab == "settings":
        ctx["git_errors"] = {k: v for k, v in st.git_errors.items() if k in s.repos}
    ctx["draft"] = None
    return render_template("skill.html", **ctx)


# ------------------------------------------------------------------ life areas
AREA_TABS = ["overview", "journal", "workspace", "activity", "settings"]


def area_view(st: State, s) -> dict:
    """Everything an area's page (and the profile's Life overview) shows: each tracker's last four weeks."""
    out = []
    for t in areas.trackers_of(s):
        out.append(areas.summary(t, areas.day_values(st.events, s.slug, t.id), st.today))
    due = [x for x in out if x["t"].kind == "habit" and x["t"].due(st.today)]
    return {"trackers": out, "due": len(due), "done": sum(1 for x in due if x["today"]),
            "logged": sum(1 for x in out if x["t"].kind != "habit" and x["today"] is not None)}


def area_page(st: State, s, tab: str):
    days = contrib.daily(st.events, s.slug)
    evs = [e for e in st.events if e["skill"] == s.slug]
    entries = areas.journal(s, 400 if tab == "journal" else 6)
    return render_template("area.html", st=st, s=s, tab=tab, tabs=AREA_TABS, view=area_view(st, s),
                           grid=grid_for(st, s.slug, None) if tab == "overview" else None,
                           streak=contrib.streaks(days, st.today), journal=entries, evs=evs,
                           daily=daily_dir(st.cfg), n_journal=len(areas.journal(s, 100000)) if tab == "journal" else None)


def _undo_today(st: State, slug: str, tracker: str):
    """Undo every event for this tracker today (habit unticked, or a number replaced) except Obsidian's, which
    live in the daily note and change when you edit it there."""
    day = st.today.isoformat()
    for e in act.read_events(store.home()):
        if e.get("skill") == slug and e.get("tracker") == tracker and e["ts"][:10] == day \
                and e.get("kind") in ("habit", "metric"):
            record("undo", amount=0, target=e["id"])


@app.post("/s/<slug>/track")
def area_track(slug):
    """Tick or untick a habit, or log a number, for today."""
    st = _cached_state()
    s = get_skill(st, slug)
    tid = request.form.get("tracker", "")
    t = next((x for x in areas.trackers_of(s) if x.id == tid), None) if s.is_area else None
    if t:
        if t.kind == "habit":
            done = request.form.get("done") == "1"
            _undo_today(st, slug, t.id)
            if done:
                record("habit", amount=1, unit="", note=t.name, skill=slug, tracker=t.id)
        else:
            v = areas.value_of(t, request.form.get("value", ""))
            if v is not None:
                _undo_today(st, slug, t.id)
                record("metric", amount=v, unit=t.unit, skill=slug, tracker=t.id,
                       note=f"{t.name}: {areas.fmt(v)}{(' ' + t.unit) if t.unit else ''}")
    if request.headers.get("X-Requested-With") == "fetch":
        return "", 204
    return back(url_for("skill_page", slug=slug))


@app.post("/s/<slug>/journal")
def area_journal(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    text = request.form.get("text", "").strip()[:4000]
    if text:
        path = areas.add_journal(s, text)
        record("journal", amount=1, unit="entry", skill=slug, ref=path,
               note=" ".join(text.split())[:120])
    return back(url_for("skill_page", slug=slug, tab="journal"))


@app.post("/areas/new")
def new_area():
    tpl = areas.TEMPLATES.get(request.form.get("template", ""))
    title = request.form.get("title", "").strip() or (tpl[0] if tpl else "")
    if not title:
        return redirect(url_for("skills_page"))
    goal = request.form.get("goal", "").strip() or (tpl[1] if tpl and title == tpl[0] else "")
    s = store.create_area(title, goal, tpl[2] if tpl else [], private=request.form.get("shared") != "on")
    return redirect(url_for("skill_page", slug=s.slug, tab="settings" if not tpl else "overview"))


# ------------------------------------------------------------------ recall (spaced review of highlights)
def recall_cards(st: State) -> list:
    folders = list(st.cfg.get("notes_dirs", [])) + [x.notes_dir for x in st.skills]
    attributor = contrib.Attributor(st.skills, st.cfg.get("notes_dirs", []))
    cards = recall.collect(folders, lambda p: attributor.skill_for({"ref": p}))
    recall.attach_history(cards, st.events)
    return cards


@app.get("/recall")
def recall_page():
    st = _cached_state()
    slug = request.args.get("skill", "")
    every = recall_cards(st)
    cards = [c for c in every if not slug or c.skill == slug]
    q = recall.queue(cards, st.today, st.events)
    todo = q["due"] + q["new"]
    card = todo[0] if todo else None
    nxt = {}
    if card:
        for g in recall.GRADES:
            due, days, _ = recall.schedule(card.reviews + [(st.today.isoformat(), g)])
            nxt[g] = days
    skills_with = sorted({c.skill for c in every if c.skill})
    return render_template("recall.html", st=st, q=q, card=card, left=len(todo), nxt=nxt, slug=slug,
                           skills_with=[st.by_slug[x] for x in skills_with if x in st.by_slug])


@app.post("/recall/grade")
def recall_grade():
    st = _cached_state()
    cid, g = request.form.get("card", ""), request.form.get("grade", type=int)
    card = next((c for c in recall_cards(st) if c.id == cid), None)
    if card and g in recall.GRADES:
        record("recall", amount=g, unit="grade", card=cid, skill=card.skill or None, note=card.title[:120])
    return redirect(url_for("recall_page", skill=request.form.get("skill") or None))


def module_time(s, mods, evs):
    """Minutes per module: estimated minutes of finished lessons plus study logs tagged with a lesson."""
    where = {lsn.id: m.title for m in mods for lsn in m.lessons}
    est = {lsn.id: lsn.minutes for m in mods for lsn in m.lessons}
    out = defaultdict(float)
    for e in evs:
        lid = e.get("lesson")
        if lid in where:
            out[where[lid]] += float(e.get("amount") or 0) if e["kind"] == "log" else (est[lid] if e["kind"] == "lesson" else 0)
    return [(m.title, out.get(m.title, 0)) for m in mods]


def mastery(mods, evs):
    quiz = defaultdict(list)
    for e in evs:
        if e["kind"] == "quiz" and e.get("module"):
            quiz[e["module"]].append(float(e.get("amount") or 0))
    rows = []
    for m in mods:
        pct = m.done / len(m.lessons) if m.lessons else 0
        qs = quiz.get(m.title, [])
        best = max(qs) if qs else None
        # finishing lessons gets you to 60%; quizzes prove the rest
        score = 0.6 * pct + (0.4 * best if best is not None else 0)
        rows.append({"m": m, "pct": pct, "quizzes": len(qs), "best": best, "score": score,
                     "label": "Mastered" if score >= 0.9 else "Solid" if score >= 0.7 else
                     "Learning" if score >= 0.3 else "Not started" if score == 0 else "Started"})
    return rows


@app.post("/s/<slug>/lesson/<lid>")
def toggle_lesson(slug, lid):
    st = _cached_state()
    s = get_skill(st, slug)
    done = request.form.get("done") == "1"
    lsn = store.set_lesson(s, lid, done)
    if lsn:
        if done:
            record("lesson", amount=1, unit="lesson", note=lsn.title, skill=slug, lesson=lid, module=lsn.module)
        else:
            for e in reversed(act.read_events(store.home())):
                if e.get("kind") == "lesson" and e.get("lesson") == lid:
                    record("undo", amount=0, target=e["id"])
                    break
    return back(url_for("skill_page", slug=slug, tab="curriculum"))


@app.post("/s/<slug>/settings")
def skill_settings(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    f = request.form
    s.title = f.get("title", s.title).strip() or s.title
    s.goal = f.get("goal", "").strip()
    s.level = f.get("level", s.level) if f.get("level") in store.LEVELS else s.level
    s.tags = [t.strip().lstrip("#") for t in re.split(r"[,\n]", f.get("tags", "")) if t.strip()]
    s.paths = [p.strip() for p in f.get("paths", "").splitlines() if p.strip()]
    s.repos = [p.strip() for p in f.get("repos", "").splitlines() if p.strip()]
    if re.fullmatch(r"#[0-9a-fA-F]{6}", f.get("color", "")):
        s.color = f["color"]
    s.pinned = f.get("pinned") == "on"
    s.private = f.get("private") == "on"
    if s.is_area and "trackers" in f:
        parsed, seen = [areas.parse(x) for x in f.get("trackers", "").splitlines() if x.strip()], set()
        s.trackers = [t.line() for t in parsed if t and not (t.id in seen or seen.add(t.id))]   # one line per key
    store.save_skill(s)
    return redirect(url_for("skill_page", slug=slug, tab="settings", saved=1))


@app.post("/s/<slug>/archive")
def archive(slug):
    s = get_skill(_cached_state(), slug)
    store.archive_skill(s)
    return redirect(url_for("skills_page", archived=s.title))


@app.post("/s/<slug>/pin")
def pin(slug):
    s = get_skill(_cached_state(), slug)
    s.pinned = not s.pinned
    store.save_skill(s)
    return back(url_for("skill_page", slug=slug))


@app.post("/log")
def log():
    st = _cached_state()
    slug = request.form.get("skill", "")
    minutes = request.form.get("minutes_other", type=float) or request.form.get("minutes", type=float) or 0
    note = request.form.get("note", "").strip()[:300]
    lid = request.form.get("lesson") or None
    if slug in st.by_slug and minutes > 0:
        s = st.by_slug[slug]
        lsn = store.find_lesson(s, lid) if lid else None
        record("log", amount=minutes, unit="min", note=note or (lsn.title if lsn else ""), skill=slug,
               lesson=lsn.id if lsn else None, module=lsn.module if lsn else None)
        if lsn and request.form.get("finished") == "on" and not lsn.done:
            store.set_lesson(s, lsn.id, True)
            record("lesson", amount=1, unit="lesson", note=lsn.title, skill=slug, lesson=lsn.id, module=lsn.module)
    return back(url_for("profile"))


@app.post("/checkin")
def checkin():
    mood = request.form.get("mood", type=int)
    if mood and 1 <= mood <= 5:
        record("checkin", amount=mood, unit="mood", note=MOODS[mood - 1])
    return back(url_for("profile"))


@app.post("/undo/<eid>")
def undo(eid):
    record("undo", amount=0, target=eid)
    return back(url_for("profile"))


def back(default: str):
    nxt = request.form.get("next") or request.args.get("next") or ""
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else default)


# ------------------------------------------------------------------ curriculum with Gisa
@app.post("/s/<slug>/curriculum/draft")
def curriculum_draft(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    hours = request.form.get("hours", type=float) or 4
    sources = source_titles(st, s)
    done = [lsn.title for m in store.curriculum(s) for lsn in m.lessons if lsn.done]
    try:
        draft, error = ai.draft_curriculum(s.title, s.goal, s.level, hours, sources, done), ""
    except ai.AIError as e:
        draft, error = "", str(e)
    mods = store.curriculum(s)
    d, t = progress(s)
    return render_template("skill.html", st=st, s=s, tab="curriculum", tabs=TABS, mods=mods, done=d, total=t,
                           nxt=next_up(s), streak=contrib.streaks(contrib.daily(st.events, slug), st.today),
                           evs=[], t={}, draft={"text": draft, "error": error, "hours": hours})


@app.post("/s/<slug>/curriculum")
def curriculum_save(slug):
    s = get_skill(_cached_state(), slug)
    text = request.form.get("text", "")
    if request.form.get("mode") == "append" and text.strip():
        old = store.read_curriculum(s).rstrip()
        body = "\n".join(line for line in text.splitlines() if not line.startswith("# "))
        text = old + "\n\n" + body.strip() + "\n"
    if text.strip():
        store.save_curriculum_text(s, text)          # lessons keep their progress by title; no ids to manage
    return redirect(url_for("skill_page", slug=slug, tab="curriculum"))


@app.post("/s/<slug>/curriculum/edit")
def curriculum_edit(slug):
    """Edit the curriculum on the page: lessons are found by their (hidden) id, so progress always carries over."""
    s = get_skill(_cached_state(), slug)
    f = request.form
    action, lid, module, title = f.get("action", ""), f.get("lesson", ""), f.get("module", ""), f.get("title", "")
    minutes = f.get("minutes", type=int)
    ok = {
        "edit": lambda: store.edit_lesson(s, lid, title, minutes),
        "delete": lambda: store.delete_lesson(s, lid),
        "up": lambda: store.move_lesson(s, lid, -1),
        "down": lambda: store.move_lesson(s, lid, 1),
        "add": lambda: store.add_lesson(s, module, title, minutes),
        "add_module": lambda: store.add_module(s, title),
        "rename_module": lambda: store.rename_module(s, module, title),
        "delete_module": lambda: store.delete_module(s, module),
    }.get(action, lambda: False)()
    return redirect(url_for("skill_page", slug=slug, tab="curriculum", **({} if ok else {"error": "Couldn't make that change"})))


def source_titles(st: State, s) -> list[str]:
    """Titles of source notes that belong to this skill (by tag), for Gisa to build lessons around."""
    out = []
    tags = {t.lower() for t in s.tags} | {s.slug}
    for d in st.cfg.get("notes_dirs", []):
        d = os.path.expanduser(d)
        if not os.path.isdir(d):
            continue
        for path in sn.find_notes(d)[:500]:
            try:
                fm = sn.read_frontmatter(open(path, encoding="utf-8").read())
            except OSError:
                continue
            vals = []
            for k in ("tags", "skills", "skill"):
                v = fm.get(k)
                vals += v if isinstance(v, list) else [v] if v else []
            if tags & {str(v).lower().lstrip("#") for v in vals}:
                out.append(str(fm.get("title") or os.path.splitext(os.path.basename(path))[0]))
    return out


# ------------------------------------------------------------------ quizzes
def lesson_context(st: State, s, lsn) -> str:
    """The lesson's own lines from CURRICULUM.md plus highlights from this skill's source notes."""
    text = store.read_curriculum(s).splitlines()
    ctx = []
    if lsn:
        ctx.append(text[lsn.line])
        for line in text[lsn.line + 1:]:
            if not line.startswith((" ", "\t")):
                break
            ctx.append(line.strip())
    tags = {t.lower() for t in s.tags} | {s.slug}
    for d in st.cfg.get("notes_dirs", []):
        d = os.path.expanduser(d)
        if not os.path.isdir(d):
            continue
        for path in sn.find_notes(d)[:300]:
            try:
                m, hls, _ = sn.read_note(path)
                fm = sn.read_frontmatter(open(path, encoding="utf-8").read())
            except (OSError, ValueError):
                continue
            vals = [str(v).lower() for k in ("tags", "skills") for v in (fm.get(k) if isinstance(fm.get(k), list) else [fm.get(k)] if fm.get(k) else [])]
            if tags & set(vals):
                ctx += [f"[{m.title}, p. {h.page}] {h.text}" for h in hls[:15]]
    return "\n".join(ctx)


@app.post("/s/<slug>/quiz")
def quiz_start(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    lsn = store.find_lesson(s, request.form.get("lesson", ""))
    module = request.form.get("module", "")
    topic = lsn.title if lsn else module or s.title
    context = lesson_context(st, s, lsn)
    if not lsn and module:
        mod = next((m for m in store.curriculum(s) if m.title == module), None)
        if mod:
            context = "\n".join(f"- {x.title}" for x in mod.lessons) + "\n" + context
    try:
        questions, error = ai.make_quiz(s.title, topic, context), ""
    except ai.AIError as e:
        questions, error = [], str(e)
    return render_template("quiz.html", st=st, s=s, lesson=lsn, module=(lsn.module if lsn else module), topic=topic,
                           questions=questions, error=error, result=None, answers=[])


@app.post("/s/<slug>/quiz/grade")
def quiz_grade(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    questions = json.loads(request.form.get("questions", "[]"))
    answers = [request.form.get(f"a{i}", "") for i in range(len(questions))]
    lsn = store.find_lesson(s, request.form.get("lesson", ""))
    module, topic = request.form.get("module", ""), request.form.get("topic", s.title)
    try:
        result, error = ai.grade_quiz(s.title, topic, questions, answers, lesson_context(st, s, lsn)), ""
    except ai.AIError as e:
        result, error = None, str(e)
    if result:
        record("quiz", amount=result["score"], unit="score", note=topic, skill=slug,
               lesson=lsn.id if lsn else None, module=module or None)
        save_attempt(s, topic, questions, answers, result)
    return render_template("quiz.html", st=st, s=s, lesson=lsn, module=module, topic=topic, questions=questions,
                           answers=answers, error=error, result=result)


def save_attempt(s, topic, questions, answers, result):
    folder = os.path.join(s.folder, "quizzes")
    os.makedirs(folder, exist_ok=True)
    name = f"{dt.datetime.now():%Y-%m-%d-%H%M}-{store.slugify(topic)[:40]}.md"
    lines = [f"# Quiz: {topic}", "", f"Score: **{round(result['score'] * 100)}%**", ""]
    for i, q in enumerate(questions):
        it = result["grades"][i]
        lines += [f"## {i + 1}. {q}", "", answers[i] or "_(no answer)_", "", f"> {it['score']}/2 · {it['feedback']}", ""]
    if result.get("next"):
        lines += ["## Review next", "", result["next"], ""]
    with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


@app.get("/s/<slug>/quiz/<name>")
def quiz_attempt(slug, name):
    s = get_skill(_cached_state(), slug)
    path = os.path.join(s.folder, "quizzes", os.path.basename(name))
    if not os.path.isfile(path):
        abort(404)
    return render_template("page.html", title=f"{s.title} · quiz", back=url_for("skill_page", slug=slug, tab="evaluate"),
                           body=open(path, encoding="utf-8").read())


# ------------------------------------------------------------------ workspace: the skill's files + the Adobo tools
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".obsidian", ".trash"}
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _scan(folder: str, depth: int = 3, limit: int = 400) -> list[str]:
    out = []
    folder = os.path.expanduser(folder)
    if not os.path.isdir(folder):
        return out
    base = os.path.abspath(folder).count(os.sep)
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        if os.path.abspath(root).count(os.sep) - base >= depth:
            dirs[:] = []
        for f in files:
            if not f.startswith((".", "~$")):
                out.append(os.path.join(root, f))
            if len(out) >= limit:
                return out
    return out


_folder_of = store.folder_of


def gisa_notes_dir(st: State, s) -> str:
    """Where this skill's source notes go (Gisa, Kulo's export): the skill's own notes/ folder, which is
    inside the skill's repo when its work lives in one."""
    return s.notes_dir


def tool_env(st: State, s, tool_key: str) -> dict:
    """Tell the tool which skill it's working for: where notes go (Kulo) and which notes to cite (Hain)."""
    os.makedirs(s.notes_dir, exist_ok=True)
    if tool_key == "kulo":
        return {"KULO_NOTES_DIR": s.notes_dir}
    dirs = [s.notes_dir] + [os.path.expanduser(d) for d in st.cfg.get("notes_dirs", [])]
    return {"ADOBO_NOTES_DIRS": os.pathsep.join(d for d in dirs if os.path.isdir(d))}


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _short(path: str, s) -> str:
    """A folder as you'd say it: files/ or notes/ inside the skill, ~/… for your home, else the last two folders."""
    d = os.path.dirname(os.path.abspath(path))
    if _key(d).startswith(_key(s.folder)):
        return os.path.relpath(d, s.folder).replace(os.sep, "/") + "/"
    shown = nice_path(d)
    if shown != d:                                       # inside the vault or your home folder
        return shown + "/"
    home = os.path.expanduser("~")
    if _key(d).startswith(_key(home)):
        return "~/" + os.path.relpath(d, home).replace(os.sep, "/")
    parts = d.replace("\\", "/").rstrip("/").split("/")
    return ".../" + "/".join(parts[-2:])


def _is_source_note(path: str) -> bool:
    if not path.lower().endswith(".md"):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(2000)
    except OSError:
        return False
    tags = sn.read_frontmatter(head).get("tags")
    return "source" in (tags if isinstance(tags, list) else [tags])


def _note_tags(path: str) -> set[str]:
    try:
        fm = sn.read_frontmatter(open(path, encoding="utf-8").read())
    except OSError:
        return set()
    vals = []
    for k in ("tags", "skills", "skill"):
        v = fm.get(k)
        vals += v if isinstance(v, list) else [v] if v else []
    return {str(v).lower().lstrip("#") for v in vals}


def workspace(st: State, s) -> dict:
    """The skill's files, grouped: things to read, things you're writing, source notes."""
    touched = {}
    for e in st.events:
        ref = e.get("ref")
        if ref and os.path.isabs(ref):
            touched[_key(ref)] = e["ts"][:10]
    seen, groups = set(), {"read": [], "write": [], "notes": []}

    def add(path, group, name=None):
        k = _key(path)
        seen.add(k)
        groups[group].append({"path": os.path.abspath(path), "name": name or os.path.basename(path),
                              "where": os.path.dirname(os.path.abspath(path)), "shown": _short(path, s),
                              "ext": os.path.splitext(path)[1].lower(),
                              "modified": dt.date.fromtimestamp(os.path.getmtime(path)).isoformat(),
                              "touched": touched.get(k, "")})

    note_dirs = [_key(s.notes_dir), _key(os.path.join(s.folder, "notes"))]
    own = [s.writing_dir, s.files_dir, s.notes_dir, os.path.join(s.folder, "writing"),
           os.path.join(s.folder, "files"), os.path.join(s.folder, "notes")]
    for folder in own + [_folder_of(p) for p in s.paths]:
        for path in _scan(folder):
            ext = os.path.splitext(path)[1].lower()
            if _key(path) in seen or ext not in tools.READ_EXT + tools.WRITE_EXT:
                continue
            if ext in tools.READ_EXT:
                add(path, "read")
            elif any(_key(path).startswith(d) for d in note_dirs) or _is_source_note(path):
                add(path, "notes")
            else:
                add(path, "write")
    tags = {t.lower() for t in s.tags} | {s.slug}
    for d in st.cfg.get("notes_dirs", []):           # source notes in your vault tagged for this skill
        d = os.path.expanduser(d)
        for path in sn.find_notes(d)[:500] if os.path.isdir(d) else []:
            if _key(path) not in seen and tags & _note_tags(path):
                add(path, "notes")
    for path, why in linked(st, s):            # pages you linked in Obsidian
        if _key(path) not in seen:
            add(path, "write")
            groups["write"][-1]["linked"] = why
    groups["write"] = _pair_drafts(groups["write"])
    for g in groups.values():
        g.sort(key=lambda f: max(f["touched"], f["modified"]), reverse=True)
    return {"groups": groups, "allowed": seen}


def linked(st: State, s) -> list[tuple[str, str]]:
    """Pages in the skill's vault(s) linked to it with [[wikilinks]] (see vault.py)."""
    own_pages = [s.readme, s.curriculum_path]
    for d in (s.writing_dir, s.notes_dir, os.path.join(s.folder, "writing"), os.path.join(s.folder, "notes")):
        own_pages += [p for p in _scan(d) if p.lower().endswith(".md")]
    names = {s.title, s.slug}
    lessons = {lsn.title for m in store.curriculum(s) for lsn in m.lessons}
    out, roots = [], []
    for start in (store.home(), s.home_dir):
        root = vault.vault_of(start)
        if root and root not in roots:
            roots.append(root)
            out += vault.linked_pages(root, own_pages, names, lessons, exclude=[store.home(), s.home_dir],
                                      all_skills={x.title for x in st.skills})
    return out


def _pair_drafts(files: list[dict]) -> list[dict]:
    """paper.md + paper.docx (Hain saves both) show as one row; Write opens the original, not the copy."""
    by_stem: dict[str, list[dict]] = {}
    for f in files:
        by_stem.setdefault(_key(os.path.splitext(f["path"])[0]), []).append(f)
    out = []
    for group in by_stem.values():
        exts = {f["ext"]: f for f in group}
        md = exts.get(".md") or exts.get(".markdown")
        if md and ".docx" in exts and len(group) == 2:
            main = exts[".docx"] if _is_hain_copy(md["path"]) else md
            out.append(dict(main, formats=[".md", ".docx"], md=md["path"],
                            touched=max(md["touched"], exts[".docx"]["touched"]),
                            modified=max(md["modified"], exts[".docx"]["modified"])))
        else:
            out += [dict(f, formats=[f["ext"]], md=f["path"] if f["ext"] in (".md", ".markdown") else "",
                         linked=f.get("linked", "")) for f in group]
    return out


def _is_hain_copy(path: str) -> bool:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.read(400)
            return "Hain copy of" in head or "Sulat copy of" in head        # Hain was called Sulat
    except OSError:
        return False


def _workspace_file(st: State, s, path: str) -> str:
    """The file, but only if it's one of this skill's workspace files: Sarsa never opens anything else."""
    if not path or _key(path) not in workspace(st, s)["allowed"]:
        abort(400)
    return os.path.abspath(path)


def _ws_redirect(slug, **msg):
    return redirect(url_for("skill_page", slug=slug, tab="workspace", **{k: v for k, v in msg.items() if v}))


@app.post("/s/<slug>/open")
def ws_open(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    tool = tools.find().get(request.form.get("tool", ""))
    if not tool or tool.key not in ("kulo", "hain"):
        abort(400)
    path = _workspace_file(st, s, request.form["file"]) if request.form.get("file") else None
    try:
        tools.open_in(tool, path, tool_env(st, s, tool.key))
    except (OSError, RuntimeError) as e:
        return _ws_redirect(slug, error=str(e))
    return _ws_redirect(slug, opened=f"Opened {os.path.basename(path) if path else tool.label}"
                                     + (f" in {tool.label}" if path else ""))


@app.post("/s/<slug>/analyse")
def ws_analyse(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    pdf = _workspace_file(st, s, request.form.get("file", ""))
    if not pdf.lower().endswith(".pdf"):
        abort(400)
    notes = gisa_notes_dir(st, s)
    os.makedirs(notes, exist_ok=True)
    try:
        tools.analyse(tools.find()["gisa"], pdf, notes, slug, [slug], os.path.join(store.home(), ".cache"),
                      use_ai=request.form.get("ai", "1") == "1")
    except (OSError, RuntimeError) as e:
        return _ws_redirect(slug, error=str(e))
    return _ws_redirect(slug, opened=f"Gisa is reading {os.path.basename(pdf)}")


@app.post("/s/<slug>/upload")
def ws_upload(slug):
    s = get_skill(_cached_state(), slug)
    store.ensure_dirs(s)
    saved = 0
    for f in request.files.getlist("files"):
        name = BAD_NAME.sub("_", os.path.basename((f.filename or "").replace("\\", "/"))).strip(" .")
        if not name or os.path.splitext(name)[1].lower() not in tools.READ_EXT + tools.WRITE_EXT:
            continue
        stem, ext = os.path.splitext(name)
        folder = s.files_dir if ext.lower() in tools.READ_EXT else s.writing_dir
        dest, n = os.path.join(folder, name), 2
        while os.path.exists(dest):
            dest, n = os.path.join(folder, f"{stem} ({n}){ext}"), n + 1
        f.save(dest)
        saved += 1
    if not saved:
        return _ws_redirect(slug, error="Nothing added: Sarsa takes PDFs, EPUBs and documents (.docx, .md, .txt).")
    return _ws_redirect(slug, opened=f"Added {saved} file{'s' if saved != 1 else ''} to {s.title}")


@app.post("/s/<slug>/new-doc")
def ws_new_doc(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    title = request.form.get("title", "").strip()[:120] or "Untitled"
    stem = BAD_NAME.sub("_", title).strip(" .") or "Untitled"
    store.ensure_dirs(s)
    path, n = os.path.join(s.writing_dir, stem + ".md"), 2
    while os.path.exists(path):
        path, n = os.path.join(s.writing_dir, f"{stem} ({n}).md"), n + 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"---\nskill: \"[[{s.title}]]\"\n---\n# {title}\n\n")
    vault.forget()
    where = request.form.get("open", "hain")
    try:
        if where == "obsidian":
            tools.open_uri("obsidian://open?path=" + quote(path))
            return _ws_redirect(slug, opened=f"Created {os.path.basename(path)} and opened it in Obsidian")
        tool = tools.find()["hain"]
        if where == "hain" and tool.ready:
            tools.open_in(tool, path, tool_env(st, s, tool.key))
            return _ws_redirect(slug, opened=f"Created {os.path.basename(path)} and opened it in Hain")
    except (OSError, RuntimeError) as e:
        return _ws_redirect(slug, error=f"Created {os.path.basename(path)}, but couldn't open it: {e}")
    return _ws_redirect(slug, opened=f"Created {os.path.basename(path)}")


# ------------------------------------------------------------------ graph
def _graph_args():
    st = _cached_state()
    scope = request.args.get("skill", "")
    if scope and scope not in st.by_slug:
        abort(404)
    mode = "all" if request.args.get("mode") == "all" else "skills"
    depth = min(max(request.args.get("depth", default=2, type=int), 1), 3)
    return st, scope, mode, depth


@app.get("/graph")
def graph_page():
    st, scope, mode, depth = _graph_args()
    data = graph.build(st, linked, scope or None, mode, depth)
    return render_template("graph.html", st=st, scope=st.by_slug.get(scope), mode=mode, depth=depth, data=data)


@app.get("/graph.json")
def graph_json():
    st, scope, mode, depth = _graph_args()
    return jsonify(graph.build(st, linked, scope or None, mode, depth))


# ------------------------------------------------------------------ sync to GitHub
def sync_repos(st: State) -> list[str]:
    """The repo Sarsa lives in (your learning vault) plus any repo a skill writes into."""
    out = []
    for start in [store.home()] + [s.home_dir for s in st.skills]:
        r = sync.repo_of(start)
        if r and r not in out:
            out.append(r)
    return out


@app.post("/sync")
def sync_now():
    st = _cached_state()
    results = [sync.sync(r) for r in sync_repos(st)]
    sync.remember(store.home(), results)
    vault.forget()
    ok = all(r["ok"] for r in results) if results else False
    nxt = request.form.get("next") or "/settings"
    sep = "&" if "?" in nxt else "?"
    return redirect((nxt if nxt.startswith("/") and not nxt.startswith("//") else "/settings") + f"{sep}sync={'ok' if ok else 'fail'}")


# ------------------------------------------------------------------ inbox
@app.get("/inbox")
def inbox():
    st = _cached_state()
    items = [e for e in st.events if not e["skill"]][::-1]
    return render_template("inbox.html", st=st, items=items[:200], more=max(0, len(items) - 200))


@app.post("/inbox/assign")
def inbox_assign():
    st = _cached_state()
    slug = request.form.get("skill", "")
    ids = request.form.getlist("id")
    if slug in st.by_slug:
        s = st.by_slug[slug]
        for eid in ids:
            record("assign", amount=0, target=eid, skill=slug)
        if request.form.get("rule") == "on":
            refs = {e.get("ref") for e in st.events if e.get("id") in ids and e.get("ref")}
            for folder in sorted({os.path.dirname(r) for r in refs if os.path.isabs(r)}):
                if folder and folder not in s.paths:
                    s.paths.append(folder)
            store.save_skill(s)
    return redirect(url_for("inbox"))


# ------------------------------------------------------------------ weekly reviews
def week_name(d: dt.date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def week_stats(st: State) -> str:
    monday = st.today - dt.timedelta(days=st.today.weekday())
    since, prev = monday.isoformat(), (monday - dt.timedelta(days=7)).isoformat()
    private = {x.slug for x in st.skills if x.private}
    shared = [e for e in st.events if e["skill"] not in private]
    week = [e for e in shared if e["ts"][:10] >= since]
    last = [e for e in shared if prev <= e["ts"][:10] < since]
    days = contrib.daily(shared)
    lines = [f"Week of {since} (today is {st.today}). Points this week: {sum(e['score'] for e in week):.1f}, "
             f"last week: {sum(e['score'] for e in last):.1f}. Current streak: {contrib.streaks(days, st.today)[0]} days.",
             "", "By skill this week:"]
    for slug, v in contrib.share(week, "skill"):
        name = st.by_slug[slug].title if slug in st.by_slug else "Unsorted"
        lines.append(f"- {name}: {v:.1f} pts")
    lines += ["", "What was done:"] + [f"- {x['text']}" for x in summarize(week, st)]
    quiet = [s.title for s in st.skills if s.slug not in private and (last_active(st, s.slug) or "0") < (st.today - dt.timedelta(days=14)).isoformat()]
    if quiet:
        lines += ["", "No activity for 2+ weeks: " + ", ".join(quiet)]
    lines += ["", "Next up lessons:"]
    for s in st.skills:
        n = next_up(s) if s.slug not in private else None
        if n:
            lines.append(f"- {s.title}: {n.title} ({n.module})")
    return "\n".join(lines)


@app.get("/reviews")
def reviews():
    st = _cached_state()
    files = sorted(glob.glob(os.path.join(store.home(), "reviews", "*.md")), reverse=True)
    current = week_name(st.today)
    return render_template("reviews.html", st=st, files=[os.path.basename(f)[:-3] for f in files], current=current,
                           stats=week_stats(st), error=request.args.get("error", ""))


@app.post("/reviews")
def review_write():
    st = _cached_state()
    stats = week_stats(st)
    try:
        notes, error = ai.weekly_review(stats), ""
    except ai.AIError as e:
        notes, error = "", str(e)
    name = week_name(st.today)
    text = f"# Week {name}\n\n## Numbers\n\n{stats}\n\n## Gisa's review\n\n{notes or '_Gisa was not available: ' + error + '_'}\n"
    os.makedirs(os.path.join(store.home(), "reviews"), exist_ok=True)
    with open(os.path.join(store.home(), "reviews", name + ".md"), "w", encoding="utf-8") as f:
        f.write(text)
    return redirect(url_for("review_page", name=name))


@app.get("/reviews/<name>")
def review_page(name):
    path = os.path.join(store.home(), "reviews", os.path.basename(name) + ".md")
    if not os.path.isfile(path):
        abort(404)
    return render_template("page.html", title=f"Week {name}", back=url_for("reviews"), body=open(path, encoding="utf-8").read())


# ------------------------------------------------------------------ settings
@app.route("/settings", methods=["GET", "POST"])
def settings():
    cfg = store.settings(raw=True)             # shown and saved as typed, so relative folders stay portable
    if request.method == "POST":
        cfg["notes_dirs"] = [p.strip() for p in request.form.get("notes_dirs", "").splitlines() if p.strip()]
        cfg["github_user"] = request.form.get("github_user", "").strip()
        cfg["git_email"] = request.form.get("git_email", "").strip()
        cfg["video_cookies"] = request.form.get("video_cookies", "").strip().lower()
        store.save_settings(cfg)
        return redirect(url_for("settings", saved=1))
    return render_template("settings.html", st=_cached_state(), cfg=cfg, home=store.home(), email=gitsrc.git_email(),
                           tools=tools.find(), repos=[sync.status(r) for r in sync_repos(_cached_state())],
                           last_sync=sync.last(store.home()),
                           pointer=act.pointer_file())


# ------------------------------------------------------------------ goals: the role you're working toward
def goal_view(st: State, g: gl.Goal, rows: dict) -> dict:
    items = gl.resolve(g, st.by_slug)
    started = [rows[i["skill"].slug] for i in items if i["skill"]]
    done, total = sum(r["done"] for r in started), sum(r["total"] for r in started)
    return {"g": g, "entries": [dict(i, row=rows.get(i["skill"].slug) if i["skill"] else None) for i in items],
            "started": len(started), "done": done, "total": total}


def _split_names(text: str) -> list[str]:
    return [x.strip(" -*•\t") for x in re.split(r"[\n,;]", text or "") if x.strip(" -*•\t")]


@app.get("/goals")
def goals_page():
    st = _cached_state()
    rows = {r["s"].slug: r for r in skill_rows(st)}
    return render_template("goals.html", st=st, views=[goal_view(st, g, rows) for g in gl.goals()])


@app.post("/goals/new")
def goal_new():
    title = request.form.get("title", "").strip()
    if not title:
        return redirect(url_for("goals_page"))
    g = gl.create_goal(title, request.form.get("notes", ""), _split_names(request.form.get("skills", "")))
    return redirect(url_for("goal_page", slug=g.slug))


def get_goal(slug: str) -> gl.Goal:
    g = gl.load_goal(slug)
    if not g:
        abort(404)
    return g


@app.get("/g/<slug>")
def goal_page(slug):
    st = _cached_state()
    g = get_goal(slug)
    rows = {r["s"].slug: r for r in skill_rows(st)}
    view = goal_view(st, g, rows)
    slugs = {i["skill"].slug for i in view["entries"] if i["skill"]}
    projs = [p for s in st.skills if s.slug in slugs for p in gl.projects(s.slug)]
    return render_template("goal.html", st=st, **view, projects=projs)


@app.post("/g/<slug>")
def goal_edit(slug):
    g = get_goal(slug)
    f = request.form
    action, item = f.get("action", ""), f.get("item", "")
    if action == "add":
        gl.add_skills(g, _split_names(f.get("skills", "")))
    elif action == "remove":
        gl.remove_skill(g, item)
    elif action == "start" and item in g.skills:
        s = store.create_skill(item, level="new")
        gl.mark_started(g, item, s.slug)
        return redirect(url_for("skill_page", slug=s.slug, tab="curriculum"))
    elif action == "save":
        g.title = f.get("title", "").strip() or g.title
        gl.save_goal(g, f.get("notes", ""))
    elif action == "delete":
        os.remove(g.path)
        return redirect(url_for("goals_page"))
    return redirect(url_for("goal_page", slug=slug))


# ------------------------------------------------------------------ add a skill from a link
_READ: dict[tuple[str, str], tuple[float, str, str]] = {}      # (link, browser) -> (when, title, text)
READ_KEEP_S = 30 * 60


def _read_link(url: str, cookies: str) -> tuple[str, str]:
    """A page or video as text. Gisa loads while it's read, and a reading is kept for half an hour so trying again
    (or a second goal from the same link) skips the download, transcription and text recognition."""
    now = time.time()
    for k in [k for k, v in _READ.items() if now - v[0] > READ_KEEP_S]:
        del _READ[k]
    hit = _READ.get((url, cookies))
    if hit:
        return hit[1], hit[2]
    ai.warm()
    title, text = videoread.fetch(url, cookies) if videoread.is_video(url) else linkread.fetch(url)
    if len(_READ) >= 16:
        del _READ[min(_READ, key=lambda k: _READ[k][0])]
    _READ[(url, cookies)] = (now, title, text)
    return title, text


@app.post("/import")
def import_link():
    st = _cached_state()
    f = request.form
    url, pasted, goal_slug = f.get("url", "").strip(), f.get("text", "").strip(), f.get("goal", "")
    if url and not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    g = gl.load_goal(goal_slug) if goal_slug else None
    ctx = dict(st=st, goals=gl.goals(), url=url, goal_slug=goal_slug, plan=None, error="", pasted="")
    try:
        if pasted:
            title, text = "", pasted
        elif url:
            title, text = _read_link(url, st.cfg.get("video_cookies", ""))
        else:
            raise linkread.LinkError("Paste a link or the page's text.")
        plan = ai.plan_from_page(title, url, text, g.title if g else "")
    except (linkread.LinkError, videoread.VideoError, ai.AIError) as e:
        ctx.update(error=str(e), pasted=pasted)
        return render_template("import.html", **ctx)
    match = next((s for s in st.skills if s.title.lower() == plan["skill"].lower()), None)
    known = {s.title.lower() for s in st.skills}
    if not g and plan["role"]:
        g = gl.find_goal(plan["role"])
    plan["curriculum"] = store.strip_ids(plan["curriculum"])
    ctx.update(plan=plan, page_title=title, match=match, known=known,
               goal_slug=g.slug if g else ("new" if plan["role"] else ""))
    return render_template("import.html", **ctx)


@app.post("/import/save")
def import_save():
    st = _cached_state()
    f = request.form
    title, url, cur = f.get("title", "").strip(), f.get("url", "").strip(), f.get("curriculum", "")
    target = st.by_slug.get(f.get("target", ""))
    if not title and not target:
        return redirect(url_for("skills_page"))
    if target:                                   # add the recommended lessons after what the skill already has
        s = target
        body = "\n".join(ln for ln in cur.splitlines() if not ln.startswith("# "))
        store.save_curriculum_text(s, store.read_curriculum(s).rstrip() + "\n\n" + body.strip() + "\n")
    else:
        s = store.create_skill(title, f.get("goal", ""), f.get("level", "new"), f.get("tags", ""))
        if "- [ ]" in cur:
            store.save_curriculum_text(s, cur)
    if url:
        text = open(s.readme, encoding="utf-8").read().rstrip()
        if url not in text:
            with open(s.readme, "w", encoding="utf-8") as fh:
                fh.write(text + f"\n\nRecommended path from <{url}> (added {st.today.isoformat()}).\n")
    choice = f.get("goal_choice", "")
    g = gl.load_goal(choice) if choice not in ("", "new") else None
    if choice == "new" and f.get("goal_title", "").strip():
        g = gl.create_goal(f["goal_title"].strip())
    if g:
        gl.add_skills(g, [s.slug] + f.getlist("key_skill"))
    return redirect(url_for("skill_page", slug=s.slug, tab="curriculum", imported=1))


# ------------------------------------------------------------------ projects under a skill
@app.post("/s/<slug>/projects")
def project_edit(slug):
    st = _cached_state()
    s = get_skill(st, slug)
    f = request.form
    action = f.get("action", "")
    uses = [u for u in f.getlist("uses") if u in st.by_slug and u != slug]
    if action == "add" and f.get("title", "").strip():
        gl.create_project(slug, f["title"], f.get("status", "idea"), f.get("link", ""), uses, f.get("description", ""))
    else:
        p = gl.load_project(slug, f.get("project", ""))
        if p and action == "save":
            p.title = f.get("title", "").strip() or p.title
            p.status = f.get("status") if f.get("status") in gl.STATUSES else p.status
            p.link, p.uses = f.get("link", "").strip(), uses
            gl.save_project(p, f.get("description", ""))
        elif p and action == "status" and f.get("status") in gl.STATUSES:
            p.status = f["status"]
            gl.save_project(p)
        elif p and action == "delete":
            gl.delete_project(p)
    return redirect(url_for("skill_page", slug=s.slug, tab="projects"))


@app.errorhandler(404)
def not_found(_e):
    return render_template("page.html", title="Not found", back="/", body="# Not found\n\nThat page doesn't exist."), 404
