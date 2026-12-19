"""Life areas: tracker syntax, journal files, daily-note fields, per-day values, streaks, the web routes, and that
private areas never reach Gisa. Run from the sarsa folder:  python tests/areas_test.py
"""
import datetime as dt
import json
import os
import sys
import tempfile

VAULT = tempfile.mkdtemp()
HOME = os.path.join(VAULT, "Sarsa")
os.makedirs(os.path.join(VAULT, ".obsidian"))
os.environ["SARSA_HOME"] = HOME
os.environ["SARSA_NO_POINTER"] = "1"
os.environ["SARSA_TODAY"] = "2026-12-13"          # a Sunday
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import activity as act  # noqa: E402
from sarsa import areas, contrib, server, store  # noqa: E402

TODAY = dt.date(2026, 12, 13)
store.ensure_home()

# ------------------------------------------------------------------ tracker syntax
t = areas.parse("Workout | habit | mon wed fri")
assert (t.name, t.kind, t.days, t.id) == ("Workout", "habit", [0, 2, 4], "workout")
assert t.due(dt.date(2026, 12, 14)) and not t.due(TODAY)
t = areas.parse("Sleep | number h | >= 7")
assert (t.kind, t.unit, t.op, t.target) == ("number", "h", ">=", 7.0)
assert t.met(7) and not t.met(6.5) and t.met(None) is None and t.goal_text == "at least 7 h"
t = areas.parse("Spending | number PHP | at most 500")
assert (t.op, t.target, t.unit) == ("<=", 500.0, "PHP") and t.met(499) and not t.met(501)
t = areas.parse("Mood | scale 1-10")
assert (t.kind, t.low, t.high) == ("scale", 1, 10) and areas.value_of(t, "11") is None and areas.value_of(t, "7") == 7
assert areas.parse("Read") .kind == "habit" and areas.parse("") is None and areas.parse(" | habit") is None
for line in ["Workout | habit | mon wed fri", "Sleep | number h | >= 7", "Mood | scale 1-5", "Water | number",
             "Weight | number kg | <= 80", "Tidy | habit"]:
    assert areas.parse(areas.parse(line).line()).line() == areas.parse(line).line() == line, line
assert areas.value_of(areas.parse("X | habit"), "yes") == 1 and areas.value_of(areas.parse("X | habit"), "no") == 0
assert areas.value_of(areas.parse("X | habit"), "maybe") is None
assert areas.value_of(areas.parse("X | number"), "7,5 h") == 7.5 and areas.value_of(areas.parse("X | number"), "abc") is None

num = areas.parse("Spending | number PHP")
assert [areas.value_of(num, x) for x in ("1,500", "12,000.50", "7,5", "1 500", "-3", "2.", "1,5,0")] == \
    [1500, 12000.5, 7.5, 1500, -3, 2, None], [areas.value_of(num, x) for x in ("1,500", "12,000.50", "7,5", "1 500", "-3", "2.", "1,5,0")]
assert areas.parse("Budget review | habit | monthly").days == []                # "monthly" isn't Monday
assert areas.parse("Run | habit | Tuesdays, thurs").days == [1, 3]
assert areas.parse("読書 | habit").id == "読書" != areas.parse("運動 | habit").id
assert areas.key_of("Deep  Work!") == "deep-work"

# ------------------------------------------------------------------ an area on disk, read back the same
h = store.create_area("Health", "Feel good", ["Workout | habit | mon wed fri", "Sleep | number h | >= 7",
                                              "Water | number glasses | >= 8", "Energy | scale 1-5"])
assert h.slug == "health" and h.is_area and h.private
back = store.load_skill("health")
assert back.is_area and back.private and back.trackers == h.trackers, back.trackers
assert [x.id for x in areas.trackers_of(back)] == ["workout", "sleep", "water", "energy"]
skill = store.create_skill("Statistics")
text = open(skill.readme, encoding="utf-8").read()
assert "kind:" not in text and "trackers" not in text and "private" not in text       # skills' files don't change
assert not store.load_skill("statistics").is_area

