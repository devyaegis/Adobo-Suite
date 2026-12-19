"""pageguard: cited pages must hold their claims; tidy() repairs small models' formatting slips."""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pageguard as pg  # noqa: E402
import research_note as rn  # noqa: E402

PAGES = [
    ("201", "Chapter 9. Cities and climate. Urban planners face many pressures from growth and housing demand."),
    ("202", "Street trees shade sidewalks and cool the air in dense neighbourhoods during summer afternoons."),
    ("203", "Measurements showed that street trees lowered surface temperatures by four degrees in the test district."),
    ("204", "Budgets for maintenance of urban trees fell by 12% after 2015, and many cities stopped planting."),
    ("205", "Conclusion: shade policy must be funded."),
]
fails = []


def check(got, want, what):
    ok = want(got) if callable(want) else got == want
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        print("     got:", repr(got))
        fails.append(what)


g = lambda md: pg.guard(md, PAGES)  # noqa: E731

# a claim on its cited page keeps its citation
check(g("- [finding] Street trees lowered surface temperatures by four degrees (p. 203)"),
      "- [finding] Street trees lowered surface temperatures by four degrees (p. 203)", "supported claim kept")
check(g("Street tree temperatures fell by 4 degrees (p. 203)."), "Street tree temperatures fell by 4 degrees (p. 203).",
      "number word on the page matches a digit in the claim")
# the live failure: the claim is on p. 203 but was cited p. 204
check(g("- Street trees lowered surface temperatures by four degrees in the test district (p. 204)"),
      "- Street trees lowered surface temperatures by four degrees in the test district (p. 203)",
      "wrong page corrected to the page that holds the claim")
check(g("Maintenance budgets for urban trees fell 12% after 2015 (p. 201)"),
      "Maintenance budgets for urban trees fell 12% after 2015 (p. 204)", "a far page is used when support is strong")
# numbers and units that aren't on the cited page
check(g("- Street trees lowered surface temperatures by 4°C (p. 203)"),
      "- Street trees lowered surface temperatures by 4°C (p. ?)", "a unit the page doesn't have (°C) is marked")
check(g("- Street trees lowered surface temperatures by 7 degrees (p. 203)"),
      "- Street trees lowered surface temperatures by 7 degrees (p. ?)", "a number the page doesn't have is marked")
check(g("Street trees lowered surface temperatures by four percent (p. 203)"),
      "Street trees lowered surface temperatures by four percent (p. ?)", "percent not on the page is marked")
check(g("- Budgets for tree maintenance fell by 12 percent after 2015 (p. 204)"),
      "- Budgets for tree maintenance fell by 12 percent after 2015 (p. 204)", "% and 'percent' are the same unit")
# a claim on no page, and pages the PDF doesn't have
check(g("- Cities banned cars from downtown streets entirely (p. 202)"),
      "- Cities banned cars from downtown streets entirely (p. ?)", "unsupported claim marked")
check(g("Every street tree lowered temperatures by four degrees (p. 999)."),
      "Every street tree lowered temperatures by four degrees (p. 203).", "nonexistent page: claim found elsewhere")
check(g("Something else entirely happened (p. 999)."), "Something else entirely happened (p. ?).",
      "nonexistent page and no support: marked")
# only the PDF's own labels count: a label that appears only in a note body is not a page
check(pg.guard("Street trees cool sidewalks (p. 7)", PAGES),
      "Street trees cool sidewalks (p. 202)", "a page label from the note body is not accepted")
check(pg.guard("Street trees cool sidewalks (p. 7)", {"201", "202"}), "Street trees cool sidewalks (p. ?)",
      "label-set mode checks existence only")
# citation forms
check(g("Street trees lowered surface temperatures (pp. 202–203)."),
      "Street trees lowered surface temperatures (pp. 202–203).", "pp. with an en dash")
check(g("Street trees lowered surface temperatures (pp. 202-203)."),
      "Street trees lowered surface temperatures (pp. 202-203).", "pp. with a hyphen")
check(g("Street trees shade sidewalks and lowered temperatures by four degrees (p. 202, 203)."),
      "Street trees shade sidewalks and lowered temperatures by four degrees (p. 202, 203).", "a list of pages")
check(g("As Lee writes, street trees shade sidewalks, p. 202, in summer."),
      "As Lee writes, street trees shade sidewalks, p. 202, in summer.", "a bare p. N is checked (kept)")
check(g("As Lee writes, street trees shade sidewalks, p. 205, in summer."),
      "As Lee writes, street trees shade sidewalks, p. 202, in summer.", "a bare p. N is checked (corrected)")
check(g("Shade policy must be funded (p. 205). Also (p. 9)."), "Shade policy must be funded (p. 205). Also (p. ?).",
      "two citations on one line are judged separately")
check(pg._locs("212-14"), ["212", "213", "214"], "abbreviated range expands")
check(pg.numbers("twenty-five people, 1,200 trips, 0.50 share, 4,5 m"), {"25", "1200", "0.5", "4.5"},
      "numbers: words, thousands, decimals")

# tidy
check(pg.tidy("**Key terms**, urban heat, shade"), "**Key terms.** urban heat, shade", "tidy: '**Key terms**,'")
check(pg.tidy("**Limitations:** few sites."), "**Limitations.** few sites.", "tidy: '**Limitations:**'")
check(pg.tidy("**Key findings:**\n- Trees cool streets, (p. 201)"), "**Key findings**\n- Trees cool streets (p. 201)",
      "tidy: stray comma before the page")
check(pg.tidy("- Trees cool streets (p. 201),"), "- Trees cool streets (p. 201)", "tidy: trailing comma")
check(pg.tidy("- a\n    - nested  item"), "- a\n    - nested item", "tidy keeps indentation")

# research_note uses the guard and tidy
check(rn.check_pages("**Key terms**, trees\n- Street trees cool the air in dense neighbourhoods, (p. 201)", PAGES),
      "**Key terms.** trees\n- Street trees cool the air in dense neighbourhoods (p. 202)", "check_pages = tidy + guard")

# streaming: Ollama's lines are joined and progress is reported
seen = []
lines = [b'{"message":{"content":"Hel"},"done":false}\n', b"\n", b'{"message":{"content":"lo"},"done":false}\n',
         b'{"message":{"content":""},"done":true}\n']
check(rn.read_stream(lines, seen.append), "Hello", "stream joined")
check(seen, [1, 2], "progress per token")
buf = io.StringIO()
t = rn.Ticker("part 1/2", buf)
for n in range(1, 120):
    t(n)
t.close()
check(buf.getvalue(), "..\n", "ticker prints dots when not a terminal")

if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("pageguard_test ok")

# ---- review fixes: a sentence's number after "p. 2," isn't a page; number phrases are whole numbers
import pageguard as _pg  # noqa: E402
assert [m.group(1) for m in _pg.CITE.finditer("On p. 2, 12 households reported")] == ["2"]
assert [m.group(1) for m in _pg.CITE.finditer("(p. 12, 14)")] == ["12, 14"]
assert _pg.numbers("one hundred twenty households") == {"120"}
assert _pg.numbers("two million") == _pg.numbers("2 million") == _pg.numbers("2,000,000") == {"2000000"}
print("pageguard review fixes ok")
