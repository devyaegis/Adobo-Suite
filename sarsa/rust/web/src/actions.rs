//! The actions (server.py's POST routes): they change the Sarsa home, then redirect or answer with a page.

use crate::http::{self, redirect, url, Req, Resp};
use crate::pages::{self, obj, render, slug_args};
use crate::state::{self, St};
use crate::workspace::{self, READ_EXT, WRITE_EXT};
use regex::Regex;
use sarsa_core::activity;
use sarsa_core::frontmatter as fm;
use sarsa_core::store::{self, Lesson, Skill};
use sarsa_core::{goals as gl, py};
use serde_json::{json, Value};
use std::collections::HashSet;
use std::path::Path;
use std::sync::LazyLock;

fn rec(
    kind: &str,
    amount: Value,
    unit: &str,
    note: &str,
    skill: Option<&str>,
    extra: &[(&str, Value)],
) {
    let _ = activity::record(
        "sarsa",
        kind,
        amount,
        unit,
        None,
        note,
        skill,
        &store::home(),
        extra,
    );
}

fn opt(v: Option<&str>) -> Value {
    v.map(|s| Value::String(s.into())).unwrap_or(Value::Null)
}

/// back(default): the form's or query's `next` when it is a local path.
fn back(req: &Req, default: &str) -> Resp {
    let nxt = req
        .fopt("next")
        .filter(|v| !v.is_empty())
        .or_else(|| req.arg("next").filter(|v| !v.is_empty()))
        .unwrap_or("");
    redirect(if nxt.starts_with('/') && !nxt.starts_with("//") {
        nxt
    } else {
        default
    })
}

fn skill_url(slug: &str, q: &[(&str, String)]) -> String {
    url(&format!("/s/{slug}"), q)
}

fn ffloat(req: &Req, k: &str) -> Option<f64> {
    req.fopt(k).and_then(sarsa_core::parse_float)
}

fn fint(req: &Req, k: &str) -> Option<i64> {
    req.fopt(k).and_then(sarsa_core::parse_int)
}

