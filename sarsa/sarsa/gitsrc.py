"""Commits from repos linked to a skill, as contribution events.

A skill's `repos:` entry is a local folder (read with `git log`, your commits only) or `github:owner/name`
(GitHub's API; set GITHUB_TOKEN for private repos). Results are cached in <Sarsa home>/.cache/commits.json.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

TTL = 15 * 60
SEP = "\x1f"


def _cache_path(home: str) -> str:
    return os.path.join(home, ".cache", "commits.json")


def _load_cache(home: str) -> dict:
    try:
        with open(_cache_path(home), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_cache(home: str, cache: dict):
    try:
        os.makedirs(os.path.dirname(_cache_path(home)), exist_ok=True)
        with open(_cache_path(home), "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass


def git_email() -> str:
    try:
        return subprocess.run(["git", "config", "--global", "user.email"], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_log(out: str) -> list[dict]:
    commits, seen = [], set()
    for line in out.splitlines():
        parts = line.split(SEP)
        if len(parts) < 3 or parts[0] in seen:
            continue
        seen.add(parts[0])
        commits.append({"sha": parts[0], "ts": parts[1], "msg": parts[2]})
    return commits


def local_commits(path: str, author: str, days: int = 400) -> list[dict]:
    path = os.path.expanduser(path)
    cmd = ["git", "-C", path, "log", "--all", f"--since={days}.days", f"--format=%H{SEP}%aI{SEP}%s"]
    if author:
        cmd.insert(4, f"--author={author}")
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "git log failed")
    return parse_log(r.stdout)


def github_commits(full_name: str, user: str, days: int = 400) -> list[dict]:
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "sarsa-learning"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    out = []
    for page in range(1, 6):
        q = urllib.parse.urlencode({"since": since, "per_page": 100, "page": page, **({"author": user} if user else {})})
        req = urllib.request.Request(f"https://api.github.com/repos/{full_name}/commits?{q}", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as r:
            batch = json.load(r)
        for c in batch:
            info = c.get("commit", {})
            out.append({"sha": c.get("sha", ""), "ts": (info.get("author") or {}).get("date", ""),
                        "msg": (info.get("message") or "").split("\n")[0]})
        if len(batch) < 100:
            break
    return out


def commits_for(entry: str, home: str, email: str = "", github_user: str = "", force: bool = False):
    """(commits, error) for one repos: entry, using the cache when it's fresh (or when fetching fails)."""
    cache = _load_cache(home)
    hit = cache.get(entry)
    if hit and not force and time.time() - hit.get("fetched", 0) < TTL:
        return hit.get("commits", []), hit.get("error", "")
    try:
        if entry.startswith("github:"):
            commits = github_commits(entry[7:].strip(), github_user)
        else:
            commits = local_commits(entry, email or git_email())
        err = ""
    except (OSError, RuntimeError, subprocess.SubprocessError, urllib.error.URLError, ValueError) as e:
        commits = (hit or {}).get("commits", [])
        err = str(e)[:200]
    cache[entry] = {"fetched": time.time(), "commits": commits, "error": err}
    _save_cache(home, cache)
    return commits, err


def commit_events(skills, home: str, email: str = "", github_user: str = "") -> tuple[list[dict], dict]:
    """Commit events for every linked repo, plus {entry: error} for the ones that couldn't be read."""
    events, errors = [], {}
    for s in skills:
        for entry in s.repos:
            commits, err = commits_for(entry, home, email, github_user)
            if err:
                errors[entry] = err
            for c in commits:
                ts = c["ts"]
                if ts.endswith("Z"):        # GitHub gives UTC: show it on your local calendar day
                    try:
                        ts = dt.datetime.fromisoformat(ts[:-1] + "+00:00").astimezone().isoformat(timespec="seconds")
                    except ValueError:
                        pass
                events.append({"id": "c-" + c["sha"][:12], "ts": ts, "app": "git", "kind": "commit",
                               "amount": 1, "unit": "commit", "note": c["msg"], "ref": entry, "skill": s.slug})
    return events, errors
