"""Editing an existing outline (what Kulo's bookmark panel does): get_toc(simple=False) gives each entry's target
and open/closed state, and set_toc on those rows, changed, writes them back without losing them. PyMuPDF makes the
reference file and reads Dahon's result back. Run from the suite folder:
    python dahon/tests/toc_edit_test.py
"""
import os
import sys
import tempfile

import pymupdf

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "dahon", "src"))
import dahon  # noqa: E402

T = tempfile.mkdtemp()
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def rows(toc):
    """level, title, page, rounded target and zoom, closed? per entry (comparable across libraries)."""
    out = []
    for lvl, title, pno, dest in toc:
        to = dest.get("to") if dest.get("kind") == 1 else None
        out.append((lvl, title, pno, (round(to.x), round(to.y)) if to is not None else None,
                    round(dest.get("zoom") or 0, 2), bool(dest.get("collapse"))))
    return out


# reference file by PyMuPDF: a cropped page, targets part-way down, a closed entry, an entry without a page
src = os.path.join(T, "src.pdf")
m = pymupdf.open()
for _ in range(4):
    m.new_page(width=500, height=700)
m[2].set_cropbox(pymupdf.Rect(20, 30, 480, 680))
m.set_toc([[1, "One", 1, {"kind": 1, "to": pymupdf.Point(50, 300), "zoom": 0}],
           [2, "One.a", 2, {"kind": 1, "to": pymupdf.Point(10, 120), "zoom": 1.5}],
           [1, "Two", 3, {"kind": 1, "to": pymupdf.Point(40, 200), "zoom": 0, "collapse": True}],
           [2, "Two.a", 4],
           [1, "Nowhere", -1]], collapse=0)
m.save(src)
ref = rows(pymupdf.open(src).get_toc(simple=False))

d = dahon.open(src)
mine = d.get_toc(simple=False)
check([r[:3] for r in mine] == [r[:3] for r in pymupdf.open(src).get_toc()], f"simple part as PyMuPDF's: {mine}")
check(rows(mine) == ref, f"targets and closed state as PyMuPDF reads them: {rows(mine)} vs {ref}")
check(all(len(r) == 3 for r in d.get_toc()), "get_toc() stays [level, title, page]")

# edit like Kulo: rename, move "Nowhere" first, nest "Two" under "One", retarget "One.a" to page 4
toc = [list(r) for r in mine]
toc[0][1] = "Chapter One — renamed"
nowhere = toc.pop(4)
toc.insert(0, nowhere)
toc[3][0], toc[4][0] = 2, 3                       # Two becomes One's child, Two.a goes with it
toc[2][2] = 4
toc[2][3] = {"kind": 1, "page": 3, "to": pymupdf.Point(72, 36), "zoom": 0}
d.set_toc(toc, collapse=0)
out = os.path.join(T, "edited.pdf")
d.save(out)
want = [(1, "Nowhere", -1, None, 0, False), (1, "Chapter One — renamed", 1, (50, 300), 0, False),
        (2, "One.a", 4, (72, 36), 0, False), (2, "Two", 3, ref[2][3], 0, False), (3, "Two.a", 4, ref[3][3], 0, False)]
check(rows(d.get_toc(simple=False)) == want, f"Dahon reads its edit back: {rows(d.get_toc(simple=False))}")
check(rows(pymupdf.open(out).get_toc(simple=False)) == want,
      f"PyMuPDF reads the edit: {rows(pymupdf.open(out).get_toc(simple=False))}")

# round trip unchanged: nothing moves
d2 = dahon.open(src)
d2.set_toc(d2.get_toc(simple=False), collapse=0)
check(rows(dahon.open("pdf", d2.tobytes()).get_toc(simple=False)) == ref, "rewriting the outline as read changes nothing")

