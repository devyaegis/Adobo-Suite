//! YAML frontmatter as Sarsa reads and edits it (port of the frontmatter part of sourcenote.py):
//! flat keys, inline or block lists; edits only touch the keys they set.

use crate::py;
use regex::Regex;
use std::sync::LazyLock;

static FM_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?sm)\A---[ \t]*\r?\n(.*?)(?:\r?\n)?^---[ \t]*(?:\r?\n|\z)").unwrap()
});
static KEY_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^([A-Za-z_][\w\-]*)[ \t]*:(.*)$").unwrap());
static ITEM_INDENT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[ \t]+-[ \t]*(.*)$").unwrap());
static ITEM_FLAT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^-[ \t]+(.*)$").unwrap());
static COMMENT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\s+#.*$").unwrap());
static NEEDS_QUOTES: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?i)^[\s\-?:,\[\]{}#&*!|>'"%@`]|: |\s#|\s$|^(true|false|yes|no|null|~)$"#)
        .unwrap()
});
static NUMBERISH: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[\d.eE+\-]+$").unwrap());
static YEAR: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^\d{4}$").unwrap());

/// A frontmatter value: a string or a list (Python str / list).
#[derive(Clone, Debug, PartialEq)]
pub enum Val {
    S(String),
    L(Vec<Val>),
}

impl Val {
    /// Python truthiness.
    pub fn truthy(&self) -> bool {
        match self {
            Val::S(s) => !s.is_empty(),
            Val::L(l) => !l.is_empty(),
        }
    }
    /// str(value)
    pub fn py_str(&self) -> String {
        match self {
            Val::S(s) => s.clone(),
            Val::L(l) => {
                let items: Vec<String> = l.iter().map(|v| v.py_repr()).collect();
                format!("[{}]", items.join(", "))
            }
        }
    }
    pub fn py_repr(&self) -> String {
        match self {
            Val::S(s) => {
                if s.contains('\'') && !s.contains('"') {
                    format!("\"{}\"", s.replace('\\', "\\\\"))
                } else {
                    format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))
                }
            }
            Val::L(_) => self.py_str(),
        }
    }
    pub fn as_list(&self) -> Option<&Vec<Val>> {
        match self {
            Val::L(l) => Some(l),
            _ => None,
        }
    }
}

pub type Fm = Vec<(String, Val)>;

pub fn get<'a>(fm: &'a Fm, key: &str) -> Option<&'a Val> {
    fm.iter().find(|(k, _)| k == key).map(|(_, v)| v)
}

/// str(fm.get(key) or default)
pub fn get_str(fm: &Fm, key: &str, default: &str) -> String {
    match get(fm, key) {
        Some(v) if v.truthy() => v.py_str(),
        _ => default.to_string(),
    }
}

/// (frontmatter text or None, body)
pub fn split(text: &str) -> (Option<String>, String) {
    match FM_RE.captures(text) {
        Some(c) => {
            let end = c.get(0).unwrap().end();
            (
                Some(c.get(1).map(|m| m.as_str().to_string()).unwrap_or_default()),
                text[end..].to_string(),
            )
        }
        None => (None, text.to_string()),
    }
}

fn scalar(v: &str) -> Val {
    let v = py::strip(v);
    if v.is_empty() || v == "~" || v == "null" {
        return Val::S(String::new());
    }
    if v.starts_with('"') {
        return match serde_json::from_str::<serde_json::Value>(v) {
            Ok(serde_json::Value::String(s)) => Val::S(s),
            Ok(other) => Val::S(other.to_string()),
            Err(_) => Val::S(v.trim_matches('"').to_string()),
        };
    }
    if v.starts_with('\'') && v.ends_with('\'') && v.chars().count() >= 2 {
        return Val::S(v[1..v.len() - 1].replace("''", "'"));
    }
    if v.starts_with('[') && v.ends_with(']') {
        return Val::L(
            split_inline(&v[1..v.len() - 1])
                .iter()
                .filter(|x| !py::strip(x).is_empty())
                .map(|x| scalar(x))
                .collect(),
        );
    }
    Val::S(COMMENT.replace(v, "").to_string())
}

fn split_inline(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut q: Option<char> = None;
    for ch in s.chars() {
        if let Some(qc) = q {
            cur.push(ch);
            if ch == qc {
                q = None;
            }
        } else if ch == '"' || ch == '\'' {
            q = Some(ch);
            cur.push(ch);
        } else if ch == ',' {
            out.push(std::mem::take(&mut cur));
        } else {
            cur.push(ch);
        }
    }
    out.push(cur);
    out
}

/// read_frontmatter: flat keys, inline or block lists; "key:" with nothing under it is "".
pub fn read(text: &str) -> Fm {
    let (fm, _) = split(text);
    let mut out: Fm = Vec::new();
    let Some(fm) = fm else { return out };
    let mut key: Option<String> = None;
    for line in py::splitlines(&fm) {
        if let Some(m) = KEY_RE.captures(&line) {
            let k = m[1].to_string();
            let val = &m[2];
            let v = if py::strip(val).is_empty() {
                Val::L(vec![])
            } else {
                scalar(val)
            };
            match out.iter_mut().find(|(kk, _)| *kk == k) {
                Some(slot) => slot.1 = v,
                None => out.push((k.clone(), v)),
            }
            key = Some(k);
            continue;
        }
        let lm = ITEM_INDENT
            .captures(&line)
            .or_else(|| ITEM_FLAT.captures(&line));
        if let (Some(lm), Some(k)) = (lm, &key) {
            if let Some(slot) = out.iter_mut().find(|(kk, _)| kk == k) {
                if let Val::L(l) = &mut slot.1 {
                    l.push(scalar(&lm[1]));
                }
            }
        }
    }
    for (_, v) in out.iter_mut() {
        if *v == Val::L(vec![]) {
            *v = Val::S(String::new());
        }
    }
    out
}

