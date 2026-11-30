"""The graph: skills and Obsidian pages as nodes, wikilinks and skill membership as links.
Run from the sarsa folder:  python tests/graph_test.py
"""
import os
import sys
import tempfile

TMP = tempfile.mkdtemp()
VAULT = os.path.join(TMP, "Vault")
os.makedirs(os.path.join(VAULT, ".obsidian"))
os.environ.update(SARSA_HOME=os.path.join(VAULT, "Sarsa"), SARSA_NO_POINTER="1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import graph, server, store  # noqa: E402


def write(rel, text):
    p = os.path.join(VAULT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)
    return p


store.ensure_home()
la = store.create_skill("Linear Algebra")
store.save_curriculum(la, "## Essence\n- [ ] Matrix transformations (~45m)\n")
cs = store.create_skill("CS 101")
write("Matrix transformations.md", "See [[Eigenvectors]].\n")
write("Eigenvectors.md", "# Eigen\n")
write("Daily/Mon.md", "Did [[CS 101]] and [[Lonely]].\n")
write("Lonely.md", "nothing links out\n")
write("Far away.md", "[[Eigenvectors]]\n")
write("Projects/README.md", "x\n")
write("Areas/README.md", "y\n")
write(os.path.join("Sarsa", "skills", "linear-algebra", "writing", "Draft.md"), "about [[Matrix transformations]]\n")
write(os.path.join("Sarsa", "skills", "cs-101", "notes", "knuth.md"), "---\ntags: [source]\n---\n")

st = server.load()
g = graph.build(st, server.linked, None, "all")
ids = {n["id"]: n for n in g["nodes"]}
label = {n["label"]: n for n in g["nodes"]}
assert ids["skill:linear-algebra"]["kind"] == "skill" and ids["skill:linear-algebra"]["url"] == "/s/linear-algebra"
assert not any(n["label"] in ("CURRICULUM",) for n in g["nodes"]), "a skill's README and curriculum fold into its node"
assert label["Draft"]["kind"] == "writing" and label["knuth"]["kind"] == "note"
assert label["Matrix transformations"]["url"].startswith("obsidian://open?path=")
assert {"README · Projects", "README · Areas"} <= set(label), "same name in two folders: say where"


def linked(a, b):
    a, b = label.get(a, {}).get("id", a), label.get(b, {}).get("id", b)
    return any({e["source"], e["target"]} == {a, b} for e in g["links"])


assert linked("Matrix transformations", "Eigenvectors"), "wikilinks"
assert linked("Matrix transformations", "skill:linear-algebra"), "lesson topic belongs to the skill"
assert linked("Draft", "skill:linear-algebra") and linked("knuth", "skill:cs-101"), "the skill's own pages"
assert linked("Mon", "skill:cs-101"), "a page linking the skill"
assert label["Matrix transformations"]["color"] == la.color, "a page takes its skill's colour"

# Skills view: skills and what's one step away (Far away links only to Eigenvectors, so it's left out)
gs = graph.build(st, server.linked, None, "skills")
names = {n["label"] for n in gs["nodes"]}
assert {"Linear Algebra", "CS 101", "Matrix transformations", "Mon"} <= names and "Far away" not in names
# local graph: depth 1 vs 2 around Linear Algebra
g1 = {n["label"] for n in graph.build(st, server.linked, "linear-algebra", depth=1)["nodes"]}
g2 = {n["label"] for n in graph.build(st, server.linked, "linear-algebra", depth=2)["nodes"]}
assert "Eigenvectors" not in g1 and "Eigenvectors" in g2 and "CS 101" not in g2

app = server.app
app.testing = True
c = app.test_client()
html = c.get("/graph").get_data(as_text=True)
assert 'data-graph' in html and 'id="graph-data"' in html and "Nodes as a list" in html
assert c.get("/graph?skill=linear-algebra&depth=3").status_code == 200 and c.get("/graph?skill=nope").status_code == 404
assert c.get("/graph.json?mode=all").get_json()["mode"] == "all"
assert 'href="/graph?skill=cs-101"' in c.get("/s/cs-101").get_data(as_text=True)
print("ALL GRAPH TESTS PASSED")
