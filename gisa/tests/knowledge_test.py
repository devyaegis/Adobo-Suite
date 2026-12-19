"""Knowledge pool: claims from PDFs, web pages and your notes; cross-references; brief, deep, reindex.
The model and the embeddings are faked, so this runs without Ollama."""
import contextlib
import io
import json
import math
import os
import re
import sys
import tempfile

import dahon as pymupdf

tmp = tempfile.mkdtemp()
os.environ["SARSA_HOME"] = os.path.join(tmp, ".no-sarsa")
os.environ["USERPROFILE"] = os.environ["HOME"] = tmp
os.environ["GISA_DB"] = os.path.join(tmp, "kb.db")
for k in ("RESEARCH_NOTES_DIR", "ADOBO_NOTES_DIRS", "GISA_KNOWLEDGE_DIR"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gisa  # noqa: E402
import knowledge as kb  # noqa: E402
import research_note as rn  # noqa: E402
import sourcenote as sn  # noqa: E402
import web  # noqa: E402

vault = os.path.join(tmp, "Vault")
notes = os.path.join(vault, "Sources")
os.makedirs(notes)
with open(os.path.join(tmp, ".gisa.json"), "w") as f:
    json.dump({"notes": notes, "model": "m"}, f)


# ---- fakes: a model that answers by prompt, and word-count embeddings
VOCAB = ["frequency", "ridership", "headway", "dispatch", "fare", "operators", "terminal", "gps", "drivers", "trip"]


def fake_embed(texts):
    out = []
    for t in texts:
        v = [t.lower().count(w) + 0.01 for w in VOCAB]
        n = math.sqrt(sum(x * x for x in v))
        out.append([x / n for x in v])
    return out


MAP = {
    "Transit": "- [finding] Higher bus frequency raises ridership on urban routes (p. 1)\n"
               "- [statistic] Ridership grew 20% after headway was cut to 10 minutes (p. 2)\n"
               "- [claim] Something on a page that does not exist (p. 99)",
    "Operators": "- [finding] Bus frequency increases did not raise ridership in rural Laguna routes (p. 1)\n"
                 "- [statistic] Only 3 of 10 operators use a dispatch system despite GPS on every bus (p. 1)",
    "Dispatch": "- [finding] Terminal dispatch by headway cuts bus bunching (p. 1)\n"
                "- [definition] Headway is the time between two buses on the same route (p. 2)",
}
calls = {"judge": 0, "extract": 0, "brief": 0}


def fake_ollama(prompt, system, model, timeout=600, **_):
    if system == rn.MAP_PROMPT:
        for k, v in MAP.items():
            if k in prompt:
                return v
        return "- [finding] Nothing much here at all (p. 1)"
    if system == rn.REDUCE_PROMPT:
        return "**Summary.** A note.\n\n**Key findings**\n- Point (p. 1)"
    if system == kb.JUDGE_PROMPT:
        calls["judge"] += 1
        a = prompt.split("CANDIDATES:")[0].lower()
        out = []
        for line in prompt.split("CANDIDATES:")[1].strip().splitlines():
            n, text = line.split(". ", 1)
            t = text.lower()
            if "ridership" in a and "ridership" in t:
                rel = "contradicts" if ("did not" in a) != ("did not" in t) else "supports"
            elif "headway" in a and "headway" in t:
                rel = "related"
            else:
                rel = "unrelated"
            out.append(f"{n}: {rel}")
        return "\n".join(out)
    if system == kb.EXTRACT_PROMPT:
        calls["extract"] += 1
        if "evening" in prompt.split("\n\n", 1)[1]:          # the page text, not the question
            return "- [statistic] Evening ridership doubled when frequency went to every 10 minutes (p. 2)"
        return "NONE"
    if system == kb.BRIEF_PROMPT:
        calls["brief"] += 1
        n = len(re.findall(r"^\[\d+\]", prompt, re.M))
        return f"**Answer.** Frequency raises ridership in cities [1] but not in rural routes [2].\n\n" \
               f"**Evidence**\n- [1][{n}]\n\n**Where sources disagree.** [1] vs [2].\n\n**Gaps.** \"rural transit demand\""
    raise AssertionError("unexpected prompt: " + system[:60])


rn.ollama = fake_ollama
rn.ollama_models = lambda: ["m:latest", "nomic-embed-text:latest"]
kb.embed = fake_embed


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


# ---- 1. two PDFs: claims in the pool and in the notes, cross-referenced both ways
# the pages hold the claims the fake model finds: Gisa checks every claim against its cited page
a = make_pdf("a.pdf", "Transit frequency", "Smith, Jane",
             ["Transit text one.\nHigher bus frequency raises ridership on urban routes.",
              "Transit text two. Ridership grew 20% after headway was cut to 10 minutes.\n"
              "Evening ridership doubled when frequency went to every 10 minutes. evening service"])
b = make_pdf("b.pdf", "Operators in Laguna", "Cruz, Ana",
             ["Operators text. Bus frequency increases did not raise ridership\nin rural Laguna routes. "
              "Only 3 of 10 operators\nuse a dispatch system despite GPS on every bus."])
code, out = run("note", a, "--notes", notes)
assert code == 0 and "2 claims added" in out, out             # the (p. 99) claim was dropped
code, out = run("note", b, "--notes", notes)
assert code == 0 and "2 claims added" in out and "links to claims" in out, out
db = kb.connect()
s = kb.stats(db)
assert s["sources"] == 2 and s["claims"] == 4 and s["contradicts"] >= 1 and s["vectors"] == 4, s
na = next(os.path.join(notes, f) for f in os.listdir(notes) if f.startswith("smith"))
nb = next(os.path.join(notes, f) for f in os.listdir(notes) if f.startswith("cruz"))
ta, tb = open(na, encoding="utf-8").read(), open(nb, encoding="utf-8").read()
block_a = sn.get_block(ta, kb.CLAIMS_BLOCK)
assert re.search(r"- \[finding\] Higher bus frequency raises ridership on urban routes \(p\. 1\) \^c-[0-9a-f]{6}", block_a), block_a
assert "p. 99" not in block_a
# the contradiction is written in both notes, as links to the other note's claim
assert "contradicts [[" in block_a and "#^c-" in block_a, block_a
assert "contradicts [[" in sn.get_block(tb, kb.CLAIMS_BLOCK)

# ---- 2. a web page: sections, § locators, full text saved, claims linked to the PDFs
html = """<html><head><title>Dispatch | Site</title><meta property="og:site_name" content="TransitLab">
<meta property="article:published_time" content="2025-03-01"></head><body><nav>menu</nav>
<h1>Dispatch</h1><p>Dispatch text about terminals and buses, long enough to count as a real section of text here.</p>
<h2>Headway</h2><p>Headway explained: the time between two buses on the same route.</p><footer>f</footer></body></html>"""
meta, sections = web.parse(html, "https://transitlab.org/dispatch")
assert meta.title == "Dispatch | Site" and meta.year == "2025" and meta.container == "TransitLab", meta
assert sections[0][0] == "1" and sections[1][1].startswith("Headway."), sections
web.page = lambda url: (web.parse(html, url)[0], web.parse(html, url)[1], "2026-11-30")
code, out = run("web", "https://transitlab.org/dispatch")
assert code == 0 and "2 claims added" in out, out
wnote = next(os.path.join(notes, f) for f in os.listdir(notes) if f.startswith("transitlab") and not f.endswith("fulltext.md"))
wt = open(wnote, encoding="utf-8").read()
fm = sn.read_frontmatter(wt)
assert fm["item_type"] == "webpage" and fm["url"] == "https://transitlab.org/dispatch" and fm["accessed"] == "2026-11-30"
assert "(§1) ^c-" in sn.get_block(wt, kb.CLAIMS_BLOCK) and os.path.exists(wnote.replace(".md", ".fulltext.md"))
# a second run of the same page updates the same note
code, out = run("web", "https://transitlab.org/dispatch")
assert "updating" in out and len([f for f in os.listdir(notes) if f.startswith("transitlab")]) == 2, out
# private addresses are refused
for bad in ("http://127.0.0.1:11434", "http://192.168.1.1", "file:///etc/passwd"):
    try:
        web.check_url(bad)
        raise AssertionError(bad)
    except ValueError:
        pass

# ---- 3. your own thoughts: gisa add, and notes in Knowledge/
code, out = run("add", "Operators in Laguna pay drivers per trip, so frequency raises driver income")
assert code == 0 and "1 new claim" in out, out
kdir = os.path.join(vault, "Knowledge")
with open(os.path.join(kdir, "Field notes.md"), "w", encoding="utf-8") as f:
    f.write("---\ntags: [field]\n---\n# Field notes\n\n- Drivers at the Calamba terminal wait 40 minutes for a full bus\n"
            "- short\n\nA paragraph about ridership: commuters choose the bus that leaves first, not the cheapest fare.\n")
code, out = run("kb", "ingest")
assert "2 new claim" in out, out
s = kb.stats(db)
assert s["mine"] == 3, s
# a changed note replaces its old claims; a deleted one leaves the pool
with open(os.path.join(kdir, "Field notes.md"), "w", encoding="utf-8") as f:
    f.write("- Drivers at the Calamba terminal now wait 20 minutes\n")
run("kb", "ingest")
mine = [r["text"] for r in db.execute("SELECT text FROM claims WHERE mine=1")]
assert any("20 minutes" in t for t in mine) and not any("40 minutes" in t for t in mine), mine
os.remove(os.path.join(kdir, "Field notes.md"))
run("kb", "ingest")
assert kb.stats(db)["mine"] == 1

# ---- 4. brief: answers from the pool, cites claims; --save writes an Obsidian note with block links
code, out = run("brief", "does frequency raise ridership?", "--save")
assert code == 0 and "(smithndtransit, p. 1)" in out or "p. 1)" in out, out
assert "From " in out and "Saved:" in out, out
brief_path = out.split("Saved: ")[1].strip()
bt = open(brief_path, encoding="utf-8").read()
assert sn.read_frontmatter(bt)["type"] == "brief" and re.search(r"\[\[[^\]|]+#\^c-[0-9a-f]{6}\|", bt), bt

# ---- 5. deep: re-reads the best sources, adds what's new, then answers
before = kb.stats(db)["claims"]
code, out = run("brief", "evening ridership with higher frequency", "--deep")
assert code == 0 and calls["extract"] >= 1 and "new claims" in out, out
assert kb.stats(db)["claims"] == before + 1, (before, kb.stats(db))
assert "Evening ridership doubled" in sn.get_block(open(na, encoding="utf-8").read(), kb.CLAIMS_BLOCK)

# ---- 6. reindex: the pool is rebuilt from the notes, links and your edits included
with open(na, encoding="utf-8") as f:
    t = f.read()
t = t.replace("Higher bus frequency raises ridership on urban routes", "Higher bus frequency raises ridership a lot on urban routes")
with open(na, "w", encoding="utf-8") as f:
    f.write(t)
links_before = kb.stats(db)["links"]
code, out = run("kb", "reindex")
assert code == 0 and "Rebuilt:" in out, out
s = kb.stats(db)
assert s["links"] == links_before and s["mine"] == 1, (s, links_before)
assert db.execute("SELECT 1 FROM claims WHERE text LIKE '%a lot on urban%'").fetchone()
code, out = run("kb")
assert "Knowledge pool: 4 sources" in out and "search by meaning: on" in out, out
print("knowledge_test ok")
