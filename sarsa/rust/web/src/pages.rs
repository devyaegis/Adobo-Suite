//! The pages (server.py's GET routes and the POST routes that answer with a page).

use crate::http::{self, Req, Resp};
use crate::jinja::{self, app_name};
use crate::state::{self, St};
use crate::workspace;
use chrono::Duration;
use indexmap::IndexMap;
use sarsa_core::contrib;
use sarsa_core::store::{self, Skill};
use sarsa_core::{goals as gl, py};
use serde_json::{json, Map, Value};

pub const TABS: [&str; 8] = [
    "overview",
    "workspace",
    "curriculum",
    "projects",
    "activity",
    "insights",
    "evaluate",
    "settings",
];

/// Everything server.py's context processor adds, plus `request`.
fn common(req: &Req, st: &St, view_args: Option<Value>) -> Map<String, Value> {
    let mut c = Map::new();
    let inbox = st
        .events
        .iter()
        .filter(|e| contrib::skill_of(e).is_empty())
        .count();
    let lessons: Map<String, Value> = st
        .skills
        .iter()
        .map(|s| {
            let v: Vec<Value> = store::curriculum(s)
                .iter()
                .flat_map(|m| {
                    m.lessons
                        .iter()
                        .filter(|l| !l.done)
                        .map(|l| json!({"id": l.id, "title": l.title, "module": m.title}))
                        .collect::<Vec<_>>()
                })
                .collect();
            (s.slug.clone(), Value::Array(v))
        })
        .collect();
    c.insert("nav_inbox".into(), inbox.into());
    c.insert("nav_skills".into(), st.skills_value());
    c.insert("nav_lessons".into(), Value::Object(lessons));
    c.insert("path".into(), req.path.clone().into());
    let shown = if req.arg("sync").map(|v| !v.is_empty()).unwrap_or(false) {
        crate::sync::last(&store::home())
    } else {
        Map::new()
    };
    c.insert("sync_shown".into(), Value::Object(shown));
    c.insert(
        "import_goals".into(),
        Value::Array(gl::goals().iter().map(gl::Goal::to_value).collect()),
    );
    let mut args = Map::new();
    for (k, v) in &req.args {
        args.entry(k.clone()).or_insert_with(|| v.clone().into());
    }
    c.insert(
        "request".into(),
        json!({"path": req.path, "full_path": req.full_path(), "method": req.method, "args": args,
                                       "view_args": view_args}),
    );
    c
}

pub fn render(
    req: &Req,
    st: &St,
    view_args: Option<Value>,
    name: &str,
    ctx: Map<String, Value>,
    status: u16,
) -> Resp {
    let mut all = common(req, st, view_args);
    all.extend(ctx);
    let env = jinja::env();
    let out = env
        .get_template(name)
        .and_then(|t| t.render(minijinja::Value::from_serialize(Value::Object(all))));
    match out {
        Ok(html) => Resp::html(status, html),
        Err(e) => {
            eprintln!("template {name}: {e:#}");
            http::error_page(500)
        }
    }
}

pub fn slug_args(slug: &str) -> Option<Value> {
    Some(json!({"slug": slug}))
}

pub fn not_found(req: &Req, st: &St, view_args: Option<Value>) -> Resp {
    let ctx = json!({"title": "Not found", "back": "/", "body": "# Not found\n\nThat page doesn't exist."});
    render(req, st, view_args, "page.html", obj(ctx), 404)
}

pub fn obj(v: Value) -> Map<String, Value> {
    match v {
        Value::Object(m) => m,
        _ => Map::new(),
    }
}

fn int_arg(req: &Req, k: &str) -> Option<i64> {
    req.arg(k).and_then(sarsa_core::parse_int)
}

