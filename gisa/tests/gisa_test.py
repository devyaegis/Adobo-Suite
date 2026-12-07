"""gisa find / ask, with Ollama faked."""
import contextlib
import io
import json
import os
import sys
import tempfile

import dahon as pymupdf

tmp = tempfile.mkdtemp()
os.environ["SARSA_HOME"] = os.path.join(tmp, ".no-sarsa")
os.environ["USERPROFILE"] = os.environ["HOME"] = tmp      # no real ~/.gisa.json
os.environ.pop("RESEARCH_NOTES_DIR", None)
os.environ.pop("ADOBO_NOTES_DIRS", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gisa  # noqa: E402
import research_note as rn  # noqa: E402


def make_pdf(name, title, author, pages):
    path = os.path.join(tmp, name)
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((72, 72), text)
    doc.set_metadata({"title": title, "author": author})
    doc.save(path)
    return path


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = gisa.main(list(argv))
    return code, out.getvalue()


notes = os.path.join(tmp, "Vault")
os.makedirs(notes)
a = make_pdf("a.pdf", "Transit networks", "Smith, Jane",
             ["Intro to buses.", "Frequency is freedom: buses every 10 minutes.", "Fares and ridership grew 20%."])
b = make_pdf("b.pdf", "Bicycle lanes", "Cruz, Ana", ["Protected lanes cut injuries."])
pa = rn.process(a, notes, "m", False, False, False, 900, lambda *_: None)
rn.process(b, notes, "m", False, False, True, 900, lambda *_: None)   # also writes a .fulltext.md
key = os.path.splitext(os.path.basename(pa))[0]

# find: matches title words, ranks, skips .fulltext.md companions, no AI needed
code, out = run("find", "transit", "--notes", notes)
assert code == 0 and key in out and "Bicycle" not in out, out
code, out = run("find", "lanes", "--notes", notes)
assert code == 0 and out.count("·") >= 2 and "fulltext" not in out, out
code, out = run("find", "zeppelin", "--notes", notes)
assert code == 1 and "No source notes" in out, out

# ask: sends only matching pages with their labels; invented pages become (p. ?)
seen = {}
rn.ollama_models = lambda: ["m:latest"]


def fake(prompt, system, model, **_):
    seen.update(prompt=prompt, model=model)
    return "Every 10 minutes (p. 2). Also (p. 9)."


rn.ollama = fake
code, out = run("ask", key, "what frequency did they find?", "--notes", notes, "--model", "m")
assert code == 0, out
assert "[p. 2] Frequency is freedom" in seen["prompt"] and "[p. 1]" not in seen["prompt"] and "[p. 3]" not in seen["prompt"], seen["prompt"]
assert "(p. 2)" in out and "(p. 9)" not in out and "(p. ?)" in out and key in out, out

# ask by .md path, unknown key, Ollama down
code, out = run("ask", pa, "frequency?", "--model", "m")
assert code == 0, out
code, out = (None, None)
try:
    run("ask", "nosuchkey", "x", "--notes", notes)
except SystemExit as e:
    assert "No source note" in str(e), e
else:
    raise AssertionError("unknown key should fail")
rn.ollama_models = lambda: None
code, out = run("ask", key, "frequency?", "--notes", notes, "--model", "m")
assert code == 1 and "isn't reachable" in out, out

# `gisa paper.pdf` and `gisa note paper.pdf` still make notes
code, out = run("note", a, "--notes", notes, "--no-ai", "--no-save")
assert code == 0 and "updating" in out, out
# without --notes: Gisa's notes folder + $ADOBO_NOTES_DIRS + every Sarsa skill's notes/ are searched
sarsa = os.path.join(tmp, "Sarsa")
skill_notes = os.path.join(sarsa, "skills", "urban-design", "notes")
os.makedirs(skill_notes)
os.makedirs(os.path.join(sarsa, "skills", "urban-design", "notes", "sub"))
with open(os.path.join(sarsa, "skills", "urban-design", "README.md"), "w") as f:
    f.write("---\ntitle: Urban design\n---\n")
# a skill whose work lives in its own repo keeps its notes in <repo>/Sarsa/notes
repo = os.path.join(tmp, "repos", "econ")
os.makedirs(os.path.join(sarsa, "skills", "econ"))
os.makedirs(os.path.join(repo, "Sarsa", "notes"))
with open(os.path.join(sarsa, "skills", "econ", "README.md"), "w") as f:
    f.write(f"---\ntitle: Econ\npaths: [{repo.replace(os.sep, '/')}]\n---\n")
c = make_pdf("c.pdf", "Walkable streets", "Lee, Bo", ["Short blocks help walking."])
rn.process(c, skill_notes, "m", False, False, False, 900, lambda *_: None)
other = os.path.join(tmp, "Other")
os.makedirs(other)
d = make_pdf("d.pdf", "Parking minimums", "Shoup, Don", ["Parking requirements raise rents."])
rn.process(d, other, "m", False, False, False, 900, lambda *_: None)
os.environ["SARSA_HOME"] = sarsa
os.environ["ADOBO_NOTES_DIRS"] = other + os.pathsep + os.path.join(tmp, "missing")
with open(os.path.join(tmp, ".gisa.json"), "w") as f:
    json.dump({"notes": notes}, f)
dirs = gisa.notes_dirs()
repo_notes = os.path.join(repo, "Sarsa", "notes")
assert dirs[0] == notes and other in dirs and skill_notes in dirs and repo_notes in dirs and len(dirs) == 4, dirs
code, out = run("find", "streets")
assert code == 0 and "Walkable" in out, out
code, out = run("find", "parking")
assert code == 0 and "Parking minimums" in out, out
code, out = run("find", "transit")
assert code == 0 and out.count("Transit networks") == 1, out          # found once, not per folder
code, out = run("find", "streets", "--notes", notes)                    # --notes: only that folder
assert code == 1, out

# no notes folder chosen: `gisa note` writes to the Sarsa home's Sources folder, not ./notes
os.remove(os.path.join(tmp, ".gisa.json"))
code, out = run("note", c, "--no-ai", "--no-save")
assert code == 0 and os.path.join(sarsa, "Sources") in out, out
print("gisa_test ok")
