"""Run every test in the suite and print one summary.

    python run_tests.py                 # everything
    python run_tests.py sarsa kulo      # just these apps
    python run_tests.py -k area         # only test files whose name contains "area"

Each app's tests are plain scripts (no pytest). They run in their own process, from the folder they expect: Dahon's
from the suite's root, every other app's from its own folder (Dahon's code is in dahon/src/, so the root's dahon/
folder no longer shadows the installed package; the per-app folders are what those tests were written for).
Qt runs offscreen, and nothing touches your real Sarsa home or settings.
"""
from __future__ import annotations

import glob
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
APPS = {"dahon": ROOT, "sarsa": "sarsa", "kulo": "kulo", "hain": "hain", "gisa": "gisa"}
TIMEOUT = int(os.environ.get("ADOBO_TEST_TIMEOUT", 900))


def env() -> dict:
    e = dict(os.environ)
    e.setdefault("QT_QPA_PLATFORM", "offscreen")
    if sys.platform == "win32":
        e.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    nowhere = os.path.join(tempfile.gettempdir(), "adobo-tests-no-sarsa")
    e.setdefault("SARSA_HOME", nowhere)              # tests that need a home make their own; the rest record nothing
    e["SARSA_NO_POINTER"] = e["ISIP_NO_POINTER"] = "1"
    e["PYTHONIOENCODING"] = "utf-8"
    return e


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):          # test output can hold any character; a cp1252 console must not crash
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    only = ""
    if "-k" in argv:
        i = argv.index("-k")
        only, argv = argv[i + 1], argv[:i] + argv[i + 2:]
    apps = argv or list(APPS)
    results = []
    for app in apps:
        if app not in APPS:
            print(f"unknown app: {app} (one of {', '.join(APPS)})")
            return 2
        cwd = APPS[app] if os.path.isabs(APPS[app]) else os.path.join(ROOT, APPS[app])
        for path in sorted(glob.glob(os.path.join(ROOT, app, "tests", "*_test.py"))):
            name = f"{app}/{os.path.basename(path)}"
            if only and only not in name:
                continue
            t = time.time()
            try:
                p = subprocess.run([sys.executable, path], cwd=cwd, env=env(), capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=TIMEOUT)
                ok, out = p.returncode == 0, (p.stdout + p.stderr).strip()
            except subprocess.TimeoutExpired:
                ok, out = False, f"timed out after {TIMEOUT} s"
            dt = time.time() - t
            results.append((name, ok, dt))
            last = out.splitlines()[-1] if out else ""
            print(f"{'ok  ' if ok else 'FAIL'} {name:<36} {dt:6.1f}s  {last[:90]}", flush=True)
            if not ok:
                print("\n".join("     | " + x for x in out.splitlines()[-25:]), flush=True)
    failed = [n for n, ok, _ in results if not ok]
    total = sum(d for _, _, d in results)
    print(f"\n{len(results) - len(failed)}/{len(results)} passed in {total:.0f}s" +
          (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed or not results else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
