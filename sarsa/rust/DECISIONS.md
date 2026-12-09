# Sarsa in Rust: decisions

## ADR-001: Port Sarsa first, as an HTTP server behind a Rust front door
Status: accepted (2026-12-08)
Context: The Adobo Suite is ~27k lines of Python (Sarsa 4.8k, Kulo 7.1k, Hain 12.4k, Gisa 2.5k). rust-anything ports servers, CLIs and functions; it has no path for Qt GUIs.
Decision: Sarsa (Flask) goes first through `app record --http` / `front-door` / `wire` / `lift`. Gisa's Ollama client is ported inside Sarsa. Kulo and Hain come later, by hand.
Consequences: The Rust Sarsa must answer every recorded request the way the Python one does.

## ADR-002: Templates stay Jinja, rendered by minijinja
Status: accepted (2026-12-08)
Decision: The 18 templates in `sarsa/templates` are rendered unchanged by minijinja (pycompat methods enabled); Flask helpers (`url_for`, filters `minutes`, `num`, `md`, `base`, globals) are reimplemented in Rust.
Consequences: Byte-for-byte HTML is the bar. Template data that Python computes through properties is computed in Rust before rendering.

## ADR-003: Equivalence bar
Status: accepted (2026-12-08)
Decision: Status, the headers that matter and bodies match byte for byte after rust-anything's noise wildcards (timestamps, ids, absolute paths of the fresh working directory).
Consequences: Markdown rendering must match Python-Markdown ("extra", "sane_lists") on what Sarsa's own files contain.

