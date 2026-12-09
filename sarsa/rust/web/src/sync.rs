//! Sync to GitHub: commit, pull --rebase, push; never forced (port of sync.py).

use sarsa_core::py;
use serde_json::{json, Map, Value};
use std::path::Path;
use std::process::Command;

struct Out {
    code: i32,
    stdout: String,
    stderr: String,
}

/// subprocess.run(argv, capture_output=True, timeout=secs): the program is killed after `secs` seconds and the
/// error reads like TimeoutExpired's.
pub fn run(argv: &[&str], secs: u64) -> Result<std::process::Output, String> {
    use std::io::Read;
    use std::process::Stdio;
    let mut child = Command::new(argv[0])
        .args(&argv[1..])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| e.to_string())?;
    let pipe = |r: Option<Box<dyn Read + Send>>| {
        std::thread::spawn(move || {
            let mut buf = Vec::new();
            if let Some(mut r) = r {
                let _ = r.read_to_end(&mut buf);
            }
            buf
        })
    };
    let out = pipe(
        child
            .stdout
            .take()
            .map(|r| Box::new(r) as Box<dyn Read + Send>),
    );
    let err = pipe(
        child
            .stderr
            .take()
            .map(|r| Box::new(r) as Box<dyn Read + Send>),
    );
    let until = std::time::Instant::now() + std::time::Duration::from_secs(secs);
    let status = loop {
        match child.try_wait().map_err(|e| e.to_string())? {
            Some(s) => break s,
            None if std::time::Instant::now() >= until => {
                let _ = child.kill();
                let _ = child.wait();
                let cmd = Value::Array(argv.iter().map(|a| Value::String((*a).into())).collect());
                return Err(format!(
                    "Command '{}' timed out after {secs} seconds",
                    sarsa_core::py_repr(&cmd)
                ));
            }
            None => std::thread::sleep(std::time::Duration::from_millis(20)),
        }
    };
    Ok(std::process::Output {
        status,
        stdout: out.join().unwrap_or_default(),
        stderr: err.join().unwrap_or_default(),
    })
}

/// json.dump's defaults: ASCII only, ", " and ": ".
pub const JSON_DUMP: py::Dumps = py::Dumps {
    ensure_ascii: true,
    sort_keys: false,
    item_sep: ", ",
    key_sep: ": ",
};

fn git(repo: &str, args: &[&str]) -> Result<Out, String> {
    git_t(repo, args, 60)
}

fn git_t(repo: &str, args: &[&str], secs: u64) -> Result<Out, String> {
    let mut argv = vec!["git", "-C", repo];
    argv.extend_from_slice(args);
    let o = run(&argv, secs)?;
    Ok(Out {
        code: o.status.code().unwrap_or(-1),
        stdout: String::from_utf8_lossy(&o.stdout).into(),
        stderr: String::from_utf8_lossy(&o.stderr).into(),
    })
}

pub fn repo_of(path: &str) -> Option<String> {
    let mut p = py::abspath(py::expanduser(path));
    while !p.is_dir() {
        let parent = p.parent()?.to_path_buf();
        if parent == p {
            return None;
        }
        p = parent;
    }
    let r = git_t(&py::path_str(&p), &["rev-parse", "--show-toplevel"], 10).ok()?;
    let top = r.stdout.trim();
    if r.code == 0 && !top.is_empty() {
        Some(py::path_str(py::normpath(Path::new(top))))
    } else {
        None
    }
}

pub fn status(repo: &str) -> Value {
    let run = || -> Result<Value, String> {
        let branch = git_t(repo, &["rev-parse", "--abbrev-ref", "HEAD"], 10)?
            .stdout
            .trim()
            .to_string();
        let remote = git_t(repo, &["remote", "get-url", "origin"], 10)?
            .stdout
            .trim()
            .to_string();
        let changed = py::splitlines(&git_t(repo, &["status", "--porcelain"], 20)?.stdout)
            .iter()
            .filter(|l| !l.trim().is_empty())
            .count();
        let last = git_t(repo, &["log", "-1", "--format=%cr"], 10)?
            .stdout
            .trim()
            .to_string();
        Ok(
            json!({"repo": repo, "name": py::basename(repo), "branch": branch, "remote": remote, "changed": changed, "last_commit": last}),
        )
    };
    run().unwrap_or_else(|e| json!({"repo": repo, "error": e}))
}

fn rebase_in_progress(repo: &str) -> Result<bool, String> {
    let gd = git_t(repo, &["rev-parse", "--git-dir"], 10)?
        .stdout
        .trim()
        .to_string();
    let gd = if Path::new(&gd).is_absolute() {
        gd
    } else {
        py::pjoin(&[repo, &gd])
    };
    Ok(
        Path::new(&gd).join("rebase-merge").is_dir()
            || Path::new(&gd).join("rebase-apply").is_dir(),
    )
}

