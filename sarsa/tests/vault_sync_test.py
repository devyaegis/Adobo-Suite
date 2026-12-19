"""Obsidian links in the Writing list, and Sync to GitHub (against a local bare repo standing in for GitHub).
Run from the sarsa folder:  python tests/vault_sync_test.py
"""
import os
import subprocess
import sys
import tempfile

TMP = tempfile.mkdtemp()
VAULT = os.path.join(TMP, "Learning Vault")
HOME = os.path.join(VAULT, "Sarsa")
os.makedirs(os.path.join(VAULT, ".obsidian"))
os.environ.update(SARSA_HOME=HOME, SARSA_NO_POINTER="1", GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="t@example.com",
                  GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="t@example.com")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import server, store, sync, tools, vault  # noqa: E402


def write(rel, text, root=VAULT):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


store.ensure_home()
s = store.create_skill("Linear Algebra", "Understand linear maps")
store.save_curriculum(s, "## Essence\n- [ ] Matrix transformations (~45m)\n- [ ] Determinants (~45m)\n")
with open(s.readme, "a", encoding="utf-8") as f:
    f.write("\nReading list: [[Grokking notes]]\n")
topic = write("Matrix transformations.md", "# Matrix transformations\n")
back = write("Daily/2026-11-29.md", "Worked on [[Linear Algebra]] today.\n")
fwd = write("References/Grokking notes.md", "# Grokking\n")
other = write("Unrelated.md", "Nothing here. [[Cooking]]\n")
for name in ("Calculus", "CS 101", "Discrete Math"):
    store.create_skill(name)
write("README.md", "| [[Linear Algebra]] | [[Calculus]] | [[CS 101]] | [[Discrete Math]] |\n")   # an index: not shown
write("Templates/Template.md", "[[Linear Algebra]]\n")                  # templates aren't real pages

app = server.app
app.testing = True
c = app.test_client()
for d in (s.writing_dir, s.notes_dir, s.files_dir):
    assert os.path.isdir(d), "a new skill's folders exist right away, inside the vault"
assert vault.vault_of(s.writing_dir) == VAULT

ws = server.workspace(server.load(), store.load_skill("linear-algebra"))
write_rows = {os.path.basename(f["path"]): f.get("linked", "") for f in ws["groups"]["write"]}
assert write_rows == {"Matrix transformations.md": "a lesson's topic", "2026-11-29.md": "links to this skill",
                      "Grokking notes.md": "linked from this skill"}, write_rows
html = c.get("/s/linear-algebra?tab=workspace").get_data(as_text=True)
assert "links to this skill" in html and 'data-open="#new-page"' in html and "Unrelated" not in html

# linked pages can be opened (in Hain) like the skill's own files; unlinked ones can't
opened = []
tools.open_in = lambda tool, path=None, env=None: opened.append(path)
_r = c.post("/s/linear-algebra/open", data={"tool": "hain", "file": back})
assert _r.status_code == 302 and opened[-1] == os.path.abspath(back)
assert c.post("/s/linear-algebra/open", data={"tool": "hain", "file": other}).status_code == 400

# a page you start in Obsidian, linking the skill, shows up (after the short cache)
new = write("Ideas/Eigenvectors.md", "See [[Linear Algebra]].\n")
vault.forget()
names = [os.path.basename(f["path"]) for f in server.workspace(server.load(), store.load_skill("linear-algebra"))["groups"]["write"]]
assert "Eigenvectors.md" in names

# ------------------------------------------------------------------ sync
assert c.get("/settings").get_data(as_text=True).count("Sync to GitHub") == 1
assert "isn't in a git repo" in c.get("/settings").get_data(as_text=True)
remote = os.path.join(TMP, "github.git")
git(TMP, "init", "-q", "--bare", "-b", "main", remote)
git(VAULT, "init", "-q", "-b", "main")
git(VAULT, "remote", "add", "origin", remote)
git(VAULT, "add", "-A")
git(VAULT, "commit", "-q", "-m", "start")
git(VAULT, "push", "-q", "-u", "origin", "main")
pc = os.path.join(TMP, "pc")
subprocess.run(["git", "clone", "-q", remote, pc], check=True)

assert server.sync_repos(server.load()) == [os.path.normpath(sync.repo_of(VAULT))]
st = sync.status(sync.repo_of(VAULT))
assert st["changed"] == 0 and st["branch"] == "main"
write("Sarsa/skills/linear-algebra/writing/Week 1.md", "# Week 1\n")
assert sync.status(sync.repo_of(VAULT))["changed"] == 1

# the PC pushes something meanwhile; Sync commits, pulls it in, pushes
write("From PC.md", "made on the PC\n", root=pc)
git(pc, "add", "-A")
git(pc, "commit", "-q", "-m", "pc")
git(pc, "push", "-q")
r = c.post("/sync", data={"next": "/settings"})
assert r.status_code == 302 and r.headers["Location"].endswith("/settings?sync=ok"), r.headers["Location"]
assert os.path.isfile(os.path.join(VAULT, "From PC.md")), "the other computer's work came in"
git(pc, "pull", "-q")
assert os.path.isfile(os.path.join(pc, "Sarsa", "skills", "linear-algebra", "writing", "Week 1.md")), "and yours went out"
assert ".gitkeep" in os.listdir(os.path.join(pc, "Sarsa", "skills", "linear-algebra", "notes")), "empty folders travel"
assert not os.path.exists(os.path.join(pc, "Sarsa", ".cache")), ".cache stays on each computer"
page = c.get("/settings?sync=ok").get_data(as_text=True)
assert "synced" in page or "Up to date" in page

# both computers change the same line: nothing is overwritten, your commit stays, the repo is left clean
write("Matrix transformations.md", "# Matrix transformations\nPC version\n", root=pc)
git(pc, "commit", "-q", "-am", "pc edit")
git(pc, "push", "-q")
write("Matrix transformations.md", "# Matrix transformations\nLaptop version\n")
res = sync.sync(sync.repo_of(VAULT))
assert not res["ok"] and "Matrix transformations.md" in res["summary"], res
assert "Laptop version" in open(topic, encoding="utf-8").read()
assert not sync._rebase_in_progress(VAULT) and git(VAULT, "status", "--porcelain") == ""
assert git(VAULT, "log", "-1", "--format=%s").startswith("Sarsa sync:")
r = c.post("/sync", data={"next": "/skills"})
assert r.headers["Location"].endswith("/skills?sync=fail")
assert "Both computers changed" in c.get("/skills?sync=fail").get_data(as_text=True)

# no remote: says so instead of failing oddly
lone = os.path.join(TMP, "lone")
os.makedirs(lone)
git(lone, "init", "-q")
assert "No GitHub remote" in sync.sync(lone)["summary"]

# relative notes folders in sarsa.json resolve against the vault, so one config works on every computer
store.ensure_home()
cfg = store.settings(raw=True)
store.save_settings({**cfg, "notes_dirs": ["Sources", os.path.join(TMP, "abs")]})
assert store.settings()["notes_dirs"] == [os.path.join(VAULT, "Sources"), os.path.normpath(os.path.join(TMP, "abs"))]
assert store.settings(raw=True)["notes_dirs"][0] == "Sources"
c2 = server.app.test_client()
assert ">Sources\n" in c2.get("/settings").get_data(as_text=True)
store.save_settings(cfg)
print("ALL VAULT & SYNC TESTS PASSED")