## ADR-004: Compatibility
Status: accepted (2026-12-08)
Decision: Same on-disk formats (skills/*/README.md frontmatter, CURRICULUM.md with ^l- ids, goals/*.md, projects, activity/<host>.jsonl, sarsa.json, reviews/), same env vars (SARSA_HOME, ISIP_HOME, SARSA_PORT, SARSA_TODAY, SARSA_NO_POINTER, SARSA_NO_BROWSER, SARSA_MODEL, OLLAMA_HOST, ADOBO_ROOT, GITHUB_TOKEN), same routes and port 5077, same pointer file ~/.config/adobo/sarsa-home.
Consequences: Python and Rust Sarsa can run on the same home, one at a time.

## ADR-005: Video import calls programs
Status: accepted (2026-12-08)
Decision: yt-dlp, tesseract and ffmpeg run as executables; speech through whisper.cpp when available, skipped otherwise. No Python at run time.
Consequences: Video quality may differ slightly from faster-whisper; video import is not part of the recorded cases (network).

## ADR-006: Desktop window with wry/tao
Status: accepted (2026-12-08)
Decision: `sarsa --app` opens a wry webview (WebView2 / WebKitGTK) on the built-in server; app id "sarsa" (Linux) and AppUserModelID "Adobo.Sarsa" (Windows).

## ADR-007: Side-by-side cutover
Status: accepted (2026-12-08)
Decision: The Rust app lives in `sarsa/rust/`; Python Sarsa stays as reference. Launchers switch only after replay passes 100% and the user has tried it.

## ADR-008: Stack
Status: accepted (2026-12-08)
Decision: axum + tokio, minijinja, serde/serde_json, regex, chrono, pulldown-cmark (shaped to Python-Markdown output), ureq for Ollama and links, wry/tao for the window.
Targets: x86_64-pc-windows-msvc (laptop), x86_64-unknown-linux-gnu (CachyOS PC).

## ADR-009: Waive 2 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 2 obligations: `route:sarsa/server.py#POST /s/<slug>/analyse`, `route:sarsa/server.py#POST /s/<slug>/open`
Decision: waived, because These routes launch Kulo, Hain or Gisa on this computer every time they are recorded or replayed. Their allow-list and messages were checked line by line against server.py.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-010: Waive 1 obligation
Status: accepted (2026-12-09)
Context: no recorded case exercises 1 obligation: `route:sarsa/server.py#GET /s/<slug>/quiz/<name>`
Decision: waived, because A 2xx answer needs a saved quiz in the fixture, and adding one changes the fixture and with it 82 recordings (the skill page lists quizzes). The page was checked by hand against Flask.
Consequences: `app lift` no longer stops on it, and nothing proves the lifted program reproduces it; delete the entry from the decisions file to make it block again

## ADR-011: Waive 3 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 3 obligations: `error:sarsa/linkread.py#_get:raise LinkError(f"The site answered with an error ({e.code})`, `error:sarsa/linkread.py#_reddit:raise LinkError("Couldn't read that Reddit thread. Paste its`, `error:sarsa/linkread.py#fetch:raise LinkError("That page had almost no text Sarsa could re`
Decision: waived, because These need a live website to answer: an HTTP error status, a Reddit thread, a page with almost no text. Checked live against Python: same messages for a 404 and an unreachable host.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-012: Waive 4 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 4 obligations: `error:sarsa/videoread.py#fetch:raise VideoError("Couldn't read that video. Check the link, `, `error:sarsa/videoread.py#fetch:raise VideoError("Reading videos needs yt-dlp. Install it wi`, `error:sarsa/videoread.py#fetch:raise VideoError("That video has no captions and nothing muc`, `error:sarsa/videoread.py#fetch:raise VideoError("That video needs you to be signed in. In S`
Decision: waived, because These need yt-dlp and a live video site; yt-dlp is not installed on the recording machine.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-013: Waive 4 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 4 obligations: `error:sarsa/ai.py#clean_curriculum:raise AIError("Gisa's draft had no lessons in it. Try again,`, `error:sarsa/ai.py#grade_quiz:raise AIError("Gisa couldn't grade this attempt. Your answer`, `error:sarsa/ai.py#make_quiz:raise AIError("Gisa couldn't write a quiz this time. Try aga`, `error:sarsa/ai.py#plan_from_page:raise AIError("Gisa couldn't read a plan out of that page. T`
Decision: waived, because These need a running Ollama that returns unusable output; the recordings run with Gisa off. The messages were checked against ai.py.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-014: Waive 1 obligation
Status: accepted (2026-12-09)
Context: no recorded case exercises 1 obligation: `error:sarsa/gitsrc.py#local_commits:raise RuntimeError(r.stderr.strip() or "git log failed")`
Decision: waived, because It needs a broken git repository linked to a skill; the message is kept and shown on skill pages as in Python.
Consequences: `app lift` no longer stops on it, and nothing proves the lifted program reproduces it; delete the entry from the decisions file to make it block again

## ADR-015: Waive 2 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 2 obligations: `error:sarsa/tools.py#analyse:raise RuntimeError("Gisa isn't installed next to Sarsa.")`, `error:sarsa/tools.py#open_in:raise RuntimeError(f"{tool.label} isn't installed next to Sa`
Decision: waived, because Reached only through the /open and /analyse routes, which launch desktop apps (waived above).
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-016: Waive 1 obligation
Status: accepted (2026-12-09)
Context: no recorded case exercises 1 obligation: `error:sarsa/sourcenote.py#_pdf_lib:raise ImportError("Dahon, the Adobo Suite's PDF engine, isn'`
Decision: waived, because No Sarsa route reaches it: it is Gisa's PDF path, which runs as Gisa's own program.
Consequences: `app lift` no longer stops on it, and nothing proves the lifted program reproduces it; delete the entry from the decisions file to make it block again

## ADR-017: Waive 3 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 3 obligations: `env:HOME`, `env:ISIP_HOME`, `env:USERPROFILE`
Decision: waived, because They matter only when SARSA_HOME is unset (the old home name ISIP_HOME, and ~). Ported in core/activity.rs and py::expanduser, which follows ntpath and posixpath.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-018: Waive 3 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 3 obligations: `env:ADOBO_ROOT`, `env:GITHUB_TOKEN`, `env:SARSA_MODEL`
Decision: waived, because Read in ai.rs, gitsrc.rs and workspace.rs exactly as in Python; recording them needs Ollama, GitHub or the other Adobo apps.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-019: Waive 7 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 7 obligations: `env:PATH`, `env:PATHEXT`, `env:ProgramFiles`, `env:SARSA_WHISPER_MODEL`, `env:TEMP`, `env:TMP`, `env:TMPDIR`
Decision: waived, because Tool lookup and temporary folders for video import, which needs yt-dlp (not installed on the recording machine).
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-020: Waive 8 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 8 obligations: `export:fixture/make_home.py#HERE`, `export:fixture/make_home.py#HOME`, `export:fixture/make_home.py#e`, `export:fixture/make_home.py#events`, `export:fixture/make_home.py#lines`, `export:fixture/make_home.py#p`, `export:fixture/make_home.py#skill`, `export:fixture/make_home.py#write`
Decision: waived, because Builds the recording fixture; not part of Sarsa.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-021: Waive 99 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 99 obligations: `export:sarsa/server.py#APP_NAMES`, `export:sarsa/server.py#BAD_NAME`, `export:sarsa/server.py#DIAL`, `export:sarsa/server.py#HERE`, `export:sarsa/server.py#IDLE_EXIT`, `export:sarsa/server.py#LAST_SEEN`, `export:sarsa/server.py#MOODS`, `export:sarsa/server.py#READ_KEEP_S`, `export:sarsa/server.py#SKIP_DIRS`, `export:sarsa/server.py#State` and 89 more, listed in rust/obligations-decisions.toml
Decision: waived, because Route handlers and their helpers: their behaviour reaches users only as HTTP responses, which are recorded or bound.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-022: Waive 129 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 129 obligations: `export:sarsa/activity.py#KINDS`, `export:sarsa/activity.py#META_KINDS`, `export:sarsa/activity.py#host`, `export:sarsa/activity.py#isip_home`, `export:sarsa/activity.py#now`, `export:sarsa/activity.py#pointer_file`, `export:sarsa/activity.py#read_events`, `export:sarsa/activity.py#record`, `export:sarsa/activity.py#sarsa_home`, `export:sarsa/contrib.py#Attributor.skill_for` and 119 more, listed in rust/obligations-decisions.toml
Decision: waived, because Ported in rust/core; reached only through the routes, which compare every page byte for byte.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-023: Waive 50 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 50 obligations: `export:sarsa/ai.py#AIError`, `export:sarsa/ai.py#HOST`, `export:sarsa/ai.py#MODEL`, `export:sarsa/ai.py#PLAN_CTX`, `export:sarsa/ai.py#TEACHER`, `export:sarsa/ai.py#chat`, `export:sarsa/ai.py#clean_curriculum`, `export:sarsa/ai.py#describe_error`, `export:sarsa/ai.py#draft_curriculum`, `export:sarsa/ai.py#grade_quiz` and 40 more, listed in rust/obligations-decisions.toml
Decision: waived, because Ported in rust/web; the paths that need Ollama, GitHub or the other apps are covered by the error-path decisions.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-024: Waive 19 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 19 obligations: `export:sarsa/linkread.py#BLOCK`, `export:sarsa/linkread.py#LinkError`, `export:sarsa/linkread.py#MAX_BYTES`, `export:sarsa/linkread.py#SKIP`, `export:sarsa/linkread.py#UA`, `export:sarsa/linkread.py#fetch`, `export:sarsa/linkread.py#html_to_text`, `export:sarsa/videoread.py#AUDIO_FMT`, `export:sarsa/videoread.py#CALL_TO_ACTION`, `export:sarsa/videoread.py#HOSTS` and 9 more, listed in rust/obligations-decisions.toml
Decision: waived, because Ported; html_to_text matched Python on 120,000 generated pages, and decoding and html.unescape on 106,000 cases.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-025: Waive 57 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 57 obligations: `export:sarsa/sourcenote.py#ANALYSIS_BLOCK`, `export:sarsa/sourcenote.py#BQ_RE`, `export:sarsa/sourcenote.py#CR_TYPES`, `export:sarsa/sourcenote.py#DOI_RE`, `export:sarsa/sourcenote.py#FIELDS`, `export:sarsa/sourcenote.py#FM_RE`, `export:sarsa/sourcenote.py#FORMAT_VERSION`, `export:sarsa/sourcenote.py#HIGHLIGHTS_BLOCK`, `export:sarsa/sourcenote.py#HL_RE`, `export:sarsa/sourcenote.py#Highlight` and 47 more, listed in rust/obligations-decisions.toml
Decision: waived, because The shared source-note library: Sarsa uses only parse_highlights and the front-matter reader (ported); the rest belongs to Kulo and Gisa.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-026: Waive 5 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 5 obligations: `error:fixture/serve.py#(module):sys.exit(main(["serve"]))`, `error:sarsa/__main__.py#(module):sys.exit(main())`, `export:sarsa/__main__.py#IDLE_EXIT`, `export:sarsa/__main__.py#main`, `export:sarsa/__main__.py#open_window`
Decision: waived, because Ported in web/src/launcher.rs (sarsa and sarsaw binaries); the app's cases are HTTP requests, so a command line can't be recorded. Checked side by side: 29/29 commands identical (stdout, stderr, exit code, files), server console output identical, reviewer repros fixed.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-027: Waive 4 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 4 obligations: `export:sarsa/window.py#APP_ID`, `export:sarsa/window.py#ICON`, `export:sarsa/window.py#available`, `export:sarsa/window.py#run`
Decision: waived, because Ported in web/src/window.rs (wry/tao); a window can't be recorded. Checked on the fixture: renders, saves size and place, screenshot hook writes an image.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-028: Waive 8 obligations
Status: accepted (2026-12-09)
Context: no recorded case exercises 8 obligations: `env:BROWSER`, `env:LOCALAPPDATA`, `env:SARSA_IDLE_EXIT`, `env:SARSA_NO_BROWSER`, `env:SARSA_PORT`, `env:SARSA_WINDOW`, `env:SARSA_WINDOW_SHOT`, `env:XDG_DATA_HOME`
Decision: waived, because Read only by the launcher and the window, ported and checked side by side as in the launcher and window decisions.
Consequences: `app lift` no longer stops on them, and nothing proves the lifted program reproduces them; delete the entry from the decisions file to make them block again

## ADR-029: Waive 1 obligation
Status: accepted (2026-12-09)
Context: no recorded case exercises 1 obligation: `error:sarsa/linkread.py#fetch:raise LinkError("That link is a PDF. Add it to a skill's Wor`
Decision: waived, because Python checks for a PDF only after downloading the page, so the case needs a live site serving a PDF; the message was checked against linkread.py.
Consequences: `app lift` no longer stops on it, and nothing proves the lifted program reproduces it; delete the entry from the decisions file to make it block again
