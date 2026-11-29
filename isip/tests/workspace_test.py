"""Isip workspace: finding the Adobo tools, listing a skill's files, and opening them (tools mocked, Gisa for real).
Run from the isip folder:  python tests/workspace_test.py
"""
import io
import os
import sys
import tempfile
import time

HOME = tempfile.mkdtemp()
os.environ["ISIP_HOME"] = HOME
os.environ["ISIP_NO_POINTER"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pymupdf  # noqa: E402

from isip import activity as act  # noqa: E402
from isip import server, store, tools  # noqa: E402

store.ensure_home()
s = store.create_skill("Statistics", "Read methods sections", "beginner", "stats")
papers = tempfile.mkdtemp()
pdf = os.path.join(papers, "Gelman 2020 Regression.pdf")
doc = pymupdf.open()
doc.new_page().insert_text((72, 72), "Regression and other stories. Chapter one.")
doc.save(pdf)
draft = os.path.join(papers, "lit review.docx")
open(draft, "wb").write(b"x")
open(os.path.join(papers, "ignore.exe"), "wb").write(b"x")
s.paths = [papers]
store.save_skill(s)

# ------------------------------------------------------------------ tools: found in the Adobo suite next to isip/
found = tools.find()
suite = os.path.dirname(tools.ISIP_DIR)
if os.path.isdir(os.path.join(suite, "pagbabasa")):
    assert all(t.ready for t in found.values()), found
    assert os.path.samefile(found["sulat"].folder, os.path.join(suite, "sulat"))
os.environ["ADOBO_ROOT"] = os.path.join(HOME, "nowhere")
assert tools.find()["gisa"].folder in ("", found["gisa"].folder)
del os.environ["ADOBO_ROOT"]

# ------------------------------------------------------------------ the workspace listing
app = server.app
app.testing = True
c = app.test_client()
st = server.load()
ws = server.workspace(st, st.by_slug["statistics"])
names = {k: [f["name"] for f in v] for k, v in ws["groups"].items()}
assert names["read"] == ["Gelman 2020 Regression.pdf"] and names["write"] == ["lit review.docx"], names
assert not any("ignore.exe" in n for g in names.values() for n in g)

html = c.get("/s/statistics?tab=workspace").get_data(as_text=True)
assert "Gelman 2020 Regression.pdf" in html and "Add files" in html and "Pagbabasa" in html and "Gisa" in html

# upload: saved in the skill's files/, odd names cleaned, duplicates numbered, other types refused
data = {"files": [(io.BytesIO(b"%PDF-1.4"), "../../evil?.pdf"), (io.BytesIO(b"x"), "notes.md"), (io.BytesIO(b"x"), "a.exe")]}
r = c.post("/s/statistics/upload", data=data, content_type="multipart/form-data")
assert r.status_code == 302 and "Added+2+files" in r.headers["Location"], r.headers["Location"]
def visible(d):
    return sorted(f for f in os.listdir(d) if not f.startswith("."))


# things to read go to files/, documents to writing/
assert s.files_dir == os.path.join(papers, "Isip", "files") and visible(s.files_dir) == ["evil_.pdf"]
assert visible(s.writing_dir) == ["notes.md"]
c.post("/s/statistics/upload", data={"files": [(io.BytesIO(b"y"), "notes.md")]}, content_type="multipart/form-data")
assert "notes (2).md" in os.listdir(s.writing_dir)
assert "error=" in c.post("/s/statistics/upload", data={"files": [(io.BytesIO(b"x"), "a.exe")]},
                          content_type="multipart/form-data").headers["Location"]

# opening: only workspace files, only Pagbabasa or Sulat
opened = []
real_open = tools.open_in
envs = []
tools.open_in = lambda tool, path=None, env=None: (opened.append((tool.key, path)), envs.append(env or {}))
assert c.post("/s/statistics/open", data={"tool": "pagbabasa", "file": pdf}).status_code == 302
assert opened[-1] == ("pagbabasa", os.path.abspath(pdf))
# the skill's work lives in its own folder (papers/), so its notes and new files go to papers/Isip/
assert s.home_dir == os.path.join(papers, "Isip") and envs[-1]["PAGBABASA_NOTES_DIR"] == os.path.join(papers, "Isip", "notes")
assert os.path.isdir(os.path.join(papers, "Isip", "notes"))
assert c.post("/s/statistics/open", data={"tool": "sulat", "file": draft}).status_code == 302
assert envs[-1]["ADOBO_NOTES_DIRS"].split(os.pathsep)[0] == os.path.join(papers, "Isip", "notes")
assert c.post("/s/statistics/open", data={"tool": "pagbabasa", "file": os.path.join(papers, "ignore.exe")}).status_code == 400
assert c.post("/s/statistics/open", data={"tool": "pagbabasa", "file": os.path.abspath(__file__)}).status_code == 400
assert c.post("/s/statistics/open", data={"tool": "gisa", "file": pdf}).status_code == 400
assert c.post("/s/statistics/open", data={"tool": "sulat"}).status_code == 302 and opened[-1] == ("sulat", None)
assert c.post("/s/statistics/open", data={"tool": "sulat", "file": draft},
              headers={"Origin": "http://evil.example"}).status_code == 403
r = c.post("/s/statistics/new-doc", data={"title": "Week 1: notes/plan", "open": "sulat"})
new = os.path.join(s.writing_dir, "Week 1_ notes_plan.md")
text = open(new, encoding="utf-8").read()
assert text.startswith('---\nskill: "[[Statistics]]"\n---\n# Week 1: notes/plan'), text
uris = []
real_uri = tools.open_uri
tools.open_uri = uris.append
r = c.post("/s/statistics/new-doc", data={"title": "Obsidian page", "open": "obsidian"})
assert uris and uris[-1].startswith("obsidian://open?path=") and "Obsidian%20page.md" in uris[-1]
assert "opened+it+in+Obsidian" in r.headers["Location"]
tools.open_uri = real_uri
assert opened[-1] == ("sulat", new) or not tools.find()["sulat"].ready
tools.open_in = real_open

# ------------------------------------------------------------------ Gisa for real (no AI): note written, tagged, counted
if tools.find()["gisa"].ready:
    assert c.post("/s/statistics/analyse", data={"file": draft}).status_code == 400, "only PDFs"
    r = c.post("/s/statistics/analyse", data={"file": pdf, "ai": "0"})
    assert r.status_code == 302 and "Gisa+is+reading" in r.headers["Location"]
    job = tools.jobs_for("statistics")[0]
    for _ in range(120):
        if job.done:
            break
        time.sleep(0.5)
    assert job.ok, job.tail(10)
    notes = visible(s.notes_dir)
    assert len(notes) == 1 and notes[0].endswith(".md"), notes
    text = open(os.path.join(s.notes_dir, notes[0]), encoding="utf-8").read()
    assert "statistics" in text, "the note is tagged for the skill"
    st = server.load()
    ev = [e for e in st.events if e["kind"] == "source-note"]
    assert ev and ev[0]["skill"] == "statistics", "Gisa's activity counts for the skill (its notes folder)"
    page = c.get("/s/statistics?tab=workspace").get_data(as_text=True)
    assert "Note written" in page and notes[0] in page and "obsidian://open?path=" in page

# .md + .docx from Sulat show as one row; Write opens the original, Obsidian the .md
open(os.path.join(papers, "essay.md"), "w", encoding="utf-8").write("# Essay\n")
open(os.path.join(papers, "essay.docx"), "wb").write(b"x")
open(os.path.join(papers, "report.docx"), "wb").write(b"x")
open(os.path.join(papers, "report.md"), "w", encoding="utf-8").write("<!-- Sulat copy of report.docx. -->\n\n# R\n")
rows = {f["name"]: f for f in server.workspace(server.load(), store.load_skill("statistics"))["groups"]["write"]}
assert rows["essay.md"]["formats"] == [".md", ".docx"] and "essay.docx" not in rows
assert rows["report.docx"]["formats"] == [".md", ".docx"] and rows["report.docx"]["md"].endswith("report.md"), rows.keys()
html = c.get("/s/statistics?tab=workspace").get_data(as_text=True)
assert html.count('class="fmt"') >= 4 and "a folder inside this skill" in html

# a skill with no folders of its own keeps everything in the Isip home
plain = store.create_skill("Rust")
assert plain.home_dir == plain.folder and plain.notes_dir == os.path.join(plain.folder, "notes")

# the Skills tab tracker and the lesson squares
store.save_curriculum(plain, "## Basics\n- [x] Install (~10m)\n- [ ] Ownership (~1h)\n- [ ] Borrowing (~1h)\n")
act.record("isip", "log", amount=30, unit="min", skill="rust", home=HOME)
assert "Skill tracker" not in c.get("/skills").get_data(as_text=True), "the tracker is a toggle, not the default"
html = c.get("/skills?view=tracker").get_data(as_text=True)
assert "Skill tracker" in html and html.count('class="wk ') == server.TRACK_WEEKS * 2 and "2 of 2 skills active" in html and "1 of 4 lessons done (25%)" in html
html = c.get("/skills").get_data(as_text=True)
assert 'lsq done' in html and 'lsq next' in html and "Next: Ownership" in html
html = c.get("/s/rust").get_data(as_text=True)
assert "Curriculum progress" in html and "1 of 3 lessons done" in html

# every skill's folders exist from the start (and survive git while empty)
fresh = store.create_skill("Calculus")
for d in (fresh.writing_dir, fresh.notes_dir, fresh.files_dir):
    assert os.path.isdir(d) and os.listdir(d) == [".gitkeep"], d

# reading a PDF in the skill's folders counts for it, no tags needed
act.record("pagbabasa", "read", amount=12, unit="pages", ref=pdf, home=HOME)
assert [e["skill"] for e in server.load().events if e["kind"] == "read"] == ["statistics"]
assert "ready" in c.get("/settings").get_data(as_text=True)
print("ALL WORKSPACE TESTS PASSED")
