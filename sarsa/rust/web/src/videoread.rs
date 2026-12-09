//! Read a video (YouTube, TikTok, Instagram and Facebook reels) as text for Gisa: title, description and what's said
//! (port of sarsa/videoread.py).
//!
//! What's said comes from the video's own captions when it has them (YouTube nearly always does). Otherwise the audio is
//! transcribed on this computer with whisper.cpp, if it's installed. Nothing is sent anywhere but the video's site.
//! Everything runs as separate programs (ADR-005), found on PATH:
//!
//!   yt-dlp                          reading video links at all
//!   ffmpeg                          audio and frames for the two steps below
//!   whisper-cli (whisper.cpp)       transcribing videos without captions (most reels); needs a ggml model:
//!                                   SARSA_WHISPER_MODEL as a file path, or ggml-<SARSA_WHISPER_MODEL or "small">.bin
//!                                   beside whisper-cli or in a models folder up to two levels above it
//!   tesseract (optional)            reading text shown on screen in short videos (reels that list resources as
//!                                   captions burned into the picture); found on PATH or in its Windows install folder
//!   sarsa.json "video_cookies"      a browser to borrow your log-in from ("firefox", "edge", "chrome"), for Instagram
//!                                   and Facebook videos that only show to signed-in people

use indexmap::IndexMap;
use regex::Regex;
use sarsa_core::py;
use serde_json::Value;
use std::collections::HashMap;
use std::ffi::OsString;
use std::io::{BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use crate::linkread::{unescape, urlparse};

const MAX_TRANSCRIBE_S: f64 = 20.0 * 60.0; // longer videos without captions: title and description only
const MAX_SCREEN_S: f64 = 3.0 * 60.0; // on-screen text is read only in short videos (reels, shorts)
const SCREEN_STEP_S: f64 = 0.5; // how often a frame is read
const MAX_FRAMES: usize = 120; // at most this many frames are read (only frames showing a new caption count)
const VIDEO_FMT: &str = "b[height<=720]/b/bv*[height<=720]/ba/w"; // picture and sound in one small file when the site has it
const AUDIO_FMT: &str = "bestaudio[ext=m4a]/bestaudio/best";
const HOSTS: &[&str] = &[
    "youtube.com",
    "youtu.be",
    "tiktok.com",
    "instagram.com",
    "facebook.com",
    "fb.watch",
];
const TIMEOUT_S: u64 = 30;

macro_rules! re {
    ($p:expr) => {{
        static R: OnceLock<Regex> = OnceLock::new();
        R.get_or_init(|| Regex::new($p).expect("constant regex"))
    }};
}

/// "Follow for more!"
fn call_to_action() -> &'static Regex {
    re!(r"(?i)^\W*(follow|like|subscribe|share|save|comment)\b.{0,40}$")
}

pub fn is_video(url: &str) -> bool {
    let Ok(u) = urlparse(url) else { return false };
    let host = u.hostname().unwrap_or_default().to_lowercase();
    if !HOSTS
        .iter()
        .any(|h| host == *h || host.ends_with(&format!(".{h}")))
    {
        return false;
    }
    let path = u.path.to_lowercase();
    if host.contains("facebook.com") {
        // only video links: reels, watch, videos, shared reels
        return re!(r"/(reel|reels|watch|videos?|share/[rv])\b").is_match(&path)
            || host == "fb.watch";
    }
    if host.contains("instagram.com") {
        return re!(r"/(reel|reels|p|tv)/").is_match(&path);
    }
    true
}

// ------------------------------------------------------------------ captions
fn vtt_text(vtt: &str) -> String {
    let mut out: Vec<String> = Vec::new();
    for line in py::splitlines(vtt) {
        let s = py::strip(&line);
        if s.is_empty()
            || s == "WEBVTT"
            || s.contains("-->")
            || s.chars().all(crate::pycodecs::isdigit)
            || re!(r"^(Kind|Language|NOTE|STYLE)\b").is_match(s)
        {
            continue;
        }
        let s = py::strip(&unescape(&re!(r"<[^>]+>").replace_all(s, ""))).to_string();
        // auto captions repeat each line as it scrolls
        if !s.is_empty() && out.last() != Some(&s) {
            out.push(s);
        }
    }
    out.join(" ")
}

/// re.sub(r"\s+", " ", s) with Python's idea of whitespace.
fn collapse_space(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut in_space = false;
    for c in s.chars() {
        if py::is_space(c) {
            if !in_space {
                out.push(' ');
            }
            in_space = true;
        } else {
            out.push(c);
            in_space = false;
        }
    }
    out
}

fn json3_text(raw: &str) -> String {
    let Ok(Value::Object(doc)) = serde_json::from_str::<Value>(raw) else {
        return String::new();
    };
    let events = doc
        .get("events")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let parts: Vec<String> = events
        .iter()
        .map(|e| {
            e.get("segs")
                .and_then(Value::as_array)
                .map(|segs| {
                    segs.iter()
                        .filter_map(|s| s.get("utf8").and_then(Value::as_str))
                        .collect::<String>()
                })
                .unwrap_or_default()
        })
        .filter(|p| !py::strip(p).is_empty())
        .collect();
    py::strip(&collapse_space(&parts.join(" "))).to_string()
}

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64() != Some(0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// info.get(key) or "" for a text field.
fn text<'a>(info: &'a Value, key: &str) -> &'a str {
    info.get(key).and_then(Value::as_str).unwrap_or("")
}

