"""Sync to GitHub: commit, pull (rebase onto what the other computer pushed), push. For the vault Sarsa lives in and
any other repo a skill writes into (e.g. a research vault).

Nothing is ever forced: if both computers changed the same lines, the rebase is undone, your commit stays local,
and the result says which files to fix (in Obsidian or any editor) before syncing again.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import socket
import subprocess


def _git(repo: str, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


def repo_of(path: str) -> str | None:
    p = os.path.abspath(os.path.expanduser(path))
    while not os.path.isdir(p):
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent
    try:
        r = _git(p, "rev-parse", "--show-toplevel", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return os.path.normpath(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def status(repo: str) -> dict:
    """Branch, remote, and how many files changed since the last commit (no network)."""
    try:
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD", timeout=10).stdout.strip()
        remote = _git(repo, "remote", "get-url", "origin", timeout=10).stdout.strip()
        changed = [ln for ln in _git(repo, "status", "--porcelain", timeout=20).stdout.splitlines() if ln.strip()]
        last = _git(repo, "log", "-1", "--format=%cr", timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return {"repo": repo, "error": str(e)}
    return {"repo": repo, "name": os.path.basename(repo), "branch": branch, "remote": remote,
            "changed": len(changed), "last_commit": last}


def _rebase_in_progress(repo: str) -> bool:
    gitdir = _git(repo, "rev-parse", "--git-dir", timeout=10).stdout.strip()
    gitdir = gitdir if os.path.isabs(gitdir) else os.path.join(repo, gitdir)
    return os.path.isdir(os.path.join(gitdir, "rebase-merge")) or os.path.isdir(os.path.join(gitdir, "rebase-apply"))


def sync(repo: str, message: str | None = None) -> dict:
    """Commit everything, pull --rebase from origin, push. Returns {"ok", "summary", "detail"}."""
    st = status(repo)
    if st.get("error"):
        return {"repo": repo, "ok": False, "summary": "Couldn't read the repo", "detail": st["error"]}
    if not st["remote"]:
        return {"repo": repo, "ok": False, "summary": "No GitHub remote (origin) is set for this folder", "detail": ""}
    branch = st["branch"]
    if branch == "HEAD":
        return {"repo": repo, "ok": False, "summary": "Not on a branch; open the repo and check out your branch first",
                "detail": ""}
    if _rebase_in_progress(repo):
        return {"repo": repo, "ok": False, "summary": "A previous sync is half-finished in this repo (rebase in "
                "progress). Finish or abort it in a terminal first.", "detail": ""}
    committed = 0
    if st["changed"]:
        _git(repo, "add", "-A")
        msg = message or f"Sarsa sync: {socket.gethostname()} {dt.datetime.now():%Y-%m-%d %H:%M}"
        r = _git(repo, "commit", "-q", "-m", msg)
        if r.returncode != 0:
            return {"repo": repo, "ok": False, "summary": "Couldn't commit your changes", "detail": r.stderr.strip()}
        committed = st["changed"]
    r = _git(repo, "pull", "--rebase", "--quiet", "origin", branch, timeout=120)
    if r.returncode != 0:
        conflicted = [f for f in _git(repo, "diff", "--name-only", "--diff-filter=U", "-z").stdout.split("\0") if f]
        if _rebase_in_progress(repo):
            _git(repo, "rebase", "--abort")
        files = ", ".join(conflicted[:6]) or "see details"
        return {"repo": repo, "ok": False, "committed": committed,
                "summary": f"Both computers changed the same lines ({files}). Your changes are saved in a local "
                           "commit; nothing was pushed.", "detail": (r.stderr or r.stdout).strip()[-600:]}
    r = _git(repo, "push", "--quiet", "origin", f"HEAD:{branch}", timeout=120)
    if r.returncode != 0:
        return {"repo": repo, "ok": False, "committed": committed, "summary": "Couldn't push to GitHub",
                "detail": r.stderr.strip()[-600:]}
    return {"repo": repo, "ok": True, "committed": committed,
            "summary": (f"Saved {committed} changed file{'s' if committed != 1 else ''} and synced"
                        if committed else "Up to date with GitHub"), "detail": ""}


def remember(home: str, results: list[dict]):
    try:
        os.makedirs(os.path.join(home, ".cache"), exist_ok=True)
        with open(os.path.join(home, ".cache", "sync.json"), "w", encoding="utf-8") as f:
            json.dump({"at": dt.datetime.now().isoformat(timespec="seconds"), "results": results}, f)
    except OSError:
        pass


def last(home: str) -> dict:
    try:
        with open(os.path.join(home, ".cache", "sync.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}
