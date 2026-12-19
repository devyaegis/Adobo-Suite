"""Citation styles, group authors, editors, style fallback and BibTeX/CSL-JSON import:
python tests/references_test.py"""
import json
import os
import sys
import tempfile

os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hain import matcher, styles  # noqa: E402
from hain import sourcenote as sn  # noqa: E402
from hain.bibimport import import_file, latex_to_text, parse_bibtex, parse_csl_json  # noqa: E402
from hain.citations import parse_citations, surnames  # noqa: E402
from hain.library import Source, match  # noqa: E402
from hain.review import run_review  # noqa: E402

E = styles.bibliography_entry


def eq(got, want):
    assert got == want, f"\n got: {got!r}\nwant: {want!r}"


# ---------------------------------------------------------------- 1. no-author web page
web = sn.SourceMeta(title="Web page", item_type="webpage", container="BBC News", url="https://bbc.co.uk/x")
eq(E(web, "APA 7"), "*Web page*. (n.d.). BBC News. https://bbc.co.uk/x")
eq(E(web, "Chicago (author-date)"), "“Web page.” n.d. BBC News. https://bbc.co.uk/x.")
eq(E(web, "Harvard"), "*Web page* (n.d.) BBC News. Available at: https://bbc.co.uk/x.")
eq(E(web, "MLA 9"), "“Web page.” *BBC News*. https://bbc.co.uk/x.")
eq(E(web, "IEEE", 1), "[1] “Web page,” BBC News. [Online]. Available: https://bbc.co.uk/x")
web.year = "2021"
eq(E(web, "APA 7"), "*Web page*. (2021). BBC News. https://bbc.co.uk/x")
eq(E(web, "Harvard"), "*Web page* (2021) BBC News. Available at: https://bbc.co.uk/x.")
eq(E(web, "Chicago (author-date)"), "“Web page.” 2021. BBC News. https://bbc.co.uk/x.")
eq(E(web, "MLA 9"), "“Web page.” *BBC News*, 2021. https://bbc.co.uk/x.")
for st in styles.STYLES:
    assert E(web, st, 1).count("Web page") == 1, (st, E(web, st, 1))
# with an author, nothing changed
web.authors = ["Lee, Ann"]
eq(E(web, "APA 7"), "Lee, A. (2021). *Web page*. BBC News. https://bbc.co.uk/x")
eq(E(web, "Harvard"), "Lee, A. (2021) *Web page*. BBC News. Available at: https://bbc.co.uk/x.")
eq(E(web, "Chicago (author-date)"), "Lee, Ann. 2021. “Web page.” BBC News. https://bbc.co.uk/x.")
# no-author article: plain title in the author's place, no repetition
art = sn.SourceMeta(title="Heat and health", year="2020", container="Lancet", volume="5", issue="2", pages="1-9")
eq(E(art, "APA 7"), "Heat and health. (2020). *Lancet*, *5*(2), 1–9.")
eq(E(art, "Harvard"), "‘Heat and health’ (2020) *Lancet*, 5(2), pp. 1–9.")
eq(E(art, "Chicago (author-date)"), "“Heat and health.” 2020. *Lancet* 5 (2): 1–9.")
# ordinary article unchanged
art.authors = ["Smith, Alan", "Jones, Maria"]
eq(E(art, "APA 7"), "Smith, A., & Jones, M. (2020). Heat and health. *Lancet*, *5*(2), 1–9.")
eq(E(art, "Harvard"), "Smith, A. and Jones, M. (2020) ‘Heat and health’, *Lancet*, 5(2), pp. 1–9.")

# ---------------------------------------------------------------- 3. unknown style falls back to APA everywhere
it = styles.CiteItem(art, "5", 1)
eq(E(art, "Vancouver?"), E(art, "APA 7"))
eq(styles.in_text([it], "Vancouver?"), styles.in_text([it], "APA 7"))
eq(styles.narrative(it, "nope"), styles.narrative(it, "APA 7"))
eq(styles.bibliography([art], "nope"), styles.bibliography([art], "APA 7"))
eq(styles.in_text([it], "nope"), "(Smith & Jones, 2020, p. 5)")

# ---------------------------------------------------------------- 4. editors
ch = sn.SourceMeta(title="Cities and heat", authors=["Brown, Tom"], year="2019", item_type="chapter",
                   container="Urban Climate", editors=["Editor, Anna", "Other, Bert"], pages="10-20",
                   publisher="Springer")