# open/closed: an entry written closed reads back closed, and stays closed through an edit of another entry
d3 = dahon.open(src)
toc = d3.get_toc(simple=False)
toc[2][3]["collapse"] = True                      # "Two" (it has a child) starts closed
d3.set_toc(toc, collapse=0)
d3 = dahon.open("pdf", d3.tobytes())
check([bool(r[3].get("collapse")) for r in d3.get_toc(simple=False)] == [False, False, True, False, False],
      "a closed entry reads back closed")
toc = d3.get_toc(simple=False)
toc[0][1] = "Renamed"
d3.set_toc(toc, collapse=0)
check([bool(r[3].get("collapse")) for r in d3.get_toc(simple=False)] == [False, False, True, False, False],
      "and stays closed when another entry changes")
check(pymupdf.open("pdf", d3.tobytes()).xref_get_key(pymupdf.open("pdf", d3.tobytes()).get_toc(False)[2][3]["xref"],
                                                     "Count")[1].startswith("-"), "PyMuPDF sees it closed (/Count < 0)")

# after deleting every entry the outline is gone, and it can be made again
d2.set_toc([])
check(d2.get_toc() == [], "emptied")
d2.set_toc([[1, "Back", 2]])
check(d2.get_toc() == [[1, "Back", 2]], "made again")

# entries that aren't plain page targets, and styled ones, made by pikepdf as other writers make them: a web link,
# a program to launch, a script, a named destination, a GoTo action, a FitH and a FitR view, a red bold italic
# entry. Renaming one entry leaves every other exactly as the file had it.
import pikepdf  # noqa: E402

odd = os.path.join(T, "odd.pdf")
with pikepdf.open(src) as pdf:
    P = [pg.obj for pg in pdf.pages]
    pdf.Root.Names = pikepdf.Dictionary(Dests=pikepdf.Dictionary(Names=pikepdf.Array(
        [pikepdf.String("chap2"), pikepdf.Array([P[1], pikepdf.Name.Fit])])))

    def entry(title, **kw):
        return pdf.make_indirect(pikepdf.Dictionary(Title=pikepdf.String(title), **kw))
    ents = [entry("Web", A=pikepdf.Dictionary(S=pikepdf.Name.URI, URI=pikepdf.String("https://example.com/a"))),
            entry("Run", A=pikepdf.Dictionary(S=pikepdf.Name.Launch, F=pikepdf.String("notes.txt"))),
            entry("Script", A=pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert(1)"))),
            entry("Named", Dest=pikepdf.String("chap2")),
            entry("Action", A=pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=pikepdf.Array([P[3], pikepdf.Name.XYZ,
                                                                                      30, 600, 0]))),
            entry("FitH", Dest=pikepdf.Array([P[2], pikepdf.Name.FitH, 500])),
            entry("FitR", Dest=pikepdf.Array([P[0], pikepdf.Name.FitR, 10, 20, 300, 400])),
            entry("Red", Dest=pikepdf.Array([P[1], pikepdf.Name.XYZ, 0, 650, 0]), C=pikepdf.Array([1, 0, 0]), F=3)]
    root = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Outlines, First=ents[0], Last=ents[-1],
                                                Count=len(ents)))
    for i, e in enumerate(ents):
        e.Parent = root
        if i:
            e.Prev = ents[i - 1]
        if i < len(ents) - 1:
            e.Next = ents[i + 1]
    pdf.Root.Outlines = root
    pdf.save(odd)


def raw_outline(data):
    """Per entry: title and every key but the tree's links, pages as numbers (comparable across files)."""
    with pikepdf.open(data if isinstance(data, str) else __import__("io").BytesIO(data)) as pdf:
        pages = {pg.obj.objgen: i for i, pg in enumerate(pdf.pages)}

        def plain(o):
            if isinstance(o, pikepdf.Dictionary):
                if o.objgen in pages:
                    return ("page", pages[o.objgen])
                return {k: plain(o[k]) for k in o.keys() if k not in ("/Parent", "/Prev", "/Next", "/First",
                                                                     "/Last", "/Count", "/Title")}
            if isinstance(o, pikepdf.Array):
                return [plain(x) for x in o]
            if isinstance(o, (pikepdf.Name, pikepdf.String)):
                return str(o)
            return float(o) if not isinstance(o, bool) else o
        out, e = [], pdf.Root.Outlines.get("/First")
        while e is not None:
            out.append((str(e.Title), plain(e)))
            e = e.get("/Next")
        return out