fn truncate(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

// ------------------------------------------------------------------ study log
pub fn log(req: &Req, st: &St) -> Resp {
    let slug = req.f("skill");
    // `a or b or 0`: the first value that is set and not zero (NaN counts as set)
    let minutes = [ffloat(req, "minutes_other"), ffloat(req, "minutes")]
        .into_iter()
        .flatten()
        .find(|m| *m != 0.0)
        .unwrap_or(0.0);
    let note = truncate(py::strip(&req.f("note")), 300);
    let lid = req
        .fopt("lesson")
        .filter(|v| !v.is_empty())
        .map(String::from);
    if let Some(s) = st.by_slug(&slug) {
        if minutes > 0.0 {
            let lsn = lid.as_deref().and_then(|l| store::find_lesson(s, l));
            let n = if note.is_empty() {
                lsn.as_ref().map(|l| l.title.clone()).unwrap_or_default()
            } else {
                note.clone()
            };
            rec(
                "log",
                py::fnum(minutes),
                "min",
                &n,
                Some(&slug),
                &[
                    ("lesson", opt(lsn.as_ref().map(|l| l.id.as_str()))),
                    ("module", opt(lsn.as_ref().map(|l| l.module.as_str()))),
                ],
            );
            if let Some(l) = &lsn {
                if req.fopt("finished") == Some("on") && !l.done {
                    store::set_lesson(s, &l.id, true);
                    rec(
                        "lesson",
                        json!(1),
                        "lesson",
                        &l.title,
                        Some(&slug),
                        &[("lesson", json!(l.id)), ("module", json!(l.module))],
                    );
                }
            }
        }
    }
    back(req, "/")
}

pub fn checkin(req: &Req) -> Resp {
    if let Some(m) = fint(req, "mood") {
        if (1..=5).contains(&m) {
            rec(
                "checkin",
                json!(m),
                "mood",
                crate::jinja::MOODS[(m - 1) as usize],
                None,
                &[],
            );
        }
    }
    back(req, "/")
}

pub fn undo(req: &Req, eid: &str) -> Resp {
    rec("undo", json!(0), "", "", None, &[("target", json!(eid))]);
    back(req, "/")
}

pub fn toggle_lesson(req: &Req, s: &Skill, lid: &str) -> Resp {
    let done = req.fopt("done") == Some("1");
    if let Some(l) = store::set_lesson(s, lid, done) {
        if done {
            rec(
                "lesson",
                json!(1),
                "lesson",
                &l.title,
                Some(&s.slug),
                &[("lesson", json!(lid)), ("module", json!(l.module))],
            );
        } else {
            let evs = activity::read_events(&store::home());
            if let Some(e) = evs.iter().rev().find(|e| {
                e.get("kind").and_then(Value::as_str) == Some("lesson")
                    && e.get("lesson").and_then(Value::as_str) == Some(lid)
            }) {
                rec(
                    "undo",
                    json!(0),
                    "",
                    "",
                    None,
                    &[("target", e.get("id").cloned().unwrap_or(Value::Null))],
                );
            }
        }
    }
    back(req, &skill_url(&s.slug, &[("tab", "curriculum".into())]))
}

// ------------------------------------------------------------------ skills
static TAG_SPLIT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[,\n]").unwrap());
static COLOR: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^#[0-9a-fA-F]{6}$").unwrap());

fn lines_of(s: &str) -> Vec<String> {
    py::splitlines(s)
        .iter()
        .map(|p| py::strip(p).to_string())
        .filter(|p| !p.is_empty())
        .collect()
}

pub fn skill_settings(req: &Req, s: &Skill) -> Resp {
    let mut s = s.clone();
    let t = py::strip(req.fopt("title").unwrap_or(&s.title)).to_string();
    if !t.is_empty() {
        s.title = t;
    }
    s.goal = py::strip(&req.f("goal")).to_string();
    if let Some(l) = req.fopt("level").filter(|l| store::LEVELS.contains(l)) {
        s.level = l.to_string();
    }
    s.tags = TAG_SPLIT
        .split(&req.f("tags"))
        .filter(|t| !py::strip(t).is_empty())
        .map(|t| py::strip(t).trim_start_matches('#').to_string())
        .collect();
    s.paths = lines_of(&req.f("paths"));
    s.repos = lines_of(&req.f("repos"));
    let color = req.f("color");
    if COLOR.is_match(&color) && !color.ends_with('\n') {
        s.color = color;
    }
    s.pinned = req.fopt("pinned") == Some("on");
    store::save_skill(&s);
    redirect(&skill_url(
        &s.slug,
        &[("tab", "settings".into()), ("saved", "1".into())],
    ))
}

pub fn archive(s: &Skill) -> Resp {
    store::archive_skill(s);
    redirect(&url("/skills", &[("archived", s.title.clone())]))
}

pub fn pin(req: &Req, s: &Skill) -> Resp {
    let mut s = s.clone();
    s.pinned = !s.pinned;
    store::save_skill(&s);
    back(req, &format!("/s/{}", s.slug))
}

pub fn new_skill(req: &Req) -> Resp {
    let title = py::strip(&req.f("title")).to_string();
    if title.is_empty() {
        return redirect("/skills");
    }
    let s = store::create_skill(
        &title,
        &req.f("goal"),
        req.fopt("level").unwrap_or("new"),
        &req.f("tags"),
    );
    redirect(&skill_url(&s.slug, &[("tab", "curriculum".into())]))
}

// ------------------------------------------------------------------ curriculum
pub fn curriculum_save(req: &Req, s: &Skill) -> Resp {
    let mut text = req.f("text");
    if req.fopt("mode") == Some("append") && !py::strip(&text).is_empty() {
        let old = py::rstrip(&store::read_curriculum(s)).to_string();
        let body = py::splitlines(&text)
            .into_iter()
            .filter(|l| !l.starts_with("# "))
            .collect::<Vec<_>>()
            .join("\n");
        text = format!("{old}\n\n{}\n", py::strip(&body));
    }
    if !py::strip(&text).is_empty() {
        store::save_curriculum_text(s, &text);
    }
    redirect(&skill_url(&s.slug, &[("tab", "curriculum".into())]))
}

pub fn curriculum_edit(req: &Req, s: &Skill) -> Resp {
    let (lid, module, title) = (req.f("lesson"), req.f("module"), req.f("title"));
    let minutes = fint(req, "minutes");
    let ok = match req.f("action").as_str() {
        "edit" => store::edit_lesson(s, &lid, &title, minutes),
        "delete" => store::delete_lesson(s, &lid),
        "up" => store::move_lesson(s, &lid, -1),
        "down" => store::move_lesson(s, &lid, 1),
        "add" => store::add_lesson(s, &module, &title, minutes),
        "add_module" => store::add_module(s, &title),
        "rename_module" => store::rename_module(s, &module, &title),
        "delete_module" => store::delete_module(s, &module),
        _ => false,
    };
    let mut q = vec![("tab", "curriculum".to_string())];
    if !ok {
        q.push(("error", "Couldn't make that change".into()));
    }
    redirect(&skill_url(&s.slug, &q))
}

fn note_values(f: &fm::Fm, keys: &[&str]) -> Vec<String> {
    keys.iter()
        .flat_map(|k| sarsa_core::fm_values(fm::get(f, k)))
        .collect()
}

fn skill_tags(s: &Skill) -> HashSet<String> {
    let mut t: HashSet<String> = s.tags.iter().map(|x| x.to_lowercase()).collect();
    t.insert(s.slug.clone());
    t
}

/// Titles of source notes that belong to this skill (by tag).
fn source_titles(st: &St, s: &Skill) -> Vec<String> {
    let tags = skill_tags(s);
    let mut out = Vec::new();
    for d in store::notes_dirs(&st.cfg) {
        let d = py::expanduser(&d);
        if !Path::new(&d).is_dir() {
            continue;
        }
        for path in fm::find_notes(&d).into_iter().take(500) {
            let Ok(text) = py::read_text(&path) else {
                continue;
            };
            let f = fm::read(&text);
            let vals: HashSet<String> = note_values(&f, &["tags", "skills", "skill"])
                .iter()
                .map(|v| v.to_lowercase().trim_start_matches('#').to_string())
                .collect();
            if !tags.is_disjoint(&vals) {
                let t = fm::get(&f, "title")
                    .filter(|v| v.truthy())
                    .map(|v| v.py_str());
                out.push(t.unwrap_or_else(|| py::splitext(&py::basename(&path)).0));
            }
        }
    }
    out
}

pub fn curriculum_draft(req: &Req, st: &St, s: &Skill) -> Resp {
    let hours = ffloat(req, "hours").filter(|h| *h != 0.0);
    let h = hours.unwrap_or(4.0);
    let sources = source_titles(st, s);
    let done: Vec<String> = store::curriculum(s)
        .iter()
        .flat_map(|m| {
            m.lessons
                .iter()
                .filter(|l| l.done)
                .map(|l| l.title.clone())
                .collect::<Vec<_>>()
        })
        .collect();
    let (text, error) =
        match crate::ai::draft_curriculum(&s.title, &s.goal, &s.level, h, &sources, &done) {
            Ok(t) => (t, String::new()),
            Err(e) => (String::new(), e),
        };
    let hv = hours.map(py::fnum).unwrap_or(Value::from(4));
    pages::draft_page(
        req,
        st,
        s,
        json!({"text": text, "error": error, "hours": hv}),
    )
}

// ------------------------------------------------------------------ quizzes
static HL_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"^\s*[-*+]\s+[“"](?P<text>.+?)[”"](?:\s*\((?:pp?\.|page)\s*(?P<page>[\w\-–]+)\))?(?:\s*\*\[(?P<kind>\w+)\]\*)?\s*(?:\^[\w\-]+)?\s*$"#).unwrap()
});
static NOTE_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^\s*[-*+]\s+\*\*Note(?:\s*\((?:pp?\.|page)\s*(?P<page>[\w\-–]+)\))?:\*\*\s*(?P<text>.+?)\s*(?:\^[\w\-]+)?\s*$").unwrap()
});
static BQ_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^>\s?(?P<text>.+?)\s*\((?:pp?\.|page)\s*(?P<page>[\w\-–]+)\)\s*$").unwrap()
});

