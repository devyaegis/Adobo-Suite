"""python -m sarsa                      open Sarsa in your browser (http://127.0.0.1:5077)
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
    if _port_busy(port):                    # already running: just show it
        webbrowser.open(url)
        return 0
    if not os.environ.get("SARSA_NO_BROWSER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    print(f"Sarsa is running at {url}  (data: {store.home()})  Ctrl+C to stop.")
    from .server import app
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
