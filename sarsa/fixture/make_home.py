"""Build the fixed Sarsa home that rust-anything records the Python server against (and the Rust port replays).
Run from the sarsa folder:  python fixture/make_home.py     (rewrites fixture/home)
Everything is pinned: lesson ids, event ids and dates, so two recordings of the original give the same answers."""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.join(HERE, "home")
shutil.rmtree(HOME, ignore_errors=True)
os.environ["SARSA_HOME"] = HOME
os.environ["SARSA_NO_POINTER"] = "1"
sys.path.insert(0, os.path.dirname(HERE))

from sarsa import goals as gl  # noqa: E402
from sarsa import store  # noqa: E402

store.ensure_home()


def write(rel, text):
    p = os.path.join(HOME, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def skill(slug, title, goal, level, tags, color, created, pinned=False, notes=""):
    write(f"skills/{slug}/README.md",
          f"---\ntitle: {title}\ngoal: {goal}\nlevel: {level}\ntags: [{', '.join(tags)}]\npaths: []\nrepos: []\n"
          f"color: '{color}'\npinned: {'true' if pinned else 'false'}\ncreated: {created}\n---\n"
          f"# {title}\n\n{goal}\n" + (f"\n{notes}\n" if notes else ""))


skill("statistics", "Statistics", "Read papers and run my own analyses", "beginner", ["statistics", "stats"],
      "#6f74e0", "2026-10-01", pinned=True,
      notes="## Why\n\nI want to **understand** the numbers in *papers*.\n\n- hypothesis tests\n- regression\n\n"
            "| Topic | Done |\n|---|---|\n| Means | yes |\n\nSee [Khan Academy](https://www.khanacademy.org).")
write("skills/statistics/CURRICULUM.md",
      "# Statistics: curriculum\n\n## Foundations\n"
      "- [x] Descriptive statistics (~45m) ^l-aa0001\n"
      "- [x] Probability basics (~1h) ^l-aa0002\n"
      "- [ ] Distributions (~50m) ^l-aa0003\n"
      "  - [ ] Normal\n"
      "\n## Inference\n"
      "- [ ] Hypothesis tests (~1.5h) ^l-aa0004\n"
      "- [ ] Confidence intervals ^l-aa0005\n")
skill("linux", "Linux", "Be at home in the terminal", "new", ["linux"], "#3fb3a3", "2026-11-10")
write("skills/linux/CURRICULUM.md",
      "# Linux: curriculum\n\n## Getting started\n"
      "- [ ] Write down why you're learning this (~15m) ^l-bb0001\n"
      "- [ ] Linux Survival: navigation (~30m) ^l-bb0002\n")
for s in store.skills():
    store.ensure_dirs(s)

gl.create_goal("Data analyst", "Get a junior data analyst role.", ["statistics", "SQL", "Python"])
p = gl.create_project("statistics", "Coffee survey analysis", "active", "https://example.com/coffee", ["linux"],
                      "Clean and test a small survey dataset.")

events = [
    ("e000001", "2026-11-02T09:00:00+08:00", "sarsa", "log", 45, "min", "statistics", "", "Means and medians"),
    ("e000002", "2026-11-02T10:00:00+08:00", "sarsa", "lesson", 1, "", "statistics", "", "Descriptive statistics"),
    ("e000003", "2026-11-15T20:00:00+08:00", "kulo", "read", 24, "pages", "statistics", "OpenIntro.pdf", ""),
    ("e000004", "2026-11-20T21:00:00+08:00", "hain", "write", 640, "words", "", "notes/draft.md", ""),
    ("e000005", "2026-11-25T08:30:00+08:00", "sarsa", "log", 30, "min", "linux", "", "ls, cd, pwd"),
    ("e000006", "2026-11-27T19:00:00+08:00", "sarsa", "quiz", 0.8, "", "statistics", "", "Probability basics"),
    ("e000007", "2026-11-28T18:00:00+08:00", "kulo", "highlight", 3, "", "", "Paper.pdf", ""),
    ("e000008", "2026-11-28T07:00:00+08:00", "sarsa", "checkin", 4, "mood", "", "", "Focused"),
]
lines = []
for eid, ts, app, kind, amount, unit, sk, ref, note in events:
    e = {"id": eid, "ts": ts, "app": app, "kind": kind, "amount": amount, "unit": unit, "note": note}
    if ref:
        e["ref"] = ref
    if sk:
        e["skill"] = sk
    lines.append(json.dumps(e, ensure_ascii=False))
write("activity/fixture.jsonl", "\n".join(lines) + "\n")
write("reviews/2026-W47.md", "# Week 47\n\nGood week for statistics.\n")
os.makedirs(os.path.join(HOME, ".obsidian"), exist_ok=True)       # the home is an Obsidian vault: graph and links
os.makedirs(os.path.join(HOME, ".obsidian"), exist_ok=True)       # the home is an Obsidian vault: graph and links
write(".obsidian/app.json", "{}\n")
write("Notes/Regression.md", "# Regression\n\nPart of [[Statistics]]. See [[Hypothesis tests]] and [[Bash basics]].\n")
write("Notes/Hypothesis tests.md", "# Hypothesis tests\n\nUsed in [[Regression]].\n")
write("Notes/Bash basics.md", "# Bash basics\n\nFor [[linux]]: [[Pipes|pipes]].\n")
write("Notes/Index.md", "# Index\n\n[[Statistics]] [[Linux]] [[Regression]]\n")
write("Sources/openintro.md", "---\ntype: source\ntitle: OpenIntro Statistics\ntags: [source, statistics]\npdf: OpenIntro.pdf\n---\n# OpenIntro Statistics\n")
write("skills/statistics/writing/essay.md", "---\nskill: \"[[Statistics]]\"\n---\n# Essay\n\nAbout [[Regression]].\n")
write("sarsa.json", json.dumps({"notes_dirs": ["Sources"]}, indent=2))
print("wrote", HOME)
