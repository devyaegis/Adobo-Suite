//! sarsa/__main__.py: the `sarsa` command. Serves the app (in the browser, or in its own window with `--app`),
//! logs a study session, starts a skill, prints today's points. Output, exit codes and side effects follow the
//! Python launcher; the server's console lines follow Werkzeug's development server.

use crate::state;
use chrono::Duration;
use indexmap::IndexMap;
use sarsa_core::{activity as act, contrib, py, store};
use std::io::{IsTerminal, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::Ordering;
use std::sync::Mutex;

/// The module docstring, which help prints.
pub const DOC: &str = "python -m sarsa                      open Sarsa in your browser (http://127.0.0.1:5077)\npython -m sarsa --app                open Sarsa as a desktop app (its own window); closing it stops Sarsa\npython -m sarsa log <skill> <min> [what]   log a study session from the terminal\npython -m sarsa new \"<title>\" [goal]       start a new skill\npython -m sarsa stats                      today's points and your streaks\npython -m sarsa --home <folder> ...        use (and remember) another Sarsa folder, e.g. inside your Obsidian vault\n";

/// sys.stdout after _quiet_logs: the log file when the app was started without a console.
static LOG: Mutex<Option<std::fs::File>> = Mutex::new(None);

/// A printed line as Python's text streams write it: newlines become CRLF on Windows.
fn text_line(line: &str) -> String {
    if cfg!(windows) {
        format!("{}\r\n", line.replace('\n', "\r\n"))
    } else {
        format!("{line}\n")
    }
}

/// print(): to stdout, or to <home>/.cache/sarsa.log when there is no console.
fn say(line: &str) {
    if let Ok(mut log) = LOG.lock() {
        if let Some(f) = log.as_mut() {
            let _ = f.write_all(text_line(line).as_bytes());
            return;
        }
    }
    let mut out = std::io::stdout().lock();
    let _ = out.write_all(text_line(line).as_bytes());
    let _ = out.flush();
}

/// print(..., file=sys.stderr)
pub(crate) fn say_err(line: &str) {
    if let Ok(mut log) = LOG.lock() {
        if let Some(f) = log.as_mut() {
            let _ = f.write_all(text_line(line).as_bytes());
            return;
        }
    }
    let _ = std::io::stderr()
        .lock()
        .write_all(text_line(line).as_bytes());
}

/// An uncaught ValueError: Python prints its traceback and exits with 1.
fn value_error(what: &str, raw: &str) -> i32 {
    say_err("Traceback (most recent call last):");
    say_err(&format!(
        "ValueError: invalid literal for {what}: {}",
        sarsa_core::py_repr(&serde_json::Value::String(raw.into()))
    ));
    1
}

/// int(os.environ.get(name, default)), saturated to i128 (Python's ints have no limit, but over 4300 digits
/// the conversion itself raises).
fn env_int(name: &str, default: i64) -> Result<i128, i32> {
    let v = match std::env::var(name) {
        Err(_) => return Ok(default as i128),
        Ok(v) => v,
    };
    let Some(t) = sarsa_core::int_str(&v) else {
        return Err(value_error("int() with base 10", &v));
    };
    let n = t.trim_start_matches(['+', '-']).len();
    if n > 4300 {
        say_err("Traceback (most recent call last):");
        say_err(&format!(
            "ValueError: Exceeds the limit (4300 digits) for integer string conversion: value has {n} digits; \
             use sys.set_int_max_str_digits() to increase the limit"
        ));
        return Err(1);
    }
    Ok(t.parse::<i128>().unwrap_or(if t.starts_with('-') {
        i128::MIN
    } else {
        i128::MAX
    }))
}

fn env_set(name: &str) -> bool {
    std::env::var_os(name).is_some_and(|v| !v.is_empty())
}

/// `sarsa [args]`: the exit code python -m sarsa gives.
pub fn main(argv: Vec<String>) -> i32 {
    // IDLE_EXIT is read when the module loads, so a bad value stops every command
    let idle_exit = match env_int("SARSA_IDLE_EXIT", 180) {
        Ok(v) => v,
        Err(code) => return code,
    };
    let window =
        argv.iter().any(|a| a == "--app") || std::env::var("SARSA_WINDOW").is_ok_and(|v| v == "1");
    let mut args: Vec<String> = argv.into_iter().filter(|a| a != "--app").collect();
    if let Some(i) = args.iter().position(|a| a == "--home") {
        if i + 1 >= args.len() {
            say("--home needs a folder");
            return 2;
        }
        let h = py::path_str(py::abspath(py::expanduser(&args[i + 1])));
        // no other thread exists yet: the server and the window start further down
        std::env::set_var("SARSA_HOME", h);
        args.drain(i..i + 2);
    }
    store::ensure_home(None, true);
    let cmd = args.first().map(String::as_str).unwrap_or("serve");
    match cmd {
        "-h" | "--help" | "help" => {
            say(DOC);
            0
        }
        "log" => log(&args),
        "new" => {
            if args.len() < 2 {
                say("usage: python -m sarsa new \"<title>\" [\"goal\"]");
                return 2;
            }
            let s = store::create_skill(&args[1], &args[2..].join(" "), "new", "");
            say(&format!("Created {}: {}", s.title, s.folder()));
            0
        }
        "stats" => {
            let st = state::load();
            let days = contrib::daily(&st.events, None);
            let today = chrono::Local::now().date_naive();
            let (cur, longest) = contrib::streaks(&days, today);
            let pts = days.get(&contrib::iso(today)).copied().unwrap_or(0.0);
            say(&format!(
                "Today: {} pts, streak {cur} days (longest {longest})",
                py::fixed(pts, 1)
            ));
            let since = contrib::iso(today - Duration::days(6));
            for (slug, v) in contrib::share(&st.events, "skill", &since) {
                let title = st
                    .by_slug(&slug)
                    .map(|s| s.title.as_str())
                    .unwrap_or("Unsorted");
                say(&format!("  {title}: {} pts this week", py::fixed(v, 1)));
            }
            0
        }
        "serve" => serve(window, idle_exit),
        _ => {
            say(DOC);
            2
        }
    }
}

fn log(args: &[String]) -> i32 {
    if args.len() < 3 {
        say("usage: python -m sarsa log <skill> <minutes> [\"what you did\"]");
        return 2;
    }
    let mut skills: IndexMap<String, store::Skill> = IndexMap::new();
    for s in store::skills() {
        skills.insert(s.slug.clone(), s);
    }
    let want = args[1].to_lowercase();
    let slug = if skills.contains_key(&want) {
        want
    } else {
        skills
            .iter()
            .find(|(_, s)| s.title.to_lowercase().starts_with(&want))
            .map(|(k, _)| k.clone())
            .unwrap_or_default()
    };
    if slug.is_empty() {
        let names: Vec<&str> = skills.keys().map(String::as_str).collect();
        let names = if names.is_empty() {
            "(none yet)".to_string()
        } else {
            names.join(", ")
        };
        say(&format!("No skill called '{}'. Skills: {names}", args[1]));
        return 1;
    }
    let Some(minutes) = sarsa_core::parse_float(&args[2]) else {
        say("Minutes must be a number, e.g. 40");
        return 2;
    };
    let home = store::home();
    act::record(
        "sarsa",
        "log",
        py::float_json(minutes),
        "min",
        None,
        &args[3..].join(" "),
        Some(&slug),
        &home,
        &[],
    );
    say(&format!(
        "Logged {} min of {}.",
        py::format_g(minutes),
        skills[&slug].title
    ));
    0
}

// ------------------------------------------------------------------ serve
fn port_busy(port: u16) -> bool {
    TcpStream::connect(SocketAddr::from(([127, 0, 0, 1], port))).is_ok()
}

fn serve(window: bool, idle_exit: i128) -> i32 {
    let port = match env_int("SARSA_PORT", 5077) {
        Ok(p) => p,
        Err(code) => return code,
    };
    let Ok(port) = u16::try_from(port) else {
        say_err("Traceback (most recent call last):");
        say_err("OverflowError: connect_ex(): port must be 0-65535.");
        return 1;
    };
    let url = format!("http://127.0.0.1:{port}/");
    if window && crate::window::available() {
        return desktop_app(port, &url);
    }
    let show = {
        let url = url.clone();
        move || {
            if window {
                open_window(&url);
            } else {
                browser_open(&url);
            }
        }
    };
    if port_busy(port) {
        show();
        return 0;
    }
    if window {
        quiet_logs(&store::home());
        crate::LAST_SEEN.store(crate::now_ms(), Ordering::Relaxed);
        std::thread::spawn(move || idle_watch(idle_exit));
    }
    // threading.Timer is not a daemon thread: Python waits for it even when the server stops at once
    let browser = (!env_set("SARSA_NO_BROWSER")).then(|| {
        std::thread::spawn(move || {
            std::thread::sleep(std::time::Duration::from_millis(800));
            show();
        })
    });
    say(&format!(
        "Sarsa is running at {url}  (data: {})  Ctrl+C to stop.",
        store::home()
    ));
    say(" * Serving Flask app 'sarsa.server'");
    say(" * Debug mode: off");
    let code = match bind(port) {
        Ok(bound) => serve_on(bound, true, true),
        Err(code) => code,
    };
    if let Some(b) = browser {
        let _ = b.join();
    }
    code
}

/// A bound listening socket and the runtime it belongs to.
pub struct Bound {
    rt: tokio::runtime::Runtime,
    listener: tokio::net::TcpListener,
}

/// make_server: binds 127.0.0.1:port with SO_REUSEADDR and a backlog of 128, as Werkzeug does. A failure
/// prints Werkzeug's message and gives exit code 1.
pub fn bind(port: u16) -> Result<Bound, i32> {
    let rt = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
        .map_err(|e| {
            say_err(&e.to_string());
            1
        })?;
    let listener = {
        let _in_rt = rt.enter();
        tokio::net::TcpSocket::new_v4().and_then(|s| {
            s.set_reuseaddr(true)?;
            s.bind(SocketAddr::from(([127, 0, 0, 1], port)))?;
            s.listen(128)
        })
    };
    match listener {
        Ok(listener) => Ok(Bound { rt, listener }),
        Err(e) => {
            say_err(&strerror(&e));
            if e.kind() == std::io::ErrorKind::AddrInUse {
                say_err(&format!(
                    "Port {port} is in use by another program. Either identify and stop that program, or \
                     start the server with a different port."
                ));
            }
            rt.shutdown_background();
            Err(1)
        }
    }
}

/// serve_forever, logging each request like Werkzeug. `banner` prints run_simple's startup lines (make_server,
/// used by the app window, prints none). With `stop_on_ctrl_c` Ctrl+C ends it at once; without, Ctrl+C is
/// ignored, as it is while Qt's event loop runs the app window. Requests still running are not waited for
/// (Werkzeug's request threads are daemon threads).
pub fn serve_on(bound: Bound, banner: bool, stop_on_ctrl_c: bool) -> i32 {
    let Bound { rt, listener } = bound;
    let code = rt.block_on(async move {
        if banner {
            let port = listener.local_addr().map(|a| a.port()).unwrap_or(0);
            log_line(&format!(
                "{}\n * Running on http://127.0.0.1:{port}",
                style(
                    "WARNING: This is a development server. Do not use it in a production deployment. Use a \
                     production WSGI server instead.",
                    &[1, 31]
                )
            ));
            log_line(&style("Press CTRL+C to quit", &[33]));
        }
        let app = axum::Router::new().fallback(logged);
        let ctrl_c = async move {
            loop {
                let _ = tokio::signal::ctrl_c().await;
                if stop_on_ctrl_c {
                    break;
                }
            }
        };
        tokio::select! {
            r = axum::serve(listener, app) => if let Err(e) = r { say_err(&e.to_string()); return 1; },
            _ = ctrl_c => {}
        }
        0
    });
    rt.shutdown_background();
    code
}

/// OSError.strerror: the system's message without Rust's " (os error N)" or Windows' closing period.
fn strerror(e: &std::io::Error) -> String {
    let s = e.to_string();
    let s = match s.rfind(" (os error ") {
        Some(i) => s[..i].to_string(),
        None => s,
    };
    s.trim_end_matches(|c: char| c == '.' || c <= ' ')
        .to_string()
}

/// The werkzeug logger's handler: stderr, coloured except on a Windows console that isn't a terminal
/// (colorama strips the codes there).
fn styled() -> bool {
    !cfg!(windows) || std::io::stderr().is_terminal()
}

fn style(s: &str, codes: &[u8]) -> String {
    if !styled() {
        return s.to_string();
    }
    let mut v = s.to_string();
    for c in codes {
        v = format!("\x1b[{c}m{v}");
    }
    format!("{v}\x1b[0m")
}

fn log_line(s: &str) {
    say_err(s.trim_end());
}

async fn logged(req: axum::extract::Request) -> axum::response::Response {
    let target = req
        .uri()
        .path_and_query()
        .map(|p| p.as_str().to_string())
        .unwrap_or_else(|| req.uri().to_string());
    // http.server reduces a target starting with // to a single /
    let target = if target.starts_with("//") {
        format!("/{}", target.trim_start_matches('/'))
    } else {
        target
    };
    let version = match req.version() {
        axum::http::Version::HTTP_09 => "HTTP/0.9",
        axum::http::Version::HTTP_10 => "HTTP/1.0",
        _ => "HTTP/1.1",
    };
    let msg = format!("{} {} {version}", req.method(), uri_to_iri(&target));
    let resp = crate::serve(req).await;
    let code = resp.status().as_u16();
    let msg: String = msg
        .chars()
        .map(|c| match c as u32 {
            0..=0x1f | 0x7f..=0x9f => format!("\\x{:02x}", c as u32),
            0x5c => "\\\\".into(),
            _ => c.to_string(),
        })
        .collect();
    let msg = match code {
        100..=199 => style(&msg, &[1]),
        200 => msg,
        304 => style(&msg, &[36]),
        300..=399 => style(&msg, &[32]),
        404 => style(&msg, &[33]),
        400..=499 => style(&msg, &[1, 31]),
        _ => style(&msg, &[1, 35]),
    };
    let when = chrono::Local::now().format("%d/%b/%Y %H:%M:%S");
    log_line(&format!("127.0.0.1 - - [{when}] \"{msg}\" {code} -"));
    resp
}

/// werkzeug.urls.uri_to_iri for a request target: percent-escapes are decoded as UTF-8, except runs of the ones
/// that must stay quoted (controls, space, %, DEL, and / ? # in the path, & = + # in the query); bytes that are
/// not UTF-8 stay quoted.
fn uri_to_iri(target: &str) -> String {
    let (path, query) = match target.split_once('?') {
        Some((p, q)) => (p, Some(q)),
        None => (target, None),
    };
    let mut out = unquote_part(path, b"/?#");
    if let Some(q) = query {
        out.push('?');
        out.push_str(&unquote_part(q, b"&=+#"));
    }
    out
}

fn unquote_part(s: &str, keep: &[u8]) -> String {
    let b = s.as_bytes();
    let hex = |i: usize| -> Option<u8> {
        let h = std::str::from_utf8(b.get(i + 1..i + 3)?).ok()?;
        u8::from_str_radix(h, 16)
            .ok()
            .filter(|_| h.bytes().all(|c| c.is_ascii_hexdigit()))
    };
    let unsafe_byte = |v: u8| v <= 0x20 || v == 0x25 || v == 0x7f || keep.contains(&v);
    let mut out = String::new();
    let mut pending: Vec<u8> = Vec::new();
    let flush = |pending: &mut Vec<u8>, out: &mut String| {
        let mut rest: &[u8] = pending;
        while !rest.is_empty() {
            match std::str::from_utf8(rest) {
                Ok(t) => {
                    out.push_str(t);
                    break;
                }
                Err(e) => {
                    let good = e.valid_up_to();
                    out.push_str(std::str::from_utf8(&rest[..good]).unwrap_or_default());
                    let bad = e.error_len().unwrap_or(rest.len() - good);
                    for v in &rest[good..good + bad] {
                        out.push_str(&format!("%{v:02X}"));
                    }
                    rest = &rest[good + bad..];
                }
            }
        }
        pending.clear();
    };
    let mut i = 0;
    while i < b.len() {
        match (b[i], hex(i)) {
            (b'%', Some(v)) if unsafe_byte(v) => {
                flush(&mut pending, &mut out);
                out.push_str(&s[i..i + 3]);
                i += 3;
            }
            (b'%', Some(v)) => {
                pending.push(v);
                i += 3;
            }
            (c, _) => {
                pending.push(c);
                i += 1;
            }
        }
    }
    flush(&mut pending, &mut out);
    out
}

fn idle_watch(idle_exit: i128) {
    loop {
        std::thread::sleep(std::time::Duration::from_secs(15));
        let idle_ms = crate::now_ms().saturating_sub(crate::LAST_SEEN.load(Ordering::Relaxed));
        if idle_ms as f64 / 1000.0 > idle_exit as f64 {
            std::process::exit(0);
        }
    }
}

// ------------------------------------------------------------------ app window (Start menu / desktop shortcut)
/// Run the server inside this process (unless one is already running) and show the window; closing the window
/// ends the process, and with it a server started here.
fn desktop_app(port: u16, url: &str) -> i32 {
    quiet_logs(&store::home());
    if !port_busy(port) {
        // make_server binds here, before the window: a port that can't be bound stops Sarsa with Werkzeug's message
        let bound = match bind(port) {
            Ok(b) => b,
            Err(code) => return code,
        };
        std::thread::spawn(move || serve_on(bound, false, false));
    }
    let data = std::env::var("LOCALAPPDATA")
        .ok()
        .filter(|v| !v.is_empty())
        .or_else(|| {
            std::env::var("XDG_DATA_HOME")
                .ok()
                .filter(|v| !v.is_empty())
        })
        .unwrap_or_else(|| py::pjoin(&[&py::expanduser("~"), ".local", "share"]));
    crate::window::run(url, &data)
}

/// Chromium-based browsers that can open a page as an app window (no tabs or address bar).
fn browsers() -> Vec<PathBuf> {
    if cfg!(windows) {
        let roots: Vec<String> = ["PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"]
            .iter()
            .map(|k| std::env::var(k).unwrap_or_default())
            .collect();
        let rel = [
            r"Microsoft\Edge\Application\msedge.exe",
            r"Google\Chrome\Application\chrome.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
        ];
        let mut out = Vec::new();
        for p in rel {
            for r in roots.iter().filter(|r| !r.is_empty()) {
                let full = PathBuf::from(py::pjoin(&[r, p]));
                if full.is_file() {
                    out.push(full);
                }
            }
        }
        out
    } else {
        [
            "microsoft-edge",
            "microsoft-edge-stable",
            "google-chrome",
            "google-chrome-stable",
            "chromium",
            "chromium-browser",
            "brave-browser",
            "brave",
        ]
        .iter()
        .filter_map(|n| crate::videoread::which(n))
        .collect()
    }
}

/// Open Sarsa in its own window, with its own browser profile so it never mixes with your tabs. Falls back to
/// the normal browser when no Chromium-based browser is installed.
pub fn open_window(url: &str) -> bool {
    let found = browsers();
    let Some(browser) = found.first() else {
        return browser_open(url);
    };
    let base = std::env::var("LOCALAPPDATA")
        .ok()
        .filter(|v| !v.is_empty())
        .unwrap_or_else(|| py::pjoin(&[&py::expanduser("~"), ".local", "share"]));
    let profile = py::pjoin(&[&base, "Adobo", "sarsa-window"]);
    let _ = std::fs::create_dir_all(&profile);
    let mut c = Command::new(browser);
    c.arg(format!("--app={url}"))
        .arg(format!("--user-data-dir={profile}"))
        .arg("--no-first-run");
    if cfg!(not(windows)) {
        c.arg("--class=sarsa"); // Linux: the taskbar shows Sarsa's icon, not the browser's
    }
    c.args([
        "--no-default-browser-check",
        "--window-size=1320,900",
        "--disable-sync",
        "--disable-features=msImplicitSignin,msEdgeSignInPromo,SigninInterception",
    ]);
    detach(&mut c);
    let _ = c.spawn();
    true
}

/// DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP on Windows, a new session elsewhere; no standard streams.
fn detach(c: &mut Command) {
    c.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0000_0008 | 0x0000_0200);
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        c.process_group(0);
    }
}

