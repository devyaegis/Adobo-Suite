//! The graph: skills and Obsidian pages as nodes, [[wikilinks]] and skill membership as links (port of graph.py).

use crate::store::{self, Skill};
use crate::{py, vault};
use indexmap::IndexMap;
use serde_json::{json, Map, Value};
use std::collections::{BTreeSet, HashMap, HashSet, VecDeque};

fn k(p: &str) -> String {
    py::path_key(p)
}

/// urllib.parse.quote(s) with safe="/".
pub fn quote(s: &str, safe: &str) -> String {
    let mut out = String::new();
    for b in s.as_bytes() {
        let c = *b as char;
        if c.is_ascii_alphanumeric() || "_.-~".contains(c) || safe.contains(c) {
            out.push(c);
        } else {
            out.push_str(&format!("%{:02X}", b));
        }
    }
    out
}

/// `linked` lists a skill's linked pages, as server.linked does.
pub fn build(
    skills: &[Skill],
    linked: &dyn Fn(&Skill) -> Vec<(String, String)>,
    scope: Option<&str>,
    mode: &str,
    depth: i64,
) -> Value {
    let home = store::home();
    let sep = py::sep();
    let skill_of_folder: Vec<(String, &Skill)> =
        skills.iter().map(|s| (k(&s.folder()), s)).collect();
    let mut nodes: IndexMap<String, Map<String, Value>> = IndexMap::new();
    let mut edges: BTreeSet<(String, String)> = BTreeSet::new();
    let pair = |a: &str, b: &str| {
        if a <= b {
            (a.to_string(), b.to_string())
        } else {
            (b.to_string(), a.to_string())
        }
    };

    for s in skills {
        let id = format!("skill:{}", s.slug);
        let v = json!({"id": id, "label": s.title, "kind": "skill", "color": s.color, "url": format!("/s/{}", s.slug), "skill": s.slug});
        nodes.insert(id, v.as_object().cloned().unwrap_or_default());
    }

    let home_k = k(&home);
    let page_id = |path: &str| -> Option<String> {
        let kk = k(path);
        if kk.starts_with(&format!("{home_k}{sep}")) {
            for (folder, s) in &skill_of_folder {
                if kk.starts_with(&format!("{folder}{sep}")) {
                    let rel = py::relpath(&kk, folder);
                    let first = rel.split(sep).next().unwrap_or("").to_string();
                    return Some(
                        if !["writing", "notes", "files"].contains(&first.as_str()) {
                            format!("skill:{}", s.slug)
                        } else {
                            format!("page:{kk}")
                        },
                    );
                }
            }
            return None;
        }
        Some(format!("page:{kk}"))
    };

    let mut roots: Vec<String> = Vec::new();
    let mut starts = vec![home.clone()];
    starts.extend(skills.iter().map(|s| s.home_dir()));
    for st in starts {
        if let Some(r) = vault::vault_of(&st) {
            if !roots.contains(&r) {
                roots.push(r);
            }
        }
    }
    for root in &roots {
        let idx = vault::index(root);
        for (path, targets) in &idx.links {
            let Some(pid) = page_id(path) else { continue };
            if !nodes.contains_key(&pid) {
                let abs = py::path_str(py::abspath(path));
                let label = py::splitext(&py::basename(path)).0;
                let v = json!({"id": pid, "label": label, "kind": "page", "url": format!("obsidian://open?path={}", quote(&abs, "/")),
                               "path": abs, "root": root});
                nodes.insert(pid.clone(), v.as_object().cloned().unwrap_or_default());
            }
            for t in targets {
                if let Some(tp) = idx.pages.get(t) {
                    if let Some(tid) = page_id(tp) {
                        if tid != pid {
                            edges.insert(pair(&pid, &tid));
                        }
                    }
                }
            }
        }
        let mut titles: HashMap<String, &Skill> = HashMap::new();
        for s in skills {
            titles.insert(vault::key(&s.title), s);
        }
        for s in skills {
            titles.insert(vault::key(&s.slug), s);
        }
        for (name, path) in &idx.pages {
            if let (Some(s), Some(pid)) = (titles.get(name), page_id(path)) {
                if pid.starts_with("page:") {
                    edges.insert(pair(&pid, &format!("skill:{}", s.slug)));
                }
            }
        }
    }

    for s in skills {
        let sid = format!("skill:{}", s.slug);
        for (path, _) in linked(s) {
            if let Some(pid) = page_id(&path) {
                if nodes.contains_key(&pid) && pid != sid {
                    edges.insert(pair(&pid, &sid));
                }
            }
        }
        for (d, kind) in [(s.writing_dir(), "writing"), (s.notes_dir(), "note")] {
            let dk = format!("{}{sep}", k(&d));
            for (pid, n) in nodes.iter_mut() {
                let is_page = n.get("kind").and_then(|v| v.as_str()) == Some("page");
                let p = n
                    .get("path")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .to_string();
                if is_page && k(&p).starts_with(&dk) {
                    n.insert("kind".into(), kind.into());
                    edges.insert(pair(pid, &sid));
                }
            }
        }
    }

    // same name in two places: say where each one is
    let mut by_label: IndexMap<String, Vec<String>> = IndexMap::new();
    for (id, n) in &nodes {
        if n.get("kind").and_then(|v| v.as_str()) != Some("skill") {
            by_label
                .entry(n["label"].as_str().unwrap_or("").to_lowercase())
                .or_default()
                .push(id.clone());
        }
    }
    for group in by_label.values() {
        if group.len() > 1 {
            let roots: HashSet<String> = group
                .iter()
                .map(|g| nodes[g]["root"].as_str().unwrap_or("").to_string())
                .collect();
            for id in group {
                let n = &nodes[id];
                let root = n["root"].as_str().unwrap_or("");
                let path = n["path"].as_str().unwrap_or("");
                let where_ = if roots.len() > 1 {
                    py::basename(root)
                } else {
                    let b = py::basename(&py::dirname(path));
                    if b.is_empty() {
                        py::basename(root)
                    } else {
                        b
                    }
                };
                let label = format!("{} · {}", n["label"].as_str().unwrap_or(""), where_);
                nodes
                    .get_mut(id)
                    .unwrap()
                    .insert("label".into(), label.into()); // INFALLIBLE: id comes from nodes
            }
        }
    }

    let mut adj: HashMap<String, HashSet<String>> = HashMap::new();
    for (a, b) in &edges {
        adj.entry(a.clone()).or_default().insert(b.clone());
        adj.entry(b.clone()).or_default().insert(a.clone());
    }
    let empty = HashSet::new();
    let nb = |id: &str| adj.get(id).unwrap_or(&empty);

    let mut keep: HashSet<String> = nodes.keys().cloned().collect();
    let start = scope.map(|s| format!("skill:{s}"));
    if let Some(start) = start.filter(|s| nodes.contains_key(s)) {
        let mut seen: HashMap<String, i64> = HashMap::from([(start.clone(), 0)]);
        let mut q = VecDeque::from([start]);
        while let Some(cur) = q.pop_front() {
            if seen[&cur] >= depth {
                continue;
            }
            for n in nb(&cur) {
                if !seen.contains_key(n) {
                    seen.insert(n.clone(), seen[&cur] + 1);
                    q.push_back(n.clone());
                }
            }
        }
        keep = seen.into_keys().collect();
    } else if mode == "skills" {
        let sk: HashSet<String> = nodes
            .keys()
            .filter(|n| n.starts_with("skill:"))
            .cloned()
            .collect();
        keep = sk.iter().flat_map(|s| nb(s).iter().cloned()).collect();
        keep.extend(sk);
    }

    let mut color: HashMap<String, Value> = HashMap::new();
    for id in &keep {
        if id.starts_with("page:") {
            let sk: Vec<&Value> = nb(id)
                .iter()
                .filter(|n| n.starts_with("skill:"))
                .map(|n| &nodes[n.as_str()]["color"])
                .collect();
            if sk.len() == 1 {
                color.insert(id.clone(), sk[0].clone());
            }
        }
    }
    let mut out_nodes: Vec<Map<String, Value>> = keep
        .iter()
        .map(|id| {
            let mut n = nodes[id.as_str()].clone();
            n.shift_remove("path");
            n.shift_remove("root");
            n.insert(
                "degree".into(),
                Value::from(nb(id).iter().filter(|x| keep.contains(*x)).count()),
            );
            if let Some(c) = color.get(id) {
                n.insert("color".into(), c.clone());
            }
            n
        })
        .collect();
    out_nodes.sort_by(|a, b| a["id"].as_str().cmp(&b["id"].as_str()));
    let out_links: Vec<Value> = edges
        .iter()
        .filter(|(a, b)| keep.contains(a) && keep.contains(b))
        .map(|(a, b)| json!({"source": a, "target": b}))
        .collect();
    json!({"nodes": out_nodes, "links": out_links, "scope": scope.unwrap_or(""), "mode": mode})
}