// ------------------------------------------------------------------ profile
pub fn profile(req: &Req, st: &St) -> Resp {
    let year = int_arg(req, "year");
    let day = req.arg("day").unwrap_or("").to_string();
    let (grid, days) = state::grid_for(st, None, year);
    let (cur, longest) = contrib::streaks(&days, st.today);
    let since = contrib::iso(st.today - Duration::days(364));
    let mut years: Vec<i64> = st.events.iter().filter_map(state::year_of).collect();
    years.push(st.today.format("%Y").to_string().parse().unwrap_or(0));
    years.sort_unstable();
    years.dedup();
    years.reverse();
    let rows = state::skill_rows(st);
    let mut pinned: Vec<&Map<String, Value>> =
        rows.iter().filter(|r| r["s"]["pinned"] == true).collect();
    if pinned.is_empty() {
        pinned = rows.iter().collect();
        pinned.sort_by(|a, b| {
            state::fval(&b["score"])
                .partial_cmp(&state::fval(&a["score"]))
                .unwrap_or(std::cmp::Ordering::Equal)
        });
        pinned.truncate(6);
    }
    let shown: Vec<&sarsa_core::activity::Event> = st
        .events
        .iter()
        .filter(|e| day.is_empty() || state::day10(e) == day)
        .collect();
    let mut by_month: IndexMap<String, Vec<&sarsa_core::activity::Event>> = IndexMap::new();
    for e in &shown {
        by_month
            .entry(contrib::ts(e).chars().take(7).collect())
            .or_default()
            .push(e);
    }
    let mut keys: Vec<&String> = by_month.keys().collect();
    keys.sort();
    keys.reverse();
    let mut months = Vec::new();
    for m in keys.into_iter().take(4) {
        let lines = state::summarize(&by_month[m], st);
        let n = lines.len() as i64;
        months.push(json!([
            state::month_label(m),
            lines.into_iter().take(6).collect::<Vec<_>>(),
            n - 6
        ]));
    }
    let day_events: Vec<Value> = if day.is_empty() {
        vec![]
    } else {
        shown
            .iter()
            .rev()
            .take(50)
            .map(|e| Value::Object((*e).clone()))
            .collect()
    };
    let today = contrib::iso(st.today);
    let ctx = json!({"st": st.value(), "grid": grid, "year": year, "years": years, "cur": cur, "longest": longest,
        "mood": st.checkins.get(&today), "moods": state::mood_stats(st), "sessions": state::guided(st, 3),
        "totals": state::totals(&st.events, &since), "pinned": pinned.into_iter().take(6).collect::<Vec<_>>(),
        "share": state::share_bars(st, &since), "months": months, "day": day, "day_events": day_events});
    render(req, st, None, "profile.html", obj(ctx), 200)
}

// ------------------------------------------------------------------ skills
pub fn skills_page(req: &Req, st: &St) -> Resp {
    let q = py::strip(req.arg("q").unwrap_or("")).to_lowercase();
    let sort = req.arg("sort").unwrap_or("recent").to_string();
    let mut rows: Vec<Map<String, Value>> = state::skill_rows(st)
        .into_iter()
        .filter(|r| {
            let s = &r["s"];
            let tags: Vec<String> = s["tags"]
                .as_array()
                .map(|a| a.iter().map(sarsa_core::py_str).collect())
                .unwrap_or_default();
            q.is_empty()
                || format!("{} {}", s["title"].as_str().unwrap_or(""), tags.join(" "))
                    .to_lowercase()
                    .contains(&q)
        })
        .collect();
    let key = |r: &Map<String, Value>| -> Value {
        match sort.as_str() {
            "name" => r["s"]["title"].as_str().unwrap_or("").to_lowercase().into(),
            "progress" => {
                let t = r["total"].as_i64().unwrap_or(0);
                if t > 0 {
                    py::fnum(r["done"].as_i64().unwrap_or(0) as f64 / t as f64)
                } else {
                    Value::from(0)
                }
            }
            "effort" => r["score"].clone(),
            _ => r["last"].clone(),
        }
    };
    rows.sort_by(|a, b| {
        let o = sarsa_core::cmp_values(&key(a), &key(b));
        if sort != "name" {
            o.reverse()
        } else {
            o
        }
    });
    let view = if req.arg("view") == Some("tracker") {
        "tracker"
    } else {
        "list"
    };
    let track = if view == "tracker" {
        state::tracker(st, &mut rows)
    } else {
        Value::Null
    };
    let ctx =
        json!({"st": st.value(), "rows": rows, "q": q, "sort": sort, "view": view, "track": track});
    render(req, st, None, "skills.html", obj(ctx), 200)
}

