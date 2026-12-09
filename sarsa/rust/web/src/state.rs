//! What every page reads (server.py's State and load()) and the pieces pages share.

use crate::jinja::{fmt_minutes, fmt_num, MOODS};
use chrono::{Datelike, Duration, NaiveDate};
use indexmap::IndexMap;
use sarsa_core::activity::{self, Event};
use sarsa_core::contrib::{self, Days};
use sarsa_core::store::{self, Lesson, Skill};
use sarsa_core::{goals as gl, py};
use serde_json::{json, Map, Value};
use std::collections::HashSet;

pub struct St {
    pub skills: Vec<Skill>,
    pub events: Vec<Event>,
    pub git_errors: IndexMap<String, String>,
    pub cfg: Map<String, Value>,
    pub today: NaiveDate,
    pub checkins: IndexMap<String, i64>,
}

pub fn today() -> NaiveDate {
    match std::env::var("SARSA_TODAY") {
        Ok(v) if !v.is_empty() => {
            contrib::date(&v).unwrap_or_else(|| chrono::Local::now().date_naive())
        }
        _ => chrono::Local::now().date_naive(),
    }
}

pub fn load() -> St {
    let home = store::home();
    let skills = store::skills();
    for s in &skills {
        store::ensure_dirs(s);
    }
    let cfg = store::settings(false);
    let s_of = |k: &str| cfg.get(k).map(sarsa_core::py_str).unwrap_or_default();
    let (commits, git_errors) =
        crate::gitsrc::commit_events(&skills, &home, &s_of("git_email"), &s_of("github_user"));
    let raw = activity::read_events(&home);
    let mut all = raw.clone();
    all.extend(commits);
    let events = {
        let mut attributor = contrib::Attributor::new(&skills, &store::notes_dirs(&cfg));
        contrib::effective(&all, &mut attributor)
    };
    let checkins = checkins_from(&raw);
    St {
        skills,
        events,
        git_errors,
        cfg,
        today: today(),
        checkins,
    }
}

impl St {
    pub fn by_slug(&self, slug: &str) -> Option<&Skill> {
        self.skills.iter().find(|s| s.slug == slug)
    }
    pub fn by_slug_value(&self) -> Value {
        Value::Object(
            self.skills
                .iter()
                .map(|s| (s.slug.clone(), s.to_value()))
                .collect(),
        )
    }
    pub fn skills_value(&self) -> Value {
        Value::Array(self.skills.iter().map(Skill::to_value).collect())
    }
    /// The `st` a template sees.
    pub fn value(&self) -> Value {
        json!({"skills": self.skills_value(), "by_slug": self.by_slug_value(), "events": self.events,
               "git_errors": self.git_errors, "cfg": self.cfg, "today": contrib::iso(self.today),
               "checkins": self.checkins})
    }
    pub fn title_of(&self, slug: &str) -> String {
        self.by_slug(slug)
            .map(|s| s.title.clone())
            .unwrap_or_else(|| "Unsorted".into())
    }
}

pub fn checkins_from(raw: &[Event]) -> IndexMap<String, i64> {
    let undone: HashSet<String> = raw
        .iter()
        .filter(|e| e.get("kind").and_then(Value::as_str) == Some("undo"))
        .map(|e| {
            e.get("target")
                .map(sarsa_core::py_str)
                .unwrap_or_else(|| "None".into())
        })
        .collect();
    let mut out = IndexMap::new();
    for e in raw {
        let id = e
            .get("id")
            .map(sarsa_core::py_str)
            .unwrap_or_else(|| "None".into());
        if e.get("kind").and_then(Value::as_str) == Some("checkin") && !undone.contains(&id) {
            let a = e
                .get("amount")
                .filter(|v| sarsa_core::truthy(v))
                .cloned()
                .unwrap_or(Value::from(3));
            let Some(f) = sarsa_core::py_float(Some(&a)) else {
                continue;
            };
            if !f.is_finite() {
                continue;
            }
            out.insert(contrib::day_of(e), (f.trunc() as i64).clamp(1, 5));
        }
    }
    out
}

