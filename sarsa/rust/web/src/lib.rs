//! Sarsa's web app in Rust (port of sarsa/server.py): the same routes, pages and actions, rendering the original
//! Jinja templates, on the same Sarsa home.

pub mod actions;
pub mod ai;
pub mod gitsrc;
pub mod http;
pub mod jinja;
pub mod launcher;
pub mod linkread;
pub mod links;
pub mod md;
pub mod pages;
pub mod pycodecs;
pub mod pytables;
pub mod state;
pub mod sync;
pub mod videoread;
pub mod window;
pub mod workspace;

use http::{Req, Resp};
use std::cell::OnceCell;
use std::path::PathBuf;

/// The sarsa project folder (the one holding the `sarsa` package with its templates and static files).
/// SARSA_DIR overrides; otherwise the folder this crate was built from.
pub fn sarsa_dir() -> PathBuf {
    match std::env::var_os("SARSA_DIR") {
        Some(d) if !d.is_empty() => PathBuf::from(d),
        _ => sarsa_core::py::normpath(&PathBuf::from(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../.."
        ))),
    }
}

/// Werkzeug's routing table: (method, pattern). `<x>` matches one path segment, `<path:x>` the rest.
const ROUTES: &[(&str, &str)] = &[
    ("GET", "/alive"),
    ("GET", "/"),
    ("GET", "/skills"),
    ("POST", "/skills/new"),
    ("GET", "/s/<slug>"),
    ("POST", "/s/<slug>/lesson/<lid>"),
    ("POST", "/s/<slug>/settings"),
    ("POST", "/s/<slug>/archive"),
    ("POST", "/s/<slug>/pin"),
    ("POST", "/log"),
    ("POST", "/checkin"),
    ("POST", "/undo/<eid>"),
    ("POST", "/s/<slug>/curriculum/draft"),
    ("POST", "/s/<slug>/curriculum"),
    ("POST", "/s/<slug>/curriculum/edit"),
    ("POST", "/s/<slug>/quiz"),
    ("POST", "/s/<slug>/quiz/grade"),
    ("GET", "/s/<slug>/quiz/<name>"),
    ("POST", "/s/<slug>/open"),
    ("POST", "/s/<slug>/analyse"),
    ("POST", "/s/<slug>/upload"),
    ("POST", "/s/<slug>/new-doc"),
    ("GET", "/graph"),
    ("GET", "/graph.json"),
    ("POST", "/sync"),
    ("GET", "/inbox"),
    ("POST", "/inbox/assign"),
    ("GET", "/reviews"),
    ("POST", "/reviews"),
    ("GET", "/reviews/<name>"),
    ("GET", "/settings"),
    ("POST", "/settings"),
    ("GET", "/goals"),
    ("POST", "/goals/new"),
    ("GET", "/g/<slug>"),
    ("POST", "/g/<slug>"),
    ("POST", "/import"),
    ("POST", "/import/save"),
    ("POST", "/s/<slug>/projects"),
    ("GET", "/static/<path:filename>"),
];

fn match_route(pattern: &str, path: &str) -> Option<Vec<String>> {
    let pp: Vec<&str> = pattern.split('/').collect();
    let sp: Vec<&str> = path.split('/').collect();
    let mut vals = Vec::new();
    for (i, p) in pp.iter().enumerate() {
        if p.starts_with("<path:") {
            // the path converter: [^/].*?
            let rest = sp.get(i..)?.join("/");
            if rest.is_empty() || rest.starts_with('/') {
                return None;
            }
            vals.push(rest);
            return Some(vals);
        }
        let s = sp.get(i)?;
        if p.starts_with('<') {
            if s.is_empty() {
                return None;
            }
            vals.push((*s).to_string());
        } else if p != s {
            return None;
        }
    }
    if sp.len() != pp.len() {
        return None;
    }
    Some(vals)
}