fn modules_value(mods: &[store::Module]) -> Value {
    Value::Array(mods.iter().map(store::Module::to_value).collect())
}

fn streak_value(st: &St, slug: &str) -> Value {
    let (a, b) = contrib::streaks(&contrib::daily(&st.events, Some(slug)), st.today);
    json!([a, b])
}

fn module_time(mods: &[store::Module], evs: &[&sarsa_core::activity::Event]) -> Value {
    let mut where_: IndexMap<String, (String, i64)> = IndexMap::new();
    for m in mods {
        for l in &m.lessons {
            where_.insert(l.id.clone(), (m.title.clone(), l.minutes));
        }
    }
    let mut out: IndexMap<String, f64> = IndexMap::new();
    for e in evs {
        let Some(lid) = e.get("lesson").map(sarsa_core::py_str) else {
            continue;
        };
        if let Some((title, est)) = where_.get(&lid) {
            let k = contrib::kind(e);
            let add = if k == "log" {
                contrib::amount(e)
            } else if k == "lesson" {
                *est as f64
            } else {
                0.0
            };
            *out.entry(title.clone()).or_insert(0.0) += add;
        }
    }
    Value::Array(
        mods.iter()
            .map(|m| {
                json!([
                    m.title,
                    out.get(&m.title)
                        .map(|v| py::fnum(*v))
                        .unwrap_or(Value::from(0))
                ])
            })
            .collect(),
    )
}

fn mastery(mods: &[store::Module], evs: &[&sarsa_core::activity::Event]) -> Value {
    let mut quiz: IndexMap<String, Vec<f64>> = IndexMap::new();
    for e in evs {
        let m = e
            .get("module")
            .filter(|v| sarsa_core::truthy(v))
            .map(sarsa_core::py_str);
        if contrib::kind(e) == "quiz" {
            if let Some(m) = m {
                quiz.entry(m).or_default().push(contrib::amount(e));
            }
        }
    }
    let mut rows = Vec::new();
    for m in mods {
        let pct = if m.lessons.is_empty() {
            0.0
        } else {
            m.done() as f64 / m.lessons.len() as f64
        };
        let qs = quiz.get(&m.title).cloned().unwrap_or_default();
        let best = qs.iter().cloned().fold(None, |a: Option<f64>, x| {
            Some(a.map_or(x, |a| if x > a { x } else { a }))
        });
        let score = 0.6 * pct + best.map(|b| 0.4 * b).unwrap_or(0.0);
        let label = if score >= 0.9 {
            "Mastered"
        } else if score >= 0.7 {
            "Solid"
        } else if score >= 0.3 {
            "Learning"
        } else if score == 0.0 {
            "Not started"
        } else {
            "Started"
        };
        rows.push(json!({"m": m.to_value(), "pct": if m.lessons.is_empty() { Value::from(0) } else { py::fnum(pct) },
                         "quizzes": qs.len(), "best": best.map(py::fnum), "score": py::fnum(score), "label": label}));
    }
    Value::Array(rows)
}

fn glob_quizzes(folder: &str) -> Vec<String> {
    let dir = py::pjoin(&[folder, "quizzes"]);
    let mut v: Vec<String> = store::listdir_sorted(&dir)
        .into_iter()
        .filter(|n| n.ends_with(".md") && !n.starts_with('.'))
        .map(|n| py::pjoin(&[&dir, &n]))
        .collect();
    v.sort();
    v.reverse();
    v.truncate(12);
    v
}

