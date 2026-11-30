"""Sarsa tests: scoring, levels, streaks, attribution, curriculum files, git, the web app, Gisa (mocked).
Run from the sarsa folder:  python tests/sarsa_test.py
"""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile

HOME = tempfile.mkdtemp()
os.environ["SARSA_HOME"] = HOME
os.environ["SARSA_NO_POINTER"] = "1"          # leave your real setup alone
os.environ["SARSA_TODAY"] = "2026-11-29"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import activity as act  # noqa: E402
from sarsa import ai, contrib, gitsrc, server, store  # noqa: E402

TODAY = dt.date(2026, 11, 29)
store.ensure_home()


def ev(day, kind, amount=1, skill=None, ref=None, eid=None, **kw):
    e = {"id": eid or f"e{abs(hash((day, kind, amount, skill, ref))) % 10**9}", "ts": f"{day}T10:00:00+08:00",
         "app": "test", "kind": kind, "amount": amount, "unit": ""}
    if skill:
        e["skill"] = skill
    if ref:
        e["ref"] = ref
    e.update(kw)
    return e


def write_events(events, host="laptop"):
    with open(os.path.join(HOME, "activity", f"{host}.jsonl"), "a", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")


# ------------------------------------------------------------------ scoring
assert contrib.score({"kind": "log", "amount": 30}) == 2
assert contrib.score({"kind": "lesson"}) == 3
assert contrib.score({"kind": "quiz", "amount": 1}) == 4 and contrib.score({"kind": "quiz", "amount": 0}) == 1
assert contrib.score({"kind": "read", "amount": 25}) == 2.5
assert contrib.score({"kind": "write", "amount": -300}) == 0
assert contrib.score({"kind": "commit"}) == 1 and contrib.score({"kind": "assign"}) == 0
assert contrib.score({"kind": "log", "amount": "junk"}) == 0

# ------------------------------------------------------------------ levels: quartiles of non-zero days
days = {f"2026-11-{d:02d}": float(d) for d in range(1, 21)}        # 1..20
t = contrib.thresholds(days, TODAY)
assert t == (6.0, 11.0, 15.0, 20.0), t
assert [contrib.level(v, t) for v in (0, 1, 6, 7, 11, 12, 15, 16, 99)] == [0, 1, 1, 2, 2, 3, 3, 4, 4]
assert contrib.thresholds({}, TODAY)[:3] == (1, 2, 3)
assert contrib.thresholds({"2025-01-01": 50.0}, TODAY)[:3] == (1, 2, 3), "days older than a year are ignored"

# ------------------------------------------------------------------ streaks
sd = {"2026-11-29": 1, "2026-11-28": 1, "2026-11-27": 1, "2026-11-20": 1, "2026-11-19": 1, "2026-11-18": 1,
      "2026-11-17": 1, "2026-11-16": 0}
assert contrib.streaks(sd, TODAY) == (3, 4)
assert contrib.streaks({"2026-11-28": 1, "2026-11-27": 1}, TODAY) == (2, 2), "a quiet today keeps yesterday's streak"
assert contrib.streaks({"2026-11-26": 1}, TODAY) == (0, 1)

# ------------------------------------------------------------------ year grid: hand-checked fixture
weeks, months = contrib.year_grid({"2026-11-29": 5.0, "2026-11-23": 1.0}, {"2026-11-29": 2}, TODAY)
assert all(len(w) == 7 for w in weeks) and weeks[0][0].date <= "2025-11-30"
cells = {c.date: c for w in weeks for c in w}
assert weeks[-1][0].date == "2026-11-29" and weeks[-1][0].inside, "2026-11-29 is a Sunday: first cell of the last week"
assert cells["2026-11-29"].level == 4 and cells["2026-11-29"].count == 2 and cells["2026-11-23"].level == 1
assert not cells[weeks[0][0].date].inside or weeks[0][0].date == "2025-11-30"
assert sum(c.inside for w in weeks for c in w) == 365
assert months[-1][1] == "2026-11" and len(months) >= 12

# ------------------------------------------------------------------ skills + curriculum files
s = store.create_skill("Statistics", "Read methods sections", "beginner", "stats, Math")
assert s.slug == "statistics" and s.tags == ["stats", "Math"] and os.path.isfile(s.curriculum_path)
assert store.create_skill("Statistics").slug == "statistics-2"
r = store.create_skill("Rust")
open(s.curriculum_path, "w", encoding="utf-8", newline="").write("# Stats\r\n\r\nIntro paragraph I wrote.\r\n\r\n## Foundations\r\n- [ ] Descriptive stats (~45m)\r\n"
                         "  - [ ] a sub-step, not a lesson\r\n  notes under the lesson\r\n- [x] Probability (~1.5h)\r\n\r\n"
                         "## Inference\r\n- [ ] Tests (~1h) ^l-keepme\r\n")
mods = store.curriculum(s)
assert [m.title for m in mods] == ["Foundations", "Inference"]
assert [(lsn.title, lsn.done, lsn.minutes) for lsn in mods[0].lessons] == [("Descriptive stats", False, 45), ("Probability", True, 90)]
assert mods[1].lessons[0].id == "l-keepme", "existing ids are kept"
lid = mods[0].lessons[0].id
assert lid.startswith("l-")
before = store.read_curriculum(s)
store.set_lesson(s, lid, True)
after = store.read_curriculum(s)
assert after.replace(f"- [x] Descriptive stats (~45m) ^{lid}", f"- [ ] Descriptive stats (~45m) ^{lid}") == before, \
    "ticking changes only that checkbox"
assert "Intro paragraph I wrote." in after and "  - [ ] a sub-step" in after and "\r\n" in after
store.set_lesson(s, lid, False)
assert store.read_curriculum(s) == before
s.paths = ["D:/Papers/Stats"]
s.pinned = True
store.save_skill(s)
s2 = store.load_skill("statistics")
assert s2.paths == ["D:/Papers/Stats"] and s2.pinned and s2.goal == "Read methods sections" and s2.notes == ""

# ------------------------------------------------------------------ attribution
vault = tempfile.mkdtemp()
note = os.path.join(vault, "smith2020.md")
with open(note, "w", encoding="utf-8") as f:
    f.write("---\ntitle: Urban stats\ntags:\n  - source\n  - math\n---\n# Urban stats\n")
at = contrib.Attributor(store.skills(), [vault])
assert at.skill_for({"skill": "rust"}) == "rust"
assert at.skill_for({"skill": "nope", "ref": "d:\\papers\\stats\\a.pdf" if os.name == "nt" else "D:/Papers/Stats/a.pdf"}) == "statistics"
assert at.skill_for({"ref": "D:/Papers/Statsx/a.pdf"}) == "", "folder rules match whole folders only"
assert at.skill_for({"ref": note}) == "statistics", "source-note tags (case-insensitive) pick the skill"
assert at.skill_for({"ref": "C:/elsewhere/b.pdf"}) == contrib.INBOX
assert contrib.path_matches("/v/Stats/deep/x.md", "/v/Stats/**")

# ------------------------------------------------------------------ events from two computers, undo + assign
write_events([ev("2026-11-29", "log", 30, "statistics", eid="a1"), ev("2026-11-28", "read", 20, ref="C:/x/book.pdf", eid="a2")])
write_events([ev("2026-11-29", "lesson", 1, "rust", eid="b1"), ev("2026-11-27", "log", 15, "rust", eid="b2")], host="pc")
with open(os.path.join(HOME, "activity", "pc.jsonl"), "a", encoding="utf-8") as f:
    f.write("{not json\n\n")
assert len(act.read_events(HOME)) == 4, "both computers' files are merged; bad lines skipped"
act.record("sarsa", "undo", amount=0, target="b2", home=HOME)
act.record("sarsa", "assign", amount=0, target="a2", skill="rust", home=HOME)
st = server.load()
ids = {e["id"]: e for e in st.events}
assert "b2" not in ids and ids["a2"]["skill"] == "rust" and ids["a1"]["score"] == 2
assert act.record("x", "log", home=os.path.join(HOME, "missing")) is None, "no Sarsa folder: nothing is recorded"

# ------------------------------------------------------------------ git commits from a local repo
repo = tempfile.mkdtemp()
git = ["git", "-C", repo, "-c", "user.email=me@example.com", "-c", "user.name=Me"]
subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
open(os.path.join(repo, "a.txt"), "w").write("x")
subprocess.run(git + ["add", "."], check=True)
subprocess.run(git + ["commit", "-q", "-m", "first | with a pipe"], check=True)
subprocess.run(["git", "-C", repo, "-c", "user.email=other@example.com", "-c", "user.name=O", "commit", "-q",
                "--allow-empty", "-m", "someone else"], check=True)
commits = gitsrc.local_commits(repo, "me@example.com")
assert [c["msg"] for c in commits] == ["first | with a pipe"], commits
rs = store.load_skill("rust")
rs.repos = [repo]
store.save_skill(rs)
cevs, errs = gitsrc.commit_events([rs], HOME, "me@example.com")
assert len(cevs) == 1 and cevs[0]["kind"] == "commit" and cevs[0]["skill"] == "rust" and not errs
_, errs = gitsrc.commit_events([store.Skill("x", "X", repos=[os.path.join(repo, "nope")])], HOME, "me@example.com")
assert errs, "an unreadable repo is reported, not fatal"

# ------------------------------------------------------------------ web app
app = server.app
app.testing = True
c = app.test_client()
for url in ["/", "/?year=2026", "/?day=2026-11-29", "/skills", "/skills?sort=progress&q=st", "/inbox", "/reviews",
            "/settings"] + [f"/s/statistics?tab={t}" for t in server.TABS]:
    resp = c.get(url)
    assert resp.status_code == 200, (url, resp.status_code)
assert c.get("/s/nope").status_code == 404
page = c.get("/").get_data(as_text=True)
assert "contributions in the last year" in page and 'data-d="2026-11-29"' in page and "Statistics" in page

resp = c.post("/log", data={"skill": "statistics", "minutes": "25", "minutes_other": "40", "note": "ch. 3", "next": "/skills"})
assert resp.status_code == 302 and resp.headers["Location"].endswith("/skills")
assert any(e["kind"] == "log" and e["amount"] == 40 and e["note"] == "ch. 3" for e in act.read_events(HOME)), "other minutes win"
assert c.post("/log", data={"skill": "statistics", "minutes": "25", "next": "//evil.example"}).headers["Location"] == "/"
assert c.post("/log", data={"skill": "statistics"}, headers={"Origin": "http://evil.example"}).status_code == 403

c.post(f"/s/statistics/lesson/{lid}", data={"done": "1"})
assert store.find_lesson(store.load_skill("statistics"), lid).done
assert any(e["kind"] == "lesson" and e.get("lesson") == lid for e in server.load().events)
c.post(f"/s/statistics/lesson/{lid}", data={"done": "0"})
assert not store.find_lesson(store.load_skill("statistics"), lid).done
assert not any(e["kind"] == "lesson" and e.get("lesson") == lid for e in server.load().events), "unticking undoes it"

act.record("kulo", "read", amount=12, unit="pages", ref="C:/Inbox/paper.pdf", home=HOME)
inbox_ev = [e for e in server.load().events if not e["skill"]]
assert inbox_ev and "paper.pdf" in c.get("/inbox").get_data(as_text=True)
c.post("/inbox/assign", data={"skill": "rust", "id": [e["id"] for e in inbox_ev], "rule": "on"})
assert "C:/Inbox" in store.load_skill("rust").paths and not [e for e in server.load().events if not e["skill"]]

c.post("/s/rust/settings", data={"title": "Rust lang", "goal": "CLI", "level": "beginner", "tags": "rust, #cli",
                                 "paths": "C:/Inbox\nD:/code", "repos": repo, "color": "#123456", "pinned": "on"})
rs = store.load_skill("rust")
assert rs.title == "Rust lang" and rs.tags == ["rust", "cli"] and rs.color == "#123456" and rs.pinned and rs.repos == [repo]
c.post("/skills/new", data={"title": "Urban planning", "goal": "Critique a transit plan"})
assert store.load_skill("urban-planning")

# ------------------------------------------------------------------ Gisa (mocked): curriculum, quiz, review, failures
replies = []
ai.chat = lambda prompt, system=ai.TEACHER, timeout=240, fmt=None: replies.pop(0)
replies.append("Here you go!\n\n## 1. Basics\n1. Install Rust and run hello world\n- **Ownership** (~1h)\n  Reading: The Book ch. 4\n\n### Practice\n- [ ] Build a CLI\n")
html = c.post("/s/rust/curriculum/draft", data={"hours": "5"}).get_data(as_text=True)
assert "Gisa&#39;s draft" in html or "Gisa's draft" in html
draft = ai.clean_curriculum("## 1. Basics\n1. Install Rust\n- **Ownership** (~1h)\n\n### Practice\n- [ ] Build a CLI\n", "Rust")
assert draft.count("- [ ]") == 3 and "## 1. Basics" in draft and "(~45m)" in draft and "**" not in draft
c.post("/s/rust/curriculum", data={"text": draft, "mode": "replace"})
assert len([lsn for m in store.curriculum(store.load_skill("rust")) for lsn in m.lessons]) == 3
c.post("/s/rust/curriculum", data={"text": "# x\n## More\n- [ ] Extra (~20m)\n", "mode": "append"})
assert [m.title for m in store.curriculum(store.load_skill("rust"))][-1] == "More"

replies.append('Sure: {"questions": ["What is ownership?", "Why borrow?"]}')
html = c.post("/s/rust/quiz", data={"module": "1. Basics"}).get_data(as_text=True)
assert "What is ownership?" in html and 'name="a1"' in html
replies.append('```json\n{"grades": [{"score": 2, "feedback": "Good"}, {"score": "7", "feedback": "x"}], "next": "Lifetimes"}\n```')
html = c.post("/s/rust/quiz/grade", data={"questions": json.dumps(["What is ownership?", "Why borrow?"]),
                                          "a0": "Each value has one owner", "a1": "", "module": "1. Basics",
                                          "topic": "1. Basics"}).get_data(as_text=True)
assert "50%" in html, "2/2 + empty answer (forced to 0) = 50%"
q = [e for e in server.load().events if e["kind"] == "quiz"]
assert q and q[-1]["amount"] == 0.5 and q[-1]["module"] == "1. Basics"
assert os.listdir(os.path.join(store.load_skill("rust").folder, "quizzes"))
assert "1. Basics" in c.get("/s/rust?tab=evaluate").get_data(as_text=True)

replies.append("not json at all")
html = c.post("/s/rust/quiz/grade", data={"questions": json.dumps(["Q?"]), "a0": "A"}).get_data(as_text=True)
assert "couldn" in html.lower() and "kept" in html

def down(*a, **k):
    raise ai.AIError("Gisa (Ollama) isn't running.")
ai.chat = down
assert "isn&#39;t running" in c.post("/s/rust/quiz", data={"module": "x"}).get_data(as_text=True)
resp = c.post("/reviews")
assert resp.status_code == 302
review = open(os.path.join(HOME, "reviews", server.week_name(TODAY) + ".md"), encoding="utf-8").read()
assert "## Numbers" in review and "Gisa was not available" in review and "Next up lessons" in review
assert c.get(resp.headers["Location"]).status_code == 200

# ------------------------------------------------------------------ focus check-in + guided sessions
c.post("/checkin", data={"mood": "4"})
c.post("/checkin", data={"mood": "9"})                                  # out of range: ignored
st = server.load()
assert st.checkins.get(act.now()[:10]) == 4 and len([e for e in act.read_events(HOME) if e["kind"] == "checkin"]) == 1
assert not any(e["kind"] == "checkin" for e in st.events), "how you feel isn't scored as effort"
os.environ["SARSA_TODAY"] = act.now()[:10]                              # the check-in is stamped with the real date
page = c.get("/").get_data(as_text=True)
os.environ["SARSA_TODAY"] = TODAY.isoformat()
assert "How do you feel today?" in page and 'aria-valuenow="4"' in page and "Checked in today." in page
assert "data-session" in page and "Pick up where you left off" in page
cards = server.guided(st)
assert cards and all(not g["lesson"].done and g["minutes"] > 0 for g in cards)
assert cards[0]["skill"].pinned, "pinned skills come first"
assert 'data-session' in c.get("/s/rust?tab=curriculum").get_data(as_text=True)
ms = server.mood_stats(st)
assert len(ms["recent"]) == 14 and ms["count"] == 1 and len(ms["avg"]) == 5

# ------------------------------------------------------------------ CLI
from sarsa.__main__ import main  # noqa: E402
assert main(["log", "stat", "20", "flashcards"]) == 0
assert any(e.get("note") == "flashcards" and e["skill"] == "statistics" for e in act.read_events(HOME))
assert main(["log", "nothing", "5"]) == 1 and main(["log", "stat", "x"]) == 2
assert main(["stats"]) == 0

print("ALL SARSA TESTS PASSED")
