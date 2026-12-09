# Sarsa port map

Goal: a pure Rust Sarsa (server + desktop window) that answers like the Python one. Decisions: [DECISIONS.md](DECISIONS.md) (ADR-001..008).

Recording: fixture home `../fixture/home` (built by `../fixture/make_home.py`), requests `../fixture/inputs.jsonl`, original started by `../fixture/serve.py`.

| Unit | Python | State |
|---|---|---|
| store | store.py, sourcenote.py frontmatter | ported (core), replay-covered |
| activity + contrib | activity.py, contrib.py | ported (core), replay-covered |
| goals | goals.py | ported (core), replay-covered |
| pages (read) | server.py GET routes, templates | ported (web: pages.rs, jinja.rs), wired, replay 82/82 |
| actions (write) | server.py POST routes | ported (web: actions.rs), wired, replay 82/82 |
| graph + vault | graph.py, vault.py | ported (core), replay-covered |
| gisa | ai.py | ported (web: ai.rs); only the "Ollama not running" path is recorded |
| links + video | linkread.py, videoread.py | ported (web: linkread.rs, videoread.rs, links.rs); video path untested (yt-dlp/ffmpeg/tesseract/whisper-cli not installed) |
| sync + git | sync.py, gitsrc.py, tools.py | ported (web: sync.rs, gitsrc.rs, workspace.rs); POST /sync, /open, /analyse, /upload not recorded |
| window | window.py | open |

Out of scope for now: Kulo, Hain (Qt apps).

Front door: `app` routes every request (`*`) to `sarsa-web`; `RUST_ANYTHING_UNIT_SARSA_WEB=original` sends it all back to Flask. Replay 87/87, fallback rate 0%.
Launcher: `sarsa` / `sarsaw` (no console) binaries = `python -m sarsa` / `pythonw -m sarsa` (web/src/launcher.rs: serve, --app, log, new, stats, --home); window in web/src/window.rs (wry/tao).
Lift: 18 items and 6 families left, each with a proposal in [OBLIGATIONS-PLAN.md](OBLIGATIONS-PLAN.md).