/// The context every skill tab shares.
fn skill_ctx(st: &St, s: &Skill, tab: &str) -> (Map<String, Value>, Vec<store::Module>) {
    let mods = store::curriculum(s);
    let (done, total) = state::progress(s);
    let evs: Vec<&sarsa_core::activity::Event> = st
        .events
        .iter()
        .filter(|e| contrib::skill_of(e) == s.slug)
        .collect();
    let evs_owned: Vec<sarsa_core::activity::Event> = evs.iter().map(|e| (*e).clone()).collect();
    let goals = gl::goals();
    let ctx = json!({"st": st.value(), "s": s.to_value(), "tab": tab, "tabs": TABS, "mods": modules_value(&mods),
        "done": done, "total": total, "nxt": state::next_up(s).map(|l| state::lesson_value(&l)),
        "streak": streak_value(st, &s.slug), "evs": evs_owned, "t": state::totals(&evs_owned, ""),
        "skill_goals": gl::goals_for(&s.slug, &goals, &st.skills).iter().map(gl::Goal::to_value).collect::<Vec<_>>(),
        "n_projects": gl::projects(&s.slug).len()});
    (obj(ctx), mods)
}

pub fn skill_page(req: &Req, st: &St, slug: &str) -> Resp {
    let Some(s) = st.by_slug(slug) else {
        return not_found(req, st, slug_args(slug));
    };
    let tab = req
        .arg("tab")
        .filter(|t| TABS.contains(t))
        .unwrap_or("overview");
    let (mut ctx, mods) = skill_ctx(st, s, tab);
    let evs: Vec<&sarsa_core::activity::Event> = st
        .events
        .iter()
        .filter(|e| contrib::skill_of(e) == slug)
        .collect();
    let days = contrib::daily(&st.events, Some(slug));
    let recent = |n: usize| {
        Value::Array(
            evs.iter()
                .rev()
                .take(n)
                .map(|e| Value::Object((*e).clone()))
                .collect(),
        )
    };
    if tab == "projects" {
        ctx.insert(
            "projects".into(),
            Value::Array(
                gl::projects(slug)
                    .iter()
                    .map(gl::Project::to_value)
                    .collect(),
            ),
        );
        ctx.insert(
            "used_in".into(),
            Value::Array(
                gl::projects_using(slug, &st.skills)
                    .iter()
                    .map(gl::Project::to_value)
                    .collect(),
            ),
        );
        ctx.insert("statuses".into(), json!(gl::STATUSES));
    }
    match tab {
        "overview" => {
            ctx.insert("grid".into(), state::grid_for(st, Some(slug), None).0);
            ctx.insert("recent".into(), recent(8));
        }
        "activity" => {
            ctx.insert("recent".into(), recent(300));
        }
        "insights" => {
            ctx.insert("weeks".into(), state::weekly_value(&days, st.today, 26));
            let owned: Vec<_> = evs.iter().map(|e| (*e).clone()).collect();
            ctx.insert(
                "kinds".into(),
                Value::Array(
                    contrib::share(&owned, "kind", "")
                        .into_iter()
                        .map(|(k, v)| json!([contrib::kind_label(&k), py::fnum(v)]))
                        .collect(),
                ),
            );
            let mut by_app: IndexMap<String, f64> = IndexMap::new();
            for e in &evs {
                let a = e.get("app").map(sarsa_core::py_str).unwrap_or_default();
                *by_app.entry(app_name(&a)).or_insert(0.0) += contrib::escore(e);
            }
            let mut apps: Vec<(String, f64)> = by_app.into_iter().collect();
            apps.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
            ctx.insert(
                "apps".into(),
                Value::Array(
                    apps.into_iter()
                        .map(|(k, v)| json!([k, py::fnum(v)]))
                        .collect(),
                ),
            );
            ctx.insert("modtime".into(), module_time(&mods, &evs));
        }
        "evaluate" => {
            ctx.insert("mastery".into(), mastery(&mods, &evs));
            ctx.insert("attempts".into(), json!(glob_quizzes(&s.folder())));
        }
        "workspace" => {
            let ws = workspace::workspace(st, s);
            ctx.insert("ws".into(), workspace::ws_value(&ws));
            ctx.insert("tools".into(), workspace::tools_value(&workspace::find()));
            ctx.insert("jobs".into(), workspace::jobs_for(slug));
            ctx.insert("notes_target".into(), s.notes_dir().into());
        }
        "settings" => {
            let errs: Map<String, Value> = st
                .git_errors
                .iter()
                .filter(|(k, _)| s.repos.contains(k))
                .map(|(k, v)| (k.clone(), v.clone().into()))
                .collect();
            ctx.insert("git_errors".into(), Value::Object(errs));
        }
        _ => {}
    }
    ctx.insert("draft".into(), Value::Null);
    render(req, st, slug_args(slug), "skill.html", ctx, 200)
}

