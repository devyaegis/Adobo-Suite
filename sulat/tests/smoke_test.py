"""Headless smoke test: python tests/smoke_test.py"""
import io, os, sys, tempfile, time
os.environ["ISIP_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-isip")   # never record test runs
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["SULAT_DATA"] = tempfile.mkdtemp()

from sulat.app import app, store
from sulat.matcher import analyze

SRC = ("The industrial revolution transformed the economic and social structure of Britain during the late eighteenth "
       "century. Factories replaced cottage industries, and workers migrated from rural villages to rapidly growing "
       "cities in search of steady wages. Steam power allowed manufacturers to locate their mills far from rivers, "
       "which changed the geography of production across the country. ") * 2
OTHER = "Photosynthesis converts light energy into chemical energy stored in glucose molecules inside plant cells. " * 5
store.add_document("History reading", "h.txt", "Prof", "reference", SRC)
store.add_document("Biology notes", "b.txt", "", "reference", OTHER)

paper = ("My essay begins with an original sentence written entirely by me about something else. "
         "Factories replaced cottage industries, and workers migrated from rural villages to rapidly growing cities "
         "in search of steady wages. I think this matters a lot for how we understand modern life today. "
         '"Steam power allowed manufacturers to locate their mills far from rivers" as one historian wrote.\n\n'
         "References\nSmith, J. (2001). The industrial revolution transformed the economic and social structure.")
rep = analyze(paper, "Test", store, {"check_web": False})
assert len(rep["sources"]) == 1, rep["sources"]
assert rep["sources"][0]["title"].startswith("History reading")
assert 20 < rep["score"] < 60, rep["score"]
assert len(rep["matches"]) == 1 and rep["matches"][0]["words"] == 19, rep["matches"]
assert {x["reason"] for x in rep["excluded"]} == {"quote", "bibliography"}
print("analyze ok:", rep["score"], "%")

c = app.test_client()
r = c.post("/api/check", data={"text": paper, "title": "API test", "check_web": "0",
           "files": (io.BytesIO(SRC.encode()), "copy.txt")}, content_type="multipart/form-data")
job = r.get_json()["job"]
while (j := c.get(f"/api/jobs/{job}").get_json())["status"] == "running":
    time.sleep(0.1)
assert j["status"] == "done" and len(j["reports"]) == 2, j
reps = {c.get(f"/api/reports/{i}").get_json()["title"]: c.get(f"/api/reports/{i}").get_json() for i in j["reports"]}
assert reps["copy"]["score"] == 100.0, reps["copy"]["score"]
assert reps["copy"]["sources"][0]["title"].startswith("History reading")
assert c.get("/").status_code == 200 and len(c.get("/api/library").get_json()) == 4

# batch members are compared with each other (collusion)
shared = "Our group concluded that the bridge design failed because the engineers ignored thermal expansion in the steel deck. "
a = ("Alice wrote this opening line herself without any help at all. " + shared) * 1
b = ("Bob has a totally different introduction to his lab report here. " + shared) * 1
r = c.post("/api/check", data={"check_web": "0", "files": [(io.BytesIO(a.encode()), "alice.txt"), (io.BytesIO(b.encode()), "bob.txt")]},
           content_type="multipart/form-data")
job = r.get_json()["job"]
while (j := c.get(f"/api/jobs/{job}").get_json())["status"] == "running":
    time.sleep(0.1)
alice = c.get(f"/api/reports/{j['reports'][0]}").get_json()
assert alice["sources"][0]["title"] == "bob", alice["sources"]
print("api ok")

# file extraction
import pymupdf as fitz, docx
pdf = fitz.open(); pdf.new_page().insert_text((72, 72), "Hello from a PDF document with several words in it.")
from sulat.text import extract_text
assert "PDF document" in extract_text(pdf.tobytes(), "a.pdf")
d = docx.Document(); d.add_paragraph("Hello from a Word document."); b = io.BytesIO(); d.save(b)
assert "Word document" in extract_text(b.getvalue(), "a.docx")
print("extract ok\nALL PASSED")
