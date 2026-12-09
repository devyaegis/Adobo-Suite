# What still blocks the lift

`rust-anything obligations . --check` lists **18** items (down from 445), plus **6** families the ledger can't prove complete.

## Applied (approved 2026-12-09)

- **Bound** in `obligations-bindings.toml`:
  - 26 routes to the cases that reach them.
  - Gisa's "isn't running" message and the empty-import message to the cases that show them.
  - The link errors "doesn't look like a web link" and "Couldn't open that link", to two new cases: `c10-import-badlink` and `c11-import-unreachable`, a closed local port that never leaves the computer.
  - `SARSA_HOME`, `SARSA_TODAY`, `SARSA_NO_POINTER` and `OLLAMA_HOST` to every case.
- **Waived** with reasons, ADR-009 to ADR-025 in `DECISIONS.md`:
  - 3 routes (open, analyse, saved quiz).
  - 15 error paths (live sites, yt-dlp, Ollama output, broken git, desktop apps, Dahon).
  - 13 environment variables.
  - 362 exports.
- **Recorded:** 5 new cases (c07 to c11). Replay passes 87/87 with a 0% fallback rate, and the 82 original recordings are unchanged byte for byte.

## Still blocking: proposals waiting for your yes

| Item | Proposal | Why |
|---|---|---|
| `__main__.py`: `main`, `open_window`, `IDLE_EXIT`, its `(module)` exit, and `fixture/serve.py`'s `(module)` exit | waive | Ported in `web/src/launcher.rs` (the `sarsa` and `sarsaw` binaries). The app's cases are HTTP requests, so a command line can't be recorded. Checked side by side instead: 29/29 commands identical, covering stdout, stderr, exit code and the files written, and the server's console output is identical. |
| `window.py`: `run`, `available`, `APP_ID`, `ICON` | waive | Ported in `web/src/window.rs` (wry/tao). A window can't be recorded. Checked by opening it on the fixture: the page renders, size and place are saved, and the screenshot hook writes an image. |
| `SARSA_PORT`, `SARSA_NO_BROWSER`, `BROWSER`, `SARSA_IDLE_EXIT`, `SARSA_WINDOW`, `SARSA_WINDOW_SHOT`, `LOCALAPPDATA`, `XDG_DATA_HOME` | waive | Read only by the launcher and the window, ported and checked as above. |
| `linkread.py` `fetch` ("That link is a PDF…") | waive | Python checks this only after downloading the page, so it needs a live site that serves a PDF. I had proposed recording it, which turned out not to be possible offline. |
| The 6 families (`export`, `command`, `flag`, `route`, `env`, `error-path`) | attest | Every gap comes from `install.ps1`, a PowerShell installer the Python detectors can't read; it isn't part of the app. |

After these, `obligations --check` would list nothing and `app lift` can run.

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