pub fn mood_stats(st: &St) -> Value {
    let days = contrib::daily(&st.events, None);
    let mut by: Vec<Vec<f64>> = vec![vec![]; 5];
    for (d, m) in &st.checkins {
        by[(*m - 1) as usize].push(days.get(d).copied().unwrap_or(0.0));
    }
    let avg: Vec<(String, f64, usize)> = by
        .iter()
        .enumerate()
        .map(|(i, v)| {
            (
                MOODS[i].to_string(),
                if v.is_empty() {
                    0.0
                } else {
                    py::round_to(v.iter().sum::<f64>() / v.len() as f64, 1)
                },
                v.len(),
            )
        })
        .collect();
    let mut recent = Vec::new();
    for i in (0..14).rev() {
        let d = contrib::iso(st.today - Duration::days(i));
        recent.push(json!([
            d,
            st.checkins.get(&d),
            py::fnum(py::round_to(days.get(&d).copied().unwrap_or(0.0), 1))
        ]));
    }
    let mut best: Option<&(String, f64, usize)> = None;
    for a in avg.iter().filter(|a| a.2 >= 2) {
        if best.map(|b| a.1 > b.1).unwrap_or(true) {
            best = Some(a);
        }
    }
    let tup = |a: &(String, f64, usize)| json!([a.0, py::fnum(a.1), a.2]);
    json!({"avg": avg.iter().map(tup).collect::<Vec<_>>(), "recent": recent, "best": best.map(tup), "count": st.checkins.len()})
}

pub fn last_active(st: &St, slug: &str) -> String {
    st.events
        .iter()
        .rev()
        .find(|e| contrib::skill_of(e) == slug)
        .map(|e| contrib::ts(e).chars().take(10).collect())
        .unwrap_or_default()
}

pub fn next_up(s: &Skill) -> Option<Lesson> {
    store::curriculum(s)
        .into_iter()
        .flat_map(|m| m.lessons)
        .find(|l| !l.done)
}

pub fn progress(s: &Skill) -> (usize, usize) {
    let mods = store::curriculum(s);
    (
        mods.iter().map(|m| m.done()).sum(),
        mods.iter().map(|m| m.lessons.len()).sum(),
    )
}

pub fn lesson_value(l: &Lesson) -> Value {
    serde_json::to_value(l).unwrap_or(Value::Null)
}

pub fn guided(st: &St, limit: usize) -> Value {
    let mut order: Vec<(bool, String, &Skill)> = st
        .skills
        .iter()
        .map(|s| (s.pinned, last_active(st, &s.slug), s))
        .collect();
    // sorted(..., reverse=True) is stable: equal keys keep their order
    order.sort_by(|a, b| (b.0, &b.1).cmp(&(a.0, &a.1)));
    let mut out = Vec::new();
    for (_, _, s) in order {
        if let Some(l) = next_up(s) {
            let minutes = if l.minutes != 0 { l.minutes } else { 25 };
            out.push(
                json!({"skill": s.to_value(), "lesson": lesson_value(&l), "minutes": minutes}),
            );
        }
        if out.len() >= limit {
            break;
        }
    }
    Value::Array(out)
}

/// totals(events, since): minutes, pages, words and highlights summed; other kinds counted.
pub fn totals(events: &[Event], since: &str) -> Map<String, Value> {
    let mut t: IndexMap<String, f64> = IndexMap::new();
    for e in events {
        if contrib::ts(e).chars().take(10).collect::<String>().as_str() >= since {
            let k = contrib::kind(e);
            let add = if ["log", "read", "write", "highlight"].contains(&k.as_str()) {
                contrib::amount(e)
            } else {
                1.0
            };
            *t.entry(k).or_insert(0.0) += add;
        }
    }
    t.into_iter().map(|(k, v)| (k, py::fnum(v))).collect()
}

