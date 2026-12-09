//! A skill's workspace: its files, grouped, and the Adobo tools that open them (server.py's workspace pieces and
//! tools.py).

use crate::state::St;
use indexmap::IndexMap;
use sarsa_core::frontmatter as fm;
use sarsa_core::store::{self, Skill};
use sarsa_core::{py, vault};
use serde_json::{json, Map, Value};
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

pub const READ_EXT: [&str; 5] = [".pdf", ".epub", ".xps", ".oxps", ".cbz"];
pub const WRITE_EXT: [&str; 4] = [".docx", ".md", ".markdown", ".txt"];
const SKIP_DIRS: [&str; 6] = [
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    ".obsidian",
    ".trash",
];

// ------------------------------------------------------------------ tools
pub struct Tool {
    pub key: &'static str,
    pub label: &'static str,
    pub does: &'static str,
    pub folder: String,
    pub python: String,
}

impl Tool {
    pub fn ready(&self) -> bool {
        !self.folder.is_empty() && !self.python.is_empty()
    }
    pub fn value(&self) -> Value {
        json!({"key": self.key, "label": self.label, "does": self.does, "folder": self.folder, "python": self.python, "ready": self.ready()})
    }
}

const TOOLS: [(&str, &str, &str, [&str; 2], &str); 3] = [
    (
        "kulo",
        "Kulo",
        "Read, highlight and annotate PDFs",
        ["kulo", "Kulo"],
        "kulo/__init__.py",
    ),
    (
        "hain",
        "Hain",
        "Write papers; cite and check sources",
        ["hain", "Hain"],
        "hain/__init__.py",
    ),
    (
        "gisa",
        "Gisa",
        "Turn a PDF into a source note with an AI summary",
        ["gisa", "Gisa"],
        "research_note.py",
    ),
];

fn roots() -> Vec<String> {
    let sd = py::path_str(crate::sarsa_dir());
    let mut r = Vec::new();
    if let Ok(a) = std::env::var("ADOBO_ROOT") {
        if !a.is_empty() {
            r.push(py::path_str(py::abspath(py::expanduser(&a))));
        }
    }
    r.push(py::dirname(&sd));
    r.push(py::pjoin(&[&sd, "tools"]));
    r
}

fn python_for(root: &str, gui: bool) -> String {
    let sd = py::path_str(crate::sarsa_dir());
    for venv in [py::pjoin(&[root, ".venv"]), py::pjoin(&[&sd, ".venv"])] {
        if cfg!(windows) {
            let exe = py::pjoin(&[
                &venv,
                "Scripts",
                if gui { "pythonw.exe" } else { "python.exe" },
            ]);
            if Path::new(&exe).is_file() {
                return exe;
            }
        } else if Path::new(&venv).join("bin").join("python").is_file() {
            return py::pjoin(&[&venv, "bin", "python"]);
        }
    }
    // sys.executable: the Python that runs Sarsa; without one, the first python on PATH
    let names: &[&str] = if cfg!(windows) {
        &["python.exe"]
    } else {
        &["python3", "python"]
    };
    for n in names {
        if let Some(paths) = std::env::var_os("PATH") {
            for d in std::env::split_paths(&paths) {
                let p = d.join(n);
                if p.is_file() {
                    return py::path_str(p);
                }
            }
        }
    }
    String::new()
}

pub fn find() -> IndexMap<&'static str, Tool> {
    let sd = py::path_str(crate::sarsa_dir());
    let tools_dir = py::pjoin(&[&sd, "tools"]);
    let mut out = IndexMap::new();
    for (key, label, does, dirs, marker) in TOOLS {
        let mut t = Tool {
            key,
            label,
            does,
            folder: String::new(),
            python: String::new(),
        };
        'roots: for root in roots() {
            for d in dirs {
                let folder = py::pjoin(&[&root, d]);
                if Path::new(&folder).join(marker).is_file() {
                    t.folder = folder;
                    let suite = if root != tools_dir {
                        root.clone()
                    } else {
                        sd.clone()
                    };
                    t.python = python_for(&suite, key != "gisa");
                    break 'roots;
                }
            }
        }
        out.insert(key, t);
    }
    out
}

pub fn tools_value(tools: &IndexMap<&'static str, Tool>) -> Value {
    Value::Object(
        tools
            .iter()
            .map(|(k, t)| (k.to_string(), t.value()))
            .collect(),
    )
}