/// /s/<slug>/curriculum/draft answers with the curriculum tab and Gisa's draft (or why there is none).
pub fn draft_page(req: &Req, st: &St, s: &Skill, draft: Value) -> Resp {
    let mods = store::curriculum(s);
    let (d, t) = state::progress(s);
    let ctx = json!({"st": st.value(), "s": s.to_value(), "tab": "curriculum", "tabs": TABS, "mods": modules_value(&mods),
        "done": d, "total": t, "nxt": state::next_up(s).map(|l| state::lesson_value(&l)),
        "streak": streak_value(st, &s.slug), "evs": [], "t": {}, "draft": draft});
    render(req, st, slug_args(&s.slug), "skill.html", obj(ctx), 200)
}

pub fn quiz_attempt(req: &Req, st: &St, slug: &str, name: &str) -> Resp {
    let Some(s) = st.by_slug(slug) else {
        return not_found(req, st, json!({"slug": slug, "name": name}).into());
    };
    let path = py::pjoin(&[&s.folder(), "quizzes", &py::basename(name)]);
    if !std::path::Path::new(&path).is_file() {
        return not_found(req, st, json!({"slug": slug, "name": name}).into());
    }
    let body = py::read_text(&path).unwrap_or_default();
    let ctx = json!({"title": format!("{} · quiz", s.title), "back": http::url(&format!("/s/{slug}"), &[("tab", "evaluate".into())]), "body": body});
    render(
        req,
        st,
        Some(json!({"slug": slug, "name": name})),
        "page.html",
        obj(ctx),
        200,
    )
}

// ------------------------------------------------------------------ graph, inbox, reviews, settings, goals
pub fn graph(req: &Req, st: &St, as_json: bool) -> Resp {
    let scope = req.arg("skill").unwrap_or("").to_string();
    if !scope.is_empty() && st.by_slug(&scope).is_none() {
        return not_found(req, st, None);
    }
    let mode = if req.arg("mode") == Some("all") {
        "all"
    } else {
        "skills"
    };
    let depth = req
        .arg("depth")
        .and_then(sarsa_core::parse_int)
        .unwrap_or(2)
        .clamp(1, 3);
    let linked = |s: &Skill| workspace::linked(st, s);
    let data = sarsa_core::graph::build(
        &st.skills,
        &linked,
        if scope.is_empty() { None } else { Some(&scope) },
        mode,
        depth,
    );
    if as_json {
        let mut body = py::dumps(&data, &py::FLASK_JSONIFY);
        body.push('\n');
        return Resp {
            status: 200,
            headers: vec![("Content-Type".into(), "application/json".into())],
            body: body.into_bytes(),
        };
    }
    let ctx = json!({"st": st.value(), "scope": st.by_slug(&scope).map(Skill::to_value), "mode": mode, "depth": depth, "data": data});
    render(req, st, None, "graph.html", obj(ctx), 200)
}

