//! Turning events into contributions: scores, skill attribution, levels, streaks and the year grid (port of contrib.py).

use crate::activity::Event;
use crate::store::Skill;
use crate::{frontmatter as fm, py};
use chrono::{Datelike, Duration, NaiveDate};
use indexmap::IndexMap;
use serde::Serialize;
use serde_json::Value;
use std::collections::{HashMap, HashSet};

pub const KIND_LABEL: [(&str, &str); 8] = [
    ("log", "Study sessions"),
    ("lesson", "Lessons"),
    ("quiz", "Quizzes"),
    ("read", "Reading"),
    ("highlight", "Highlights"),
    ("write", "Writing"),
    ("source-note", "Source notes"),
    ("commit", "Commits"),
];

pub fn kind_label(k: &str) -> String {
    KIND_LABEL
        .iter()
        .find(|(kk, _)| *kk == k)
        .map(|(_, v)| v.to_string())
        .unwrap_or_else(|| k.to_string())
}

/// float(ev.get("amount") or 0), 0.0 when it isn't a number.
pub fn amount(ev: &Event) -> f64 {
    crate::py_float(ev.get("amount")).unwrap_or(0.0)
}

pub fn kind(ev: &Event) -> String {
    ev.get("kind").map(crate::py_str).unwrap_or_default()
}

/// How much one event counts. All weights live here.
pub fn score(ev: &Event) -> f64 {
    let a = amount(ev);
    match ev.get("kind").and_then(|v| v.as_str()).unwrap_or("") {
        "log" => a.max(0.0) / 15.0,
        "lesson" => 3.0,
        "quiz" => 1.0 + 3.0 * a.clamp(0.0, 1.0),
        "read" => a.max(0.0) / 10.0,
        "highlight" => 0.25 * a.max(0.0),
        "write" => a.max(0.0) / 250.0,
        "source-note" => 2.0,
        "commit" => 1.0,
        _ => 0.0,
    }
}

pub fn day_of(ev: &Event) -> String {
    ev.get("ts")
        .map(crate::py_str)
        .unwrap_or_default()
        .chars()
        .take(10)
        .collect()
}

pub fn ts(ev: &Event) -> &str {
    ev.get("ts").and_then(|v| v.as_str()).unwrap_or("")
}

pub fn skill_of(ev: &Event) -> &str {
    ev.get("skill").and_then(|v| v.as_str()).unwrap_or("")
}

pub fn escore(ev: &Event) -> f64 {
    ev.get("score").and_then(|v| v.as_f64()).unwrap_or(0.0)
}

// ------------------------------------------------------------------ attribution
fn norm(p: &str) -> String {
    let p = py::expanduser(p).replace('\\', "/");
    let p = p.trim_end_matches('/').to_string();
    if cfg!(windows) {
        p.to_lowercase()
    } else {
        p
    }
}

/// fnmatch.fnmatch: * ? [seq] [!seq], whole string.
pub fn fnmatch(name: &str, pat: &str) -> bool {
    let (name, pat) = if cfg!(windows) {
        (
            name.to_lowercase().replace('/', "\\"),
            pat.to_lowercase().replace('/', "\\"),
        )
    } else {
        (name.to_string(), pat.to_string())
    };
    let mut re = String::from("(?s)^");
    let chars: Vec<char> = pat.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        i += 1;
        match c {
            '*' => re.push_str(".*"),
            '?' => re.push('.'),
            '[' => {
                let mut j = i;
                if j < chars.len() && chars[j] == '!' {
                    j += 1;
                }
                if j < chars.len() && chars[j] == ']' {
                    j += 1;
                }
                while j < chars.len() && chars[j] != ']' {
                    j += 1;
                }
                if j >= chars.len() {
                    re.push_str("\\[");
                } else {
                    let mut stuff: String = chars[i..j].iter().collect();
                    stuff = stuff.replace('\\', "\\\\");
                    i = j + 1;
                    if let Some(rest) = stuff.strip_prefix('!') {
                        stuff = format!("^{rest}");
                    } else if stuff.starts_with('^') {
                        stuff = format!("\\{stuff}");
                    }
                    re.push_str(&format!("[{stuff}]"));
                }
            }
            c => re.push_str(&regex::escape(&c.to_string())),
        }
    }
    re.push('$');
    regex::Regex::new(&re)
        .map(|r| r.is_match(&name))
        .unwrap_or(false)
}