fn spawn(
    cmd: &[String],
    cwd: &str,
    log: Option<&str>,
    env: &[(String, String)],
) -> Result<Child, String> {
    let mut c = Command::new(&cmd[0]);
    c.args(&cmd[1..])
        .current_dir(cwd)
        .stdin(Stdio::null())
        .env("PYTHONIOENCODING", "utf-8");
    for (k, v) in env {
        c.env(k, v);
    }
    match log {
        Some(l) => {
            let f = std::fs::File::create(l).map_err(|e| e.to_string())?;
            let f2 = f.try_clone().map_err(|e| e.to_string())?;
            c.stdout(f).stderr(f2);
        }
        None => {
            c.stdout(Stdio::null()).stderr(Stdio::null());
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0000_0200 | 0x0800_0000); // CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        c.process_group(0);
    }
    c.spawn().map_err(|e| e.to_string())
}

pub fn open_in(tool: &Tool, path: Option<&str>, env: &[(String, String)]) -> Result<(), String> {
    if !tool.ready() {
        return Err(format!("{} isn't installed next to Sarsa.", tool.label));
    }
    let mut cmd = vec![tool.python.clone(), "-m".into(), tool.key.into()];
    if let Some(p) = path {
        cmd.push(p.into());
    }
    spawn(&cmd, &tool.folder, None, env).map(|_| ())
}

pub fn open_uri(uri: &str) -> Result<(), String> {
    // os.startfile hands an unregistered scheme to the shell too (checked: no error), so neither side reports it
    let mut c = if cfg!(windows) {
        let mut c = Command::new("rundll32");
        c.args(["url.dll,FileProtocolHandler", uri]);
        c
    } else if cfg!(target_os = "macos") {
        let mut c = Command::new("open");
        c.arg(uri);
        c
    } else {
        let mut c = Command::new("xdg-open");
        c.arg(uri);
        c
    };
    c.stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

pub struct Job {
    pub id: String,
    pub pdf: String,
    pub skill: String,
    pub log: String,
    pub child: Child,
    pub started: f64,
}

pub static JOBS: Mutex<Vec<Job>> = Mutex::new(Vec::new());

fn tail(log: &str, n: usize) -> String {
    match std::fs::read(log) {
        Ok(b) => {
            let t = String::from_utf8_lossy(&b);
            let lines: Vec<&str> = t.lines().map(str::trim).filter(|l| !l.is_empty()).collect();
            lines[lines.len().saturating_sub(n)..].join("\n")
        }
        Err(_) => String::new(),
    }
}

pub fn analyse(
    tool: &Tool,
    pdf: &str,
    notes: &str,
    skill: &str,
    tags: &[String],
    logdir: &str,
    use_ai: bool,
) -> Result<(), String> {
    if !tool.ready() {
        return Err("Gisa isn't installed next to Sarsa.".into());
    }
    std::fs::create_dir_all(logdir).map_err(|e| e.to_string())?;
    let jid: String = {
        use std::fmt::Write;
        let n = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let mut s = String::new();
        let _ = write!(
            s,
            "{:010x}",
            (n ^ (std::process::id() as u128) << 20) & 0xff_ffff_ffff
        );
        s
    };
    let log = py::pjoin(&[logdir, &format!("gisa-{jid}.log")]);
    let mut cmd = vec![
        tool.python.clone(),
        "research_note.py".into(),
        pdf.into(),
        "--notes".into(),
        notes.into(),
        "--no-save".into(),
    ];
    for t in tags {
        cmd.push("--tag".into());
        cmd.push(t.clone());
    }
    if !use_ai {
        cmd.push("--no-ai".into());
    }
    let child = spawn(&cmd, &tool.folder, Some(&log), &[])?;
    let started = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0);
    if let Ok(mut j) = JOBS.lock() {
        j.push(Job {
            id: jid,
            pdf: pdf.into(),
            skill: skill.into(),
            log,
            child,
            started,
        });
    }
    Ok(())
}

/// The skill's Gisa jobs, newest first, as the template reads them (j.tail() is precomputed).
pub fn jobs_for(skill: &str) -> Value {
    let Ok(mut jobs) = JOBS.lock() else {
        return json!([]);
    };
    let mut out: Vec<(f64, Value)> = Vec::new();
    for j in jobs.iter_mut().filter(|j| j.skill == skill) {
        let status = j.child.try_wait().ok().flatten();
        let done = status.is_some();
        let ok = status.map(|s| s.success()).unwrap_or(false);
        let tail = tail(&j.log, 3);
        let mut m = Map::new();
        m.insert("id".into(), j.id.clone().into());
        m.insert("pdf".into(), j.pdf.clone().into());
        m.insert("skill".into(), j.skill.clone().into());
        m.insert("done".into(), done.into());
        m.insert("ok".into(), ok.into());
        m.insert("_tail".into(), tail.into());
        out.push((-j.started, Value::Object(m)));
    }
    out.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
    Value::Array(out.into_iter().map(|x| x.1).collect())
}