/// before_request: only this computer's browser, and no posts from other sites.
fn same_origin(req: &Req) -> bool {
    let host = req.host();
    let name = host.split(':').next().unwrap_or("");
    if name != "127.0.0.1" && name != "localhost" {
        return false;
    }
    if req.method == "POST" {
        let src = req
            .header("origin")
            .filter(|v| !v.is_empty())
            .or_else(|| req.header("referer").filter(|v| !v.is_empty()));
        if let Some(src) = src {
            if netloc(src) != host {
                return false;
            }
        }
    }
    true
}

/// urlparse(url).netloc
fn netloc(url: &str) -> String {
    let rest = match url.find(':') {
        Some(i)
            if i > 0
                && url[..i]
                    .chars()
                    .next()
                    .map(|c| c.is_ascii_alphabetic())
                    .unwrap_or(false)
                && url[..i]
                    .chars()
                    .all(|c| c.is_ascii_alphanumeric() || "+-.".contains(c)) =>
        {
            &url[i + 1..]
        }
        _ => url,
    };
    match rest.strip_prefix("//") {
        Some(r) => r.split(['/', '?', '#']).next().unwrap_or("").to_string(),
        None => String::new(),
    }
}

/// Answer one request the way the Flask app does.
pub fn handle(req: &Req) -> Resp {
    if !same_origin(req) {
        return http::error_page(403);
    }
    let method = if req.method == "HEAD" {
        "GET"
    } else {
        req.method.as_str()
    };
    let mut allowed: Vec<&str> = Vec::new();
    let mut found: Option<(&str, Vec<String>)> = None;
    for (m, pat) in ROUTES {
        if let Some(v) = match_route(pat, &req.path) {
            allowed.push(m);
            if *m == method && found.is_none() {
                found = Some((pat, v));
            }
        }
    }
    let st_cell: OnceCell<state::St> = OnceCell::new();
    let st = || st_cell.get_or_init(state::load);
    let Some((pat, v)) = found else {
        if allowed.is_empty() {
            // merge_slashes: a path that only matches with "//" merged is sent there (308), keeping the query
            if req.path.contains("//") {
                let merged = req.path.replace("//", "/");
                let hit: Vec<&str> = ROUTES
                    .iter()
                    .filter(|(_, pat)| match_route(pat, &merged).is_some())
                    .map(|(m, _)| *m)
                    .collect();
                if hit.contains(&method) {
                    let q = if req.query.is_empty() {
                        String::new()
                    } else {
                        format!("?{}", req.query)
                    };
                    return http::redirect_code(
                        &format!("http://{}{}{q}", req.host(), http::quote_path(&merged)),
                        308,
                    );
                }
                if !hit.is_empty() {
                    allowed = hit;
                }
            }
        }
        if allowed.is_empty() {
            return pages::not_found(req, st(), None);
        }
        let mut methods: Vec<&str> = allowed.clone();
        if methods.contains(&"GET") {
            methods.push("HEAD");
        }
        methods.push("OPTIONS");
        methods.sort_unstable();
        methods.dedup();
        if req.method == "OPTIONS" {
            let mut r = Resp::html(200, String::new());
            r.headers.push(("Allow".into(), methods.join(", ")));
            return r;
        }
        let mut r = http::error_page(405);
        r.headers.push(("Allow".into(), methods.join(", ")));
        return r;
    };
    let a = |i: usize| v.get(i).cloned().unwrap_or_default();
    // routes that act on one skill: a missing skill is a 404 page (after the state is loaded, as get_skill does)
    // Werkzeug reads the form only when a route first asks for it: a form it refuses is a 413 there
    let too_large = req.form_too_large && method == "POST";
    let reads_form_first = too_large
        && !matches!(
            pat,
            "/s/<slug>/archive" | "/reviews" | "/undo/<eid>" | "/s/<slug>/pin" | "/sync"
        );
    let with_skill = |f: &dyn Fn(&state::St, &sarsa_core::store::Skill) -> Resp| -> Resp {
        let slug = a(0);
        match st().by_slug(&slug) {
            Some(_) if reads_form_first => http::error_page(413),
            Some(s) => f(st(), s),
            None => pages::not_found(req, st(), pages::slug_args(&slug)),
        }
    };
    let mut resp = match pat {
        _ if reads_form_first && !pat.starts_with("/s/<slug>/") && pat != "/g/<slug>" => {
            http::error_page(413)
        }
        "/g/<slug>" if reads_form_first && sarsa_core::goals::load_goal(&a(0)).is_some() => {
            http::error_page(413)
        }
        "/alive" => {
            let mut r = Resp::html(204, String::new());
            r.body.clear();
            r
        }
        "/" => pages::profile(req, st()),
        "/skills" => pages::skills_page(req, st()),
        "/skills/new" => actions::new_skill(req),
        "/s/<slug>" => pages::skill_page(req, st(), &a(0)),
        "/s/<slug>/lesson/<lid>" => with_skill(&|_, s| actions::toggle_lesson(req, s, &a(1))),
        "/s/<slug>/settings" => with_skill(&|_, s| actions::skill_settings(req, s)),
        "/s/<slug>/archive" => with_skill(&|_, s| actions::archive(s)),
        "/s/<slug>/pin" => with_skill(&|_, s| actions::pin(req, s)),
        "/log" => actions::log(req, st()),
        "/checkin" => actions::checkin(req),
        "/undo/<eid>" => actions::undo(req, &a(0)),
        "/s/<slug>/curriculum/draft" => with_skill(&|st, s| actions::curriculum_draft(req, st, s)),
        "/s/<slug>/curriculum" => with_skill(&|_, s| actions::curriculum_save(req, s)),
        "/s/<slug>/curriculum/edit" => with_skill(&|_, s| actions::curriculum_edit(req, s)),
        "/s/<slug>/quiz" => with_skill(&|st, s| actions::quiz_start(req, st, s)),
        "/s/<slug>/quiz/grade" => with_skill(&|st, s| actions::quiz_grade(req, st, s)),
        "/s/<slug>/quiz/<name>" => pages::quiz_attempt(req, st(), &a(0), &a(1)),
        "/s/<slug>/open" => with_skill(&|st, s| actions::ws_open(req, st, s)),
        "/s/<slug>/analyse" => with_skill(&|st, s| actions::ws_analyse(req, st, s)),
        "/s/<slug>/upload" => with_skill(&|_, s| actions::ws_upload(req, s)),
        "/s/<slug>/new-doc" => with_skill(&|st, s| actions::ws_new_doc(req, st, s)),
        "/s/<slug>/projects" => with_skill(&|st, s| actions::project_edit(req, st, s)),
        "/graph" => pages::graph(req, st(), false),
        "/graph.json" => pages::graph(req, st(), true),
        "/sync" => actions::sync_now(req, st()),
        "/inbox" if method == "GET" => pages::inbox(req, st()),
        "/inbox/assign" => actions::inbox_assign(req, st()),
        "/reviews" if method == "GET" => pages::reviews(req, st()),
        "/reviews" => actions::review_write(st()),
        "/reviews/<name>" => pages::review_page(req, st(), &a(0)),
        "/settings" if method == "GET" => pages::settings(req, st()),
        "/settings" => actions::settings_save(req),
        "/goals" => pages::goals_page(req, st()),
        "/goals/new" => actions::goal_new(req),
        "/g/<slug>" if method == "GET" => pages::goal_page(req, st(), &a(0)),
        "/g/<slug>" => actions::goal_edit(req, st(), &a(0)),
        "/import" => actions::import_link(req, st()),
        "/import/save" => actions::import_save(req, st()),
        "/static/<path:filename>" => {
            static_file(req, &a(0)).unwrap_or_else(|| pages::not_found(req, st(), None))
        }
        _ => pages::not_found(req, st(), None),
    };
    // undo, pin and sync change things first and read the form ("next") after
    if too_large && matches!(pat, "/undo/<eid>" | "/s/<slug>/pin" | "/sync") && resp.status != 404 {
        resp = http::error_page(413);
    }
    if req.method == "HEAD" {
        resp.body.clear();
    }
    resp
}

