# What still blocks the lift

Every obligation is now bound or waived (ADR-009 to ADR-029). Only the **6 families** are left. They need your sign-off (attest), and the reason I gave earlier was wrong.

## Why the families can't be proven complete (58 places the scan can't read)

| Where | What the scan can't see | Status in Rust |
|---|---|---|
| `install.ps1` | A PowerShell installer | Not part of the app |
| `static/graph.js`, `static/sarsa.js` | Browser scripts | Served unchanged, byte for byte |
| 15 `expanduser` calls | Whether `HOME` or `USERPROFILE` is read | Ported (`py::expanduser`), waived in ADR-017 |
| `__main__.py` (`sys.argv`, the `_browsers` variable names) | The launcher's arguments and environment | Ported and checked side by side |
| `sourcenote.py` (dahon) | Gisa's PDF engine | No Sarsa route reaches it |
| `videoread.py` (av, faster_whisper, yt_dlp) | Those libraries' own settings | Rust runs the yt-dlp, ffmpeg and whisper.cpp programs instead |
| `window.py` (PySide6) | Qt's own environment variables (`QT_*`, `QTWEBENGINE_*`) | Replaced by WebView2/WebKitGTK |
| `__main__.py` (werkzeug and Flask) | Their environment variables | See below |

Flask and Werkzeug read three variables the Rust launcher ignores. None is set when Sarsa runs normally:

- **`FLASK_DEBUG`:** turns on Werkzeug's in-browser Python debugger. It can't be ported, because it runs Python code.
- **`FLASK_RUN_FROM_CLI=true`:** makes `app.run` return at once, so Sarsa exits without serving.
- **`WERKZEUG_RUN_MAIN=true`:** hides the startup banner and serves from the socket named in `WERKZEUG_SERVER_FD`.

**Proposal: attest all six families.** The gaps are dependencies Rust replaces or never reaches, plus the three development variables above, which Rust does not support.

## Known differences

- **Allow header order:** Flask builds the `Allow` header of a 405 from a Python set, so the order changes between runs. Rust always sorts it.
- **Rarer Asian encodings:** pages in these may decode slightly differently: Big5 (4 of 8,000 valid characters differ), JIS X 0213, the ISO-2022-JP extensions, Johab, ISO-2022-KR, HZ and UTF-7.
- **Video transcripts:** they come from whisper.cpp instead of faster-whisper, so the wording may differ.
- **Redirected console output on Windows:** when output goes to a file or pipe instead of a console, Python writes it in the ANSI code page and garbles non-Western characters. Rust writes UTF-8. A console and `sarsa.log` look the same either way.
- **The window (WebView2/WebKitGTK instead of Qt WebEngine):**
  - Size, place and zoom are kept in `window.json` instead of Qt's settings.
  - Console warnings reach `sarsa.log` through a page script.
  - `SARSA_WINDOW_SHOT` works on Windows only.
- **`webbrowser.open`:** Rust uses the commands in `BROWSER`, then the system default. It does not use the per-browser classes Python picks by name.
- **Crash output:** for a bad `SARSA_PORT` or `SARSA_IDLE_EXIT`, Rust prints the same last line and exit code as Python's traceback, but not the stack frames above it.
- **NaN durations:** an activity line holding NaN or Infinity (only `sarsa log x nan` writes one) is skipped when read, where Python reads it.