/// The best caption track: made by people before automatic, the video's own language before translations.
fn pick_track(info: &Value) -> Option<(Option<String>, Value)> {
    let lang = text(info, "language")
        .split('-')
        .next()
        .unwrap_or("")
        .to_string();
    for kind in ["subtitles", "automatic_captions"] {
        let Some(all) = info.get(kind).and_then(Value::as_object) else {
            continue;
        };
        let tracks: IndexMap<&String, &Value> = all
            .iter()
            .filter(|(k, v)| truthy(v) && *k != "live_chat")
            .collect();
        if tracks.is_empty() {
            continue;
        }
        let key = tracks
            .keys()
            .find(|k| k.ends_with("-orig"))
            .or_else(|| tracks.keys().find(|k| ***k == lang))
            .or_else(|| tracks.keys().find(|k| k.split('-').next() == Some("en")))
            .or_else(|| tracks.keys().next())
            .copied()?;
        let mut fmts: IndexMap<Option<String>, &Value> = IndexMap::new();
        for f in tracks[key]
            .as_array()
            .map(Vec::as_slice)
            .unwrap_or_default()
        {
            if f.get("url").is_some_and(truthy) {
                fmts.insert(f.get("ext").and_then(Value::as_str).map(str::to_string), f);
            }
        }
        for ext in ["json3", "vtt", "srv3"] {
            if let Some(f) = fmts.get(&Some(ext.to_string())) {
                return Some((Some(ext.to_string()), (*f).clone()));
            }
        }
        if let Some((ext, f)) = fmts.into_iter().next() {
            return Some((ext, f.clone()));
        }
    }
    None
}

/// The picked track, fetched with the headers yt-dlp would send.
/// The track's text. `jar` is the cookie file yt-dlp wrote from the browser, so a track behind a log-in is fetched
/// with the cookies ydl.urlopen would send.
fn captions(info: &Value, jar: Option<&Path>) -> String {
    let Some((ext, fmt)) = pick_track(info) else {
        return String::new();
    };
    let Some(url) = fmt.get("url").and_then(Value::as_str) else {
        return String::new();
    };
    let t = Duration::from_secs(TIMEOUT_S);
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(t)
        .timeout_read(t)
        .timeout_write(t)
        .build();
    let mut req = agent.get(url);
    for headers in [info.get("http_headers"), fmt.get("http_headers")]
        .into_iter()
        .flatten()
    {
        for (k, v) in headers.as_object().into_iter().flatten() {
            if let Some(v) = v.as_str() {
                req = req.set(k, v);
            }
        }
    }
    if let Some(cookie) = jar.and_then(|j| cookie_header(j, url)) {
        req = req.set("Cookie", &cookie);
    }
    let Ok(resp) = req.call() else {
        return String::new();
    };
    let mut body = Vec::new();
    if resp.into_reader().read_to_end(&mut body).is_err() {
        return String::new();
    }
    let raw = String::from_utf8_lossy(&body);
    if ext.as_deref() == Some("json3") {
        json3_text(&raw)
    } else {
        vtt_text(&raw)
    }
}

