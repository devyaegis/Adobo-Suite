"""Learning activity: the events Sarsa turns into contributions (green squares).

This file is vendored (copied as-is) into each Adobo app so every app works on its own.
Keep the copies in sync (in Adobo: python sync_sourcenote.py): sarsa/sarsa/activity.py,
kulo/kulo/activity.py, hain/hain/activity.py, gisa/activity.py.

- Events are appended to <Sarsa home>/activity/<computer>.jsonl, one JSON object per line. Each computer writes
  its own file, so syncing the folder (git, Obsidian Sync, Syncthing) never produces conflicts.
- The Sarsa home is $SARSA_HOME, else the path in ~/.config/adobo/sarsa-home, else ~/Sarsa (the names from before
  the rename, $ISIP_HOME, isip-home and ~/Isip, still work). If that folder doesn't
  exist, Sarsa isn't set up and nothing is recorded: the apps keep working on their own.
- record() never raises. Learning stats must never break reading or writing.
- Standard library only.
"""
from __future__ import annotations

import datetime as _dt
import glob
import json
import os
import re
import socket
import uuid

KINDS = ("log", "lesson", "quiz", "read", "highlight", "write", "source-note", "commit",
         "habit", "metric", "journal",       # life areas (Sarsa only)
         "recall")                           # a highlight reviewed (Sarsa's Recall)
META_KINDS = ("assign", "undo")      # edits to earlier events: append-only, so syncing stays conflict-free


def pointer_file() -> str:
    return os.path.join(os.path.expanduser("~"), ".config", "adobo", "sarsa-home")


def _old_pointer_file() -> str:
    return os.path.join(os.path.expanduser("~"), ".config", "adobo", "isip-home")      # Sarsa was called Isip


def sarsa_home() -> str:
    env = os.environ.get("SARSA_HOME") or os.environ.get("ISIP_HOME")
    if env:
        return os.path.expanduser(env)
    for pf in (pointer_file(), _old_pointer_file()):
        try:
            with open(pf, encoding="utf-8") as f:
                p = f.read().strip()
            if p:
                return os.path.expanduser(p)
        except OSError:
            pass
    new, old = (os.path.join(os.path.expanduser("~"), n) for n in ("Sarsa", "Isip"))
    return old if os.path.isdir(old) and not os.path.isdir(new) else new


isip_home = sarsa_home          # the name before the rename


def host() -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", socket.gethostname()).strip("-") or "computer"


def now() -> str:
    t = _dt.datetime.now().astimezone()
    fixed = os.environ.get("SARSA_TODAY")          # tests and demos pin the date: record on that day
    if fixed:
        d = _dt.date.fromisoformat(fixed)
        t = t.replace(year=d.year, month=d.month, day=d.day)
    return t.isoformat(timespec="seconds")


def record(app: str, kind: str, amount: float = 1, unit: str = "", ref: str | None = None, note: str = "",
           skill: str | None = None, home: str | None = None, **extra) -> dict | None:
    """Append one event. Returns it, or None when Sarsa isn't set up or the write failed."""
    try:
        home = home or sarsa_home()
        if not os.path.isdir(home):
            return None
        ev = {"id": uuid.uuid4().hex[:12], "ts": now(), "app": app, "kind": kind,
              "amount": amount, "unit": unit, "note": note}
        if ref:
            ev["ref"] = os.path.abspath(ref) if os.path.exists(ref) else ref
        if skill:
            ev["skill"] = skill
        ev.update({k: v for k, v in extra.items() if v is not None})
        folder = os.path.join(home, "activity")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, host() + ".jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return ev
    except Exception:  # noqa: BLE001 - recording must never break the app
        return None


def read_events(home: str | None = None) -> list[dict]:
    """Every event from every computer, oldest first. Unreadable lines are skipped."""
    home = home or sarsa_home()
    out = []
    for path in glob.glob(os.path.join(home, "activity", "*.jsonl")):
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(ev, dict) and ev.get("ts") and ev.get("kind"):
                        out.append(ev)
        except OSError:
            continue
    out.sort(key=lambda e: e["ts"])
    return out