/// Flask's send_static_file: the file's bytes with Werkzeug's caching headers.
fn static_file(req: &Req, name: &str) -> Option<Resp> {
    if name.split(['/', '\\']).any(|p| p == ".." || p.is_empty())
        || name.contains(':')
        || name.starts_with('/')
    {
        return None;
    }
    let path = sarsa_dir().join("sarsa").join("static").join(name);
    let meta = std::fs::metadata(&path).ok().filter(|m| m.is_file())?;
    let data = std::fs::read(&path).ok()?;
    let mtime = meta.modified().ok()?;
    // Werkzeug: f"{st_mtime}-{size}-{adler32(path)}", path being safe_join(static_folder, name) ("/"-joined)
    let since = mtime
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default();
    let secs = since.as_secs() as f64 + since.subsec_nanos() as f64 * 1e-9;
    let folder = sarsa_dir().join("sarsa").join("static");
    let etag = format!(
        "\"{}-{}-{}\"",
        sarsa_core::py::float_repr(secs),
        meta.len(),
        adler32(format!("{}/{name}", folder.to_string_lossy()).as_bytes())
    );
    let ext = std::path::Path::new(name)
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_lowercase();
    let ctype = match ext.as_str() {
        "css" => "text/css; charset=utf-8",
        "js" => "text/javascript; charset=utf-8",
        "txt" => "text/plain; charset=utf-8",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "ico" => "image/x-icon",
        "json" => "application/json",
        "html" => "text/html; charset=utf-8",
        // Python 3.12's mimetypes has no woff2
        _ => "application/octet-stream",
    };
    let fname = sarsa_core::py::basename(name);
    let lm = httpdate::fmt_http_date(mtime);
    let mut headers = vec![
        (
            "Content-Disposition".to_string(),
            format!("inline; filename={fname}"),
        ),
        ("Content-Type".into(), ctype.into()),
        ("Last-Modified".into(), lm.clone()),
        ("Cache-Control".into(), "no-cache".into()),
        ("ETag".into(), etag.clone()),
    ];
    // is_resource_modified: an If-None-Match that names this ETag (weakly, or "*"), else an If-Modified-Since no
    // older than the file (to the second)
    let not_modified = match req.header("if-none-match") {
        Some(inm) => inm
            .split(',')
            .map(|t| t.trim().trim_start_matches("W/"))
            .any(|t| t == "*" || t == etag),
        None => req
            .header("if-modified-since")
            .and_then(|v| httpdate::parse_http_date(v).ok())
            .is_some_and(|ims| {
                since.as_secs()
                    <= ims
                        .duration_since(std::time::UNIX_EPOCH)
                        .unwrap_or_default()
                        .as_secs()
            }),
    };
    if not_modified {
        return Some(Resp {
            status: 304,
            headers,
            body: vec![],
        });
    }
    headers.push(("Accept-Ranges".into(), "bytes".into()));
    Some(Resp {
        status: 200,
        headers,
        body: data,
    })
}

