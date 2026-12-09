//! Skills and curricula as plain Markdown in the Sarsa home (port of store.py).
//!   skills/<slug>/README.md       frontmatter + text
//!   skills/<slug>/CURRICULUM.md   "## Module" headings and "- [ ] Lesson (~45m) ^l-ab12" checkboxes
//!   sarsa.json                     app settings

use crate::frontmatter::{self as fm, Set, Val};
use crate::{activity, py};
use regex::Regex;
use serde::Serialize;
use serde_json::{Map, Value};
use std::path::Path;
use std::sync::LazyLock;

pub const PALETTE: [&str; 8] = [
    "#6f74e0", "#e0849f", "#4fa3d9", "#e3a15c", "#9b6fd6", "#3fb3a3", "#d46a6a", "#7d86c8",
];
pub const LEVELS: [&str; 4] = ["new", "beginner", "intermediate", "advanced"];

pub fn home() -> String {
    activity::sarsa_home()
}

/// Create the Sarsa home and (with `remember`) point the other apps at it. SARSA_NO_POINTER=1 turns the pointer off.
pub fn ensure_home(path: Option<&str>, remember: bool) -> String {
    let h = path.map(|s| s.to_string()).unwrap_or_else(home);
    let remember = remember
        && std::env::var("SARSA_NO_POINTER")
            .map(|v| v.is_empty())
            .unwrap_or(true);
    for d in ["skills", "activity", "reviews", ".cache"] {
        let _ = std::fs::create_dir_all(Path::new(&h).join(d));
    }
    let gi = Path::new(&h).join(".gitignore");
    if !gi.exists() {
        let _ = py::write_text(&gi, ".cache/\n");
    }
    if !remember {
        return h;
    }
    let pf = activity::pointer_file();
    if let Some(parent) = Path::new(&pf).parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let cur = std::fs::read_to_string(&pf)
        .map(|s| py::strip(&s).to_string())
        .unwrap_or_default();
    let want = py::path_str(py::abspath(&h));
    if py::normcase(&py::path_str(py::abspath(if cur.is_empty() {
        ""
    } else {
        &cur
    }))) != py::normcase(&want)
    {
        let _ = py::write_text(&pf, &want);
    }
    h
}

// ------------------------------------------------------------------ settings
/// sarsa.json; relative notes folders resolve against the vault that holds the home.
pub fn settings(raw: bool) -> Map<String, Value> {
    let mut path = Path::new(&home()).join("sarsa.json");
    if !path.exists() {
        path = Path::new(&home()).join("isip.json");
    }
    let Ok(text) = py::read_text(&path) else {
        return Map::new();
    };
    let mut d = match serde_json::from_str::<Value>(&text) {
        Ok(Value::Object(m)) => m,
        Ok(_) => Map::new(),
        Err(_) => return Map::new(),
    };
    if !raw {
        if let Some(Value::Array(dirs)) = d.get("notes_dirs").cloned() {
            let v: Vec<Value> = dirs
                .iter()
                .map(crate::py_str)
                .filter(|x| !py::strip(x).is_empty())
                .map(|x| Value::String(resolve_dir(&x)))
                .collect();
            d.insert("notes_dirs".into(), Value::Array(v));
        }
    }
    d
}

/// The resolved notes folders from settings.
pub fn notes_dirs(cfg: &Map<String, Value>) -> Vec<String> {
    match cfg.get("notes_dirs") {
        Some(Value::Array(a)) => a.iter().map(crate::py_str).collect(),
        _ => vec![],
    }
}

pub fn base_dir() -> String {
    let h = py::abspath(home());
    let mut p = h.clone();
    loop {
        if p.join(".obsidian").is_dir() {
            return py::path_str(p);
        }
        match p.parent() {
            Some(parent) if parent != p => p = parent.to_path_buf(),
            _ => return py::path_str(h),
        }
    }
}