before = raw_outline(odd)
d4 = dahon.open(odd)
toc = d4.get_toc(simple=False)
info = {r[1]: r[3] for r in toc}
check(info["Web"].get("kind") == pymupdf.LINK_URI and info["Web"].get("uri") == "https://example.com/a",
      f"a web link reads as LINK_URI: {info['Web']}")
check(info["Run"].get("kind") == pymupdf.LINK_LAUNCH and info["Run"].get("file") == "notes.txt",
      f"a launch reads as LINK_LAUNCH: {info['Run']}")
check(info["Named"].get("kind") == pymupdf.LINK_GOTO and info["Named"].get("page") == 1, "a named destination: page 2")
check(info["Action"].get("page") == 3 and [r[2] for r in toc if r[1] == "Action"] == [4],
      "a GoTo action's page is read")
check(info["Red"].get("color") == (1.0, 0.0, 0.0) and info["Red"].get("bold") and info["Red"].get("italic"),
      f"colour, bold and italic are read: {info['Red']}")
mu = {r[1]: r for r in pymupdf.open(odd).get_toc(simple=False)}
check(all(mu[t][2] == r[2] for t, r in ((r[1], r) for r in toc)), "page numbers as PyMuPDF's")
toc[0][1] = "Web site"
d4.set_toc(toc, collapse=0)
after = raw_outline(d4.tobytes())
check([t for t, _ in after] == ["Web site"] + [t for t, _ in before[1:]], "renamed")
check([e for _, e in after] == [e for _, e in before],
      "every entry keeps its own action / destination / colour / flags: "
      + str([(a, b) for a, b in zip(before, after) if a[1] != b[1]]))
mu2 = pymupdf.open("pdf", d4.tobytes()).get_toc(simple=False)
check([r[:3] for r in mu2] == [[1, "Web site", -1]] + [r[:3] for r in pymupdf.open(odd).get_toc()][1:],
      "PyMuPDF reads the same outline")
# re-pointing one: only it changes; it keeps its style
toc = d4.get_toc(simple=False)
red = next(r for r in toc if r[1] == "Red")
red[2] = 3
d4.set_toc(toc, collapse=0)
after = dict(raw_outline(d4.tobytes()))
check(after["Red"].get("/C") == [1.0, 0.0, 0.0] and after["Red"].get("/F") == 3.0 and
      after["Red"]["/Dest"][0] == ("page", 2), f"a re-pointed entry goes to its new page, still red bold italic: {after['Red']}")
check(after["FitH"] == dict(before)["FitH"] and after["Named"] == dict(before)["Named"], "the others stay as they were")
# PyMuPDF-style rows without a source make the same kinds of entries
d5 = dahon.open(src)
d5.set_toc([[1, "Web", -1, {"kind": pymupdf.LINK_URI, "uri": "https://example.com/b", "color": (0, 0, 1),
                             "bold": True}], [1, "Next", -1, {"kind": pymupdf.LINK_NAMED, "name": "NextPage"}]])
mu3 = pymupdf.open("pdf", d5.tobytes()).get_toc(simple=False)
check(mu3[0][3].get("uri") == "https://example.com/b" and mu3[0][3].get("color") == (0.0, 0.0, 1.0)
      and mu3[0][3].get("bold"), f"a new web link with colour, as PyMuPDF reads it: {mu3[0][3]}")

if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL DAHON TOC EDIT TESTS PASSED")