/// (page, text) of each highlight in a source note (sourcenote.parse_highlights).
fn highlights(text: &str) -> Vec<(String, String)> {
    let (_, body) = fm::split(text);
    let mut out = Vec::new();
    for line in py::splitlines(&body) {
        if let Some(m) = HL_RE.captures(&line) {
            out.push((
                m.name("page").map(|x| x.as_str()).unwrap_or("").to_string(),
                m["text"].to_string(),
            ));
        } else if let Some(m) = NOTE_RE.captures(&line) {
            out.push((
                m.name("page").map(|x| x.as_str()).unwrap_or("").to_string(),
                String::new(),
            ));
        } else if let Some(m) = BQ_RE.captures(&line) {
            out.push((
                m["page"].to_string(),
                m["text"].trim_matches([' ', '“', '”', '"']).to_string(),
            ));
        }
    }
    out
}

fn lesson_context(st: &St, s: &Skill, lsn: Option<&Lesson>) -> String {
    let text = py::splitlines(&store::read_curriculum(s));
    let mut ctx: Vec<String> = Vec::new();
    if let Some(l) = lsn {
        if let Some(first) = text.get(l.line) {
            ctx.push(first.clone());
        }
        for line in text.iter().skip(l.line + 1) {
            if !(line.starts_with(' ') || line.starts_with('\t')) {
                break;
            }
            ctx.push(py::strip(line).to_string());
        }
    }
    let tags = skill_tags(s);
    for d in store::notes_dirs(&st.cfg) {
        let d = py::expanduser(&d);
        if !Path::new(&d).is_dir() {
            continue;
        }
        for path in fm::find_notes(&d).into_iter().take(300) {
            let Ok(text) = py::read_text(&path) else {
                continue;
            };
            let f = fm::read(&text);
            let vals: HashSet<String> = note_values(&f, &["tags", "skills"])
                .iter()
                .map(|v| v.to_lowercase())
                .collect();
            if !tags.is_disjoint(&vals) {
                let title = fm::get(&f, "title")
                    .filter(|v| v.truthy())
                    .map(|v| v.py_str())
                    .unwrap_or_default();
                ctx.extend(
                    highlights(&text)
                        .into_iter()
                        .take(15)
                        .map(|(p, t)| format!("[{title}, p. {p}] {t}")),
                );
            }
        }
    }
    ctx.join("\n")
}

