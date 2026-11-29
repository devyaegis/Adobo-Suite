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
assert sorted(os.listdir(s.files_dir)) == ["evil_.pdf", "notes.md"]
c.post("/s/statistics/upload", data={"files": [(io.BytesIO(b"y"), "notes.md")]}, content_type="multipart/form-data")
assert "notes (2).md" in os.listdir(s.files_dir)
assert "error=" in c.post("/s/statistics/upload", data={"files": [(io.BytesIO(b"x"), "a.exe")]},
                          content_type="multipart/form-data").headers["Location"]

# opening: only workspace files, only Pagbabasa or Sulat
opened = []
real_open = tools.open_in
tools.open_in = lambda tool, path=None: opened.append((tool.key, path))
assert c.post("/s/statistics/open", data={"tool": "pagbabasa", "file": pdf}).status_code == 302
assert opened[-1] == ("pagbabasa", os.path.abspath(pdf))
assert c.post("/s/statistics/open", data={"tool": "sulat", "file": draft}).status_code == 302
assert c.post("/s/statistics/open", data={"tool": "pagbabasa", "file": os.path.join(papers, "ignore.exe")}).status_code == 400
assert c.post("/s/statistics/open", data={"tool": "pagbabasa", "file": os.path.abspath(__file__)}).status_code == 400
assert c.post("/s/statistics/open", data={"tool": "gisa", "file": pdf}).status_code == 400
assert c.post("/s/statistics/open", data={"tool": "sulat"}).status_code == 302 and opened[-1] == ("sulat", None)
assert c.post("/s/statistics/open", data={"tool": "sulat", "file": draft},
              headers={"Origin": "http://evil.example"}).status_code == 403
r = c.post("/s/statistics/new-doc", data={"title": "Week 1: notes/plan"})
new = os.path.join(s.files_dir, "Week 1_ notes_plan.md")
assert os.path.isfile(new) and open(new, encoding="utf-8").read().startswith("# Week 1: notes/plan")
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
    notes = os.listdir(s.notes_dir)
    assert len(notes) == 1 and notes[0].endswith(".md"), notes
    text = open(os.path.join(s.notes_dir, notes[0]), encoding="utf-8").read()
    assert "statistics" in text, "the note is tagged for the skill"
    st = server.load()
    ev = [e for e in st.events if e["kind"] == "source-note"]
    assert ev and ev[0]["skill"] == "statistics", "Gisa's activity counts for the skill (its notes folder)"
    page = c.get("/s/statistics?tab=workspace").get_data(as_text=True)
    assert "Note written" in page and notes[0] in page and "obsidian://open?path=" in page

# reading a PDF in the skill's folders counts for it, no tags needed
act.record("pagbabasa", "read", amount=12, unit="pages", ref=pdf, home=HOME)
assert [e["skill"] for e in server.load().events if e["kind"] == "read"] == ["statistics"]
assert "ready" in c.get("/settings").get_data(as_text=True)
print("ALL WORKSPACE TESTS PASSED")