# ------------------------------------------------------------------ journal
p = areas.add_journal(back, "First   entry\nwith a newline", dt.datetime(2026, 12, 1, 8, 5))
areas.add_journal(back, "Later today", dt.datetime(2026, 12, 13, 21, 0))
areas.add_journal(back, "Back-filled", dt.datetime(2026, 12, 1, 22, 0))       # an earlier day, written later
body = open(p, encoding="utf-8").read()
assert body.index("## 2026-12-01") < body.index("- 22:00 Back-filled") < body.index("## 2026-12-13"), body
with open(p, "a", encoding="utf-8") as f:
    f.write("continued on the next line\n\nA paragraph written in Obsidian.\n")
j = areas.journal(back)
assert {e["text"] for e in j if e["day"] == "2026-12-13"} == {"Later today continued on the next line",
                                                              "A paragraph written in Obsidian."}, j
assert any(e["text"] == "First entry with a newline" and e["time"] == "08:05" for e in j)
assert areas.add_journal(back, "   ") == ""
with open(p, "a", encoding="utf-8") as f:
    f.write("\n## 2026-12-20 Sunday\nWritten in Obsidian\n")
areas.add_journal(back, "From Sarsa", dt.datetime(2026, 12, 20, 9, 0))
body = open(p, encoding="utf-8").read()
assert body.count("## 2026-12-20") == 1 and body.index("Written in Obsidian") < body.index("- 09:00 From Sarsa"), body

# ------------------------------------------------------------------ daily notes
os.makedirs(os.path.join(VAULT, "Daily", "2026"), exist_ok=True)
with open(os.path.join(VAULT, "Daily", "2026", "2026-12-12.md"), "w", encoding="utf-8") as f:
    f.write("# Sat\n\n- water:: 6\nWorkout:: yes\nsleep:: lots\nunknown:: 3\nenergy:: 9\n")
with open(os.path.join(VAULT, "Daily", "notes.md"), "w", encoding="utf-8") as f:
    f.write("water:: 100\n")                                     # not a dated note: ignored
st = server.load()
dv = [e for e in st.events if e.get("app") == "obsidian"]
assert sorted((e["tracker"], e["amount"]) for e in dv) == [("water", 6.0), ("workout", 1.0)], dv

# ------------------------------------------------------------------ scoring, per-day values, dedupe
assert contrib.score({"kind": "habit", "amount": 1}) == 1 and contrib.score({"kind": "habit", "amount": 0}) == 0
assert contrib.score({"kind": "metric", "amount": 0}) == 0.5 and contrib.score({"kind": "journal"}) == 1