/// webbrowser.open(url): the commands in $BROWSER first (a command line with %s is split like a shell and gets
/// the URL in place of %s; a trailing & runs it in the background), then the system's default handler.
/// Python also tries the browsers it recognises by name; Sarsa's launchers never set those, so they are not
/// listed here.
pub fn browser_open(url: &str) -> bool {
    if let Ok(choices) = std::env::var("BROWSER") {
        let sep = if cfg!(windows) { ';' } else { ':' };
        for cmdline in choices.split(sep).filter(|c| !c.is_empty()) {
            let (argv, background) = if cmdline.contains("%s") {
                let Some(mut parts) = shlex::split(cmdline) else {
                    continue;
                };
                let bg = parts.last().is_some_and(|p| p == "&");
                if bg {
                    parts.pop();
                }
                (parts, bg)
            } else {
                (vec![cmdline.to_string(), "%s".to_string()], false)
            };
            let Some((prog, rest)) = argv.split_first() else {
                continue;
            };
            let mut c = Command::new(prog);
            c.args(rest.iter().map(|a| a.replace("%s", url)));
            if background {
                #[cfg(unix)]
                {
                    use std::os::unix::process::CommandExt;
                    c.process_group(0);
                }
                if let Ok(mut child) = c.spawn() {
                    if matches!(child.try_wait(), Ok(None)) {
                        return true;
                    }
                }
            } else if c.status().is_ok_and(|s| s.success()) {
                return true;
            }
        }
    }
    if cfg!(windows) {
        return crate::workspace::open_uri(url).is_ok();
    }
    // register_X_browsers: xdg-open, then gio, as BackgroundBrowser (opened = still running right after start)
    if !env_set("DISPLAY") && !env_set("WAYLAND_DISPLAY") {
        return false;
    }
    for argv in [&["xdg-open"][..], &["gio", "open", "--"][..]] {
        if crate::videoread::which(argv[0]).is_none() {
            continue;
        }
        let mut c = Command::new(argv[0]);
        c.args(&argv[1..]).arg(url);
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            c.process_group(0);
        }
        if let Ok(mut child) = c.spawn() {
            if matches!(child.try_wait(), Ok(None)) {
                return true;
            }
        }
    }
    false
}

/// Started without a console: send output to <home>/.cache/sarsa.log instead of nowhere.
fn quiet_logs(home: &str) {
    if has_console() {
        return;
    }
    let dir = Path::new(home).join(".cache");
    if std::fs::create_dir_all(&dir).is_err() {
        return;
    }
    if let Ok(f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("sarsa.log"))
    {
        if let Ok(mut log) = LOG.lock() {
            *log = Some(f);
        }
    }
}

#[cfg(windows)]
fn has_console() -> bool {
    use std::os::windows::io::AsRawHandle;
    !std::io::stdout().as_raw_handle().is_null()
}

#[cfg(not(windows))]
fn has_console() -> bool {
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn iri() {
        assert_eq!(
            uri_to_iri("/s/a%20b?q=%C3%A8ry%DF&x=%26"),
            "/s/a%20b?q=èry%DF&x=%26"
        );
        assert_eq!(uri_to_iri("/p%C3%A5th%2Fx"), "/påth%2Fx");
    }
}
