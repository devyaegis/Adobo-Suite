"""gisa find / ask, with Ollama faked."""
import contextlib
import io
import os
import sys
import tempfile

import pymupdf

tmp = tempfile.mkdtemp()
os.environ["ISIP_HOME"] = os.path.join(tmp, ".no-isip")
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
print("gisa_test ok")
