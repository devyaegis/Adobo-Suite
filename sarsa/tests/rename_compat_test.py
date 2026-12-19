"""Sarsa was called Isip (and Kulo Pagbabasa, Hain Sulat): setups, vaults and notes from before the rename keep working.
Run from the sarsa folder:  python tests/rename_compat_test.py
"""
import json
import os
import sys
import tempfile

TMP = tempfile.mkdtemp()
OLD_HOME = os.path.join(TMP, "Vault", "Isip")
os.makedirs(os.path.join(TMP, "Vault", ".obsidian"))
for k in ("SARSA_HOME", "ISIP_HOME"):
    os.environ.pop(k, None)
os.environ.update(ISIP_HOME=OLD_HOME, SARSA_NO_POINTER="1")          # only the old variable is set
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import activity as act  # noqa: E402
from sarsa import server, store  # noqa: E402

# the old $ISIP_HOME still points the apps at the vault's Isip/ folder
assert act.sarsa_home() == OLD_HOME and act.isip_home() == OLD_HOME and store.home() == OLD_HOME
store.ensure_home()

# isip.json (the old settings file) is read until Sarsa saves its own
with open(os.path.join(OLD_HOME, "isip.json"), "w", encoding="utf-8") as f:
    json.dump({"notes_dirs": ["Sources"], "github_user": "someone"}, f)
assert store.settings()["github_user"] == "someone"
assert store.settings()["notes_dirs"] == [os.path.join(TMP, "Vault", "Sources")]
store.save_settings({**store.settings(raw=True), "github_user": "someone-else"})
assert os.path.isfile(os.path.join(OLD_HOME, "sarsa.json")) and store.settings()["github_user"] == "someone-else"

# the old pointer file is followed when there's no new one
fake_home = os.path.join(TMP, "user")
os.makedirs(os.path.join(fake_home, ".config", "adobo"))
with open(os.path.join(fake_home, ".config", "adobo", "isip-home"), "w", encoding="utf-8") as f:
    f.write(OLD_HOME)
saved = {k: os.environ.get(k) for k in ("ISIP_HOME", "HOME", "USERPROFILE")}
os.environ.pop("ISIP_HOME")
os.environ["HOME"] = os.environ["USERPROFILE"] = fake_home
assert act.sarsa_home() == OLD_HOME, "isip-home still works"
os.environ.pop("ISIP_HOME", None)
os.remove(os.path.join(fake_home, ".config", "adobo", "isip-home"))
os.makedirs(os.path.join(fake_home, "Isip"))
assert act.sarsa_home() == os.path.join(fake_home, "Isip"), "an existing ~/Isip is kept in use"
for k, v in saved.items():
    if v is None:
        os.environ.pop(k, None)
    else:
        os.environ[k] = v

# events recorded by the apps under their old names count under the new ones
s = store.create_skill("Statistics")
for app, kind, unit in (("isip", "log", "min"), ("pagbabasa", "read", "pages"), ("sulat", "write", "words")):
    act.record(app, kind, amount=40, unit=unit, skill=s.slug, home=store.home())
c = server.app.test_client()
page = c.get(f"/s/{s.slug}?tab=insights").get_data(as_text=True)
assert "Kulo" in page and "Hain" in page and "pagbabasa" not in page.lower()
page = c.get(f"/s/{s.slug}?tab=activity").get_data(as_text=True)
assert ">Kulo<" in page and ">Hain<" in page and ">isip<" not in page

# a skill whose work lives in another folder keeps using the Isip/ folder made there before the rename
papers = os.path.join(TMP, "papers")
os.makedirs(os.path.join(papers, "Isip"))
s.paths = [papers]
assert s.home_dir == os.path.join(papers, "Isip")
fresh = os.path.join(TMP, "fresh")
os.makedirs(fresh)
s.paths = [fresh]
assert s.home_dir == os.path.join(fresh, "Sarsa")

# Hain's .md copies made under the old name are still recognised as copies
md = os.path.join(TMP, "Draft.md")
with open(md, "w", encoding="utf-8") as f:
    f.write("<!-- Sulat copy of Draft.docx. Edit Draft.docx; this copy is rewritten when it's saved. -->\n\nhi")
assert server._is_hain_copy(md)
print("ALL RENAME COMPAT TESTS PASSED")