// ------------------------------------------------------------------ the skill's files
fn key(p: &str) -> String {
    py::path_key(p)
}

fn sep_count(p: &Path) -> usize {
    py::path_str(py::abspath(p)).matches(py::sep()).count()
}

/// _scan: files under a folder, at most `depth` levels down and `limit` files, skipping tool and dot folders.
pub fn scan(folder: &str, depth: usize, limit: usize) -> Vec<String> {
    let mut out = Vec::new();
    let folder = py::expanduser(folder);
    let root = PathBuf::from(&folder);
    if !root.is_dir() {
        return out;
    }
    let base = sep_count(&root);
    fn go(dir: &Path, base: usize, depth: usize, limit: usize, out: &mut Vec<String>) -> bool {
        let Ok(rd) = std::fs::read_dir(dir) else {
            return false;
        };
        let mut dirs = Vec::new();
        let mut files = Vec::new();
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().to_string();
            let is_dir = e.file_type().map(|t| t.is_dir()).unwrap_or(false)
                || (e.file_type().map(|t| t.is_symlink()).unwrap_or(false) && e.path().is_dir());
            if is_dir {
                dirs.push(name)
            } else {
                files.push(name)
            }
        }
        dirs.retain(|d| !SKIP_DIRS.contains(&d.as_str()) && !d.starts_with('.'));
        if sep_count(dir) - base >= depth {
            dirs.clear();
        }
        for f in files {
            if !(f.starts_with('.') || f.starts_with("~$")) {
                out.push(py::path_str(dir.join(&f)));
            }
            if out.len() >= limit {
                return true;
            }
        }
        for d in dirs {
            if go(&dir.join(d), base, depth, limit, out) {
                return true;
            }
        }
        false
    }
    // os.walk yields the folder as given (not made absolute)
    go(&root, base, depth, limit, &mut out);
    out
}

fn short(path: &str, s: &Skill) -> String {
    let d = py::path_str(py::abspath(py::dirname(&py::path_str(py::abspath(path)))));
    if key(&d).starts_with(&key(&s.folder())) {
        return py::relpath(&d, &s.folder()).replace(py::sep(), "/") + "/";
    }
    let home = py::expanduser("~");
    if key(&d).starts_with(&key(&home)) {
        return "~/".to_string() + &py::relpath(&d, &home).replace(py::sep(), "/");
    }
    let parts: Vec<&str> = d.trim_end_matches(['/', '\\']).split(['/', '\\']).collect();
    let n = parts.len();
    ".../".to_string() + &parts[n.saturating_sub(2)..].join("/")
}

fn read_head(path: &str, chars: usize) -> Option<String> {
    let b = std::fs::read(path).ok()?;
    let t = String::from_utf8(b).ok()?;
    Some(t.replace("\r\n", "\n").chars().take(chars).collect())
}

fn is_source_note(path: &str) -> bool {
    if !path.to_lowercase().ends_with(".md") {
        return false;
    }
    let Some(head) = read_head(path, 2000) else {
        return false;
    };
    let f = fm::read(&head);
    match fm::get(&f, "tags") {
        Some(fm::Val::L(l)) => l.iter().any(|x| x.py_str() == "source"),
        Some(v) => v.py_str() == "source",
        None => false,
    }
}

pub fn note_tags(path: &str) -> HashSet<String> {
    let Ok(text) = py::read_text(path) else {
        return HashSet::new();
    };
    let f = fm::read(&text);
    let mut vals = Vec::new();
    for k in ["tags", "skills", "skill"] {
        vals.extend(sarsa_core::fm_values(fm::get(&f, k)));
    }
    vals.iter()
        .map(|v| v.to_lowercase().trim_start_matches('#').to_string())
        .collect()
}

fn mtime_date(path: &str) -> String {
    std::fs::metadata(path)
        .and_then(|m| m.modified())
        .map(|t| {
            chrono::DateTime::<chrono::Local>::from(t)
                .format("%Y-%m-%d")
                .to_string()
        })
        .unwrap_or_default()
}

