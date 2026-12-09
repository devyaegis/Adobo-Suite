//! Commits from repos linked to a skill, as contribution events (port of gitsrc.py). Results are cached in
//! <Sarsa home>/.cache/commits.json for 15 minutes.

use indexmap::IndexMap;
use sarsa_core::activity::Event;
use sarsa_core::py;
use sarsa_core::store::Skill;
use serde_json::{json, Map, Value};

const TTL: f64 = 15.0 * 60.0;
const SEP: char = '\x1f';

fn cache_path(home: &str) -> String {
    py::pjoin(&[home, ".cache", "commits.json"])
}

fn load_cache(home: &str) -> Map<String, Value> {
    match py::read_text(cache_path(home))
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
    {
        Some(Value::Object(m)) => m,
        _ => Map::new(),
    }
}

fn save_cache(home: &str, cache: &Map<String, Value>) {
    let p = cache_path(home);
    if let Some(d) = std::path::Path::new(&p).parent() {
        let _ = std::fs::create_dir_all(d);
    }
    let _ = py::write_text(
        &p,
        &py::dumps(&Value::Object(cache.clone()), &crate::sync::JSON_DUMP),
    );
}

fn now_secs() -> f64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

/// git config --global user.email
pub fn git_email() -> String {
    crate::sync::run(&["git", "config", "--global", "user.email"], 5)
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_default()
}

pub fn parse_log(out: &str) -> Vec<Value> {
    let mut seen = std::collections::HashSet::new();
    let mut commits = Vec::new();
    for line in py::splitlines(out) {
        let parts: Vec<&str> = line.split(SEP).collect();
        if parts.len() < 3 || !seen.insert(parts[0].to_string()) {
            continue;
        }
        commits.push(json!({"sha": parts[0], "ts": parts[1], "msg": parts[2]}));
    }
    commits
}

fn local_commits(path: &str, author: &str, days: i64) -> Result<Vec<Value>, String> {
    let path = py::expanduser(path);
    let mut args: Vec<String> = vec!["-C".into(), path, "log".into()];
    if !author.is_empty() {
        args.push(format!("--author={author}"));
    }
    args.push("--all".into());
    args.push(format!("--since={days}.days"));
    args.push(format!("--format=%H{SEP}%aI{SEP}%s"));
    let mut argv = vec!["git"];
    argv.extend(args.iter().map(String::as_str));
    let o = crate::sync::run(&argv, 30)?;
    if !o.status.success() {
        let err = String::from_utf8_lossy(&o.stderr).trim().to_string();
        return Err(if err.is_empty() {
            "git log failed".into()
        } else {
            err
        });
    }
    Ok(parse_log(&String::from_utf8_lossy(&o.stdout)))
}

fn github_commits(full_name: &str, user: &str, days: i64) -> Result<Vec<Value>, String> {
    let since = (chrono::Utc::now() - chrono::Duration::days(days))
        .format("%Y-%m-%dT%H:%M:%SZ")
        .to_string();
    let mut out = Vec::new();
    for page in 1..6 {
        let mut q = vec![
            ("since", since.clone()),
            ("per_page", "100".into()),
            ("page", page.to_string()),
        ];
        if !user.is_empty() {
            q.push(("author", user.to_string()));
        }
        let url = format!(
            "https://api.github.com/repos/{full_name}/commits?{}",
            crate::http::qs(&q)
        );
        let mut req = ureq::get(&url)
            .timeout(std::time::Duration::from_secs(15))
            .set("Accept", "application/vnd.github+json")
            .set("User-Agent", "sarsa-learning");
        if let Ok(t) = std::env::var("GITHUB_TOKEN") {
            if !t.is_empty() {
                req = req.set("Authorization", &format!("Bearer {t}"));
            }
        }
        let batch: Value = match req.call() {
            Ok(r) => r.into_json().map_err(|e| e.to_string())?,
            Err(ureq::Error::Status(code, r)) => {
                return Err(format!("HTTP Error {code}: {}", r.status_text()))
            }
            Err(e) => return Err(format!("<urlopen error {e}>")),
        };
        let items = batch.as_array().cloned().unwrap_or_default();
        for c in &items {
            let info = c.get("commit").cloned().unwrap_or(json!({}));
            let ts = info
                .get("author")
                .and_then(|a| a.get("date"))
                .and_then(Value::as_str)
                .unwrap_or("");
            let msg = info
                .get("message")
                .and_then(Value::as_str)
                .unwrap_or("")
                .split('\n')
                .next()
                .unwrap_or("")
                .to_string();
            out.push(json!({"sha": c.get("sha").and_then(Value::as_str).unwrap_or(""), "ts": ts, "msg": msg}));
        }
        if items.len() < 100 {
            break;
        }
    }
    Ok(out)
}

/// (commits, error) for one repos: entry, from the cache while it is fresh (or when fetching fails).
pub fn commits_for(
    entry: &str,
    home: &str,
    email: &str,
    github_user: &str,
    force: bool,
) -> (Vec<Value>, String) {
    let mut cache = load_cache(home);
    let hit = cache.get(entry).cloned();
    if let Some(h) = &hit {
        let fetched = h.get("fetched").and_then(Value::as_f64).unwrap_or(0.0);
        if !force && now_secs() - fetched < TTL {
            let commits = h
                .get("commits")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default();
            return (
                commits,
                h.get("error")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string(),
            );
        }
    }
    let res = if let Some(name) = entry.strip_prefix("github:") {
        github_commits(py::strip(name), github_user, 400)
    } else {
        let author = if email.is_empty() {
            git_email()
        } else {
            email.to_string()
        };
        local_commits(entry, &author, 400)
    };
    let (commits, err) = match res {
        Ok(c) => (c, String::new()),
        Err(e) => (
            hit.as_ref()
                .and_then(|h| h.get("commits"))
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default(),
            e.chars().take(200).collect(),
        ),
    };
    cache.insert(
        entry.to_string(),
        json!({"fetched": now_secs(), "commits": commits, "error": err}),
    );
    save_cache(home, &cache);
    (commits, err)
}

/// Commit events for every linked repo, plus {entry: error} for the ones that couldn't be read.
pub fn commit_events(
    skills: &[Skill],
    home: &str,
    email: &str,
    github_user: &str,
) -> (Vec<Event>, IndexMap<String, String>) {
    let mut events = Vec::new();
    let mut errors = IndexMap::new();
    for s in skills {
        for entry in &s.repos {
            let (commits, err) = commits_for(entry, home, email, github_user, false);
            if !err.is_empty() {
                errors.insert(entry.clone(), err);
            }
            for c in commits {
                let mut ts = c
                    .get("ts")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                if let Some(base) = ts.strip_suffix('Z') {
                    if let Ok(d) = chrono::DateTime::parse_from_rfc3339(&format!("{base}+00:00")) {
                        ts = d
                            .with_timezone(&chrono::Local)
                            .format("%Y-%m-%dT%H:%M:%S%:z")
                            .to_string();
                    }
                }
                let sha = c.get("sha").and_then(Value::as_str).unwrap_or("");
                let ev = json!({"id": format!("c-{}", sha.chars().take(12).collect::<String>()), "ts": ts, "app": "git",
                                "kind": "commit", "amount": 1, "unit": "commit",
                                "note": c.get("msg").cloned().unwrap_or(Value::Null), "ref": entry, "skill": s.slug});
                if let Value::Object(m) = ev {
                    events.push(m);
                }
            }
        }
    }
    (events, errors)
}