fn quiz_page(req: &Req, st: &St, s: &Skill, ctx: Value) -> Resp {
    let mut c = obj(ctx);
    c.insert("st".into(), st.value());
    c.insert("s".into(), s.to_value());
    render(req, st, slug_args(&s.slug), "quiz.html", c, 200)
}

pub fn quiz_start(req: &Req, st: &St, s: &Skill) -> Resp {
    let lsn = store::find_lesson(s, &req.f("lesson"));
    let module = req.f("module");
    let topic = lsn.as_ref().map(|l| l.title.clone()).unwrap_or_else(|| {
        if module.is_empty() {
            s.title.clone()
        } else {
            module.clone()
        }
    });
    let mut context = lesson_context(st, s, lsn.as_ref());
    if lsn.is_none() && !module.is_empty() {
        if let Some(m) = store::curriculum(s).into_iter().find(|m| m.title == module) {
            context = m
                .lessons
                .iter()
                .map(|x| format!("- {}", x.title))
                .collect::<Vec<_>>()
                .join("\n")
                + "\n"
                + &context;
        }
    }
    let (questions, error) = match crate::ai::make_quiz(&s.title, &topic, &context, 5) {
        Ok(q) => (q, String::new()),
        Err(e) => (vec![], e),
    };
    let module_out = lsn.as_ref().map(|l| l.module.clone()).unwrap_or(module);
    quiz_page(
        req,
        st,
        s,
        json!({"lesson": lsn.as_ref().map(state::lesson_value), "module": module_out, "topic": topic,
        "questions": questions, "error": error, "result": null, "answers": []}),
    )
}

pub fn quiz_grade(req: &Req, st: &St, s: &Skill) -> Resp {
    // json.loads, then len() and iteration: a list gives its items, a string its characters, an object its keys;
    // anything else (or bad JSON) is a TypeError/ValueError, a 500
    let raw: Value = match serde_json::from_str(req.fopt("questions").unwrap_or("[]")) {
        Ok(v) => v,
        Err(_) => return http::error_page(500),
    };
    let questions: Vec<String> = match &raw {
        Value::Array(a) => a.iter().map(sarsa_core::py_str).collect(),
        Value::String(t) => t.chars().map(String::from).collect(),
        Value::Object(m) => m.keys().cloned().collect(),
        _ => return http::error_page(500),
    };
    let answers: Vec<String> = (0..questions.len())
        .map(|i| req.f(&format!("a{i}")))
        .collect();
    let lsn = store::find_lesson(s, &req.f("lesson"));
    let module = req.f("module");
    let topic = req
        .fopt("topic")
        .map(String::from)
        .unwrap_or_else(|| s.title.clone());
    let (result, error) = match crate::ai::grade_quiz(
        &s.title,
        &topic,
        &questions,
        &answers,
        &lesson_context(st, s, lsn.as_ref()),
    ) {
        // ai.grade_quiz divides by the number of questions: none is a ZeroDivisionError, a 500
        Ok(_) if questions.is_empty() => return http::error_page(500),
        Ok(r) => (Some(r), String::new()),
        Err(e) if e == crate::ai::UNCAUGHT => return http::error_page(500),
        Err(e) => (None, e),
    };
    if let Some(r) = &result {
        rec(
            "quiz",
            r["score"].clone(),
            "score",
            &topic,
            Some(&s.slug),
            &[
                ("lesson", opt(lsn.as_ref().map(|l| l.id.as_str()))),
                (
                    "module",
                    opt(Some(module.as_str()).filter(|m| !m.is_empty())),
                ),
            ],
        );
        save_attempt(s, &topic, &questions, &answers, r);
    }
    quiz_page(
        req,
        st,
        s,
        json!({"lesson": lsn.as_ref().map(state::lesson_value), "module": module, "topic": topic,
        "questions": raw, "answers": answers, "error": error, "result": result}),
    )
}

fn save_attempt(s: &Skill, topic: &str, questions: &[String], answers: &[String], result: &Value) {
    let folder = py::pjoin(&[&s.folder(), "quizzes"]);
    let _ = std::fs::create_dir_all(&folder);
    let name = format!(
        "{}-{}.md",
        chrono::Local::now().format("%Y-%m-%d-%H%M"),
        truncate(&store::slugify(topic), 40)
    );
    let score = result["score"].as_f64().unwrap_or(0.0);
    let mut lines = vec![
        format!("# Quiz: {topic}"),
        String::new(),
        format!("Score: **{}%**", py::round_int(score * 100.0)),
        String::new(),
    ];
    for (i, q) in questions.iter().enumerate() {
        let it = &result["grades"][i];
        let a = answers
            .get(i)
            .filter(|a| !a.is_empty())
            .cloned()
            .unwrap_or_else(|| "_(no answer)_".into());
        lines.extend([
            format!("## {}. {q}", i + 1),
            String::new(),
            a,
            String::new(),
            format!(
                "> {}/2 · {}",
                sarsa_core::py_str(&it["score"]),
                it["feedback"].as_str().unwrap_or("")
            ),
            String::new(),
        ]);
    }
    if let Some(n) = result
        .get("next")
        .and_then(Value::as_str)
        .filter(|n| !n.is_empty())
    {
        lines.extend([
            "## Review next".to_string(),
            String::new(),
            n.to_string(),
            String::new(),
        ]);
    }
    let _ = py::write_text(py::pjoin(&[&folder, &name]), &lines.join("\n"));
}

