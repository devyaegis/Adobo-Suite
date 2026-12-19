"""python -m sarsa                      open Sarsa in your browser (http://127.0.0.1:5077)
python -m sarsa --app                open Sarsa as a desktop app (its own window); closing it stops Sarsa
python -m sarsa log <skill> <min> [what]   log a study session from the terminal
python -m sarsa new "<title>" [goal]       start a new skill
python -m sarsa stats                      today's points and your streaks
python -m sarsa --home <folder> ...        use (and remember) another Sarsa folder, e.g. inside your Obsidian vault
"""
from __future__ import annotations

import datetime as dt
import os
import socket
import sys
import threading
import webbrowser


def _port_busy(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    window = "--app" in args or os.environ.get("SARSA_WINDOW") == "1"
    args = [a for a in args if a != "--app"]
    if "--home" in args:
        i = args.index("--home")
        if i + 1 >= len(args):
            print("--home needs a folder")
            return 2
        os.environ["SARSA_HOME"] = os.path.abspath(os.path.expanduser(args[i + 1]))
        del args[i:i + 2]
    from . import contrib, store
    from . import activity as act
    store.ensure_home()                     # also tells Kulo, Hain and Gisa where to send activity
    cmd = args[0] if args else "serve"

    if cmd in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if cmd == "log":
        if len(args) < 3:
            print('usage: python -m sarsa log <skill> <minutes> ["what you did"]')
            return 2
        skills = {s.slug: s for s in store.skills()}
        want = args[1].lower()
        slug = want if want in skills else next((k for k, s in skills.items() if s.title.lower().startswith(want)), "")
        if not slug:
            print(f"No skill called '{args[1]}'. Skills: {', '.join(skills) or '(none yet)'}")
            return 1
        try:
            minutes = float(args[2])
        except ValueError:
            print("Minutes must be a number, e.g. 40")
            return 2
        act.record("sarsa", "log", amount=minutes, unit="min", note=" ".join(args[3:]), skill=slug, home=store.home())
        print(f"Logged {minutes:g} min of {skills[slug].title}.")
        return 0
    if cmd == "new":
        if len(args) < 2:
            print('usage: python -m sarsa new "<title>" ["goal"]')
            return 2
        s = store.create_skill(args[1], " ".join(args[2:]))
        print(f"Created {s.title}: {s.folder}")
        return 0
    if cmd == "stats":
        from .server import load
        st = load()
        days = contrib.daily(st.events)
        cur, longest = contrib.streaks(days, dt.date.today())
        print(f"Today: {days.get(dt.date.today().isoformat(), 0):.1f} pts, streak {cur} days (longest {longest})")
        for slug, v in contrib.share(st.events, "skill", (dt.date.today() - dt.timedelta(days=6)).isoformat()):
            print(f"  {st.by_slug[slug].title if slug in st.by_slug else 'Unsorted'}: {v:.1f} pts this week")
        return 0
    if cmd != "serve":
        print(__doc__)
        return 2

    port = int(os.environ.get("SARSA_PORT", 5077))
    url = f"http://127.0.0.1:{port}/"
    if window:
        from . import window as win
        if win.available():                 # the desktop app: Sarsa's own window, closed = stopped
            return _desktop_app(win, port, url)
    show = (lambda: open_window(url)) if window else (lambda: webbrowser.open(url))
    if _port_busy(port):                    # already running: just show it
        show()
        return 0
    from . import server
    if window:
        _quiet_logs(store.home())
        server.IDLE_EXIT = IDLE_EXIT        # stop once the window has been closed for a while
        threading.Thread(target=_idle_watch, args=(server,), daemon=True).start()
    if not os.environ.get("SARSA_NO_BROWSER"):
        threading.Timer(0.8, show).start()
    print(f"Sarsa is running at {url}  (data: {store.home()})  Ctrl+C to stop.")
    server.app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
    return 0


# ------------------------------------------------------------------ app window (Start menu / desktop shortcut)
def _desktop_app(win, port: int, url: str) -> int:
    """Run the server inside this process (unless one is already running, e.g. started at log-in) and show the
    window; closing the window ends the process, and with it a server started here."""
    from . import store
    _quiet_logs(store.home())
    if not _port_busy(port):
        from werkzeug.serving import make_server
        from . import server
        srv = make_server("127.0.0.1", port, server.app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    data = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") \
        or os.path.join(os.path.expanduser("~"), ".local", "share")
    return win.run(url, data)


IDLE_EXIT = int(os.environ.get("SARSA_IDLE_EXIT", 180))   # seconds without a sign of life from any Sarsa window before the server stops


def _browsers() -> list[str]:
    """Chromium-based browsers that can open a page as an app window (no tabs or address bar)."""
    if os.name == "nt":
        roots = [os.environ.get(k, "") for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
        rel = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
               r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        return [os.path.join(r, p) for p in rel for r in roots if r and os.path.isfile(os.path.join(r, p))]
    import shutil
    names = ["microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable", "chromium",
             "chromium-browser", "brave-browser", "brave"]
    return [p for p in (shutil.which(n) for n in names) if p]


def open_window(url: str) -> bool:
    """Open Sarsa in its own window, with its own browser profile so it never mixes with your tabs.
    Falls back to the normal browser when no Chromium-based browser is installed."""
    import subprocess
    found = _browsers()
    if not found:
        return webbrowser.open(url)
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    profile = os.path.join(base, "Adobo", "sarsa-window")
    os.makedirs(profile, exist_ok=True)
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    extra = [] if os.name == "nt" else ["--class=sarsa"]     # Linux: the taskbar shows Sarsa's icon, not the browser's
    subprocess.Popen([found[0], f"--app={url}", f"--user-data-dir={profile}", "--no-first-run", *extra,
                      "--no-default-browser-check", "--window-size=1320,900",
                      # a plain local window: no browser account sign-in, sync or welcome screens
                      "--disable-sync", "--disable-features=msImplicitSignin,msEdgeSignInPromo,SigninInterception"], **kw)
    return True


def _quiet_logs(home: str):
    """Started without a console (pythonw): send output to <home>/.cache/sarsa.log instead of nowhere."""
    if sys.stdout is None or sys.stderr is None:
        try:
            os.makedirs(os.path.join(home, ".cache"), exist_ok=True)
            log = open(os.path.join(home, ".cache", "sarsa.log"), "a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stdout or log
            sys.stderr = sys.stderr or log
        except OSError:
            pass


def _idle_watch(server):
    import time
    while True:
        time.sleep(15)
        if time.time() - server.LAST_SEEN > IDLE_EXIT:
            os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
