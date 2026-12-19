"""Recall: cards from highlights, the hidden word, the SM-2 schedule, today's queue, and the web page.
Run from the sarsa folder:  python tests/recall_test.py
"""
import datetime as dt
import os
import sys
import tempfile

VAULT = tempfile.mkdtemp()
HOME = os.path.join(VAULT, "Sarsa")
os.makedirs(os.path.join(VAULT, ".obsidian"))
os.makedirs(os.path.join(VAULT, "Sources"))
os.environ["SARSA_HOME"] = HOME
os.environ["SARSA_NO_POINTER"] = "1"
os.environ["SARSA_TODAY"] = "2026-12-13"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import activity as act, recall, server, store  # noqa: E402

store.ensure_home()
store.save_settings({"notes_dirs": ["Sources"]})
store.create_skill("Urban heat", tags=["heat"])
NOTE = os.path.join(VAULT, "Sources", "doe2021.md")
with open(NOTE, "w", encoding="utf-8") as f:
    f.write('---\ntitle: "Heat"\ntags:\n  - heat\n---\n<!-- kulo:highlights -->\n'
            '- “Night-time temperatures matter more for health than daytime peaks.” (p. 12) ^h-1\n'
            '- “Street trees lowered surface temperatures by up to four degrees.” (p. 14) ^h-2\n'
            '- “Too short.” (p. 3) ^h-3\n<!-- /kulo:highlights -->\n> A quote I typed myself about canopy cover and heat. (p. 20)\n')

# cards: short ones skipped; ids stable when the note changes elsewhere
cards = recall.cards_in(NOTE)
assert len(cards) == 3 and {c.page for c in cards} == {"12", "14", "20"}, [(c.page, c.text) for c in cards]
c0 = cards[0]
assert c0.answer == "temperatures" and "temperatures" not in c0.front and "_____" in c0.front
with open(NOTE, "a", encoding="utf-8") as f:
    f.write("\nMy own thoughts, added later.\n")
assert [c.id for c in recall.cards_in(NOTE)] == [c.id for c in cards]

# schedule
S = recall.schedule
assert S([]) == ("", 0, 2.5)
assert S([("2026-12-01", 2)])[:2] == ("2026-12-03", 2)
assert S([("2026-12-01", 2), ("2026-12-03", 2)])[:2] == ("2026-12-09", 6)
due, days, ease = S([("2026-12-01", 2), ("2026-12-03", 2), ("2026-12-09", 2)])
assert days == 15 and due == "2026-12-24", (due, days)
assert S([("2026-12-01", 2), ("2026-12-03", 0)])[:2] == ("2026-12-04", 1)            # forgotten: back tomorrow
assert S([("2026-12-01", 3)])[1] == 4 and S([("2026-12-01", 1)])[1] == 1
assert S([("2026-12-01", 0)] * 20)[2] == 1.3                                          # ease never below 1.3
gaps = [S([("2026-12-01", 3)] * n)[1] for n in range(1, 6)]
assert gaps == sorted(gaps) and gaps[-1] > 30, gaps                                 # easy cards spread out

# queue: due first, new capped per day
today = dt.date(2026, 12, 13)
for c in cards:
    c.reviews = []
cards[1].reviews = [("2026-12-10", 2)]                    # due 12-12: overdue
q = recall.queue(cards, today, [], new_per_day=1)
assert [c.id for c in q["due"]] == [cards[1].id] and len(q["new"]) == 1 and q["total"] == 3 and q["learned"] == 1

# web: grade, the card moves on, events count
server.app.testing = True
c = server.app.test_client()
page = c.get("/recall").get_data(as_text=True)
assert "Recall" in page and "_____" in page and "Again" in page
first = recall.queue(server.recall_cards(server.load()), today, [])["new"][0]
c.post("/recall/grade", data={"card": first.id, "grade": "2"})
c.post("/recall/grade", data={"card": "c-nope", "grade": "2"})                      # unknown card: ignored
c.post("/recall/grade", data={"card": first.id, "grade": "9"})                      # bad grade: ignored
evs = [e for e in act.read_events(HOME) if e["kind"] == "recall"]
assert len(evs) == 1 and evs[0]["card"] == first.id and evs[0]["skill"] == "urban-heat", evs
st = server.load()
again = {x.id: x for x in server.recall_cards(st)}[first.id]
assert again.reviews == [("2026-12-13", 2)] and recall.schedule(again.reviews)[0] == "2026-12-15"
q = recall.queue(server.recall_cards(st), today, st.events)
assert first.id not in [x.id for x in q["due"] + q["new"]] and q["done_today"] == 1
assert any(e["kind"] == "recall" and e["score"] == 0.25 for e in st.events)
assert c.get("/recall?skill=urban-heat").status_code == 200

# no notes at all: a helpful empty page
os.remove(NOTE)
assert "No highlights yet" in c.get("/recall").get_data(as_text=True)
print("ALL RECALL TESTS PASSED")
