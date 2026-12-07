"""Sarsa hook: Gisa writing a source note records a source-note event."""
import os
import sys
import tempfile

import dahon as pymupdf

tmp = tempfile.mkdtemp()
home = os.path.join(tmp, "Sarsa")
os.makedirs(home)
os.environ["SARSA_HOME"] = home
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
# --tag (used by Sarsa) adds the skill to the note's tags and keeps the existing ones; --no-save leaves settings alone
cfg_before = research_note.load_config()
assert research_note.main([pdf, "--notes", notes, "--no-ai", "--tag", "statistics", "--no-save"]) == 0
text = open(path, encoding="utf-8").read()
import sourcenote as sn  # noqa: E402
assert sn.read_frontmatter(text)["tags"] == ["source", "statistics"], sn.read_frontmatter(text)
assert research_note.load_config() == cfg_before
print("ALL ACTIVITY TESTS PASSED")