pub fn path_matches(reference: &str, pattern: &str) -> bool {
    let r = norm(reference);
    let p = norm(pattern);
    if p.contains(['*', '?', '[']) {
        return fnmatch(&r, &p) || fnmatch(&r, &p.replace("**/", ""));
    }
    r == p || r.starts_with(&format!("{p}/"))
}

pub struct Attributor<'a> {
    skills: &'a [Skill],
    notes_dirs: Vec<String>,
    cache: HashMap<String, HashSet<String>>,
}

impl<'a> Attributor<'a> {
    pub fn new(skills: &'a [Skill], notes_dirs: &[String]) -> Self {
        let notes_dirs = notes_dirs
            .iter()
            .filter(|d| std::path::Path::new(&py::expanduser(d)).is_dir())
            .cloned()
            .collect();
        Attributor {
            skills,
            notes_dirs,
            cache: HashMap::new(),
        }
    }

    fn note_tags(&mut self, reference: &str) -> HashSet<String> {
        if let Some(t) = self.cache.get(reference) {
            return t.clone();
        }
        let mut tags = HashSet::new();
        let low = reference.to_lowercase();
        let mut note = None;
        if low.ends_with(".md") && std::path::Path::new(reference).is_file() {
            note = Some(reference.to_string());
        } else if low.ends_with(".pdf") {
            for d in &self.notes_dirs {
                note = crate::sourcenote::find_note_for_pdf(&py::expanduser(d), reference);
                if note.is_some() {
                    break;
                }
            }
        }
        if let Some(n) = note {
            if let Ok(text) = py::read_text(&n) {
                let f = fm::read(&text);
                for key in ["skills", "tags", "skill"] {
                    for x in crate::fm_values(fm::get(&f, key)) {
                        let s = py::strip(&x).to_string();
                        if !s.is_empty() {
                            tags.insert(s.trim_start_matches('#').to_lowercase());
                        }
                    }
                }
            }
        }
        self.cache.insert(reference.to_string(), tags.clone());
        tags
    }

    pub fn skill_for(&mut self, ev: &Event) -> String {
        let named = skill_of(ev);
        if self.skills.iter().any(|s| s.slug == named) && !named.is_empty() {
            return named.to_string();
        }
        if let Some(Value::String(r)) = ev.get("ref") {
            if !r.is_empty() {
                for s in self.skills {
                    if s.workdirs().iter().any(|p| path_matches(r, p)) {
                        return s.slug.clone();
                    }
                }
                let mut tags = self.note_tags(r);
                tags.remove("source");
                if !tags.is_empty() {
                    for s in self.skills {
                        let mut st: HashSet<String> =
                            s.tags.iter().map(|t| t.to_lowercase()).collect();
                        st.insert(s.slug.clone());
                        if !tags.is_disjoint(&st) {
                            return s.slug.clone();
                        }
                    }
                }
            }
        }
        String::new()
    }
}