// ------------------------------------------------------------------ workspace
static BAD_NAME: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"[<>:"/\\|?*\x00-\x1f]"#).unwrap());

fn ws_redirect(slug: &str, msg: &[(&str, String)]) -> Resp {
    let mut q = vec![("tab", "workspace".to_string())];
    q.extend(msg.iter().filter(|(_, v)| !v.is_empty()).cloned());
    redirect(&skill_url(slug, &q))
}

fn tool_env(st: &St, s: &Skill, key: &str) -> Vec<(String, String)> {
    let _ = std::fs::create_dir_all(s.notes_dir());
    if key == "kulo" {
        return vec![("KULO_NOTES_DIR".into(), s.notes_dir())];
    }
    let mut dirs = vec![s.notes_dir()];
    dirs.extend(store::notes_dirs(&st.cfg).iter().map(|d| py::expanduser(d)));
    let sep = if cfg!(windows) { ";" } else { ":" };
    vec![(
        "ADOBO_NOTES_DIRS".into(),
        dirs.into_iter()
            .filter(|d| Path::new(d).is_dir())
            .collect::<Vec<_>>()
            .join(sep),
    )]
}

fn workspace_file(st: &St, s: &Skill, path: &str) -> Option<String> {
    if path.is_empty()
        || !workspace::workspace(st, s)
            .allowed
            .contains(&py::path_key(path))
    {
        return None;
    }
    Some(py::path_str(py::abspath(path)))
}

pub fn ws_open(req: &Req, st: &St, s: &Skill) -> Resp {
    let tools = workspace::find();
    let Some(tool) = tools
        .get(req.f("tool").as_str())
        .filter(|t| t.key == "kulo" || t.key == "hain")
    else {
        return http::error_page(400);
    };
    let path = match req.fopt("file").filter(|f| !f.is_empty()) {
        Some(f) => match workspace_file(st, s, f) {
            Some(p) => Some(p),
            None => return http::error_page(400),
        },
        None => None,
    };
    if let Err(e) = workspace::open_in(tool, path.as_deref(), &tool_env(st, s, tool.key)) {
        return ws_redirect(&s.slug, &[("error", e)]);
    }
    let msg = match &path {
        Some(p) => format!("Opened {} in {}", py::basename(p), tool.label),
        None => format!("Opened {}", tool.label),
    };
    ws_redirect(&s.slug, &[("opened", msg)])
}

pub fn ws_analyse(req: &Req, st: &St, s: &Skill) -> Resp {
    let Some(pdf) = workspace_file(st, s, &req.f("file")) else {
        return http::error_page(400);
    };
    if !pdf.to_lowercase().ends_with(".pdf") {
        return http::error_page(400);
    }
    let notes = s.notes_dir();
    let _ = std::fs::create_dir_all(&notes);
    let tools = workspace::find();
    let use_ai = req.fopt("ai").unwrap_or("1") == "1";
    if let Err(e) = workspace::analyse(
        &tools["gisa"],
        &pdf,
        &notes,
        &s.slug,
        std::slice::from_ref(&s.slug),
        &py::pjoin(&[&store::home(), ".cache"]),
        use_ai,
    ) {
        return ws_redirect(&s.slug, &[("error", e)]);
    }
    ws_redirect(
        &s.slug,
        &[("opened", format!("Gisa is reading {}", py::basename(&pdf)))],
    )
}

fn exists(p: &str) -> bool {
    Path::new(p).exists()
}

pub fn ws_upload(req: &Req, s: &Skill) -> Resp {
    store::ensure_dirs(s);
    let mut saved = 0;
    for (filename, data) in &req.files {
        // ntpath.basename: "C:x.pdf" is "x.pdf"
        let base = py::basename(&filename.replace('\\', "/"));
        let base = base.as_str();
        let name = BAD_NAME
            .replace_all(base, "_")
            .trim_matches([' ', '.'])
            .to_string();
        let (stem, ext) = py::splitext(&name);
        let lext = ext.to_lowercase();
        if name.is_empty()
            || !(READ_EXT.contains(&lext.as_str()) || WRITE_EXT.contains(&lext.as_str()))
        {
            continue;
        }
        let folder = if READ_EXT.contains(&lext.as_str()) {
            s.files_dir()
        } else {
            s.writing_dir()
        };
        let mut dest = py::pjoin(&[&folder, &name]);
        let mut n = 2;
        while exists(&dest) {
            dest = py::pjoin(&[&folder, &format!("{stem} ({n}){ext}")]);
            n += 1;
        }
        if std::fs::write(&dest, data).is_ok() {
            saved += 1;
        }
    }
    if saved == 0 {
        return ws_redirect(
            &s.slug,
            &[(
                "error",
                "Nothing added: Sarsa takes PDFs, EPUBs and documents (.docx, .md, .txt).".into(),
            )],
        );
    }
    ws_redirect(
        &s.slug,
        &[(
            "opened",
            format!(
                "Added {saved} file{} to {}",
                if saved != 1 { "s" } else { "" },
                s.title
            ),
        )],
    )
}

