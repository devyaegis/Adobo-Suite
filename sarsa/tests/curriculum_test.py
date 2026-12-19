"""Editing a curriculum without ever seeing a lesson id: on the page, or as Markdown (ids hidden, matched back by title).
Run from the sarsa folder:  python tests/curriculum_test.py
"""
import os
import sys
import tempfile

os.environ.update(SARSA_HOME=tempfile.mkdtemp(), SARSA_NO_POINTER="1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import activity as act  # noqa: E402
from sarsa import server, store  # noqa: E402

store.ensure_home()
s = store.create_skill("Linear Algebra")
store.save_curriculum(s, "# LA\n\n## Essence\n- [ ] Vectors (~30m)\n  watch 3b1b ch. 1\n- [x] Matrices (~45m)\n"
                         "- [ ] Determinants (~45m)\n\n## Practice\n- [ ] Problem set 1 (~1h)\n")


def lessons():
    return [(m.title, lsn.title, lsn.done, lsn.minutes, lsn.id) for m in store.curriculum(s) for lsn in m.lessons]


before = {t: i for _, t, _, _, i in lessons()}
app = server.app
app.testing = True
c = app.test_client()


def edit(**form):
    r = c.post(f"/s/{s.slug}/curriculum/edit", data=form)
    assert r.status_code == 302
    return "error=" not in r.headers["Location"]


# the page never shows ids, in the list or in the Markdown box
html = c.get(f"/s/{s.slug}?tab=curriculum").get_data(as_text=True)
assert "^l-" not in html.split('<textarea name="text"')[1].split("</textarea>")[0]
assert "Add a lesson" in html and "New module" in html and "data-edit-toggle" in html

# rename + change minutes: same id, same done state
assert edit(action="edit", lesson=before["Matrices"], title="Matrix multiplication", minutes="50")
row = [x for x in lessons() if x[4] == before["Matrices"]][0]
assert row[1:4] == ("Matrix multiplication", True, 50)

# move down/up within the module; the note under "Vectors" moves with it
assert edit(action="down", lesson=before["Vectors"])
assert [x[1] for x in lessons()][:3] == ["Matrix multiplication", "Vectors", "Determinants"]
assert "  watch 3b1b ch. 1" in store.read_curriculum(s).split("Vectors", 1)[1].split("\n")[1]
assert not edit(action="up", lesson=lessons()[0][4]), "can't move the first lesson up"
assert edit(action="up", lesson=before["Vectors"])

# add a lesson to a module, add / rename / remove a module
assert edit(action="add", module="Essence", title="Eigenvectors", minutes="40")
assert [x[1] for x in lessons() if x[0] == "Essence"][-1] == "Eigenvectors" and lessons()[3][3] == 40
assert lessons()[3][4].startswith("l-"), "new lessons get an id on their own"
assert edit(action="add_module", title="Project")
assert not edit(action="add_module", title="Project"), "no duplicate modules"
assert edit(action="add", module="Project", title="Build a 3D renderer", minutes="")
assert edit(action="rename_module", module="Project", title="Final project")
assert [m.title for m in store.curriculum(s)] == ["Essence", "Practice", "Final project"]
assert edit(action="delete", lesson=before["Determinants"])
assert "Determinants" not in [x[1] for x in lessons()]
assert edit(action="delete_module", module="Practice")
assert [m.title for m in store.curriculum(s)] == ["Essence", "Final project"]
assert not edit(action="edit", lesson="l-nope", title="x"), "unknown lesson: nothing changes"

# Markdown typed by hand, without ids: lessons whose titles match keep their id (and history)
act.record("sarsa", "lesson", amount=1, unit="lesson", note="Vectors", skill=s.slug, lesson=before["Vectors"],
           module="Essence", home=store.home())
raw = store.strip_ids(store.read_curriculum(s))
assert "^l-" not in raw
raw = raw.replace("- [ ] Vectors (~30m)", "- [x] Vectors (~35m)").replace("Eigenvectors", "Eigenvalues")
raw += "\n- [ ] Brand new lesson (~20m)\n"
r = c.post(f"/s/{s.slug}/curriculum", data={"text": raw, "mode": "text"})
assert r.status_code == 302
now = {t: (d, i) for _, t, d, _, i in lessons()}
assert now["Vectors"] == (True, before["Vectors"]), "same title (minutes changed): same id, ticked"
assert now["Matrix multiplication"][1] == before["Matrices"]
assert now["Eigenvalues"][1] not in before.values() and now["Brand new lesson"][1].startswith("l-")
assert all(i.startswith("l-") for _, _, _, _, i in lessons())
assert any(e.get("lesson") == now["Vectors"][1] for e in server.load().events), "history still points at the lesson"

# two lessons with the same title keep their own ids, in order
store.save_curriculum(s, "## A\n- [ ] Review (~10m)\n- [ ] Review (~10m)\n")
ids = [x[4] for x in lessons()]
store.save_curriculum_text(s, store.strip_ids(store.read_curriculum(s)))
assert [x[4] for x in lessons()] == ids

# archiving a skill moves its folder aside; nothing is deleted and the pages still work
assert "Archive this notebook" in c.get(f"/s/{s.slug}?tab=settings").get_data(as_text=True)
r = c.post(f"/s/{s.slug}/archive")
assert r.status_code == 302 and "archived=" in r.headers["Location"]
assert not os.path.exists(s.folder) and os.path.isfile(os.path.join(store.home(), "archive", s.slug, "CURRICULUM.md"))
assert s.slug not in [x.slug for x in store.skills()]
assert "Archived Linear Algebra" in c.get(r.headers["Location"]).get_data(as_text=True)
assert c.get("/").status_code == 200 and c.get(f"/s/{s.slug}").status_code == 404
print("ALL CURRICULUM TESTS PASSED")
