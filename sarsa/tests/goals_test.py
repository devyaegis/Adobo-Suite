"""Goals (roles with key skills), projects under skills, and adding a skill from a link (Gisa mocked).
Run from the sarsa folder:  python tests/goals_test.py
"""
import json
import os
import sys
import tempfile

os.environ.update(SARSA_HOME=tempfile.mkdtemp(), SARSA_NO_POINTER="1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import ai, linkread, server, store  # noqa: E402
from sarsa import goals as gl  # noqa: E402

store.ensure_home()
sql = store.create_skill("SQL")
py = store.create_skill("Python")
app = server.app
app.testing = True
c = app.test_client()

# ---------------------------------------------------------------- goals
r = c.post("/goals/new", data={"title": "Data analyst", "skills": "sql\nExcel, Statistics\nexcel", "notes": "By June"})
assert r.status_code == 302 and r.headers["Location"].endswith("/g/data-analyst")
g = gl.load_goal("data-analyst")
assert g.skills == ["sql", "Excel", "Statistics"], g.skills        # deduped, case-insensitive
assert "By June" in open(g.path, encoding="utf-8").read()
assert gl.create_goal("data analyst").slug == "data-analyst", "same name: same goal"

html = c.get("/g/data-analyst").get_data(as_text=True)
assert "1 of 3 started" in html and "Not started" in html and 'href="/s/sql"' in html
assert "Goals" in c.get("/goals").get_data(as_text=True) and "Data analyst" in c.get("/goals").get_data(as_text=True)

# a planned skill you then create yourself links up by name; Start creates it and stores the slug
store.create_skill("Statistics")
assert [r["skill"] is not None for r in gl.resolve(gl.load_goal("data-analyst"), {s.slug: s for s in store.skills()})] \
    == [True, False, True]
r = c.post("/g/data-analyst", data={"action": "start", "item": "Excel"})
assert r.headers["Location"].endswith("/s/excel?tab=curriculum")
assert gl.load_goal("data-analyst").skills == ["sql", "excel", "Statistics"]
assert gl.add_skills(gl.load_goal("data-analyst"), ["SQL", "Tableau"]) == 1, "SQL is already on the goal (by title)"
c.post("/g/data-analyst", data={"action": "remove", "item": "Tableau"})
assert "Tableau" not in gl.load_goal("data-analyst").skills

# the skill page says which goal it counts toward
html = c.get("/s/sql").get_data(as_text=True)
assert 'href="/g/data-analyst"' in html and "Toward" in html

# hand-edited frontmatter keys survive a save
p = gl.load_goal("data-analyst").path
raw = open(p, encoding="utf-8").read()
with open(p, "w", encoding="utf-8") as fh:
    fh.write(raw.replace("---\n", "---\ndue: 2027-06\n", 1))
c.post("/g/data-analyst", data={"action": "save", "title": "Data analyst", "notes": "New notes"})
text = open(p, encoding="utf-8").read()
assert "due: 2027-06" in text and "New notes" in text and "By June" not in text

# ---------------------------------------------------------------- projects
r = c.post("/s/sql/projects", data={"action": "add", "title": "Sales dashboard", "status": "active",
                                    "link": "https://example.com/repo", "description": "Public data",
                                    "uses": ["python", "sql", "nope"]})
assert r.status_code == 302
[proj] = gl.projects("sql")
assert proj.uses == ["python"] and proj.status == "active", proj         # itself and unknown skills dropped
html = c.get("/s/sql?tab=projects").get_data(as_text=True)
assert "Sales dashboard" in html and "Also used" in html and 'href="/s/python?tab=projects"' in html
html = c.get("/s/python?tab=projects").get_data(as_text=True)
assert "Used in other notebooks" in html and "Sales dashboard" in html
assert "Sales dashboard" in c.get("/g/data-analyst").get_data(as_text=True), "goal page lists its skills' projects"
c.post("/s/sql/projects", data={"action": "save", "project": proj.slug, "title": "Sales dashboard v2",
                                "status": "done", "link": "", "description": "Done", "uses": []})
proj = gl.load_project("sql", proj.slug)
assert (proj.title, proj.status, proj.uses, proj.description) == ("Sales dashboard v2", "done", [], "Done")
assert not gl.projects_using("python", store.skills())
c.post("/s/sql/projects", data={"action": "delete", "project": proj.slug})
assert not gl.projects("sql")

# ---------------------------------------------------------------- reading a page
title, text = linkread.html_to_text("<html><head><title>Learn SQL</title><style>x{}</style></head><body><nav>menu</nav>"
                                    "<h1>Start here</h1><p>Use <b>SQLBolt</b> first.</p><ul><li>Mode tutorial</li>"
                                    "<li>LeetCode SQL 50</li></ul><script>var x</script></body></html>")
assert title == "Learn SQL" and "## Start here" in text and "- Mode tutorial" in text and "Use SQLBolt first." in text
assert "menu" not in text and "var x" not in text
for bad in ("ftp://x", "https://"):
    try:
        linkread.fetch(bad)
        raise AssertionError(bad)
    except linkread.LinkError:
        pass

# Reddit threads: top comments first, read through the JSON
calls = []


def fake_get(url, timeout):
    calls.append(url)
    post = {"kind": "t3", "data": {"title": "How to become a data analyst?", "selftext": "Total beginner"}}
    comments = [{"kind": "t1", "data": {"body": "Excel first", "score": 3, "replies": ""}},
                {"kind": "t1", "data": {"body": "SQL, then Python", "score": 90,
                                        "replies": {"data": {"children": [{"kind": "t1", "data": {"body": "agree", "score": 5}}]}}}}]
    return json.dumps([{"data": {"children": [post]}}, {"data": {"children": comments}}]).encode(), "application/json"


real_get = linkread._get
linkread._get = fake_get
title, text = linkread.fetch("https://old.reddit.com/r/dataanalysis/comments/abc123/how_to/?utm=x")
linkread._get = real_get
assert calls[0].startswith("https://www.reddit.com/r/dataanalysis/comments/abc123/how_to/.json")
assert title == "How to become a data analyst?" and text.index("SQL, then Python") < text.index("Excel first")
assert "agree" in text

# ---------------------------------------------------------------- adding a skill from a link (Gisa mocked)
reply = {"skill": "Tableau", "goal": "Build dashboards", "role": "Data analyst",
         "key_skills": ["SQL", "Power BI", "Tableau", "Statistics"],
         "modules": [{"title": "Basics", "lessons": [{"title": "Connect a CSV", "minutes": 30, "resource": "Tableau Public"},
                                                     "Make a bar chart"]},
                     {"title": "Project", "lessons": [{"title": "Dashboard of your own data", "minutes": "90",
                                                       "resource": "empty"}]}]}
ai.chat = lambda *a, **k: json.dumps(reply)
ai.warm = lambda *a: None
linkread.fetch = lambda url, timeout=25: ("Tableau roadmap", "lots of words " * 50)
html = c.post("/import", data={"url": "https://example.com/tableau"}).get_data(as_text=True)
assert "Recommended path" in html and "Connect a CSV (~30m)" in html and "Resource: Tableau Public" in html
assert "^l-" not in html and "Resource: empty" not in html
assert 'value="data-analyst" selected' in html, "the page's role matches an existing goal"
assert 'value="Power BI" checked' in html and "Tableau</span>" not in html, "the skill itself isn't a key skill"
plan = ai.plan_from_page("t", "u", "x")
cur = store.strip_ids(plan["curriculum"])
r = c.post("/import/save", data={"url": "https://example.com/tableau", "title": "Tableau", "goal": "Build dashboards",
                                 "level": "new", "curriculum": cur, "goal_choice": "data-analyst",
                                 "key_skill": ["SQL", "Power BI"]})
assert r.headers["Location"].endswith("/s/tableau?tab=curriculum&imported=1")
t = store.load_skill("tableau")
assert [lsn.title for m in store.curriculum(t) for lsn in m.lessons] == \
       ["Connect a CSV", "Make a bar chart", "Dashboard of your own data"]
assert all(lsn.id for m in store.curriculum(t) for lsn in m.lessons)
assert "https://example.com/tableau" in open(t.readme, encoding="utf-8").read()
assert gl.load_goal("data-analyst").skills == ["sql", "excel", "Statistics", "tableau", "Power BI"]

# importing into an existing skill appends; a new goal can come from the page's role
before = sum(len(m.lessons) for m in store.curriculum(sql))
c.post("/import/save", data={"target": "sql", "curriculum": "# x\n\n## More SQL\n- [ ] Window functions (~45m)\n",
                             "goal_choice": "new", "goal_title": "Analytics engineer"})
assert sum(len(m.lessons) for m in store.curriculum(sql)) == before + 1
assert gl.load_goal("analytics-engineer").skills == ["sql"]

# errors come back to a form you can retry, with what you pasted
linkread.fetch = lambda url, timeout=25: (_ for _ in ()).throw(linkread.LinkError("Couldn't open that link."))
html = c.post("/import", data={"url": "https://nope.invalid"}).get_data(as_text=True)
assert "Couldn&#39;t open that link." in html and "Try again" in html
print("goals_test: all checks passed")