pub fn ws_new_doc(req: &Req, st: &St, s: &Skill) -> Resp {
    let title = truncate(py::strip(&req.f("title")), 120);
    let title = if title.is_empty() {
        "Untitled".to_string()
    } else {
        title
    };
    let stem = BAD_NAME
        .replace_all(&title, "_")
        .trim_matches([' ', '.'])
        .to_string();
    let stem = if stem.is_empty() {
        "Untitled".to_string()
    } else {
        stem
    };
    store::ensure_dirs(s);
    let mut path = py::pjoin(&[&s.writing_dir(), &format!("{stem}.md")]);
    let mut n = 2;
    while exists(&path) {
        path = py::pjoin(&[&s.writing_dir(), &format!("{stem} ({n}).md")]);
        n += 1;
    }
    let _ = py::write_text(
        &path,
        &format!("---\nskill: \"[[{}]]\"\n---\n# {title}\n\n", s.title),
    );
    sarsa_core::vault::forget();
    let name = py::basename(&path);
    let wher = req.fopt("open").unwrap_or("hain");
    let tools = workspace::find();
    let opened: Result<Option<String>, String> = if wher == "obsidian" {
        workspace::open_uri(&format!(
            "obsidian://open?path={}",
            sarsa_core::graph::quote(&path, "/")
        ))
        .map(|_| Some(format!("Created {name} and opened it in Obsidian")))
    } else if wher == "hain" && tools["hain"].ready() {
        workspace::open_in(&tools["hain"], Some(&path), &tool_env(st, s, "hain"))
            .map(|_| Some(format!("Created {name} and opened it in Hain")))
    } else {
        Ok(None)
    };
    match opened {
        Ok(Some(m)) => ws_redirect(&s.slug, &[("opened", m)]),
        Ok(None) => ws_redirect(&s.slug, &[("opened", format!("Created {name}"))]),
        Err(e) => ws_redirect(
            &s.slug,
            &[(
                "error",
                format!("Created {name}, but couldn't open it: {e}"),
            )],
        ),
    }
}

// ------------------------------------------------------------------ sync, inbox, reviews, settings
pub fn sync_now(req: &Req, st: &St) -> Resp {
    let Ok(results) = pages::sync_repos(st)
        .iter()
        .map(|r| crate::sync::sync(r))
        .collect::<Result<Vec<Value>, String>>()
    else {
        return http::error_page(500);
    };
    crate::sync::remember(&store::home(), &results);
    sarsa_core::vault::forget();
    let ok = !results.is_empty() && results.iter().all(|r| r["ok"] == true);
    let nxt = req
        .fopt("next")
        .filter(|v| !v.is_empty())
        .unwrap_or("/settings");
    let sep = if nxt.contains('?') { "&" } else { "?" };
    let base = if nxt.starts_with('/') && !nxt.starts_with("//") {
        nxt
    } else {
        "/settings"
    };
    redirect(&format!(
        "{base}{sep}sync={}",
        if ok { "ok" } else { "fail" }
    ))
}

pub fn inbox_assign(req: &Req, st: &St) -> Resp {
    let slug = req.f("skill");
    let ids = http::get_all(&req.form, "id");
    if let Some(s) = st.by_slug(&slug) {
        for eid in &ids {
            rec(
                "assign",
                json!(0),
                "",
                "",
                Some(&slug),
                &[("target", json!(eid))],
            );
        }
        if req.fopt("rule") == Some("on") {
            let mut s = s.clone();
            let refs: HashSet<String> = st
                .events
                .iter()
                .filter(|e| {
                    e.get("id")
                        .map(|i| ids.contains(&sarsa_core::py_str(i)))
                        .unwrap_or(false)
                })
                .filter_map(|e| {
                    e.get("ref")
                        .filter(|r| sarsa_core::truthy(r))
                        .map(sarsa_core::py_str)
                })
                .collect();
            let mut folders: Vec<String> = refs
                .iter()
                .filter(|r| Path::new(r.as_str()).is_absolute())
                .map(|r| py::dirname(r))
                .collect::<HashSet<_>>()
                .into_iter()
                .collect();
            folders.sort();
            for f in folders {
                if !f.is_empty() && !s.paths.contains(&f) {
                    s.paths.push(f);
                }
            }
            store::save_skill(&s);
        }
    }
    redirect("/inbox")
}

