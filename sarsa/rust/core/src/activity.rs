//! Learning activity events (port of activity.py): appended to <home>/activity/<computer>.jsonl.

use crate::py;
use regex::Regex;
use serde_json::{Map, Value};
use std::sync::LazyLock;

pub type Event = Map<String, Value>;

pub fn pointer_file() -> String {
    let home = dirs::home_dir().unwrap_or_default();
    py::path_str(home.join(".config").join("adobo").join("sarsa-home"))
}

fn old_pointer_file() -> String {
    let home = dirs::home_dir().unwrap_or_default();
    py::path_str(home.join(".config").join("adobo").join("isip-home"))
}

/// $SARSA_HOME, else the path in ~/.config/adobo/sarsa-home, else ~/Sarsa (old names still work).
pub fn sarsa_home() -> String {
    for k in ["SARSA_HOME", "ISIP_HOME"] {
        if let Ok(v) = std::env::var(k) {
            if !v.is_empty() {
                return py::expanduser(&v);
            }
        }
    }
    for pf in [pointer_file(), old_pointer_file()] {
        if let Ok(t) = std::fs::read_to_string(&pf) {
            let p = py::strip(&t);
            if !p.is_empty() {
                return py::expanduser(p);
            }
        }
    }
    let home = dirs::home_dir().unwrap_or_default();
    let new = home.join("Sarsa");
    let old = home.join("Isip");
    py::path_str(if old.is_dir() && !new.is_dir() {
        old
    } else {
        new
    })
}

static NOT_NAME: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[^A-Za-z0-9_-]+").unwrap());

pub fn host() -> String {
    let h = gethostname::gethostname().to_string_lossy().to_string();
    let s = NOT_NAME.replace_all(&h, "-").trim_matches('-').to_string();
    if s.is_empty() {
        "computer".into()
    } else {
        s
    }
}

/// datetime.now().astimezone().isoformat(timespec="seconds")
pub fn now() -> String {
    chrono::Local::now()
        .format("%Y-%m-%dT%H:%M:%S%:z")
        .to_string()
}

fn new_id() -> String {
    use rand::Rng;
    let mut r = rand::thread_rng();
    (0..12)
        .map(|_| format!("{:x}", r.gen_range(0..16)))
        .collect()
}

/// record(): append one event; None when Sarsa isn't set up or the write failed. Never panics.
/// `extra` keeps its order and skips nulls, like **extra in Python.
#[expect(
    clippy::too_many_arguments,
    reason = "mirrors activity.record's keyword arguments"
)]
pub fn record(
    app: &str,
    kind: &str,
    amount: Value,
    unit: &str,
    reference: Option<&str>,
    note: &str,
    skill: Option<&str>,
    home: &str,
    extra: &[(&str, Value)],
) -> Option<Event> {
    if !std::path::Path::new(home).is_dir() {
        return None;
    }
    let mut ev = Map::new();
    ev.insert("id".into(), Value::String(new_id()));
    ev.insert("ts".into(), Value::String(now()));
    ev.insert("app".into(), Value::String(app.into()));
    ev.insert("kind".into(), Value::String(kind.into()));
    ev.insert("amount".into(), amount);
    ev.insert("unit".into(), Value::String(unit.into()));
    ev.insert("note".into(), Value::String(note.into()));
    if let Some(r) = reference.filter(|r| !r.is_empty()) {
        let v = if std::path::Path::new(r).exists() {
            py::path_str(py::abspath(r))
        } else {
            r.to_string()
        };
        ev.insert("ref".into(), Value::String(v));
    }
    if let Some(s) = skill.filter(|s| !s.is_empty()) {
        ev.insert("skill".into(), Value::String(s.into()));
    }
    for (k, v) in extra {
        if !v.is_null() {
            ev.insert((*k).into(), v.clone());
        }
    }
    let folder = std::path::Path::new(home).join("activity");
    std::fs::create_dir_all(&folder).ok()?;
    let line = py::dumps(&Value::Object(ev.clone()), &py::PY_DEFAULT) + "\n";
    py::append_text(folder.join(host() + ".jsonl"), &line).ok()?;
    Some(ev)
}

/// Every event from every computer, oldest first. Unreadable lines are skipped.
pub fn read_events(home: &str) -> Vec<Event> {
    let mut out: Vec<Event> = Vec::new();
    let folder = std::path::Path::new(home).join("activity");
    let Ok(rd) = std::fs::read_dir(&folder) else {
        return out;
    };
    for e in rd.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if name.starts_with('.') || !name.ends_with(".jsonl") {
            continue;
        }
        let Ok(text) = py::read_text(e.path()) else {
            continue;
        };
        for line in text.split('\n') {
            let line = py::strip(line);
            if line.is_empty() {
                continue;
            }
            if let Ok(Value::Object(ev)) = serde_json::from_str::<Value>(line) {
                let truthy = |k: &str| ev.get(k).map(crate::truthy).unwrap_or(false);
                if truthy("ts") && truthy("kind") {
                    out.push(ev);
                }
            }
        }
    }
    out.sort_by(|a, b| crate::cmp_values(&a["ts"], &b["ts"]));
    out
}