pub fn inbox(req: &Req, st: &St) -> Resp {
    let items: Vec<Value> = st
        .events
        .iter()
        .filter(|e| contrib::skill_of(e).is_empty())
        .rev()
        .map(|e| Value::Object(e.clone()))
        .collect();
    let more = items.len().saturating_sub(200);
    let ctx = json!({"st": st.value(), "items": items.into_iter().take(200).collect::<Vec<_>>(), "more": more});
    render(req, st, None, "inbox.html", obj(ctx), 200)
}

pub fn reviews(req: &Req, st: &St) -> Resp {
    let dir = py::pjoin(&[&store::home(), "reviews"]);
    let mut files: Vec<String> = store::listdir_sorted(&dir)
        .into_iter()
        .filter(|n| n.ends_with(".md") && !n.starts_with('.'))
        .collect();
    files.reverse();
    let files: Vec<String> = files.iter().map(|f| f[..f.len() - 3].to_string()).collect();
    let ctx = json!({"st": st.value(), "files": files, "current": state::week_name(st.today), "stats": state::week_stats(st),
                     "error": req.arg("error").unwrap_or("")});
    render(req, st, None, "reviews.html", obj(ctx), 200)
}

pub fn review_page(req: &Req, st: &St, name: &str) -> Resp {
    let path = py::pjoin(&[
        &store::home(),
        "reviews",
        &format!("{}.md", py::basename(name)),
    ]);
    if !std::path::Path::new(&path).is_file() {
        return not_found(req, st, Some(json!({"name": name})));
    }
    let ctx = json!({"title": format!("Week {name}"), "back": "/reviews", "body": py::read_text(&path).unwrap_or_default()});
    render(
        req,
        st,
        Some(json!({"name": name})),
        "page.html",
        obj(ctx),
        200,
    )
}

pub fn sync_repos(st: &St) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut starts = vec![store::home()];
    starts.extend(st.skills.iter().map(Skill::home_dir));
    for start in starts {
        if let Some(r) = crate::sync::repo_of(&start) {
            if !out.contains(&r) {
                out.push(r);
            }
        }
    }
    out
}

pub fn settings(req: &Req, st: &St) -> Resp {
    let cfg = store::settings(true);
    let repos: Vec<Value> = sync_repos(st)
        .iter()
        .map(|r| crate::sync::status(r))
        .collect();
    let ctx = json!({"st": st.value(), "cfg": cfg, "home": store::home(), "email": crate::gitsrc::git_email(),
        "tools": workspace::tools_value(&workspace::find()), "repos": repos, "last_sync": crate::sync::last(&store::home()),
        "pointer": sarsa_core::activity::pointer_file()});
    render(req, st, None, "settings.html", obj(ctx), 200)
}

pub fn row_map(st: &St) -> IndexMap<String, Map<String, Value>> {
    state::skill_rows(st)
        .into_iter()
        .map(|r| (r["s"]["slug"].as_str().unwrap_or("").to_string(), r))
        .collect()
}

pub fn goals_page(req: &Req, st: &St) -> Resp {
    let rows = row_map(st);
    let views: Vec<Value> = gl::goals()
        .iter()
        .map(|g| state::goal_view(st, g, &rows))
        .collect();
    render(
        req,
        st,
        None,
        "goals.html",
        obj(json!({"st": st.value(), "views": views})),
        200,
    )
}

pub fn goal_page(req: &Req, st: &St, slug: &str) -> Resp {
    let Some(g) = gl::load_goal(slug) else {
        return not_found(req, st, slug_args(slug));
    };
    let rows = row_map(st);
    let mut view = obj(state::goal_view(st, &g, &rows));
    let slugs: Vec<String> = gl::resolve(&g, &st.skills)
        .iter()
        .filter_map(|i| i.skill.map(|s| s.slug.clone()))
        .collect();
    let projs: Vec<Value> = st
        .skills
        .iter()
        .filter(|s| slugs.contains(&s.slug))
        .flat_map(|s| gl::projects(&s.slug))
        .map(|p| p.to_value())
        .collect();
    view.insert("st".into(), st.value());
    view.insert("projects".into(), Value::Array(projs));
    render(req, st, slug_args(slug), "goal.html", view, 200)
}
