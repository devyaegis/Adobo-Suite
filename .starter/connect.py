"""Connects the Adobo apps to this vault. setup.sh / setup.ps1 run it with Adobo's Python; safe to run again.

    python .starter/connect.py <vault> <adobo>

- Sarsa:      its home is <vault>/Sarsa, and Kulo, Hain and Gisa send their activity there
             (~/.config/adobo/sarsa-home).
- Gisa:      new source notes go to <vault>/Sources (~/.gisa.json "notes"), unless you already chose a folder.
- Obsidian:  nothing to do: open <vault> as a vault.
"""
import json
import os
import sys


def main(vault: str, adobo: str) -> int:
    vault, adobo = os.path.abspath(vault), os.path.abspath(adobo)
    home = os.path.join(vault, "Sarsa")
    os.environ["SARSA_HOME"] = home
    sys.path.insert(0, os.path.join(adobo, "sarsa"))
    from sarsa import activity, store  # noqa: PLC0415 - Adobo's own Sarsa

    store.ensure_home(home)                                   # writes the pointer the other apps read
    for s in store.skills():
        store.ensure_ids(s)                                   # lessons get their progress ids
        store.ensure_dirs(s)
    print(f"Sarsa home:      {home}")
    print(f"  (the other apps find it through {activity.pointer_file()})")

    sources = os.path.join(vault, "Sources")
    os.makedirs(sources, exist_ok=True)
    cfg_path = os.path.join(os.path.expanduser("~"), ".gisa.json")
    try:
        with open(cfg_path, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    old = cfg.get("notes")
    if old and os.path.isdir(old) and os.path.normcase(os.path.abspath(old)) != os.path.normcase(sources):
        print(f"Gisa notes:     kept your folder {old}  (this vault's is {sources})")
    else:
        cfg["notes"] = sources
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        print(f"Gisa notes:     {sources}")
    print(f"Obsidian vault: {vault}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