pub fn yaml_str(s: &str) -> String {
    if s.is_empty() || NEEDS_QUOTES.is_match(s) || (NUMBERISH.is_match(s) && !YEAR.is_match(s)) {
        return py::dumps(&serde_json::Value::String(s.to_string()), &py::PY_DEFAULT);
    }
    s.to_string()
}

/// A value to write: a string or a list of strings.
pub enum Set {
    S(String),
    L(Vec<String>),
}

fn yaml_lines(key: &str, value: &Set) -> Vec<String> {
    match value {
        Set::L(l) if l.is_empty() => vec![format!("{key}: []")],
        Set::L(l) => {
            let mut v = vec![format!("{key}:")];
            v.extend(l.iter().map(|x| format!("  - {}", yaml_str(x))));
            v
        }
        Set::S(s) => vec![format!("{key}: {}", yaml_str(s))],
    }
}

/// update_frontmatter: set or replace only the given keys; everything else stays byte for byte.
pub fn update(text: &str, updates: &[(&str, Set)]) -> String {
    let (fm, body) = split(text);
    let mut lines: Vec<String> = fm.as_deref().map(py::splitlines).unwrap_or_default();
    let mut spans: Vec<(String, usize, usize)> = Vec::new();
    let mut i = 0;
    while i < lines.len() {
        if let Some(m) = KEY_RE.captures(&lines[i]) {
            let mut j = i + 1;
            while j < lines.len()
                && (lines[j].starts_with(' ')
                    || lines[j].starts_with('\t')
                    || lines[j].starts_with("- "))
            {
                j += 1;
            }
            let k = m[1].to_string();
            match spans.iter_mut().find(|s| s.0 == k) {
                Some(s) => {
                    s.1 = i;
                    s.2 = j;
                }
                None => spans.push((k, i, j)),
            }
            i = j;
        } else {
            i += 1;
        }
    }
    let mut edits: Vec<((usize, usize), Vec<String>)> = Vec::new();
    let mut appended = Vec::new();
    for (k, v) in updates {
        let new = yaml_lines(k, v);
        match spans.iter().find(|s| s.0 == *k) {
            Some(s) => edits.push(((s.1, s.2), new)),
            None => appended.extend(new),
        }
    }
    edits.sort_by_key(|e| std::cmp::Reverse(e.0 .0));
    for ((a, b), new) in edits {
        lines.splice(a..b, new);
    }
    lines.extend(appended);
    let nl = if text.contains("\r\n") { "\r\n" } else { "\n" };
    let rest = if fm.is_some() { body } else { text.to_string() };
    format!("---{nl}{}{nl}---{nl}{rest}", lines.join(nl))
}

/// find_notes: every .md file under a folder, skipping dot folders (os.walk order).
pub fn find_notes(folder: &str) -> Vec<String> {
    let mut out = Vec::new();
    walk(
        std::path::Path::new(folder),
        &mut |dir, files| {
            for f in files {
                if f.to_lowercase().ends_with(".md") {
                    out.push(py::path_str(dir.join(f)));
                }
            }
        },
        &|d: &str| d.starts_with('.'),
    );
    out
}

/// os.walk, top-down: calls `visit(dir, files)` then descends into subfolders not skipped.
/// Entries come in the order the file system lists them (like os.listdir/scandir).
pub fn walk(
    root: &std::path::Path,
    visit: &mut dyn FnMut(&std::path::Path, &[String]),
    skip: &dyn Fn(&str) -> bool,
) {
    let Ok(rd) = std::fs::read_dir(root) else {
        return;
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
    visit(root, &files);
    for d in dirs {
        if !skip(&d) {
            walk(&root.join(&d), visit, skip);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn roundtrip() {
        let t = "---\ntitle: Stats\ntags: [a, b]\nlist:\n  - x\n  - 'y'\nempty:\n---\nbody\n";
        let fm = read(t);
        assert_eq!(get(&fm, "title"), Some(&Val::S("Stats".into())));
        assert_eq!(
            get(&fm, "tags"),
            Some(&Val::L(vec![Val::S("a".into()), Val::S("b".into())]))
        );
        assert_eq!(
            get(&fm, "list"),
            Some(&Val::L(vec![Val::S("x".into()), Val::S("y".into())]))
        );
        assert_eq!(get(&fm, "empty"), Some(&Val::S("".into())));
        let u = update(
            t,
            &[("title", Set::S("New: one".into())), ("x", Set::L(vec![]))],
        );
        assert_eq!(u, "---\ntitle: \"New: one\"\ntags: [a, b]\nlist:\n  - x\n  - 'y'\nempty:\nx: []\n---\nbody\n");
    }
}