pub fn grid_for(st: &St, skill: Option<&str>, year: Option<i64>) -> (Value, Days) {
    let days = contrib::daily(&st.events, skill);
    let counts = contrib::counts_by_day(&st.events, skill);
    let (start, end) = match year.filter(|y| *y != 0) {
        Some(y) => {
            let y = y as i32;
            let start = NaiveDate::from_ymd_opt(y, 1, 1).unwrap_or(st.today);
            let end = NaiveDate::from_ymd_opt(y, 12, 31)
                .unwrap_or(st.today)
                .min(st.today);
            (start, end)
        }
        None => (st.today - Duration::days(364), st.today),
    };
    let (weeks, months) = contrib::year_grid(&days, &counts, end, Some(start));
    let total: i64 = weeks.iter().flatten().map(|c| c.count).sum();
    let weeks: Vec<Value> = weeks
        .iter()
        .map(|w| Value::Array(w.iter().map(|c| json!({"date": c.date, "value": py::fnum(c.value), "level": c.level, "count": c.count, "inside": c.inside})).collect()))
        .collect();
    let months: Vec<Value> = months.iter().map(|(i, m)| json!([i, m])).collect();
    (
        json!({"weeks": weeks, "months": months, "total": total, "days": days}),
        days,
    )
}

pub fn weekly_value(days: &Days, end: NaiveDate, n: i64) -> Value {
    Value::Array(
        contrib::weekly(days, end, n)
            .into_iter()
            .map(|(w, v)| json!([w, v]))
            .collect(),
    )
}

pub fn skill_rows(st: &St) -> Vec<Map<String, Value>> {
    let mut rows = Vec::new();
    for s in &st.skills {
        let days = contrib::daily(&st.events, Some(&s.slug));
        let lessons: Vec<Value> = store::curriculum(s)
            .iter()
            .flat_map(|m| {
                m.lessons
                    .iter()
                    .map(|l| json!({"title": l.title, "done": l.done, "module": m.title}))
                    .collect::<Vec<_>>()
            })
            .collect();
        let done = lessons.iter().filter(|l| l["done"] == true).count();
        let next = lessons
            .iter()
            .find(|l| l["done"] == false)
            .cloned()
            .unwrap_or(Value::Null);
        let score: f64 = days.values().sum();
        let mut r = Map::new();
        r.insert("s".into(), s.to_value());
        r.insert("done".into(), done.into());
        r.insert("total".into(), lessons.len().into());
        r.insert("lessons".into(), Value::Array(lessons));
        r.insert("next".into(), next);
        r.insert("spark".into(), weekly_value(&days, st.today, 12));
        r.insert("weeks".into(), weekly_value(&days, st.today, TRACK_WEEKS));
        r.insert("last".into(), last_active(st, &s.slug).into());
        r.insert(
            "score".into(),
            if days.is_empty() {
                Value::from(0)
            } else {
                py::fnum(score)
            },
        );
        r.insert("streak".into(), contrib::streaks(&days, st.today).0.into());
        rows.push(r);
    }
    rows
}

pub const TRACK_WEEKS: i64 = 26;

pub fn fval(v: &Value) -> f64 {
    v.as_f64().unwrap_or(0.0)
}