// ------------------------------------------------------------------ programs
/// shutil.which: the current folder first on Windows, then PATH, with PATHEXT's extensions on Windows.
pub(crate) fn which(name: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH").unwrap_or_default();
    let mut dirs: Vec<PathBuf> = Vec::new();
    if cfg!(windows) {
        dirs.push(PathBuf::from("."));
    }
    dirs.extend(std::env::split_paths(&path).filter(|d| !d.as_os_str().is_empty()));
    let exts: Vec<String> = if cfg!(windows) {
        std::env::var("PATHEXT")
            .unwrap_or_else(|_| ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.WS;.MSC".into())
            .split(';')
            .filter(|e| !e.is_empty())
            .map(str::to_string)
            .collect()
    } else {
        vec![String::new()]
    };
    for d in dirs {
        for e in &exts {
            let p = d.join(format!("{name}{e}"));
            if is_executable(&p) {
                return Some(p);
            }
        }
    }
    None
}

#[cfg(unix)]
fn is_executable(p: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    p.metadata()
        .is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}

#[cfg(not(unix))]
fn is_executable(p: &Path) -> bool {
    p.is_file()
}

fn command(exe: &Path) -> Command {
    let mut c = Command::new(exe);
    c.stdin(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    c
}

struct Output {
    status: ExitStatus,
    stdout: Vec<u8>,
    stderr: Vec<u8>,
}

/// Runs to the end (or kills it after `timeout`: None then), reading both pipes as it goes.
fn output(mut cmd: Command, timeout: Option<Duration>) -> Option<Output> {
    let mut child = cmd
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .ok()?;
    let reader = |pipe: Option<Box<dyn Read + Send>>| {
        std::thread::spawn(move || {
            let mut buf = Vec::new();
            if let Some(mut p) = pipe {
                let _ = p.read_to_end(&mut buf);
            }
            buf
        })
    };
    let out = reader(
        child
            .stdout
            .take()
            .map(|p| Box::new(p) as Box<dyn Read + Send>),
    );
    let err = reader(
        child
            .stderr
            .take()
            .map(|p| Box::new(p) as Box<dyn Read + Send>),
    );
    let status = match timeout {
        None => child.wait().ok(),
        Some(t) => wait_until(&mut child, Instant::now() + t),
    };
    let stdout = out.join().unwrap_or_default();
    let stderr = err.join().unwrap_or_default();
    status.map(|status| Output {
        status,
        stdout,
        stderr,
    })
}

fn wait_until(child: &mut Child, deadline: Instant) -> Option<ExitStatus> {
    loop {
        match child.try_wait() {
            Ok(Some(st)) => return Some(st),
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(20)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return None;
            }
        }
    }
}

/// tempfile.TemporaryDirectory: removed when dropped.
struct TempDir(PathBuf);

impl TempDir {
    fn new(prefix: &str) -> Option<TempDir> {
        static N: AtomicUsize = AtomicUsize::new(0);
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map_or(0, |d| d.as_nanos());
        for _ in 0..100 {
            let n = N.fetch_add(1, Ordering::Relaxed);
            let p =
                std::env::temp_dir().join(format!("{prefix}{:x}{nanos:x}{n}", std::process::id()));
            if std::fs::create_dir(&p).is_ok() {
                return Some(TempDir(p));
            }
        }
        None
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// The first file in `dir` whose name starts with `prefix`.
fn first_file(dir: &Path, prefix: &str) -> Option<PathBuf> {
    std::fs::read_dir(dir)
        .ok()?
        .flatten()
        .find(|e| e.file_name().to_string_lossy().starts_with(prefix))
        .map(|e| e.path())
}

/// The Cookie header http.cookiejar would send to `url` from a Netscape cookie file: matching domain (a domain
/// cookie also covers subdomains), path prefix, https for secure ones, not expired; longest paths first.
fn cookie_header(jar: &Path, url: &str) -> Option<String> {
    let text = std::fs::read_to_string(jar).ok()?;
    let u = urlparse(url).ok()?;
    let host = u.hostname().unwrap_or_default().to_lowercase();
    let path = if u.path.is_empty() {
        "/".to_string()
    } else {
        u.path.clone()
    };
    let https = u.scheme.eq_ignore_ascii_case("https");
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let mut found: Vec<(usize, String)> = Vec::new();
    for line in text.lines() {
        // "#HttpOnly_" marks an HttpOnly cookie; any other "#" line is a comment
        let line = line.strip_prefix("#HttpOnly_").unwrap_or(line);
        if line.starts_with('#') || line.trim().is_empty() {
            continue;
        }
        let f: Vec<&str> = line.split('\t').collect();
        let [domain, _, cpath, secure, expires, name, value] = f[..] else {
            continue;
        };
        let domain = domain.to_lowercase();
        let domain_ok = match domain.strip_prefix('.') {
            Some(d) => host == d || host.ends_with(&format!(".{d}")),
            None => host == domain,
        };
        let expired = expires.parse::<u64>().is_ok_and(|e| e != 0 && e < now);
        if domain_ok && path.starts_with(cpath) && (secure != "TRUE" || https) && !expired {
            let pair = if name.is_empty() {
                value.to_string()
            } else {
                format!("{name}={value}")
            };
            found.push((cpath.len(), pair));
        }
    }
    found.sort_by_key(|(len, _)| std::cmp::Reverse(*len));
    (!found.is_empty()).then(|| {
        found
            .into_iter()
            .map(|(_, c)| c)
            .collect::<Vec<_>>()
            .join("; ")
    })
}

// ------------------------------------------------------------------ speech to text
/// whisper.cpp's program and model, and ffmpeg to decode the sound for it.
fn whisper() -> Option<(PathBuf, PathBuf, PathBuf)> {
    let exe = which("whisper-cli").or_else(|| which("main"))?;
    let ffmpeg = which("ffmpeg")?;
    let name = std::env::var("SARSA_WHISPER_MODEL").unwrap_or_else(|_| "small".into());
    if Path::new(&name).is_file() {
        return Some((exe, PathBuf::from(name), ffmpeg));
    }
    let file = format!("ggml-{name}.bin");
    let dir = exe.parent().map(Path::to_path_buf).unwrap_or_default();
    let mut places = vec![dir.clone(), dir.join("models")];
    if let Some(up) = dir.parent() {
        places.push(up.join("models"));
        if let Some(up2) = up.parent() {
            places.push(up2.join("models"));
        }
    }
    let model = places
        .into_iter()
        .map(|d| d.join(&file))
        .find(|p| p.is_file())?;
    Some((exe, model, ffmpeg))
}

/// whisper.cpp's Silero VAD model (ggml-silero-*.bin), looked for beside the speech model.
fn silero_model(model: &Path) -> Option<PathBuf> {
    let mut found: Vec<PathBuf> = std::fs::read_dir(model.parent()?)
        .ok()?
        .flatten()
        .map(|e| e.path())
        .filter(|p| {
            p.file_name()
                .and_then(|n| n.to_str())
                .is_some_and(|n| n.starts_with("ggml-silero") && n.ends_with(".bin"))
        })
        .collect();
    found.sort();
    found.pop()
}

fn has_whisper() -> bool {
    whisper().is_some()
}

fn speech(path: Option<&Path>) -> String {
    let (Some(path), Some((exe, model, ffmpeg))) = (path, whisper()) else {
        return String::new();
    };
    let Some(tmp) = TempDir::new("sarsa-speech-") else {
        return String::new();
    };
    // 16 kHz mono 16-bit samples, what whisper.cpp reads
    let wav = tmp.path().join("speech.wav");
    let mut c = command(&ffmpeg);
    c.args(["-nostdin", "-v", "error", "-y", "-i"]).arg(path);
    c.args(["-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"])
        .arg(&wav);
    match output(c, None) {
        Some(o) if o.status.success() && wav.is_file() => {}
        _ => return String::new(),
    }
    let base = tmp.path().join("speech");
    let run = |vad: Option<&Path>| {
        let mut c = command(&exe);
        c.arg("-m").arg(&model).arg("-f").arg(&wav);
        c.args(["-l", "auto", "-nt", "-np", "-otxt", "-of"])
            .arg(&base);
        if let Some(v) = vad {
            // faster-whisper's vad_filter=True: Silero VAD with its default VadOptions
            c.arg("--vad").arg("-vm").arg(v);
            c.args(["-vt", "0.5", "-vspd", "0", "-vsd", "2000", "-vp", "400"]);
        }
        output(c, None)
    };
    let vad = silero_model(&model);
    let done = match vad.as_deref().map(|v| run(Some(v))) {
        Some(Some(o)) if o.status.success() => Some(o),
        // no VAD model, or a whisper-cli too old for --vad: transcribe the whole sound
        _ => run(None),
    };
    if done.is_none() {
        return String::new();
    }
    let Ok(said) = std::fs::read(base.with_extension("txt")) else {
        return String::new();
    };
    let lines: Vec<String> = py::splitlines(&String::from_utf8_lossy(&said))
        .iter()
        .map(|l| py::strip(l).to_string())
        .collect();
    py::strip(&lines.join(" ")).to_string()
}

// ------------------------------------------------------------------ text shown on screen
fn tesseract() -> Option<PathBuf> {
    if let Some(found) = which("tesseract") {
        return Some(found);
    }
    let program_files =
        std::env::var("ProgramFiles").unwrap_or_else(|_| r"C:\Program Files".into());
    let local = std::env::var("LOCALAPPDATA").unwrap_or_default();
    for base in [program_files, local] {
        if base.is_empty() {
            continue;
        }
        let exe = Path::new(&base).join("Tesseract-OCR").join("tesseract.exe");
        if exe.is_file() {
            return Some(exe);
        }
    }
    None
}

/// difflib.SequenceMatcher(None, a, b).ratio(), autojunk included.
fn ratio(a: &[u8], b: &[u8]) -> f64 {
    let (la, lb) = (a.len(), b.len());
    if la + lb == 0 {
        return 1.0;
    }
    let mut b2j: HashMap<u8, Vec<usize>> = HashMap::new();
    for (j, &c) in b.iter().enumerate() {
        b2j.entry(c).or_default().push(j);
    }
    if lb >= 200 {
        let ntest = lb / 100 + 1;
        b2j.retain(|_, v| v.len() <= ntest);
    }
    let longest = |alo: usize, ahi: usize, blo: usize, bhi: usize| -> (usize, usize, usize) {
        let (mut besti, mut bestj, mut bestsize) = (alo, blo, 0);
        let mut j2len: HashMap<usize, usize> = HashMap::new();
        for (i, c) in a.iter().enumerate().take(ahi).skip(alo) {
            let mut next: HashMap<usize, usize> = HashMap::new();
            for &j in b2j.get(c).map(Vec::as_slice).unwrap_or_default() {
                if j < blo {
                    continue;
                }
                if j >= bhi {
                    break;
                }
                let k = j
                    .checked_sub(1)
                    .and_then(|p| j2len.get(&p))
                    .copied()
                    .unwrap_or(0)
                    + 1;
                next.insert(j, k);
                if k > bestsize {
                    (besti, bestj, bestsize) = (i + 1 - k, j + 1 - k, k);
                }
            }
            j2len = next;
        }
        while besti > alo && bestj > blo && a[besti - 1] == b[bestj - 1] {
            besti -= 1;
            bestj -= 1;
            bestsize += 1;
        }
        while besti + bestsize < ahi
            && bestj + bestsize < bhi
            && a[besti + bestsize] == b[bestj + bestsize]
        {
            bestsize += 1;
        }
        (besti, bestj, bestsize)
    };
    let mut matched = 0;
    let mut queue = vec![(0, la, 0, lb)];
    while let Some((alo, ahi, blo, bhi)) = queue.pop() {
        let (i, j, k) = longest(alo, ahi, blo, bhi);
        if k > 0 {
            matched += k;
            if alo < i && blo < j {
                queue.push((alo, i, blo, j));
            }
            if i + k < ahi && j + k < bhi {
                queue.push((i + k, ahi, j + k, bhi));
            }
        }
    }
    2.0 * matched as f64 / (la + lb) as f64
}

/// One caption per frame, in order, from the readable lines each frame shows: a line the video already showed
/// (OCR reads the same caption slightly differently on each frame) is left out, and so are OCR crumbs.
fn keep_lines(frames: &[Vec<String>]) -> Vec<String> {
    let mut out = Vec::new();
    let mut seen: Vec<String> = Vec::new();
    for lines in frames {
        let mut new = Vec::new();
        for line in lines {
            let words: Vec<&str> = line
                .split(py::is_space)
                .filter(|w| {
                    !w.is_empty() && w.chars().filter(|c| crate::pycodecs::isalnum(*c)).count() >= 2
                })
                .collect();
            if !words
                .iter()
                .any(|w| w.chars().filter(|c| crate::pycodecs::isalpha(*c)).count() >= 3)
                || (words.len() < 2 && words[0].chars().count() < 5)
            {
                continue;
            }
            let text = words.join(" ");
            let key: String = text
                .to_lowercase()
                .chars()
                .filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
                .collect();
            let similar = seen[seen.len().saturating_sub(12)..].iter().any(|k| {
                let (lo, hi) = (key.len().min(k.len()), key.len().max(k.len()));
                hi > 0 && lo as f64 / hi as f64 > 0.7 && ratio(key.as_bytes(), k.as_bytes()) > 0.75
            });
            if similar {
                continue;
            }
            seen.push(key);
            new.push(text);
        }
        let caption = new.join(" ");
        if !new.is_empty() && !call_to_action().is_match(&caption) {
            out.push(caption);
        }
    }
    out
}

/// One P6 frame from ffmpeg's image2pipe: (width, height, rgb24 pixels). None at the end of the stream.
fn read_ppm(r: &mut impl BufRead) -> Option<(usize, usize, Vec<u8>)> {
    fn token(r: &mut impl BufRead) -> Option<String> {
        let mut t = String::new();
        let mut byte = [0u8; 1];
        loop {
            r.read_exact(&mut byte).ok()?;
            let c = byte[0] as char;
            if c.is_ascii_whitespace() {
                if !t.is_empty() {
                    return Some(t);
                }
            } else {
                t.push(c);
            }
        }
    }
    if token(r)? != "P6" {
        return None;
    }
    let w: usize = token(r)?.parse().ok()?;
    let h: usize = token(r)?.parse().ok()?;
    let max: usize = token(r)?.parse().ok()?;
    if max > 255 {
        return None;
    }
    let mut px = vec![0u8; w.checked_mul(h)?.checked_mul(3)?];
    r.read_exact(&mut px).ok()?;
    Some((w, h, px))
}

/// Text burned into the picture (captions, titles, lists), read from a frame every SCREEN_STEP_S seconds.
/// Only light text is kept (white or yellow, the usual caption colours): it's made black on white for Tesseract.
fn screen_text(path: &Path) -> String {
    let (Some(exe), Some(ffmpeg)) = (tesseract(), which("ffmpeg")) else {
        return String::new();
    };
    let Some(frames) = read_frames(&exe, &ffmpeg, path) else {
        return String::new();
    };
    keep_lines(&frames)
        .iter()
        .enumerate()
        .map(|(i, c)| format!("{}. {c}", i + 1))
        .collect::<Vec<_>>()
        .join("\n")
}

fn read_frames(exe: &Path, ffmpeg: &Path, path: &Path) -> Option<Vec<Vec<String>>> {
    let tmp = TempDir::new("sarsa-frames-")?;
    // a frame every SCREEN_STEP_S seconds of its own timestamps, as decoded (no rotation applied)
    let select = format!(
        "select='gte(t,0)*(isnan(prev_selected_t)+gte(t-prev_selected_t,{SCREEN_STEP_S}))',format=rgb24"
    );
    let mut c = command(ffmpeg);
    c.args(["-nostdin", "-v", "error", "-noautorotate", "-copyts", "-i"])
        .arg(path);
    c.args([
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        &select,
        "-fps_mode",
        "passthrough",
    ]);
    c.args(["-f", "image2pipe", "-c:v", "ppm", "-pix_fmt", "rgb24", "-"]);
    let mut child = c
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let mut pngs: Vec<PathBuf> = Vec::new();
    let mut prev: Option<(usize, usize, Vec<bool>)> = None;
    let mut stopped = false;
    let mut failed = false;
    if let Some(stdout) = child.stdout.take() {
        let mut r = BufReader::with_capacity(1 << 20, stdout);
        while let Some((w, h, px)) = read_ppm(&mut r) {
            if pngs.len() >= MAX_FRAMES {
                stopped = true;
                break;
            }
            let mask: Vec<bool> = px
                .as_chunks::<3>()
                .0
                .iter()
                .map(|p| p[0] > 215 && p[1] > 215)
                .collect();
            if mask.iter().filter(|m| **m).count() < 150 {
                continue; // no light text
            }
            if let Some((pw, ph, pm)) = &prev {
                if (*pw, *ph) != (w, h) {
                    failed = true; // numpy can't compare masks of two sizes
                    break;
                }
                let changed = mask.iter().zip(pm).filter(|(a, b)| a != b).count();
                if (changed as f64) / (mask.len() as f64) < 0.004 {
                    continue; // the same caption as before
                }
            }
            let rows: Vec<usize> = (0..h)
                .filter(|y| mask[y * w..(y + 1) * w].iter().any(|m| *m))
                .collect();
            let cols: Vec<usize> = (0..w).filter(|x| (0..h).any(|y| mask[y * w + x])).collect();
            let (Some(&r0), Some(&r1), Some(&c0), Some(&c1)) =
                (rows.first(), rows.last(), cols.first(), cols.last())
            else {
                continue;
            };
            let (y0, y1, x0, x1) = (
                r0.saturating_sub(12),
                (r1 + 13).min(h),
                c0.saturating_sub(12),
                (c1 + 13).min(w),
            );
            let mut pgm = format!("P5\n{} {}\n255\n", x1 - x0, y1 - y0).into_bytes();
            for y in y0..y1 {
                pgm.extend(
                    mask[y * w + x0..y * w + x1]
                        .iter()
                        .map(|m| if *m { 0u8 } else { 255u8 }),
                );
            }
            let file = tmp.path().join(format!("f{:03}.pgm", pngs.len()));
            if std::fs::write(&file, pgm).is_err() {
                failed = true;
                break;
            }
            pngs.push(file);
            prev = Some((w, h, mask));
        }
    }
    if stopped || failed {
        let _ = child.kill();
    }
    let status = child.wait().ok()?;
    if failed || (!stopped && !status.success()) {
        return None;
    }
    // Tesseract runs as separate programs, side by side
    let cpus = std::thread::available_parallelism().map_or(2, |n| n.get());
    let workers = (cpus / 2).clamp(1, 4);
    let next = AtomicUsize::new(0);
    let results: Mutex<Vec<Option<Vec<String>>>> = Mutex::new(vec![None; pngs.len()]);
    let ok = std::sync::atomic::AtomicBool::new(true);
    std::thread::scope(|s| {
        for _ in 0..workers {
            s.spawn(|| loop {
                let i = next.fetch_add(1, Ordering::SeqCst);
                if i >= pngs.len() || !ok.load(Ordering::SeqCst) {
                    break;
                }
                let mut c = command(exe);
                c.arg(&pngs[i]).args(["-", "--psm", "6"]);
                match output(c, Some(Duration::from_secs(30))) {
                    Some(o) => {
                        let lines = py::splitlines(&String::from_utf8_lossy(&o.stdout));
                        if let Ok(mut r) = results.lock() {
                            r[i] = Some(lines);
                        }
                    }
                    None => ok.store(false, Ordering::SeqCst),
                }
            });
        }
    });
    if !ok.load(Ordering::SeqCst) {
        return None;
    }
    results.into_inner().ok()?.into_iter().collect()
}

// ------------------------------------------------------------------ the whole video
/// yt-dlp's options as the Python module set them.
fn ytdlp(exe: &Path, cookies: &str) -> Command {
    let mut c = command(exe);
    c.args([
        "--ignore-config",
        "--quiet",
        "--no-warnings",
        "--no-progress",
        "--no-playlist",
    ]);
    c.args(["--socket-timeout", &TIMEOUT_S.to_string()]);
    if !cookies.is_empty() {
        c.args(["--cookies-from-browser", &py::strip(cookies).to_lowercase()]);
    }
    c
}

/// The format already picked while reading the video's details, without asking the site again.
fn download_picked(exe: &Path, cookies: &str, info_json: &Path, tmp: &Path) -> Option<PathBuf> {
    let mut c = ytdlp(exe, cookies);
    c.args(["-f", VIDEO_FMT, "-o"])
        .arg(tmp.join("media.%(ext)s"));
    c.arg("--load-info-json").arg(info_json);
    match output(c, None) {
        Some(o) if o.status.success() => first_file(tmp, "media."),
        _ => None,
    }
}

/// The audio alone, for long videos and those whose picture came without sound.
fn download_audio(exe: &Path, cookies: &str, url: &str, tmp: &Path) -> Option<PathBuf> {
    let mut c = ytdlp(exe, cookies);
    c.args(["-f", AUDIO_FMT, "-o"])
        .arg(tmp.join("audio.%(ext)s"));
    c.args([OsString::from("--"), OsString::from(url)]);
    match output(c, None) {
        Some(o) if o.status.success() => first_file(tmp, "audio."),
        _ => None,
    }
}

/// Facebook titles look like "80K views · 1.1K reactions | <the whole caption> | <page>": keep the caption's start.
fn clean_title(title: &str, uploader: &str, desc: &str) -> String {
    let mut t =
        re!(r"(?i)^\s*[\d.,]+\s*[KMB]?\s+views?\s*·\s*[\d.,]+\s*[KMB]?\s+reactions?\s*\|\s*")
            .replacen(py::strip(title), 1, "")
            .into_owned();
    if !uploader.is_empty() && t.ends_with(&format!("| {uploader}")) {
        t.truncate(t.len() - uploader.len() - 2);
        t = t.trim_end_matches([' ', '|']).to_string();
    }
    if t.chars().count() > 90 {
        // re.split(r"(?<=[.!?])\s", t, maxsplit=1)[0]
        let mut first = t.as_str();
        let mut last = None;
        for (i, c) in t.char_indices() {
            if py::is_space(c) && matches!(last, Some('.' | '!' | '?')) {
                first = &t[..i];
                break;
            }
            last = Some(c);
        }
        t = if first.chars().count() <= 90 {
            first.to_string()
        } else {
            let head: String = t.chars().take(87).collect();
            let cut = head
                .rsplit_once(' ')
                .map_or(head.as_str(), |(a, _)| a)
                .to_string();
            cut + "…"
        };
    }
    let t = py::strip(&t);
    if !t.is_empty() {
        t.to_string()
    } else {
        desc.chars().take(80).collect()
    }
}

/// (title, text) of a video. Err holds a message you can show.
pub fn fetch(url: &str, cookies: &str) -> Result<(String, String), String> {
    let Some(exe) = which("yt-dlp") else {
        return Err(
            "Reading videos needs yt-dlp. Install it with:  pip install yt-dlp  \
                    (and faster-whisper for reels without captions), then restart Sarsa."
                .into(),
        );
    };
    let failed = |msg: &str| -> String {
        let msg = re!(r"\x1b\[[0-9;]*m").replace_all(msg, "");
        let host = urlparse(url)
            .ok()
            .and_then(|u| u.hostname())
            .unwrap_or_default();
        if (cookies.is_empty() && ["instagram", "facebook"].iter().any(|h| host.contains(h)))
            || re!(r"(?i)log ?in|cookies").is_match(&msg)
        {
            return "That video needs you to be signed in. In Settings, pick the browser you're signed in \
                    with (Firefox works best), or paste what the video says instead."
                .into();
        }
        "Couldn't read that video. Check the link, or paste what it says instead.".into()
    };
    let tmp = TempDir::new("sarsa-media-").ok_or_else(|| failed(""))?;

    // the details, with a small file with picture and sound picked in case it's needed
    let mut c = ytdlp(&exe, cookies);
    c.args(["-f", VIDEO_FMT, "-o"])
        .arg(tmp.path().join("media.%(ext)s"));
    // with a browser to borrow the log-in from, yt-dlp also writes the cookies it loaded, for the captions request
    let jar = (!cookies.is_empty()).then(|| tmp.path().join("cookies.txt"));
    if let Some(j) = &jar {
        c.arg("--cookies").arg(j);
    }
    c.args([
        OsString::from("--dump-single-json"),
        OsString::from("--"),
        OsString::from(url),
    ]);
    let out = output(c, None).ok_or_else(|| failed(""))?;
    let stderr = String::from_utf8_lossy(&out.stderr).into_owned();
    if !out.status.success() {
        return Err(failed(&stderr));
    }
    let mut info: Value = serde_json::from_slice(&out.stdout).map_err(|_| failed(&stderr))?;
    if info.get("entries").is_some_and(truthy) {
        let first = info
            .get("entries")
            .and_then(Value::as_array)
            .and_then(|e| e.first())
            .cloned();
        if let Some(first) = first.filter(truthy) {
            info = first;
        }
    }
    if !info.is_object() {
        return Err(failed(&stderr));
    }
    let mut said = captions(&info, jar.as_deref().filter(|j| j.is_file()));
    let duration = info.get("duration").and_then(Value::as_f64).unwrap_or(0.0);
    let speech_wanted =
        said.is_empty() && (duration == 0.0 || duration <= MAX_TRANSCRIBE_S) && has_whisper();
    let screen = duration != 0.0 && duration <= MAX_SCREEN_S && tesseract().is_some();
    let has_sound = info.get("acodec").and_then(Value::as_str) != Some("none");
    // a short video is downloaded once: its picture for the screen text, its sound for the speech
    let short = duration != 0.0 && duration <= MAX_SCREEN_S;
    let media = if screen || (speech_wanted && has_sound && short) {
        let info_json = tmp.path().join("info.json");
        std::fs::write(&info_json, info.to_string())
            .ok()
            .and_then(|_| download_picked(&exe, cookies, &info_json, tmp.path()))
    } else {
        None
    };

    let mut source = "captions";
    let shown = match (&media, screen) {
        (Some(m), true) => screen_text(m),
        _ => String::new(),
    };
    if speech_wanted {
        let mut heard = match (&media, has_sound) {
            (Some(m), true) => speech(Some(m)),
            _ => String::new(),
        };
        if !(media.is_some() && has_sound) {
            // long, or the picture came without sound: the sound alone
            heard = speech(download_audio(&exe, cookies, url, tmp.path()).as_deref());
        }
        if !heard.is_empty() {
            said = heard;
            source = "transcribed here";
        }
    }
    drop(tmp);

    let desc = py::strip(text(&info, "description")).to_string();
    let title = clean_title(text(&info, "title"), text(&info, "uploader"), &desc);
    if said.is_empty()
        && shown.is_empty()
        && format!("{title} {desc}")
            .split(py::is_space)
            .filter(|w| !w.is_empty())
            .count()
            < 15
    {
        return Err("That video has no captions and nothing much in its description. Install faster-whisper \
                    (pip install faster-whisper) so Sarsa can transcribe it, or paste what it says."
            .into());
    }
    let who = Some(text(&info, "uploader"))
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| text(&info, "channel"));
    let mut parts = vec![
        format!("# Video: {title}")
            + &if who.is_empty() {
                String::new()
            } else {
                format!(" (by {who})")
            },
        String::new(),
    ];
    if !desc.is_empty() {
        parts.extend(["## Description".into(), desc.clone(), String::new()]);
    }
    if !shown.is_empty() {
        parts.extend([
            "## Captions shown on screen, in order (read from the picture, may have small errors)"
                .into(),
            shown,
            String::new(),
        ]);
    }
    if !said.is_empty() {
        parts.extend([format!("## What the video says ({source})"), said]);
    } else if duration > MAX_TRANSCRIBE_S {
        parts.push("(Long video without captions: only the description was read.)".into());
    }
    Ok((title, parts.join("\n")))
}

#[cfg(test)]
mod tests {
    use super::*;

    // Expected values come from running sarsa/videoread.py on the same input.
    #[test]
    fn video_links() {
        let urls = [
            "https://www.youtube.com/watch?v=x",
            "https://youtu.be/abc",
            "https://m.facebook.com/reel/123",
            "https://www.facebook.com/groups/abc",
            "https://fb.watch/xyz",
            "https://www.instagram.com/p/abc/",
            "https://www.instagram.com/someone/",
            "https://notyoutube.com/watch",
            "https://WWW.TikTok.com/@a/video/1",
            "https://www.facebook.com/share/r/abc/",
            "https://www.facebook.com/videos",
            "https://www.facebook.com/videosx",
        ];
        let want = [
            true, true, true, false, true, true, false, false, true, true, true, false,
        ];
        let got: Vec<bool> = urls.iter().map(|u| is_video(u)).collect();
        assert_eq!(got, want);
    }

    #[test]
    fn vtt_captions() {
        let vtt = "WEBVTT\nKind: captions\nLanguage: en\n\n1\n00:00:00.000 --> 00:00:01.000 align:start\n\
                   <c>Hello</c> <00:00:00.500>world &amp; you\n\n00:00:01.000 --> 00:00:02.000\nHello world &amp; you\n\
                   NOTE this\nNext line\n\n2\n00:00:02.000 --> 00:00:03.000\nNext line\n";
        assert_eq!(vtt_text(vtt), "Hello world & you Next line");
    }

    #[test]
    fn json3_captions() {
        let raw = r#"{"events":[{"segs":[{"utf8":"Hi "},{"utf8":"there"}]},{"segs":[{"utf8":"\n"}]},{"tStartMs":1},{"segs":[{"utf8":"  bye\n now "}]}]}"#;
        assert_eq!(json3_text(raw), "Hi there bye now");
        assert_eq!(json3_text("[1]"), "");
        assert_eq!(json3_text("nope"), "");
    }

    #[test]
    fn titles() {
        let t = "80K views \u{b7} 1.1K reactions | This is the caption. It goes on and on and on and on and on and on \
                 and on and on and on and on | Page";
        assert_eq!(clean_title(t, "Page", "d"), "This is the caption.");
        let long = format!("{} {}", "A".repeat(50), "b".repeat(50));
        assert_eq!(
            clean_title(&long, "", ""),
            format!("{}\u{2026}", "A".repeat(50))
        );
        assert_eq!(clean_title("  ", "", "desc here"), "desc here");
    }

    #[test]
    fn screen_lines() {
        let frames: Vec<Vec<String>> = [
            vec!["Learn Python today", "xx"],
            vec!["Learn Pyth0n today!", "Second caption here"],
            vec!["Follow for more tips"],
            vec!["ok"],
            vec!["Third one is here"],
        ]
        .iter()
        .map(|f| f.iter().map(|s| s.to_string()).collect())
        .collect();
        assert_eq!(
            keep_lines(&frames),
            [
                "Learn Python today",
                "Second caption here",
                "Third one is here"
            ]
        );
    }

    #[test]
    fn sequence_ratio() {
        // difflib.SequenceMatcher(None, a, b).ratio()
        assert!((ratio(b"learnpythontoday", b"learnpyth0ntoday") - 0.9375).abs() < 1e-12);
        assert!((ratio(b"abcd", b"bcda") - 0.75).abs() < 1e-12);
        assert_eq!(ratio(b"", b""), 1.0);
    }
}