fn is_hain_copy(path: &str) -> bool {
    match std::fs::read(path) {
        Ok(b) => {
            let head: String = String::from_utf8_lossy(&b).chars().take(400).collect();
            head.contains("Hain copy of") || head.contains("Sulat copy of")
        }
        Err(_) => false,
    }
}

fn s(v: &Value, k: &str) -> String {
    v.get(k).and_then(Value::as_str).unwrap_or("").to_string()
}

fn pair_drafts(files: Vec<Map<String, Value>>) -> Vec<Value> {
    let mut by_stem: IndexMap<String, Vec<Map<String, Value>>> = IndexMap::new();
    for f in files {
        let stem = key(&py::splitext(f["path"].as_str().unwrap_or("")).0);
        by_stem.entry(stem).or_default().push(f);
    }
    let mut out = Vec::new();
    for group in by_stem.into_values() {
        let mut exts: IndexMap<String, &Map<String, Value>> = IndexMap::new();
        for f in &group {
            exts.insert(f["ext"].as_str().unwrap_or("").to_string(), f);
        }
        let md = exts.get(".md").or_else(|| exts.get(".markdown")).copied();
        if let (Some(md), Some(docx), 2) = (md, exts.get(".docx").copied(), group.len()) {
            let mdv = Value::Object(md.clone());
            let main = if is_hain_copy(&s(&mdv, "path")) {
                docx
            } else {
                md
            };
            let mut m = main.clone();
            m.insert("formats".into(), json!([".md", ".docx"]));
            m.insert("md".into(), md["path"].clone());
            m.insert(
                "touched".into(),
                std::cmp::max(
                    s(&mdv, "touched"),
                    s(&Value::Object(docx.clone()), "touched"),
                )
                .into(),
            );
            m.insert(
                "modified".into(),
                std::cmp::max(
                    s(&mdv, "modified"),
                    s(&Value::Object(docx.clone()), "modified"),
                )
                .into(),
            );
            out.push(Value::Object(m));
        } else {
            for f in group {
                let mut m = f.clone();
                let ext = f["ext"].as_str().unwrap_or("").to_string();
                m.insert("formats".into(), json!([ext]));
                m.insert(
                    "md".into(),
                    if ext == ".md" || ext == ".markdown" {
                        f["path"].clone()
                    } else {
                        "".into()
                    },
                );
                let linked = f.get("linked").cloned().unwrap_or_else(|| "".into());
                m.insert("linked".into(), linked);
                out.push(Value::Object(m));
            }
        }
    }
    out
}

/// Pages in the skill's vault(s) linked to it with [[wikilinks]].
pub fn linked(st: &St, s: &Skill) -> Vec<(String, String)> {
    let mut own = vec![s.readme(), s.curriculum_path()];
    for d in [
        s.writing_dir(),
        s.notes_dir(),
        py::pjoin(&[&s.folder(), "writing"]),
        py::pjoin(&[&s.folder(), "notes"]),
    ] {
        own.extend(
            scan(&d, 3, 400)
                .into_iter()
                .filter(|p| p.to_lowercase().ends_with(".md")),
        );
    }
    let names = vec![s.title.clone(), s.slug.clone()];
    let lessons: Vec<String> = {
        let mut seen = HashSet::new();
        store::curriculum(s)
            .iter()
            .flat_map(|m| {
                m.lessons
                    .iter()
                    .map(|l| l.title.clone())
                    .collect::<Vec<_>>()
            })
            .filter(|t| seen.insert(t.clone()))
            .collect()
    };
    let all: Vec<String> = {
        let mut seen = HashSet::new();
        st.skills
            .iter()
            .map(|x| x.title.clone())
            .filter(|t| seen.insert(t.clone()))
            .collect()
    };
    let mut out = Vec::new();
    let mut roots: Vec<String> = Vec::new();
    let home = store::home();
    for start in [home.clone(), s.home_dir()] {
        if let Some(root) = vault::vault_of(&start) {
            if !roots.contains(&root) {
                roots.push(root.clone());
                out.extend(vault::linked_pages(
                    &root,
                    &own,
                    &names,
                    &lessons,
                    &[home.clone(), s.home_dir()],
                    &all,
                ));
            }
        }
    }
    out
}

pub struct Ws {
    pub groups: IndexMap<&'static str, Vec<Value>>,
    pub allowed: HashSet<String>,
}