eq(E(ch, "APA 7"), "Brown, T. (2019). Cities and heat. In A. Editor & B. Other (Eds.), *Urban Climate* (pp. 10–20). "
                   "Springer.")
eq(E(ch, "MLA 9"), "Brown, Tom. “Cities and heat.” *Urban Climate*, edited by Anna Editor and Bert Other, Springer, "
                   "2019, pp. 10–20.")
eq(E(ch, "Chicago (author-date)"), "Brown, Tom. 2019. “Cities and heat.” In *Urban Climate*, edited by Anna Editor and "
                                   "Bert Other, 10–20. Springer.")
eq(E(ch, "Harvard"), "Brown, T. (2019) ‘Cities and heat’, in Editor, A. and Other, B. (eds) *Urban Climate*. Springer, "
                     "pp. 10–20.")
eq(E(ch, "IEEE", 2), "[2] T. Brown, “Cities and heat,” in *Urban Climate*, A. Editor and B. Other, Eds. Springer, 2019, "
                     "pp. 10–20.")
ch.editors = ["Editor, Anna"]
assert "In A. Editor (Ed.), *Urban Climate*" in E(ch, "APA 7"), E(ch, "APA 7")
assert "in Editor, A. (ed.) *Urban Climate*" in E(ch, "Harvard"), E(ch, "Harvard")
assert "A. Editor, Ed. Springer" in E(ch, "IEEE", 1), E(ch, "IEEE", 1)
ch.editors = []   # old notes: no editors key, no editors
eq(E(ch, "APA 7"), "Brown, T. (2019). Cities and heat. In *Urban Climate* (pp. 10–20). Springer.")
eq(E(ch, "IEEE", 2), "[2] T. Brown, “Cities and heat,” in *Urban Climate*, Springer, 2019, pp. 10–20.")
# frontmatter round trip; a note without the key still loads
tmp = tempfile.mkdtemp()
p = os.path.join(tmp, "brown.md")
ch.editors = ["Editor, Anna", "Other, Bert"]
sn.write_note(p, ch)
m2, _, text = sn.read_note(p)
eq(m2.editors, ["Editor, Anna", "Other, Bert"])
assert "editors:\n  - Editor, Anna" in text, text
old = os.path.join(tmp, "old.md")
with open(old, "w", encoding="utf-8") as f:
    f.write("---\ntype: source\ntitle: Old\nauthors:\n  - Doe, J\nyear: 2001\n---\n")
eq(sn.read_note(old)[0].editors, [])

# ---------------------------------------------------------------- 2. group authors and abbreviations
paper = """Intro. World Health Organization (WHO, 2022) reported rising heat deaths. This was repeated (WHO, 2022, p. 4).
Policy guidance (World Health Organization [WHO], 2022) is clear, and Smith and Jones (2020) agree. Heat kills
(UNICEF, 2021). See also the Department of Health and Social Care (2019).
""" + "Filler sentence to keep the reference list in the last part of the document. " * 8 + """

References

Department of Health and Social Care. (2019). Heat plan for England. DHSC.
Smith, A., & Jones, M. (2020). Heat and health. Lancet, 5(2), 1–9.
UNICEF. (2021). Children and heat. UNICEF.
World Health Organization. (2022). Global report on heat. WHO Press.
"""
res = run_review(paper, [], plagiarism=False)
bad = [i.message for i in res.issues if i.category in ("citation", "reference") and i.severity in ("error", "warning")]
assert not bad, bad
who = [c for c in res.cites if c.entry is not None and c.entry.surname == "world health organization"]
eq(len(who), 3)
eq(res.entries[3].label, "World Health Organization (2022)")
eq(res.entries[0].label, "Department of Health and Social Care (2019)")
eq(surnames("Smith, A., & Jones, M."), ["Smith", "Jones"])
eq(surnames("Smith and Jones"), ["Smith", "Jones"])
eq(surnames("World Health Organization"), ["World Health Organization"])
# an abbreviation in the reference list itself
paper2 = paper.replace("World Health Organization. (2022)", "World Health Organization [WHO]. (2022)")
res2 = run_review(paper2, [], plagiarism=False)
assert not [i.message for i in res2.issues if i.severity == "error"], [i.message for i in res2.issues]
# a reference list that uses only the abbreviation
paper3 = paper.replace("World Health Organization. (2022)", "WHO. (2022)")
res3 = run_review(paper3, [], plagiarism=False)
assert not [i.message for i in res3.issues if i.severity == "error"], [i.message for i in res3.issues]
# a genuinely missing source is still reported
res4 = run_review(paper.replace("(UNICEF, 2021)", "(OECD, 2021)"), [], plagiarism=False)
msgs = [i.message for i in res4.issues]
assert any("(OECD, 2021) is not in the reference list" in m for m in msgs), msgs
assert any("UNICEF (2021) is listed but never cited" in m for m in msgs), msgs
# a "Smith (2020)" style narrative citation is untouched by the group-author rules
cs = parse_citations("As Smith (2020) and Brown and Lee (2019) said, (Garcia et al., 2018).")
eq([c.key for c in cs], ["smith|2020", "brown|2019", "garcia|2018"])
# group-author source notes: the full name is the "surname"; braces mark a name with a comma
g = Source(sn.SourceMeta(title="Global report on heat", authors=["World Health Organization"], year="2022"))
eq(g.surname, "world health organization")
eq(g.label, "World Health Organization (2022)")
eq(match(res.entries[3], [g]), g)
jj = sn.SourceMeta(title="Annual report", authors=["{Johnson & Johnson, Inc.}"], year="2020", item_type="report")
eq(E(jj, "APA 7"), "Johnson & Johnson, Inc. (2020). *Annual report*.")
eq(styles.in_text([styles.CiteItem(jj)], "APA 7"), "(Johnson & Johnson, Inc., 2020)")
eq(E(sn.SourceMeta(title="T", authors=["World Health Organization"], year="2022", item_type="book"), "IEEE", 1),
   "[1] World Health Organization, *T*. 2022.")