/// Apply assign/undo and attribute every remaining event to a skill; adds "skill" and "score".
pub fn effective(events: &[Event], attributor: &mut Attributor) -> Vec<Event> {
    let mut assigned: HashMap<String, String> = HashMap::new();
    let mut undone: HashSet<String> = HashSet::new();
    for ev in events {
        let target = ev
            .get("target")
            .filter(|v| crate::truthy(v))
            .map(crate::py_str);
        match (ev.get("kind").and_then(|v| v.as_str()), target) {
            (Some("assign"), Some(t)) => {
                assigned.insert(
                    t,
                    ev.get("skill")
                        .filter(|v| crate::truthy(v))
                        .map(crate::py_str)
                        .unwrap_or_default(),
                );
            }
            (Some("undo"), Some(t)) => {
                undone.insert(t);
            }
            _ => {}
        }
    }
    let mut out = Vec::new();
    for ev in events {
        let k = ev.get("kind").and_then(|v| v.as_str()).unwrap_or("");
        let id = ev.get("id").map(crate::py_str);
        if k == "assign" || k == "undo" || id.as_ref().map(|i| undone.contains(i)).unwrap_or(false)
        {
            continue;
        }
        let mut e = ev.clone();
        let a = id
            .as_ref()
            .and_then(|i| assigned.get(i))
            .filter(|s| !s.is_empty())
            .cloned();
        let sk = match a {
            Some(s) => s,
            None => attributor.skill_for(ev),
        };
        e.insert("skill".into(), Value::String(sk));
        let sc = score(&e);
        e.insert("score".into(), py::fnum(sc));
        if sc > 0.0 {
            out.push(e);
        }
    }
    out.sort_by(|a, b| ts(a).cmp(ts(b)));
    out
}

// ------------------------------------------------------------------ aggregation
pub type Days = IndexMap<String, f64>;

pub fn daily(events: &[Event], skill: Option<&str>) -> Days {
    let mut d = Days::new();
    for e in events {
        if skill.map(|s| skill_of(e) == s).unwrap_or(true) {
            *d.entry(day_of(e)).or_insert(0.0) += escore(e);
        }
    }
    d
}

pub fn iso(d: NaiveDate) -> String {
    d.format("%Y-%m-%d").to_string()
}

pub fn date(s: &str) -> Option<NaiveDate> {
    NaiveDate::parse_from_str(s, "%Y-%m-%d").ok()
}

pub type Quart = (f64, f64, f64, f64);

pub fn thresholds(days: &Days, end: NaiveDate) -> Quart {
    let start = iso(end - Duration::days(365));
    let e = iso(end);
    quartiles(
        days.iter()
            .filter(|(k, _)| start.as_str() < k.as_str() && k.as_str() <= e.as_str())
            .map(|(_, v)| *v),
    )
}

pub fn quartiles(values: impl Iterator<Item = f64>) -> Quart {
    let mut vals: Vec<f64> = values.filter(|v| *v > 0.0).collect();
    if vals.is_empty() {
        return (1.0, 2.0, 3.0, f64::INFINITY);
    }
    vals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let n = vals.len();
    let q = |p: f64| vals[(n - 1).min((p * (n - 1) as f64 + 0.5) as usize)];
    (q(0.25), q(0.5), q(0.75), vals[n - 1])
}

pub fn level(v: f64, t: Quart) -> i64 {
    if v <= 0.0 {
        return 0;
    }
    if v >= t.3 {
        return 4;
    }
    if v <= t.0 {
        1
    } else if v <= t.1 {
        2
    } else if v <= t.2 {
        3
    } else {
        4
    }
}

/// (current, longest); the current streak survives a quiet today.
pub fn streaks(days: &Days, today: NaiveDate) -> (i64, i64) {
    let active: HashSet<&str> = days
        .iter()
        .filter(|(_, v)| **v > 0.0)
        .map(|(k, _)| k.as_str())
        .collect();
    let mut cur = 0;
    let mut d = if active.contains(iso(today).as_str()) {
        today
    } else {
        today - Duration::days(1)
    };
    while active.contains(iso(d).as_str()) {
        cur += 1;
        d -= Duration::days(1);
    }
    let mut sorted: Vec<&str> = active.into_iter().collect();
    sorted.sort();
    let (mut longest, mut run) = (0, 0);
    let mut prev: Option<NaiveDate> = None;
    for k in sorted {
        let Some(day) = date(k) else { continue };
        run = if prev.map(|p| (day - p).num_days() == 1).unwrap_or(false) {
            run + 1
        } else {
            1
        };
        longest = longest.max(run);
        prev = Some(day);
    }
    (cur, longest)
}