pub fn workspace(st: &St, s: &Skill) -> Ws {
    let mut touched: IndexMap<String, String> = IndexMap::new();
    for e in &st.events {
        if let Some(r) = e.get("ref").and_then(Value::as_str) {
            if !r.is_empty() && Path::new(r).is_absolute() {
                touched.insert(key(r), crate::state::day10(e));
            }
        }
    }
    let mut seen: HashSet<String> = HashSet::new();
    let mut groups: IndexMap<&'static str, Vec<Map<String, Value>>> = IndexMap::new();
    for g in ["read", "write", "notes"] {
        groups.insert(g, Vec::new());
    }
    let add = |path: &str,
               group: &'static str,
               seen: &mut HashSet<String>,
               groups: &mut IndexMap<&'static str, Vec<Map<String, Value>>>| {
        let k = key(path);
        seen.insert(k.clone());
        let abs = py::path_str(py::abspath(path));
        let mut m = Map::new();
        m.insert("path".into(), abs.clone().into());
        m.insert("name".into(), py::basename(path).into());
        m.insert("where".into(), py::dirname(&abs).into());
        m.insert("shown".into(), short(path, s).into());
        m.insert("ext".into(), py::splitext(path).1.to_lowercase().into());
        m.insert("modified".into(), mtime_date(path).into());
        m.insert(
            "touched".into(),
            touched.get(&k).cloned().unwrap_or_default().into(),
        );
        if let Some(g) = groups.get_mut(group) {
            g.push(m);
        }
    };
    let note_dirs = [
        key(&s.notes_dir()),
        key(&py::pjoin(&[&s.folder(), "notes"])),
    ];
    let mut folders = vec![
        s.writing_dir(),
        s.files_dir(),
        s.notes_dir(),
        py::pjoin(&[&s.folder(), "writing"]),
        py::pjoin(&[&s.folder(), "files"]),
        py::pjoin(&[&s.folder(), "notes"]),
    ];
    folders.extend(s.paths.iter().map(|p| store::folder_of(p)));
    for folder in folders {
        for path in scan(&folder, 3, 400) {
            let ext = py::splitext(&path).1.to_lowercase();
            if seen.contains(&key(&path))
                || !(READ_EXT.contains(&ext.as_str()) || WRITE_EXT.contains(&ext.as_str()))
            {
                continue;
            }
            if READ_EXT.contains(&ext.as_str()) {
                add(&path, "read", &mut seen, &mut groups);
            } else if note_dirs.iter().any(|d| key(&path).starts_with(d.as_str()))
                || is_source_note(&path)
            {
                add(&path, "notes", &mut seen, &mut groups);
            } else {
                add(&path, "write", &mut seen, &mut groups);
            }
        }
    }
    let mut tags: HashSet<String> = s.tags.iter().map(|t| t.to_lowercase()).collect();
    tags.insert(s.slug.clone());
    for d in store::notes_dirs(&st.cfg) {
        let d = py::expanduser(&d);
        if !Path::new(&d).is_dir() {
            continue;
        }
        for path in fm::find_notes(&d).into_iter().take(500) {
            if !seen.contains(&key(&path)) && !tags.is_disjoint(&note_tags(&path)) {
                add(&path, "notes", &mut seen, &mut groups);
            }
        }
    }
    for (path, why) in linked(st, s) {
        if !seen.contains(&key(&path)) {
            add(&path, "write", &mut seen, &mut groups);
            if let Some(last) = groups.get_mut("write").and_then(|g| g.last_mut()) {
                last.insert("linked".into(), why.into());
            }
        }
    }
    let write = std::mem::take(groups.get_mut("write").unwrap()); // INFALLIBLE: inserted above
    let mut out: IndexMap<&'static str, Vec<Value>> = IndexMap::new();
    for (g, files) in groups {
        let mut v: Vec<Value> = if g == "write" {
            pair_drafts(write.clone())
        } else {
            files.into_iter().map(Value::Object).collect()
        };
        // sort by max(touched, modified), newest first; stable like Python's reverse sort
        v.sort_by(|a, b| {
            let ka = std::cmp::max(s_of(a, "touched"), s_of(a, "modified"));
            let kb = std::cmp::max(s_of(b, "touched"), s_of(b, "modified"));
            kb.cmp(&ka)
        });
        out.insert(g, v);
    }
    Ws {
        groups: out,
        allowed: seen,
    }
}

fn s_of(v: &Value, k: &str) -> String {
    v.get(k).and_then(Value::as_str).unwrap_or("").to_string()
}

pub fn ws_value(ws: &Ws) -> Value {
    json!({"groups": ws.groups, "allowed": ws.allowed.iter().collect::<Vec<_>>()})
}