# ---------------------------------------------------------------- 6. web checking is opt-in
assert matcher.DEFAULTS["check_web"] is False
from hain.app import app as flask_app  # noqa: E402
html = flask_app.test_client().get("/").get_data(as_text=True)
assert 'name="check_web">' in html and 'name="check_web" checked' not in html

# ---------------------------------------------------------------- 5. BibTeX / CSL-JSON import
BIB = r"""
% a comment line
@string{ jaus = "Journal of Applied {Urban} Studies" }
@comment{ ignored @article{nope, title = {x}} }
@Article{smith2020urban,
  author  = {Smith, Alan and Jos{\'e} M{\"u}ller and van der Berg, Kees and others},
  title   = {Urban {Heat} Islands: a ``review''},
  journal = jaus # " (Online)",
  year    = 2020, month = mar,
  volume  = "8", number = {3}, pages = {201--204},
  doi     = {https://doi.org/10.1234/jaus.8.3},
}
@incollection(brown2019,
  author = "Brown, Tom", editor = {Editor, Anna and Bert Other},
  title = "Cities and heat", booktitle = {Urban Climate}, publisher = {Springer}, pages = {10--20}, year = {2019}
)
@techreport{who2022,
  author = {{World Health Organization}}, title = {Global report}, institution = {WHO}, year = {2022}}
@misc{jj2020, author = {{Johnson \& Johnson, Inc.}}, title = {Annual report}, year = 2020,
  howpublished = {\url{https://jnj.example/report}}}
@book{broken, title = {Unclosed {brace}, year = 2001
@book{lee2018, author = {Ludwig van Beethoven}, title = {Symphonies}, year = {2018}, publisher = {Bonn}}
"""
errors = []
ms = {m.citekey: m for m in parse_bibtex(BIB, errors)}
assert "nope" not in ms
eq(ms["smith2020urban"].authors, ["Smith, Alan", "Müller, José", "van der Berg, Kees"])
eq(ms["smith2020urban"].title, "Urban Heat Islands: a “review”")
eq(ms["smith2020urban"].container, "Journal of Applied Urban Studies (Online)")
eq((ms["smith2020urban"].pages, ms["smith2020urban"].issue, ms["smith2020urban"].doi), ("201–204", "3", "10.1234/jaus.8.3"))
eq(ms["brown2019"].item_type, "chapter")
eq(ms["brown2019"].editors, ["Editor, Anna", "Other, Bert"])
eq(ms["who2022"].authors, ["World Health Organization"])
eq((ms["who2022"].item_type, ms["who2022"].publisher), ("report", "WHO"))
eq(ms["jj2020"].authors, ["{Johnson & Johnson, Inc.}"])
eq((ms["jj2020"].item_type, ms["jj2020"].url), ("webpage", "https://jnj.example/report"))
eq(ms["lee2018"].authors, ["van Beethoven, Ludwig"])
assert errors, "the unbalanced entry is reported"
eq(latex_to_text(r"Erd\H{o}s and \v{C}ech \& Co. -- {\ss}"), "Erdős and Čech & Co. – ß")