pub fn resolve_dir(d: &str) -> String {
    let d = py::expanduser(py::strip(d));
    let p = Path::new(&d);
    py::path_str(py::normpath(&if p.is_absolute() {
        p.to_path_buf()
    } else {
        Path::new(&base_dir()).join(p)
    }))
}

pub fn save_settings(d: &Map<String, Value>) {
    let _ = py::write_text(
        Path::new(&home()).join("sarsa.json"),
        &py::dumps_indent(&Value::Object(d.clone()), 2),
    );
}

// ------------------------------------------------------------------ skills
pub fn list_of(v: Option<&Val>) -> Vec<String> {
    match v {
        Some(Val::L(l)) => l
            .iter()
            .map(|x| py::strip(&x.py_str()).to_string())
            .filter(|x| !x.is_empty())
            .collect(),
        Some(Val::S(s)) if !py::strip(s).is_empty() => s
            .split(',')
            .map(|x| py::strip(x).to_string())
            .filter(|x| !x.is_empty())
            .collect(),
        _ => vec![],
    }
}

/// _list for a form field (a plain string).
pub fn list_str(s: &str) -> Vec<String> {
    list_of(Some(&Val::S(s.to_string())))
}

fn bool_of(v: Option<&Val>) -> bool {
    let s = v.map(|v| v.py_str()).unwrap_or_else(|| "None".into());
    matches!(
        py::strip(&s).to_lowercase().as_str(),
        "true" | "yes" | "1" | "on"
    )
}

/// A folder rule may be a glob (~/Vault/Stats/**): the folder is the part before the wildcard.
pub fn folder_of(pattern: &str) -> String {
    let p = py::expanduser(pattern);
    for (i, ch) in p.char_indices() {
        if matches!(ch, '*' | '?' | '[') {
            return py::dirname(&p[..i]);
        }
    }
    p
}

static NON_ALNUM: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[^a-zA-Z0-9]+").unwrap());