fn adler32(b: &[u8]) -> u32 {
    let (mut a, mut s) = (1u32, 0u32);
    for x in b {
        a = (a + *x as u32) % 65521;
        s = (s + a) % 65521;
    }
    (s << 16) | a
}

// ------------------------------------------------------------------ axum
/// Flask's MAX_CONTENT_LENGTH (server.py), MAX_FORM_MEMORY_SIZE and MAX_FORM_PARTS (Flask 3.1 defaults).
const MAX_CONTENT_LENGTH: usize = 300 * 1024 * 1024;
const MAX_FORM_MEMORY_SIZE: usize = 500_000;
const MAX_FORM_PARTS: usize = 1000;

/// The Werkzeug dev server reads a target starting with "//" as a URL with a host, and puts that host back as the
/// first segment: "//skills" is "/skills", "///" is "/", "//a//b" is "/a//b".
fn dev_server_path(raw: &str) -> String {
    match raw.strip_prefix("//") {
        Some(rest) => {
            let end = rest.find('/').unwrap_or(rest.len());
            let (netloc, path) = rest.split_at(end);
            let p = if netloc.is_empty() {
                path.to_string()
            } else {
                format!("/{netloc}{path}")
            };
            if p.is_empty() {
                "/".into()
            } else {
                p
            }
        }
        None => raw.to_string(),
    }
}