#[derive(Clone, Debug, Serialize)]
pub struct Cell {
    pub date: String,
    pub value: f64,
    pub level: i64,
    pub count: i64,
    pub inside: bool,
}

pub fn year_grid(
    days: &Days,
    counts: &IndexMap<String, i64>,
    end: NaiveDate,
    start: Option<NaiveDate>,
) -> (Vec<Vec<Cell>>, Vec<(usize, String)>) {
    let start = start.unwrap_or(end - Duration::days(364));
    let first = start - Duration::days(((start.weekday().num_days_from_monday() + 1) % 7) as i64);
    let t = thresholds(days, end);
    let mut weeks: Vec<Vec<Cell>> = Vec::new();
    let mut months: Vec<(usize, String)> = Vec::new();
    let mut d = first;
    while d <= end {
        let mut col = Vec::new();
        for _ in 0..7 {
            let k = iso(d);
            let inside = start <= d && d <= end;
            let v = if inside {
                days.get(&k).copied().unwrap_or(0.0)
            } else {
                0.0
            };
            col.push(Cell {
                date: k.clone(),
                value: py::round_to(v, 2),
                level: if inside { level(v, t) } else { 0 },
                count: if inside {
                    counts.get(&k).copied().unwrap_or(0)
                } else {
                    0
                },
                inside,
            });
            d += Duration::days(1);
        }
        if let Some(fi) = col.iter().find(|c| c.inside && &c.date[8..] <= "07") {
            let ym = fi.date[..7].to_string();
            if months.last().map(|m| m.1 != ym).unwrap_or(true) {
                months.push((weeks.len(), ym));
            }
        }
        weeks.push(col);
    }
    (weeks, months)
}

pub fn counts_by_day(events: &[Event], skill: Option<&str>) -> IndexMap<String, i64> {
    let mut c = IndexMap::new();
    for e in events {
        if skill.map(|s| skill_of(e) == s).unwrap_or(true) {
            *c.entry(day_of(e)).or_insert(0) += 1;
        }
    }
    c
}

/// Total score grouped by "skill" or "kind", largest first (ties keep first-seen order).
pub fn share(events: &[Event], key: &str, since: &str) -> Vec<(String, f64)> {
    let mut c: IndexMap<String, f64> = IndexMap::new();
    for e in events {
        if ts(e).chars().take(10).collect::<String>().as_str() >= since {
            let k = e
                .get(key)
                .filter(|v| crate::truthy(v))
                .map(crate::py_str)
                .unwrap_or_default();
            *c.entry(k).or_insert(0.0) += escore(e);
        }
    }
    let mut v: Vec<(String, f64)> = c.into_iter().collect();
    v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
    v
}

/// Score per week (Monday start) for the last `weeks` weeks, oldest first. A week with no day recorded sums
/// to Python's int 0 (sum of days.get(k, 0)), any other week to a float.
pub fn weekly(days: &Days, end: NaiveDate, weeks: i64) -> Vec<(String, Value)> {
    let monday = end - Duration::days(end.weekday().num_days_from_monday() as i64);
    let mut out = Vec::new();
    for i in (0..weeks).rev() {
        let ws = monday - Duration::weeks(i);
        let mut total = 0.0;
        let mut any = false;
        for j in 0..7 {
            if let Some(v) = days.get(&iso(ws + Duration::days(j))) {
                total += v;
                any = true;
            }
        }
        out.push((
            iso(ws),
            if any {
                py::fnum(py::round_to(total, 2))
            } else {
                Value::from(0)
            },
        ));
    }
    out
}