CSL = [{"id": "lee2019heat", "type": "article-journal", "title": "Heat waves",
        "author": [{"family": "Lee", "given": "Kim"}, {"literal": "World Health Organization"}],
        "issued": {"date-parts": [[2019, 5]]}, "container-title": "Nature", "page": "1-5", "DOI": "10.1/x"},
       {"id": "http://zotero.org/users/1/items/ABCD", "type": "chapter", "title": "On cities",
        "author": [{"family": "Diaz", "given": "Ana"}], "editor": [{"family": "Ng", "given": "Bo"}],
        "issued": {"raw": "2017"}, "container-title": "Big Book"}]
cm = parse_csl_json(json.dumps(CSL))
eq(cm[0].authors, ["Lee, Kim", "World Health Organization"])
eq((cm[0].year, cm[0].pages, cm[0].item_type), ("2019", "1–5", "article"))
eq((cm[1].citekey, cm[1].editors, cm[1].year), ("diaz2017cities", ["Ng, Bo"], "2017"))

# import into a folder: one note per entry, existing notes are never overwritten
folder = tempfile.mkdtemp()
keep = os.path.join(folder, "brown2019.md")
with open(keep, "w", encoding="utf-8") as f:
    f.write("---\ntype: source\ncitekey: brown2019\ntitle: Mine\n---\nmy own text\n")
bib = os.path.join(folder, "lib.bib")
with open(bib, "w", encoding="utf-8") as f:
    f.write(BIB)
r = import_file(bib, folder)
eq(sorted(os.path.basename(p) for p in r.created),
   ["jj2020.md", "lee2018.md", "smith2020urban.md", "who2022.md"])
assert ("brown2019", "a note with this citekey exists") in r.skipped, r.skipped
assert r.errors and "Created 4 notes." in r.summary()
with open(keep, encoding="utf-8") as f:
    assert f.read().endswith("my own text\n")
m, _, text = sn.read_note(os.path.join(folder, "smith2020urban.md"))
eq((m.citekey, m.year, m.container), ("smith2020urban", "2020", "Journal of Applied Urban Studies (Online)"))
assert "type: source" in text
eq(sn.read_note(os.path.join(folder, "jj2020.md"))[0].authors, ["{Johnson & Johnson, Inc.}"])
r2 = import_file(bib, folder)   # importing again changes nothing
eq(r2.created, [])
js = os.path.join(folder, "lib.json")
with open(js, "w", encoding="utf-8") as f:
    json.dump(CSL, f)
r3 = import_file(js, folder)
eq(sorted(os.path.basename(p) for p in r3.created), ["diaz2017cities.md", "lee2019heat.md"])
bad = os.path.join(folder, "bad.json")
with open(bad, "w", encoding="utf-8") as f:
    f.write("{not json")
assert import_file(bad, folder).errors

# the Sources panel action: file -> notes, then a result message
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
from PySide6.QtWidgets import QApplication  # noqa: E402
from hain.desktop.sources_ui import SourcesPanel  # noqa: E402
qapp = QApplication.instance() or QApplication([])
panel = SourcesPanel()
assert panel.a_import.text() == "Import BibTeX / CSL-JSON…"
panel.quiet = True
f2 = tempfile.mkdtemp()
panel.set_data([], None, [f2])
panel.import_bibliography(bib)
eq(len(panel.last_import.created), 5)
print("ALL REFERENCE TESTS PASSED")

# ---- review fix: two people with multi-word surnames are not one group author
from hain.citations import is_group as _ig  # noqa: E402
for _a in ("Dela Cruz & Santos", "Del Rosario and Lee", "Smith & De Guzman", "García Márquez and Lee"):
    assert not _ig(_a), _a
for _a in ("World Health Organization", "Department of Health and Social Care", "{Johnson & Johnson, Inc.}"):
    assert _ig(_a), _a
print("multi-word surname fix ok")
