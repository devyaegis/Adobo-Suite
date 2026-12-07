"""A scanned PDF: Gisa recognises its text (in memory), analyses it, keeps the text for ask/deep.
Needs the Tesseract program with Dahon, or Kulo next to Gisa with Tesseract's language files; skipped otherwise."""
import contextlib
import io
import json
import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
os.environ["SARSA_HOME"] = os.path.join(tmp, ".no-sarsa")
os.environ["USERPROFILE"] = os.environ["HOME"] = tmp
os.environ["GISA_DB"] = os.path.join(tmp, "kb.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dahon as pymupdf  # noqa: E402

import gisa  # noqa: E402
import knowledge as kb  # noqa: E402
import research_note as rn  # noqa: E402

if rn._dahon_ocr() is None:
    ocr = rn._kulo_ocr()
    if ocr is None or not ocr.tessdata():
        print("scan_test skipped (no Tesseract: neither Dahon's nor Kulo's text recognition is available)")
        sys.exit(0)

notes = os.path.join(tmp, "Sources")
os.makedirs(notes)
with open(os.path.join(tmp, ".gisa.json"), "w") as f:
    json.dump({"notes": notes, "model": "m"}, f)

# a two-page scan: images of text, no text layer
scan = os.path.join(tmp, "Laguna survey.pdf")
out = pymupdf.open()
for line in ("Laguna operators dispatch buses by hand at the terminal.", "Drivers wait forty minutes for a full bus."):
    src = pymupdf.open()
    p = src.new_page()
    p.insert_text((72, 100), line, fontsize=18)
    sp = out.new_page(width=p.rect.width, height=p.rect.height)
    sp.insert_image(sp.rect, pixmap=p.get_pixmap(dpi=200))
out.set_metadata({"title": "Laguna operator survey", "author": "Reyes, Maria"})
out.save(scan)
original = open(scan, "rb").read()

seen = {}


def fake(prompt, system, model, **_):
    if system == rn.MAP_PROMPT:
        seen["map"] = prompt
        return "- [finding] Laguna operators dispatch buses by hand at the terminal (p. 1)"
    if system == rn.REDUCE_PROMPT:
        return "**Summary.** Manual dispatch.\n\n**Key findings**\n- Dispatch is manual (p. 1)"
    if system == gisa.ASK_PROMPT:
        seen["ask"] = prompt
        return "They wait forty minutes (p. 2)."
    return "1: unrelated"


rn.ollama = fake
rn.ollama_models = lambda: ["m:latest"]
kb.embed = lambda texts: None

buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    code = gisa.main(["note", scan])
log = buf.getvalue()
assert code == 0 and "scanned PDF: recognising its text" in log, log          # (with Dahon, or with Kulo)
assert "dispatch buses by hand" in seen["map"].lower(), seen["map"]           # the model read the recognised text
assert open(scan, "rb").read() == original, "the PDF itself is not changed"
note = next(os.path.join(notes, f) for f in os.listdir(notes) if f.endswith(".md") and "fulltext" not in f)
ft = note.replace(".md", ".fulltext.md")
assert os.path.exists(ft) and "forty minutes" in open(ft, encoding="utf-8").read().lower()
assert "1 claims added" in log, log

# ask re-reads the recognised text (the PDF has none)
key = os.path.splitext(os.path.basename(note))[0]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = gisa.main(["ask", key, "how long do drivers wait?", "--model", "m"])
assert code == 0 and "[p. 2]" in seen["ask"] and "forty minutes" in seen["ask"].lower(), seen.get("ask")
print("scan_test ok")