def rec(day, kind, tracker, amount, eid):
    e = {"id": eid, "ts": f"{day}T{9 + len(eid) % 9:02d}:00:00+08:00", "app": "test", "kind": kind, "amount": amount,
         "unit": "", "skill": "health", "tracker": tracker}
    with open(os.path.join(HOME, "activity", "t.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(e) + "\n")


for d in ("2026-12-07", "2026-12-09", "2026-12-11"):                   # Mon, Wed, Fri
    rec(d, "habit", "workout", 1, "w" + d)
rec("2026-12-04", "habit", "workout", 1, "w4")                         # Fri before: the streak breaks at Wed 2nd
rec("2026-12-12", "metric", "water", 9, "late-water")                  # Sarsa says 9 later the same day as the note's 6
rec("2026-12-10", "metric", "sleep", 6, "s1")
rec("2026-12-10", "metric", "sleep", 7.5, "s2-later")                  # re-logged: the last one wins
st = server.load()
water = areas.day_values(st.events, "health", "water")
assert water == {"2026-12-12": 9.0}, water
assert areas.day_values(st.events, "health", "sleep") == {"2026-12-10": 7.5}
assert sum(1 for e in st.events if e.get("tracker") == "sleep") == 1          # one event per tracker and day
wk = areas.trackers_of(back)[0]
vals = areas.day_values(st.events, "health", "workout")
assert areas.habit_streak(wk, vals, TODAY) == 4, areas.habit_streak(wk, vals, TODAY)   # 11, 9, 7, 4; Wed 2 was missed
sm = areas.summary(areas.trackers_of(back)[1], areas.day_values(st.events, "health", "sleep"), TODAY)
assert sm["avg"] == 7.5 and sm["hit"] == 1 and sm["goal_days"] == 1 and len(sm["cells"]) == 28

# ------------------------------------------------------------------ web
server.app.testing = True
c = server.app.test_client()
for url in ("/s/health", "/s/health?tab=journal", "/s/health?tab=settings", "/s/health?tab=activity",
            "/s/health?tab=workspace", "/skills", "/skills?kind=area", "/skills?kind=skill", "/skills?view=tracker", "/"):
    r = c.get(url)
    assert r.status_code == 200, (url, r.status_code)
page = c.get("/s/health").get_data(as_text=True)
assert '<span class="badge">Life</span>' in page and "Workout" in page and "not due today" in page and "Curriculum" not in page
assert 'href="/s/health"' not in c.get("/skills?view=tracker").get_data(as_text=True)   # the skill tracker is skills only

c.post("/s/health/track", data={"tracker": "workout", "done": "1"})
st = server.load()
assert areas.day_values(st.events, "health", "workout").get(TODAY.isoformat()) == 1
c.post("/s/health/track", data={"tracker": "workout", "done": "0"})               # untick: undone, not "0 done"
st = server.load()
assert TODAY.isoformat() not in areas.day_values(st.events, "health", "workout")
c.post("/s/health/track", data={"tracker": "sleep", "value": "6"})
c.post("/s/health/track", data={"tracker": "sleep", "value": "7.25"})
c.post("/s/health/track", data={"tracker": "sleep", "value": "junk"})              # ignored
c.post("/s/health/track", data={"tracker": "energy", "value": "4"})
c.post("/s/health/track", data={"tracker": "nope", "value": "4"})
st = server.load()
assert areas.day_values(st.events, "health", "sleep")[TODAY.isoformat()] == 7.25
raw_sleep_today = [e for e in act.read_events(HOME) if e.get("tracker") == "sleep" and e["ts"][:10] == TODAY.isoformat()
                   and e["kind"] == "metric"]
assert len(raw_sleep_today) == 2                                            # appended, the first one undone
assert "7.25" in c.get("/s/health").get_data(as_text=True)
r = c.post("/s/health/track", data={"tracker": "statistics", "value": "1"}, follow_redirects=False)
assert c.post("/s/statistics/track", data={"tracker": "x", "done": "1"}).status_code == 302   # skills: no-op

c.post("/s/health/journal", data={"text": "Slept well after the walk"})
assert any(e["text"] == "Slept well after the walk" for e in areas.journal(store.load_skill("health")))
assert any(e["kind"] == "journal" for e in server.load().events)

c.post("/s/health/settings", data={"title": "Health", "goal": "Feel good", "tags": "health", "paths": "", "repos": "",
                                   "color": "#e0849f", "private": "on",
                                   "trackers": "Workout | habit | mon wed fri\nSteps | number | >= 8000\n | junk\n"})
s2 = store.load_skill("health")
assert s2.trackers == ["Workout | habit | mon wed fri", "Steps | number | >= 8000"] and s2.private and s2.is_area

r = c.post("/areas/new", data={"template": "money"})
assert r.status_code == 302 and store.load_skill("money").is_area and store.load_skill("money").trackers
assert store.load_skill("money").private
c.post("/areas/new", data={"template": "", "title": "Garden", "shared": "on"})
assert store.load_skill("garden").is_area and not store.load_skill("garden").private
assert c.post("/areas/new", data={"template": "", "title": ""}).status_code == 302

# ------------------------------------------------------------------ privacy: private areas never reach Gisa
store.save_skill(store.load_skill("statistics"))
with open(os.path.join(HOME, "activity", "t.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"id": "stat1", "ts": "2026-12-13T08:00:00+08:00", "app": "test", "kind": "log", "amount": 30,
                        "unit": "min", "note": "chapter 2", "skill": "statistics"}) + "\n")
stats = server.week_stats(server.load())
assert "Statistics" in stats and "Health" not in stats and "Slept" not in stats and "Money" not in stats, stats
c.post("/areas/new", data={"template": "home", "shared": "on"})
c.post("/s/home/journal", data={"text": "Fixed the tap"})
assert "Home" in server.week_stats(server.load())

print("ALL AREA TESTS PASSED")