pub fn slugify(title: &str) -> String {
    use unicode_normalization::UnicodeNormalization;
    let ascii: String = title.nfkd().filter(|c| c.is_ascii()).collect();
    let s = NON_ALNUM
        .replace_all(&ascii, "-")
        .trim_matches('-')
        .to_lowercase();
    let s: String = s.chars().take(48).collect();
    if s.is_empty() {
        "skill".into()
    } else {
        s
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct Skill {
    pub slug: String,
    pub title: String,
    pub goal: String,
    pub level: String,
    pub tags: Vec<String>,
    pub paths: Vec<String>,
    pub repos: Vec<String>,
    pub color: String,
    pub pinned: bool,
    pub created: String,
    pub body: String,
}

impl Skill {
    /// The README text beyond the generated "# Title" + goal lines.
    pub fn notes(&self) -> String {
        let lines = py::splitlines(py::strip(&self.body));
        let rest: Vec<String> = if lines.first().map(|l| l.starts_with("# ")).unwrap_or(false) {
            lines[1..].to_vec()
        } else {
            lines
        };
        let rest = py::strip(&rest.join("\n")).to_string();
        if rest == py::strip(&self.goal) {
            String::new()
        } else {
            rest
        }
    }
    pub fn folder(&self) -> String {
        py::pjoin(&[&home(), "skills", &self.slug])
    }
    pub fn home_dir(&self) -> String {
        for p in &self.paths {
            let f = folder_of(p);
            if Path::new(&f).is_dir() {
                let old = py::pjoin(&[&f, "Isip"]);
                return if Path::new(&old).is_dir()
                    && !Path::new(&py::pjoin(&[&f, "Sarsa"])).is_dir()
                {
                    old
                } else {
                    py::pjoin(&[&f, "Sarsa"])
                };
            }
        }
        self.folder()
    }
    pub fn files_dir(&self) -> String {
        py::pjoin(&[&self.home_dir(), "files"])
    }
    pub fn writing_dir(&self) -> String {
        py::pjoin(&[&self.home_dir(), "writing"])
    }
    pub fn notes_dir(&self) -> String {
        py::pjoin(&[&self.home_dir(), "notes"])
    }
    pub fn workdirs(&self) -> Vec<String> {
        let mut v = vec![self.folder()];
        v.extend(self.paths.iter().cloned());
        v
    }
    pub fn readme(&self) -> String {
        py::pjoin(&[&self.folder(), "README.md"])
    }
    pub fn curriculum_path(&self) -> String {
        py::pjoin(&[&self.folder(), "CURRICULUM.md"])
    }
    /// Everything a template can read from a skill (fields and properties).
    pub fn to_value(&self) -> Value {
        let mut m = match serde_json::to_value(self) {
            Ok(Value::Object(m)) => m,
            _ => Map::new(),
        };
        for (k, v) in [
            ("notes", self.notes()),
            ("folder", self.folder()),
            ("home_dir", self.home_dir()),
            ("files_dir", self.files_dir()),
            ("writing_dir", self.writing_dir()),
            ("notes_dir", self.notes_dir()),
            ("readme", self.readme()),
            ("curriculum_path", self.curriculum_path()),
        ] {
            m.insert(k.into(), Value::String(v));
        }
        m.insert(
            "workdirs".into(),
            Value::Array(self.workdirs().into_iter().map(Value::String).collect()),
        );
        Value::Object(m)
    }
}

pub fn load_skill(slug: &str) -> Option<Skill> {
    let path = py::pjoin(&[&home(), "skills", slug, "README.md"]);
    let text = py::read_text(&path).ok()?;
    let f = fm::read(&text);
    let (_, body) = fm::split(&text);
    Some(Skill {
        slug: slug.into(),
        title: fm::get_str(&f, "title", slug),
        goal: fm::get_str(&f, "goal", ""),
        level: fm::get_str(&f, "level", "new"),
        tags: list_of(fm::get(&f, "tags")),
        paths: list_of(fm::get(&f, "paths")),
        repos: list_of(fm::get(&f, "repos")),
        color: fm::get_str(&f, "color", ""),
        pinned: bool_of(fm::get(&f, "pinned")),
        created: fm::get_str(&f, "created", ""),
        body,
    })
}

/// sorted(os.listdir(dir)), or [] when it is missing.
pub fn listdir_sorted(dir: &str) -> Vec<String> {
    let mut v: Vec<String> = std::fs::read_dir(dir)
        .map(|rd| {
            rd.flatten()
                .map(|e| e.file_name().to_string_lossy().to_string())
                .collect()
        })
        .unwrap_or_default();
    v.sort();
    v
}

pub fn skills() -> Vec<Skill> {
    let root = py::pjoin(&[&home(), "skills"]);
    let mut out: Vec<Skill> = listdir_sorted(&root)
        .iter()
        .filter_map(|n| load_skill(n))
        .collect();
    for (i, s) in out.iter_mut().enumerate() {
        if s.color.is_empty() {
            s.color = PALETTE[i % PALETTE.len()].into();
        }
    }
    out
}

pub fn save_skill(s: &Skill) {
    let _ = std::fs::create_dir_all(s.folder());
    let mut text = if Path::new(&s.readme()).exists() {
        py::read_text(s.readme()).unwrap_or_default()
    } else {
        String::new()
    };
    if text.is_empty() {
        text = format!("# {}\n\n{}\n", s.title, s.goal);
    }
    let text = fm::update(
        &text,
        &[
            ("title", Set::S(s.title.clone())),
            ("goal", Set::S(s.goal.clone())),
            ("level", Set::S(s.level.clone())),
            ("tags", Set::L(s.tags.clone())),
            ("paths", Set::L(s.paths.clone())),
            ("repos", Set::L(s.repos.clone())),
            ("color", Set::S(s.color.clone())),
            (
                "pinned",
                Set::S(if s.pinned { "true" } else { "false" }.into()),
            ),
            ("created", Set::S(s.created.clone())),
        ],
    );
    let _ = py::write_text(s.readme(), &text);
}

/// writing/, notes/ and files/ exist from the start; a .gitkeep keeps empty ones in git.
pub fn ensure_dirs(s: &Skill) {
    for d in [s.writing_dir(), s.notes_dir(), s.files_dir()] {
        if std::fs::create_dir_all(&d).is_ok() {
            let empty = std::fs::read_dir(&d)
                .map(|mut r| r.next().is_none())
                .unwrap_or(false);
            if empty {
                let _ = std::fs::write(Path::new(&d).join(".gitkeep"), "");
            }
        }
    }
}

/// Move a skill's folder to <home>/archive/ (nothing is deleted).
pub fn archive_skill(s: &Skill) -> String {
    let root = py::pjoin(&[&home(), "archive"]);
    let _ = std::fs::create_dir_all(&root);
    let mut dest = py::pjoin(&[&root, &s.slug]);
    let mut n = 2;
    while Path::new(&dest).exists() {
        dest = py::pjoin(&[&root, &format!("{}-{}", s.slug, n)]);
        n += 1;
    }
    let _ = std::fs::rename(s.folder(), &dest);
    dest
}

pub fn today_real() -> String {
    chrono::Local::now()
        .date_naive()
        .format("%Y-%m-%d")
        .to_string()
}

pub fn create_skill(title: &str, goal: &str, level: &str, tags: &str) -> Skill {
    let base = slugify(title);
    let mut slug = base.clone();
    let mut n = 2;
    while Path::new(&py::pjoin(&[&home(), "skills", &slug])).exists() {
        slug = format!("{base}-{n}");
        n += 1;
    }
    let existing = skills().len();
    let mut t = list_str(tags);
    if t.is_empty() {
        t = vec![slug.clone()];
    }
    let s = Skill {
        slug: slug.clone(),
        title: py::strip(title).into(),
        goal: py::strip(goal).into(),
        level: if LEVELS.contains(&level) {
            level.into()
        } else {
            "new".into()
        },
        tags: t,
        paths: vec![],
        repos: vec![],
        color: PALETTE[existing % PALETTE.len()].into(),
        pinned: false,
        created: today_real(),
        body: String::new(),
    };
    save_skill(&s);
    if !Path::new(&s.curriculum_path()).exists() {
        let _ = py::write_text(s.curriculum_path(), &format!(
            "# {}: curriculum\n\n## Getting started\n- [ ] Write down why you're learning this (~15m)\n", s.title));
        ensure_ids(&s);
    }
    ensure_dirs(&s);
    s
}

// ------------------------------------------------------------------ curriculum
static LESSON: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^(\s*)- \[( |x|X)\] (.*?)\s*$").unwrap());
static LESSON_ID: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\s\^(l-[a-z0-9]+)$").unwrap());
static MINUTES: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\(~\s*(\d+(?:\.\d+)?)\s*(m|min|h|hr|hrs|hours?)\)").unwrap());
static WS: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\s+").unwrap());

#[derive(Clone, Debug, Serialize)]
pub struct Lesson {
    pub id: String,
    pub title: String,
    pub done: bool,
    pub minutes: i64,
    pub module: String,
    pub line: usize,
}

#[derive(Clone, Debug, Serialize)]
pub struct Module {
    pub title: String,
    pub lessons: Vec<Lesson>,
}

impl Module {
    pub fn done(&self) -> usize {
        self.lessons.iter().filter(|l| l.done).count()
    }
    pub fn to_value(&self) -> Value {
        let mut m = Map::new();
        m.insert("title".into(), Value::String(self.title.clone()));
        m.insert(
            "lessons".into(),
            serde_json::to_value(&self.lessons).unwrap_or(Value::Null),
        );
        m.insert("done".into(), Value::from(self.done()));
        Value::Object(m)
    }
}

/// LESSON.match(line): (indent, mark, rest)
fn lesson_match(line: &str) -> Option<(String, String, String)> {
    LESSON
        .captures(line)
        .map(|c| (c[1].to_string(), c[2].to_string(), c[3].to_string()))
}

fn minutes_of(text: &str) -> i64 {
    match MINUTES.captures(text) {
        Some(m) => {
            let n: f64 = m[1].parse().unwrap_or(0.0);
            if m[2].to_lowercase().starts_with('h') {
                (n * 60.0) as i64
            } else {
                n as i64
            }
        }
        None => 0,
    }
}

pub fn parse_curriculum(text: &str) -> Vec<Module> {
    let mut modules: Vec<Module> = Vec::new();
    for (i, line) in py::splitlines(text).iter().enumerate() {
        if let Some(t) = line.strip_prefix("## ") {
            modules.push(Module {
                title: py::strip(t).into(),
                lessons: vec![],
            });
            continue;
        }
        let Some((indent, mark, rest)) = lesson_match(line) else {
            continue;
        };
        if !indent.is_empty() {
            continue;
        }
        if modules.is_empty() {
            modules.push(Module {
                title: "Lessons".into(),
                lessons: vec![],
            });
        }
        let spaced = format!(" {rest}");
        let lid = LESSON_ID
            .captures(&spaced)
            .map(|c| c[1].to_string())
            .unwrap_or_default();
        let title = py::strip(&LESSON_ID.replace_all(&spaced, "")).to_string();
        let cur = modules.last_mut().unwrap(); // INFALLIBLE: pushed above when empty
        let module = cur.title.clone();
        cur.lessons.push(Lesson {
            id: lid,
            title: py::strip(&MINUTES.replace_all(&title, "")).into(),
            done: mark.to_lowercase() == "x",
            minutes: minutes_of(&title),
            module,
            line: i,
        });
    }
    modules
}

pub fn read_curriculum(s: &Skill) -> String {
    py::read_raw(s.curriculum_path()).unwrap_or_default()
}

pub fn curriculum(s: &Skill) -> Vec<Module> {
    parse_curriculum(&ensure_ids(s))
}

fn token_hex3() -> String {
    use rand::Rng;
    let mut r = rand::thread_rng();
    (0..3).map(|_| format!("{:02x}", r.gen::<u8>())).collect()
}

/// Give every lesson a stable ^l-xxxx id.
pub fn ensure_ids(s: &Skill) -> String {
    let text = read_curriculum(s);
    let mut lines: Vec<String> = text.split('\n').map(String::from).collect();
    let mut changed = false;
    for line in lines.iter_mut() {
        let bare = line.trim_end_matches('\r');
        if let Some((indent, _, rest)) = lesson_match(bare) {
            if indent.is_empty() && !LESSON_ID.is_match(&format!(" {rest}")) {
                let cr = if line.ends_with('\r') { "\r" } else { "" };
                *line = format!("{} ^l-{}{}", py::rstrip(bare), token_hex3(), cr);
                changed = true;
            }
        }
    }
    if changed {
        let text = lines.join("\n");
        let _ = py::write_raw(s.curriculum_path(), &text);
        return text;
    }
    text
}

/// Tick or untick one lesson; only that checkbox changes.
pub fn set_lesson(s: &Skill, lesson_id: &str, done: bool) -> Option<Lesson> {
    let text = ensure_ids(s);
    let mut lines: Vec<String> = text.split('\n').map(String::from).collect();
    for i in 0..lines.len() {
        let bare = lines[i].trim_end_matches('\r').to_string();
        if let Some((indent, _, _)) = lesson_match(&bare) {
            if indent.is_empty() && py::rstrip(&bare).ends_with(&format!("^{lesson_id}")) {
                let from = if done {
                    "- [ ]"
                } else if lines[i].contains("- [x]") {
                    "- [x]"
                } else {
                    "- [X]"
                };
                let to = if done { "- [x]" } else { "- [ ]" };
                lines[i] = lines[i].replacen(from, to, 1);
                let joined = lines.join("\n");
                let _ = py::write_raw(s.curriculum_path(), &joined);
                for m in parse_curriculum(&joined) {
                    for l in m.lessons {
                        if l.id == lesson_id {
                            return Some(l);
                        }
                    }
                }
                return None;
            }
        }
    }
    None
}

pub fn save_curriculum(s: &Skill, text: &str) {
    let _ = py::write_raw(s.curriculum_path(), &text.replace("\r\n", "\n"));
    ensure_ids(s);
}

pub fn find_lesson(s: &Skill, lesson_id: &str) -> Option<Lesson> {
    curriculum(s)
        .into_iter()
        .flat_map(|m| m.lessons)
        .find(|l| l.id == lesson_id)
}

/// The curriculum as you'd write it: no ^l-… ids.
pub fn strip_ids(text: &str) -> String {
    text.split('\n')
        .map(|line| {
            let bare = line.trim_end_matches('\r');
            if LESSON.is_match(bare) {
                LESSON_ID.replace_all(bare, "").to_string()
            } else {
                bare.to_string()
            }
        })
        .collect::<Vec<_>>()
        .join("\n")
}

fn norm_title(t: &str) -> String {
    py::strip(&WS.replace_all(&MINUTES.replace_all(t, ""), " ")).to_lowercase()
}

/// Save Markdown typed by hand; lessons keep their id when their title still matches.
pub fn save_curriculum_text(s: &Skill, text: &str) {
    let mut old: indexmap::IndexMap<String, std::collections::VecDeque<String>> =
        indexmap::IndexMap::new();
    for m in parse_curriculum(&read_curriculum(s)) {
        for l in m.lessons {
            old.entry(norm_title(&l.title)).or_default().push_back(l.id);
        }
    }
    let mut out = Vec::new();
    for line in text.replace("\r\n", "\n").split('\n') {
        let mut line = line.to_string();
        if let Some((indent, _, rest)) = lesson_match(&line) {
            if indent.is_empty() && !LESSON_ID.is_match(&format!(" {rest}")) {
                if let Some(ids) = old.get_mut(&norm_title(&rest)) {
                    if let Some(id) = ids.pop_front() {
                        line = format!("{} ^{}", py::rstrip(&line), id);
                    }
                }
            }
        }
        out.push(line);
    }
    save_curriculum(s, &out.join("\n"));
}

fn lines_of(s: &Skill) -> Vec<String> {
    ensure_ids(s)
        .replace("\r\n", "\n")
        .split('\n')
        .map(String::from)
        .collect()
}

fn write_lines(s: &Skill, lines: &[String]) {
    let _ = py::write_raw(s.curriculum_path(), &lines.join("\n"));
    ensure_ids(s);
}

fn lesson_block(lines: &[String], lesson_id: &str) -> Option<(usize, usize)> {
    for (i, line) in lines.iter().enumerate() {
        if let Some((indent, _, _)) = lesson_match(line) {
            if indent.is_empty() && py::rstrip(line).ends_with(&format!("^{lesson_id}")) {
                let mut j = i + 1;
                while j < lines.len()
                    && (lines[j].starts_with(' ') || lines[j].starts_with('\t'))
                    && !py::strip(&lines[j]).is_empty()
                {
                    j += 1;
                }
                return Some((i, j));
            }
        }
    }
    None
}

fn module_range(lines: &[String], title: &str) -> Option<(usize, usize)> {
    for (i, line) in lines.iter().enumerate() {
        if let Some(t) = line.strip_prefix("## ") {
            if py::strip(t) == title {
                let mut j = i + 1;
                while j < lines.len() && !lines[j].starts_with("## ") {
                    j += 1;
                }
                return Some((i, j));
            }
        }
    }
    None
}

fn lesson_line(title: &str, minutes: Option<i64>, done: bool) -> String {
    let title = py::strip(&WS.replace_all(&MINUTES.replace_all(title, ""), " ")).to_string();
    let m = match minutes {
        Some(m) if m != 0 => format!(" (~{m}m)"),
        _ => String::new(),
    };
    format!("- [{}] {}{}", if done { "x" } else { " " }, title, m)
}

pub fn edit_lesson(s: &Skill, lesson_id: &str, title: &str, minutes: Option<i64>) -> bool {
    let mut lines = lines_of(s);
    let Some(b) = lesson_block(&lines, lesson_id) else {
        return false;
    };
    if py::strip(title).is_empty() {
        return false;
    }
    let done = lesson_match(&lines[b.0])
        .map(|m| m.1.to_lowercase() == "x")
        .unwrap_or(false);
    lines[b.0] = format!("{} ^{}", lesson_line(title, minutes, done), lesson_id);
    write_lines(s, &lines);
    true
}

pub fn delete_lesson(s: &Skill, lesson_id: &str) -> bool {
    let mut lines = lines_of(s);
    let Some(b) = lesson_block(&lines, lesson_id) else {
        return false;
    };
    lines.drain(b.0..b.1);
    write_lines(s, &lines);
    true
}

pub fn move_lesson(s: &Skill, lesson_id: &str, step: i64) -> bool {
    let mut lines = lines_of(s);
    let Some(b) = lesson_block(&lines, lesson_id) else {
        return false;
    };
    for m in parse_curriculum(&lines.join("\n")) {
        let ids: Vec<String> = m.lessons.iter().map(|x| x.id.clone()).collect();
        if let Some(pos) = ids.iter().position(|x| x == lesson_id) {
            let k = pos as i64 + step;
            if k < 0 || k >= ids.len() as i64 {
                return false;
            }
            let Some(o) = lesson_block(&lines, &ids[k as usize]) else {
                return false;
            };
            let (first, second) = if step < 0 { (o, b) } else { (b, o) };
            let a_lines = lines[first.0..first.1].to_vec();
            let b_lines = lines[second.0..second.1].to_vec();
            let middle = lines[first.1..second.0].to_vec();
            let mut repl = b_lines;
            repl.extend(middle);
            repl.extend(a_lines);
            lines.splice(first.0..second.1, repl);
            write_lines(s, &lines);
            return true;
        }
    }
    false
}

pub fn add_lesson(s: &Skill, module: &str, title: &str, minutes: Option<i64>) -> bool {
    if py::strip(title).is_empty() {
        return false;
    }
    let mut lines = lines_of(s);
    let Some(r) = module_range(&lines, module) else {
        return false;
    };
    let mut end = r.1;
    while end > r.0 + 1 && py::strip(&lines[end - 1]).is_empty() {
        end -= 1;
    }
    lines.insert(end, lesson_line(title, minutes, false));
    write_lines(s, &lines);
    true
}

fn clean_module_title(t: &str) -> String {
    py::strip(py::strip(t).trim_start_matches('#')).to_string()
}

pub fn add_module(s: &Skill, title: &str) -> bool {
    let title = clean_module_title(title);
    if title.is_empty() || module_range(&lines_of(s), &title).is_some() {
        return false;
    }
    let mut lines = lines_of(s);
    while lines
        .last()
        .map(|l| py::strip(l).is_empty())
        .unwrap_or(false)
    {
        lines.pop();
    }
    lines.extend([String::new(), format!("## {title}"), String::new()]);
    write_lines(s, &lines);
    true
}

pub fn rename_module(s: &Skill, old: &str, new: &str) -> bool {
    let new = clean_module_title(new);
    let mut lines = lines_of(s);
    let Some(r) = module_range(&lines, old) else {
        return false;
    };
    if new.is_empty() || (new != old && module_range(&lines, &new).is_some()) {
        return false;
    }
    lines[r.0] = format!("## {new}");
    write_lines(s, &lines);
    true
}

pub fn delete_module(s: &Skill, title: &str) -> bool {
    let mut lines = lines_of(s);
    let Some(r) = module_range(&lines, title) else {
        return false;
    };
    lines.drain(r.0..r.1);
    write_lines(s, &lines);
    true
}