/// Commit everything, pull --rebase from origin, push. Err is what sync.py lets escape (a git that hangs past its
/// timeout, or cannot start after status worked): the route answers 500 then, as Flask does.
pub fn sync(repo: &str) -> Result<Value, String> {
    let st = status(repo);
    if let Some(e) = st.get("error") {
        return Ok(
            json!({"repo": repo, "ok": false, "summary": "Couldn't read the repo", "detail": e}),
        );
    }
    if st["remote"].as_str().unwrap_or("").is_empty() {
        return Ok(
            json!({"repo": repo, "ok": false, "summary": "No GitHub remote (origin) is set for this folder", "detail": ""}),
        );
    }
    let branch = st["branch"].as_str().unwrap_or("").to_string();
    if branch == "HEAD" {
        return Ok(
            json!({"repo": repo, "ok": false, "summary": "Not on a branch; open the repo and check out your branch first", "detail": ""}),
        );
    }
    if rebase_in_progress(repo)? {
        return Ok(
            json!({"repo": repo, "ok": false, "summary": "A previous sync is half-finished in this repo (rebase in progress). Finish or abort it in a terminal first.", "detail": ""}),
        );
    }
    let changed = st["changed"].as_i64().unwrap_or(0);
    let mut committed = 0;
    if changed > 0 {
        git(repo, &["add", "-A"])?;
        let msg = format!(
            "Sarsa sync: {} {}",
            gethost(),
            chrono::Local::now().format("%Y-%m-%d %H:%M")
        );
        let r = git(repo, &["commit", "-q", "-m", &msg])?;
        if r.code != 0 {
            return Ok(
                json!({"repo": repo, "ok": false, "summary": "Couldn't commit your changes", "detail": py::strip(&r.stderr)}),
            );
        }
        committed = changed;
    }
    let r = git_t(
        repo,
        &["pull", "--rebase", "--quiet", "origin", &branch],
        120,
    )?;
    if r.code != 0 {
        let conflicted: Vec<String> = git(repo, &["diff", "--name-only", "--diff-filter=U", "-z"])?
            .stdout
            .split('\0')
            .filter(|f| !f.is_empty())
            .map(String::from)
            .collect();
        if rebase_in_progress(repo)? {
            git(repo, &["rebase", "--abort"])?;
        }
        let files = conflicted
            .iter()
            .take(6)
            .cloned()
            .collect::<Vec<_>>()
            .join(", ");
        let files = if files.is_empty() {
            "see details".to_string()
        } else {
            files
        };
        let detail = if r.stderr.is_empty() {
            &r.stdout
        } else {
            &r.stderr
        };
        return Ok(json!({"repo": repo, "ok": false, "committed": committed,
            "summary": format!("Both computers changed the same lines ({files}). Your changes are saved in a local commit; nothing was pushed."),
            "detail": tail(detail, 600)}));
    }
    let r = git_t(
        repo,
        &["push", "--quiet", "origin", &format!("HEAD:{branch}")],
        120,
    )?;
    if r.code != 0 {
        return Ok(
            json!({"repo": repo, "ok": false, "committed": committed, "summary": "Couldn't push to GitHub", "detail": tail(&r.stderr, 600)}),
        );
    }
    let summary = if committed > 0 {
        format!(
            "Saved {committed} changed file{} and synced",
            if committed != 1 { "s" } else { "" }
        )
    } else {
        "Up to date with GitHub".into()
    };
    Ok(json!({"repo": repo, "ok": true, "committed": committed, "summary": summary, "detail": ""}))
}

/// socket.gethostname(): the `hostname` program prints the same name on Windows, Linux and macOS.
fn gethost() -> String {
    run(&["hostname"], 5)
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .filter(|h| !h.is_empty())
        .or_else(|| {
            std::env::var("COMPUTERNAME")
                .or_else(|_| std::env::var("HOSTNAME"))
                .ok()
        })
        .unwrap_or_default()
}

pub fn remember(home: &str, results: &[Value]) {
    let d = py::pjoin(&[home, ".cache"]);
    if std::fs::create_dir_all(&d).is_ok() {
        let v = json!({"at": chrono::Local::now().format("%Y-%m-%dT%H:%M:%S").to_string(), "results": results});
        let _ = py::write_text(py::pjoin(&[&d, "sync.json"]), &py::dumps(&v, &JSON_DUMP));
    }
}

pub fn last(home: &str) -> Map<String, Value> {
    match py::read_text(py::pjoin(&[home, ".cache", "sync.json"]))
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
    {
        Some(Value::Object(m)) => m,
        _ => Map::new(),
    }
}

/// s.strip()[-n:]
fn tail(s: &str, n: usize) -> String {
    let t = py::strip(s);
    let count = t.chars().count();
    t.chars().skip(count.saturating_sub(n)).collect()
}