/// Read an axum request, answer it on a blocking thread, and turn the answer back into an axum response.
/// server.LAST_SEEN: when any request last came in (milliseconds since the epoch), for the app window's idle exit.
pub static LAST_SEEN: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

pub fn now_ms() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

pub async fn serve(req: axum::extract::Request) -> axum::response::Response {
    use axum::response::IntoResponse;
    LAST_SEEN.store(now_ms(), std::sync::atomic::Ordering::Relaxed);
    let (parts, body) = req.into_parts();
    // MAX_CONTENT_LENGTH: a bigger body is not read; the routes that read the form answer 413
    let (bytes, too_large) = match axum::body::to_bytes(body, MAX_CONTENT_LENGTH).await {
        Ok(b) => (b, false),
        Err(_) => (axum::body::Bytes::new(), true),
    };
    let headers: Vec<(String, String)> = parts
        .headers
        .iter()
        .map(|(k, v)| {
            (
                k.as_str().to_string(),
                String::from_utf8_lossy(v.as_bytes()).into_owned(),
            )
        })
        .collect();
    let path = dev_server_path(parts.uri.path());
    let mut r = Req::new(
        parts.method.as_str(),
        &path,
        parts.uri.query().unwrap_or(""),
        headers,
        &bytes,
    );
    r.form_too_large = too_large;
    let ctype = r.header("content-type").unwrap_or("").to_string();
    if r.method == "POST" && ctype.to_lowercase().starts_with("multipart/form-data") {
        // multer straight on the buffered body: axum's Multipart extractor would cap it at 2 MB
        if let Ok(boundary) = multer::parse_boundary(&ctype) {
            let body = futures_util::stream::once(async move { Ok::<_, std::io::Error>(bytes) });
            let mut mp = multer::Multipart::new(body, boundary);
            let mut parts_seen = 0;
            while let Ok(Some(field)) = mp.next_field().await {
                parts_seen += 1;
                if parts_seen > MAX_FORM_PARTS {
                    r.form_too_large = true;
                    break;
                }
                let name = field.name().unwrap_or("").to_string();
                let file_name = field.file_name().map(String::from);
                let Ok(data) = field.bytes().await else { break };
                match file_name {
                    // request.files.getlist("files"); a file under another name is not read
                    Some(f) if name == "files" => r.files.push((f, data.to_vec())),
                    Some(_) => {}
                    None if data.len() > MAX_FORM_MEMORY_SIZE => {
                        r.form_too_large = true;
                        break;
                    }
                    None => r
                        .form
                        .push((name, String::from_utf8_lossy(&data).into_owned())),
                }
            }
        }
    }
    match tokio::task::spawn_blocking(move || handle(&r)).await {
        Ok(resp) => to_axum(resp),
        Err(_) => to_axum(http::error_page(500)).into_response(),
    }
}

pub fn to_axum(r: Resp) -> axum::response::Response {
    let mut b = axum::response::Response::builder().status(r.status);
    for (k, v) in &r.headers {
        b = b.header(k.as_str(), v.as_str());
    }
    b.body(axum::body::Body::from(r.body))
        .unwrap_or_else(|_| axum::response::Response::new(axum::body::Body::empty()))
}
