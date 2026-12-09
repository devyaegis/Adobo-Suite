//! Obsidian: which vault a folder is in, and which pages belong to a skill through [[wikilinks]] (port of vault.py).

use crate::{frontmatter, py};
use indexmap::IndexMap;
use regex::Regex;
use std::collections::{HashMap, HashSet};
use std::sync::{LazyLock, Mutex};
use std::time::Instant;

static LINK: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\[\[([^\]|#^]+)").unwrap());
static WS: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\s+").unwrap());
const SKIP: [&str; 6] = [
    ".obsidian",
    ".git",
    ".trash",
    ".cache",
    "node_modules",
    "Templates",
];
pub const HUB: usize = 4;

#[derive(Clone, Default)]
pub struct Index {
    pub pages: IndexMap<String, String>,
    pub links: IndexMap<String, HashSet<String>>,
}

static CACHE: LazyLock<Mutex<HashMap<String, (Instant, Index)>>> =
    LazyLock::new(|| Mutex::new(HashMap::new()));

pub fn vault_of(path: &str) -> Option<String> {
    let mut p = py::abspath(py::expanduser(path));
    loop {
        if p.join(".obsidian").is_dir() {
            return Some(py::path_str(&p));
        }
        match p.parent() {
            Some(parent) if parent != p => p = parent.to_path_buf(),
            _ => return None,
        }
    }
}

pub fn key(name: &str) -> String {
    WS.replace_all(py::strip(name), " ").to_lowercase()
}

pub fn index(root: &str) -> Index {
    if let Some((t, idx)) = CACHE.lock().unwrap().get(root) {
        if t.elapsed().as_secs_f64() < 20.0 {
            return idx.clone();
        }
    }
    let mut idx = Index::default();
    frontmatter::walk(
        std::path::Path::new(root),
        &mut |dir, files| {
            for f in files {
                if !f.to_lowercase().ends_with(".md") {
                    continue;
                }
                let path = py::path_str(dir.join(f));
                let stem: String = f.chars().take(f.chars().count() - 3).collect();
                idx.pages.entry(key(&stem)).or_insert(path.clone());
                let Ok(bytes) = std::fs::read(&path) else {
                    continue;
                };
                let text = String::from_utf8_lossy(&bytes).replace("\r\n", "\n");
                let text: String = text.chars().take(200_000).collect();
                let targets = LINK
                    .captures_iter(&text)
                    .map(|c| key(c[1].rsplit('/').next().unwrap_or("")))
                    .collect();
                idx.links.insert(path, targets);
            }
        },
        &|d: &str| SKIP.contains(&d) || d.starts_with('.'),
    );
    CACHE
        .lock()
        .unwrap()
        .insert(root.to_string(), (Instant::now(), idx.clone()));
    idx
}

pub fn forget() {
    CACHE.lock().unwrap().clear();
}

/// [(path, why)] of vault pages linked to the skill.
pub fn linked_pages(
    root: &str,
    own_pages: &[String],
    names: &[String],
    lessons: &[String],
    exclude: &[String],
    all_skills: &[String],
) -> Vec<(String, String)> {
    let idx = index(root);
    let sep = py::sep();
    let ex: Vec<String> = exclude.iter().map(py::path_key).collect();
    let excluded = |p: &str| {
        let k = py::path_key(p);
        ex.iter()
            .any(|e| k == *e || k.starts_with(&format!("{e}{sep}")))
    };
    let mut out: IndexMap<String, String> = IndexMap::new();
    let own: HashSet<String> = own_pages.iter().map(py::path_key).collect();
    for (path, targets) in &idx.links {
        if own.contains(&py::path_key(path)) {
            for t in targets {
                if let Some(p) = idx.pages.get(t) {
                    if !excluded(p) {
                        out.entry(p.clone())
                            .or_insert("linked from this skill".into());
                    }
                }
            }
        }
    }
    let want: HashSet<String> = names.iter().map(|n| key(n)).collect();
    let every: HashSet<String> = all_skills.iter().map(|n| key(n)).collect();
    for (path, targets) in &idx.links {
        if !targets.is_disjoint(&want)
            && !excluded(path)
            && targets.intersection(&every).count() < HUB
        {
            out.entry(path.clone())
                .or_insert("links to this skill".into());
        }
    }
    for lesson in lessons {
        if let Some(p) = idx.pages.get(&key(lesson)) {
            if !excluded(p) {
                out.entry(p.clone()).or_insert("a lesson's topic".into());
            }
        }
    }
    let mut v: Vec<(String, String)> = out.into_iter().collect();
    v.sort_by_key(|(p, _)| py::basename(p).to_lowercase());
    v
}