pub fn tracker(st: &St, rows: &mut [Map<String, Value>]) -> Value {
    let vals: Vec<f64> = rows
        .iter()
        .flat_map(|r| r["weeks"].as_array().cloned().unwrap_or_default())
        .map(|w| fval(&w[1]))
        .collect();
    let t = contrib::quartiles(vals.into_iter());
    for r in rows.iter_mut() {
        let wl: Vec<Value> = r["weeks"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(|w| json!([w[0], w[1], contrib::level(fval(&w[1]), t)]))
            .collect();
        r.insert("week_levels".into(), Value::Array(wl));
    }
    let since = contrib::iso(st.today - Duration::days(27));
    let active: HashSet<&str> = st
        .events
        .iter()
        .filter(|e| day10(e) >= since && !contrib::skill_of(e).is_empty())
        .map(contrib::skill_of)
        .collect();
    let slugs: HashSet<String> = rows
        .iter()
        .map(|r| r["s"]["slug"].as_str().unwrap_or("").to_string())
        .collect();
    let mut months: Vec<(usize, String)> = Vec::new();
    if let Some(r) = rows.first() {
        for (i, w) in r["weeks"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .enumerate()
        {
            let m: String = w[0].as_str().unwrap_or("").chars().take(7).collect();
            if months.last().map(|x| x.1 != m).unwrap_or(true) {
                months.push((i, m));
            }
        }
    }
    let pts: f64 = st
        .events
        .iter()
        .filter(|e| day10(e) >= since)
        .map(contrib::escore)
        .sum();
    json!({"active": active.iter().filter(|a| slugs.contains(**a)).count(), "skills": rows.len(),
           "done": rows.iter().map(|r| r["done"].as_i64().unwrap_or(0)).sum::<i64>(),
           "total": rows.iter().map(|r| r["total"].as_i64().unwrap_or(0)).sum::<i64>(),
           "month_pts": py::fnum(py::round_to(pts, 1)),
           "months": months.iter().map(|(i, m)| json!([i, m])).collect::<Vec<_>>(), "weeks": TRACK_WEEKS})
}

pub fn day10(e: &Event) -> String {
    contrib::ts(e).chars().take(10).collect()
}

pub fn share_bars(st: &St, since: &str) -> Value {
    let by_skill: Vec<(String, String, f64, String)> = contrib::share(&st.events, "skill", since)
        .into_iter()
        .map(|(k, v)| match st.by_slug(&k) {
            Some(s) => (s.title.clone(), s.color.clone(), v, k),
            None => ("Unsorted".into(), "var(--heat-1)".into(), v, k),
        })
        .collect();
    let by_kind: Vec<(String, f64, String)> = contrib::share(&st.events, "kind", since)
        .into_iter()
        .map(|(k, v)| (contrib::kind_label(&k), v, k))
        .collect();
    let sum: f64 = by_skill.iter().map(|x| x.2).sum();
    let total = if sum == 0.0 { 1.0 } else { sum };
    json!({"skills": by_skill.iter().map(|(n, c, v, k)| json!([n, c, py::fnum(*v), py::fnum(v / total * 100.0), k])).collect::<Vec<_>>(),
           "kinds": by_kind.iter().map(|(n, v, k)| json!([n, py::fnum(*v), py::fnum(v / total * 100.0), k])).collect::<Vec<_>>(),
           "total": if sum == 0.0 { Value::from(1) } else { py::fnum(sum) }})
}

/// GitHub-style lines for a month: "Studied Statistics for 3h 20m in 5 sessions".
pub fn summarize(events: &[&Event], st: &St) -> Vec<Value> {
    let mut groups: IndexMap<(String, String), Vec<&Event>> = IndexMap::new();
    for e in events {
        groups
            .entry((contrib::skill_of(e).to_string(), contrib::kind(e)))
            .or_default()
            .push(e);
    }
    let mut items: Vec<((String, String), Vec<&Event>)> = groups.into_iter().collect();
    items.sort_by(|a, b| {
        let sa: f64 = a.1.iter().map(|x| contrib::escore(x)).sum();
        let sb: f64 = b.1.iter().map(|x| contrib::escore(x)).sum();
        (-sa).partial_cmp(&-sb).unwrap_or(std::cmp::Ordering::Equal)
    });
    let mut lines = Vec::new();
    for ((slug, kind), evs) in items {
        let known = st.by_slug(&slug);
        let name = known
            .map(|s| s.title.clone())
            .unwrap_or_else(|| "Unsorted".into());
        let n = evs.len();
        let amt: f64 = evs.iter().map(|x| contrib::amount(x)).sum();
        let s = if n != 1 { "s" } else { "" };
        let mut text = match kind.as_str() {
            "log" => format!("Studied {name} for {} in {n} session{s}", fmt_minutes(amt)),
            "lesson" => format!("Completed {n} lesson{s} in {name}"),
            "quiz" => format!(
                "Took {n} quiz{} in {name}, averaging {}%",
                if n != 1 { "zes" } else { "" },
                py::round_int(amt / n as f64 * 100.0)
            ),
            "read" => format!("Read {} pages for {name}", fmt_num(amt)),
            "highlight" => format!("Made {} highlights for {name}", fmt_num(amt)),
            "write" => format!("Wrote {} words for {name}", fmt_num(amt)),
            "source-note" => format!("Created {n} source note{s} for {name}"),
            "commit" => format!("Made {n} commit{s} in {name}'s repos"),
            _ => format!("{n} × {kind} in {name}"),
        };
        if known.is_none() {
            text = text
                .replace(&format!(" for {name}"), " (in Inbox)")
                .replace(&format!(" in {name}'s repos"), "")
                .replace(&format!(" in {name}"), " (in Inbox)");
        }
        let color = known
            .map(|s| s.color.clone())
            .unwrap_or_else(|| "var(--muted)".into());
        lines.push(json!({"text": text, "slug": slug, "kind": kind, "color": color}));
    }
    lines
}

/// The year in an ISO date string as an int.
pub fn year_of(e: &Event) -> Option<i64> {
    contrib::ts(e).get(..4).and_then(|y| y.parse().ok())
}

pub fn month_label(m: &str) -> String {
    contrib::date(&format!("{m}-01"))
        .map(|d| d.format("%B %Y").to_string())
        .unwrap_or_default()
}

pub fn week_name(d: NaiveDate) -> String {
    let w = d.iso_week();
    format!("{}-W{:02}", w.year(), w.week())
}

pub fn week_stats(st: &St) -> String {
    let monday = st.today - Duration::days(st.today.weekday().num_days_from_monday() as i64);
    let since = contrib::iso(monday);
    let prev = contrib::iso(monday - Duration::days(7));
    let week: Vec<&Event> = st.events.iter().filter(|e| day10(e) >= since).collect();
    let last: Vec<&Event> = st
        .events
        .iter()
        .filter(|e| prev <= day10(e) && day10(e) < since)
        .collect();
    let days = contrib::daily(&st.events, None);
    let pts = |v: &[&Event]| v.iter().map(|e| contrib::escore(e)).sum::<f64>();
    let mut lines = vec![
        format!("Week of {since} (today is {}). Points this week: {}, last week: {}. Current streak: {} days.",
                contrib::iso(st.today), py::fixed(pts(&week), 1), py::fixed(pts(&last), 1), contrib::streaks(&days, st.today).0),
        String::new(),
        "By skill this week:".into(),
    ];
    let week_owned: Vec<Event> = week.iter().map(|e| (*e).clone()).collect();
    for (slug, v) in contrib::share(&week_owned, "skill", "") {
        lines.push(format!("- {}: {} pts", st.title_of(&slug), py::fixed(v, 1)));
    }
    lines.push(String::new());
    lines.push("What was done:".into());
    for x in summarize(&week, st) {
        lines.push(format!("- {}", x["text"].as_str().unwrap_or("")));
    }
    let cutoff = contrib::iso(st.today - Duration::days(14));
    let quiet: Vec<String> = st
        .skills
        .iter()
        .filter(|s| {
            let l = last_active(st, &s.slug);
            (if l.is_empty() { "0".to_string() } else { l }) < cutoff
        })
        .map(|s| s.title.clone())
        .collect();
    if !quiet.is_empty() {
        lines.push(String::new());
        lines.push(format!("No activity for 2+ weeks: {}", quiet.join(", ")));
    }
    lines.push(String::new());
    lines.push("Next up lessons:".into());
    for s in &st.skills {
        if let Some(n) = next_up(s) {
            lines.push(format!("- {}: {} ({})", s.title, n.title, n.module));
        }
    }
    lines.join("\n")
}

pub fn goal_view(st: &St, g: &gl::Goal, rows: &IndexMap<String, Map<String, Value>>) -> Value {
    let items = gl::resolve(g, &st.skills);
    let started: Vec<&Map<String, Value>> = items
        .iter()
        .filter_map(|i| i.skill.and_then(|s| rows.get(&s.slug)))
        .collect();
    let done: i64 = started
        .iter()
        .map(|r| r["done"].as_i64().unwrap_or(0))
        .sum();
    let total: i64 = started
        .iter()
        .map(|r| r["total"].as_i64().unwrap_or(0))
        .sum();
    let entries: Vec<Value> = items
        .iter()
        .map(|i| {
            json!({"item": i.item, "skill": i.skill.map(Skill::to_value), "title": i.title,
                   "row": i.skill.and_then(|s| rows.get(&s.slug)).map(|r| Value::Object(r.clone()))})
        })
        .collect();
    json!({"g": g.to_value(), "entries": entries, "started": started.len(), "done": done, "total": total})
}
