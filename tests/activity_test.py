"""Isip hook: Gisa writing a source note records a source-note event."""
import os
import sys
import tempfile

import pymupdf

tmp = tempfile.mkdtemp()
home = os.path.join(tmp, "Isip")
os.makedirs(home)
os.environ["ISIP_HOME"] = home
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import activity  # noqa: E402
import research_note  # noqa: E402

pdf = os.path.join(tmp, "Smith 2020 Transit.pdf")
doc = pymupdf.open()
doc.new_page().insert_text((72, 72), "Frequency is freedom. Transit networks that run often are easy to use.")
doc.set_metadata({"title": "Transit networks", "author": "Smith, Jane"})
doc.save(pdf)

notes = os.path.join(tmp, "Vault")
os.makedirs(notes)
path = research_note.process(pdf, notes, "llama3.2", use_ai=False, online=False, fulltext=False, chunk_words=900,
                             log=lambda *_: None)
evs = activity.read_events(home)
assert len(evs) == 1 and evs[0]["kind"] == "source-note" and evs[0]["app"] == "gisa", evs
assert os.path.normcase(evs[0]["ref"]) == os.path.normcase(path) and path.endswith(".md")
print("ALL ACTIVITY TESTS PASSED")