pub fn review_write(st: &St) -> Resp {
    let stats = state::week_stats(st);
    let (notes, error) = match crate::ai::weekly_review(&stats) {
        Ok(n) => (n, String::new()),
        Err(e) => (String::new(), e),
    };
    let name = state::week_name(st.today);
    let review = if notes.is_empty() {
        format!("_Gisa was not available: {error}_")
    } else {
        notes
    };
    let text = format!("# Week {name}\n\n## Numbers\n\n{stats}\n\n## Gisa's review\n\n{review}\n");
    let dir = py::pjoin(&[&store::home(), "reviews"]);
    let _ = std::fs::create_dir_all(&dir);
    let _ = py::write_text(py::pjoin(&[&dir, &format!("{name}.md")]), &text);
    redirect(&format!("/reviews/{}", http_path(&name)))
}

/// A URL path segment as Werkzeug's url_for quotes it.
fn http_path(seg: &str) -> String {
    let mut out = String::new();
    for b in seg.as_bytes() {
        let c = *b as char;
        if c.is_ascii_alphanumeric() || "-._~!$&'()*+,;=:@".contains(c) {
            out.push(c);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

pub fn settings_save(req: &Req) -> Resp {
    let mut cfg = store::settings(true);
    cfg.insert("notes_dirs".into(), json!(lines_of(&req.f("notes_dirs"))));
    cfg.insert(
        "github_user".into(),
        json!(py::strip(&req.f("github_user"))),
    );
    cfg.insert("git_email".into(), json!(py::strip(&req.f("git_email"))));
    cfg.insert(
        "video_cookies".into(),
        json!(py::strip(&req.f("video_cookies")).to_lowercase()),
    );
    store::save_settings(&cfg);
    redirect("/settings?saved=1")
}

// ------------------------------------------------------------------ goals
static NAME_SPLIT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[\n,;]").unwrap());

fn split_names(text: &str) -> Vec<String> {
    NAME_SPLIT
        .split(text)
        .map(|x| py::strip_chars(x, " -*•\t").to_string())
        .filter(|x| !x.is_empty())
        .collect()
}

pub fn goal_new(req: &Req) -> Resp {
    let title = py::strip(&req.f("title")).to_string();
    if title.is_empty() {
        return redirect("/goals");
    }
    let g = gl::create_goal(&title, &req.f("notes"), &split_names(&req.f("skills")));
    redirect(&format!("/g/{}", g.slug))
}

pub fn goal_edit(req: &Req, st: &St, slug: &str) -> Resp {
    let Some(mut g) = gl::load_goal(slug) else {
        return pages::not_found(req, st, slug_args(slug));
    };
    let item = req.f("item");
    match req.f("action").as_str() {
        "add" => {
            gl::add_skills(&mut g, &split_names(&req.f("skills")));
        }
        "remove" => {
            gl::remove_skill(&mut g, &item);
        }
        "start" if g.skills.contains(&item) => {
            let s = store::create_skill(&item, "", "new", "");
            gl::mark_started(&mut g, &item, &s.slug);
            return redirect(&skill_url(&s.slug, &[("tab", "curriculum".into())]));
        }
        "save" => {
            let t = py::strip(&req.f("title")).to_string();
            if !t.is_empty() {
                g.title = t;
            }
            gl::save_goal(&g, Some(&req.f("notes")));
        }
        "delete" => {
            if std::fs::remove_file(g.path()).is_err() {
                return http::error_page(500);
            }
            return redirect("/goals");
        }
        _ => {}
    }
    redirect(&format!("/g/{slug}"))
}

// ------------------------------------------------------------------ add a skill from a link
pub fn import_link(req: &Req, st: &St) -> Resp {
    let mut url_s = py::strip(&req.f("url")).to_string();
    let pasted = py::strip(&req.f("text")).to_string();
    let goal_slug = req.f("goal");
    if !url_s.is_empty()
        && !url_s.to_lowercase().starts_with("http://")
        && !url_s.to_lowercase().starts_with("https://")
    {
        url_s = format!("https://{url_s}");
    }
    let g = if goal_slug.is_empty() {
        None
    } else {
        gl::load_goal(&goal_slug)
    };
    let goals: Vec<Value> = gl::goals().iter().map(gl::Goal::to_value).collect();
    let page = |ctx: serde_json::Map<String, Value>| {
        let mut c = obj(
            json!({"st": st.value(), "goals": goals, "url": url_s, "goal_slug": goal_slug, "plan": null, "error": "", "pasted": ""}),
        );
        c.extend(ctx);
        render(req, st, None, "import.html", c, 200)
    };
    let read = if !pasted.is_empty() {
        Ok((String::new(), pasted.clone()))
    } else if !url_s.is_empty() {
        crate::links::read(
            &url_s,
            &st.cfg
                .get("video_cookies")
                .map(sarsa_core::py_str)
                .unwrap_or_default(),
        )
    } else {
        Err("Paste a link or the page's text.".to_string())
    };
    let planned = read.and_then(|(title, text)| {
        crate::ai::plan_from_page(
            &title,
            &url_s,
            &text,
            g.as_ref().map(|g| g.title.as_str()).unwrap_or(""),
        )
        .map(|p| (title, p))
    });
    let (title, mut plan) = match planned {
        Ok(x) => x,
        Err(e) => return page(obj(json!({"error": e, "pasted": pasted}))),
    };
    let skill_name = plan["skill"].as_str().unwrap_or("").to_lowercase();
    let matched = st
        .skills
        .iter()
        .find(|s| s.title.to_lowercase() == skill_name);
    let known: Vec<String> = st
        .skills
        .iter()
        .map(|s| s.title.to_lowercase())
        .collect::<HashSet<_>>()
        .into_iter()
        .collect();
    let role = plan["role"].as_str().unwrap_or("").to_string();
    let g = g.or_else(|| {
        if role.is_empty() {
            None
        } else {
            gl::find_goal(&role)
        }
    });
    plan["curriculum"] = json!(store::strip_ids(plan["curriculum"].as_str().unwrap_or("")));
    let goal_out = match &g {
        Some(g) => g.slug.clone(),
        None if !role.is_empty() => "new".into(),
        None => String::new(),
    };
    page(obj(
        json!({"plan": plan, "page_title": title, "match": matched.map(Skill::to_value), "known": known, "goal_slug": goal_out}),
    ))
}

pub fn import_save(req: &Req, st: &St) -> Resp {
    let title = py::strip(&req.f("title")).to_string();
    let url_s = py::strip(&req.f("url")).to_string();
    let cur = req.f("curriculum");
    let target = st.by_slug(&req.f("target"));
    if title.is_empty() && target.is_none() {
        return redirect("/skills");
    }
    let s = match target {
        Some(s) => {
            let body = py::splitlines(&cur)
                .into_iter()
                .filter(|l| !l.starts_with("# "))
                .collect::<Vec<_>>()
                .join("\n");
            store::save_curriculum_text(
                s,
                &format!(
                    "{}\n\n{}\n",
                    py::rstrip(&store::read_curriculum(s)),
                    py::strip(&body)
                ),
            );
            s.clone()
        }
        None => {
            let s = store::create_skill(
                &title,
                &req.f("goal"),
                req.fopt("level").unwrap_or("new"),
                &req.f("tags"),
            );
            if cur.contains("- [ ]") {
                store::save_curriculum_text(&s, &cur);
            }
            s
        }
    };
    if !url_s.is_empty() {
        let text = py::rstrip(&py::read_text(s.readme()).unwrap_or_default()).to_string();
        if !text.contains(&url_s) {
            let _ = py::write_text(
                s.readme(),
                &format!(
                    "{text}\n\nRecommended path from <{url_s}> (added {}).\n",
                    sarsa_core::contrib::iso(st.today)
                ),
            );
        }
    }
    let choice = req.f("goal_choice");
    let mut g = if choice.is_empty() || choice == "new" {
        None
    } else {
        gl::load_goal(&choice)
    };
    let gt = py::strip(&req.f("goal_title")).to_string();
    if choice == "new" && !gt.is_empty() {
        g = Some(gl::create_goal(&gt, "", &[]));
    }
    if let Some(mut g) = g {
        let mut items = vec![s.slug.clone()];
        items.extend(http::get_all(&req.form, "key_skill"));
        gl::add_skills(&mut g, &items);
    }
    redirect(&skill_url(
        &s.slug,
        &[("tab", "curriculum".into()), ("imported", "1".into())],
    ))
}

// ------------------------------------------------------------------ projects
pub fn project_edit(req: &Req, st: &St, s: &Skill) -> Resp {
    let action = req.f("action");
    let uses: Vec<String> = http::get_all(&req.form, "uses")
        .into_iter()
        .filter(|u| st.by_slug(u).is_some() && *u != s.slug)
        .collect();
    if action == "add" && !py::strip(&req.f("title")).is_empty() {
        gl::create_project(
            &s.slug,
            &req.f("title"),
            req.fopt("status").unwrap_or("idea"),
            &req.f("link"),
            &uses,
            &req.f("description"),
        );
    } else if let Some(mut p) = gl::load_project(&s.slug, &req.f("project")) {
        let status = req.f("status");
        match action.as_str() {
            "save" => {
                let t = py::strip(&req.f("title")).to_string();
                if !t.is_empty() {
                    p.title = t;
                }
                if gl::STATUSES.contains(&status.as_str()) && req.fopt("status").is_some() {
                    p.status = status;
                }
                p.link = py::strip(&req.f("link")).to_string();
                p.uses = uses;
                gl::save_project(&p, Some(&req.f("description")));
            }
            "status" if gl::STATUSES.contains(&status.as_str()) && req.fopt("status").is_some() => {
                p.status = status;
                gl::save_project(&p, None);
            }
            "delete" => gl::delete_project(&p),
            _ => {}
        }
    }
    redirect(&skill_url(&s.slug, &[("tab", "projects".into())]))
}
