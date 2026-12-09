//! Goals (the role you're working toward) and projects under skills (port of goals.py).
//!   goals/<slug>.md                 frontmatter (title, skills, created) + notes
//!   skills/<slug>/projects/<p>.md   frontmatter (title, status, link, uses, created) + description

use crate::frontmatter::{self as fm, Set};
use crate::py;
use crate::store::{self, Skill};
use serde_json::{Map, Value};
use std::path::Path;

/// The file's text with its body replaced by "# Title" + notes when notes are given (or the file is new).
fn with_body(path: &str, title: &str, notes: Option<&str>) -> String {
    let text = if Path::new(path).exists() {
        py::read_text(path).unwrap_or_default()
    } else {
        String::new()
    };
    if !text.is_empty() && notes.is_none() {
        return text;
    }
    let (f, _) = fm::split(&text);
    let body = format!(
        "{}\n",
        py::rstrip(&format!(
            "# {}\n\n{}",
            title,
            py::strip(notes.unwrap_or(""))
        ))
    );
    match f {
        Some(f) => format!("---\n{f}\n---\n{body}"),
        None => body,
    }
}

fn body_notes(body: &str) -> String {
    let lines = py::splitlines(py::strip(body));
    let rest = if lines.first().map(|l| l.starts_with("# ")).unwrap_or(false) {
        &lines[1..]
    } else {
        &lines[..]
    };
    py::strip(&rest.join("\n")).to_string()
}

#[derive(Clone, Debug)]
pub struct Goal {
    pub slug: String,
    pub title: String,
    pub skills: Vec<String>,
    pub created: String,
    pub body: String,
}

impl Goal {
    pub fn path(&self) -> String {
        py::pjoin(&[&goals_dir(), &format!("{}.md", self.slug)])
    }
    pub fn notes(&self) -> String {
        body_notes(&self.body)
    }
    pub fn to_value(&self) -> Value {
        let mut m = Map::new();
        m.insert("slug".into(), self.slug.clone().into());
        m.insert("title".into(), self.title.clone().into());
        m.insert("skills".into(), self.skills.clone().into());
        m.insert("created".into(), self.created.clone().into());
        m.insert("body".into(), self.body.clone().into());
        m.insert("path".into(), self.path().into());
        m.insert("notes".into(), self.notes().into());
        Value::Object(m)
    }
}

pub fn goals_dir() -> String {
    py::pjoin(&[&store::home(), "goals"])
}

pub fn unique<I: IntoIterator<Item = String>>(items: I) -> Vec<String> {
    let mut seen = std::collections::HashSet::new();
    let mut out = Vec::new();
    for x in items {
        let x = py::strip(&x).to_string();
        if !x.is_empty() && seen.insert(x.to_lowercase()) {
            out.push(x);
        }
    }
    out
}

pub fn load_goal(slug: &str) -> Option<Goal> {
    let text = py::read_text(py::pjoin(&[&goals_dir(), &format!("{slug}.md")])).ok()?;
    let f = fm::read(&text);
    let (_, body) = fm::split(&text);
    Some(Goal {
        slug: slug.into(),
        title: fm::get_str(&f, "title", slug),
        skills: unique(store::list_of(fm::get(&f, "skills"))),
        created: fm::get_str(&f, "created", ""),
        body,
    })
}

fn md_names(dir: &str) -> Vec<String> {
    let mut v: Vec<String> = store::listdir_sorted(dir)
        .into_iter()
        .filter(|n| n.ends_with(".md"))
        .map(|n| n[..n.len() - 3].to_string())
        .collect();
    v.sort();
    v
}

pub fn goals() -> Vec<Goal> {
    md_names(&goals_dir())
        .iter()
        .filter_map(|n| load_goal(n))
        .collect()
}

pub fn save_goal(g: &Goal, notes: Option<&str>) {
    let _ = std::fs::create_dir_all(goals_dir());
    let text = with_body(&g.path(), &g.title, notes);
    let text = fm::update(
        &text,
        &[
            ("title", Set::S(g.title.clone())),
            ("skills", Set::L(g.skills.clone())),
            ("created", Set::S(g.created.clone())),
        ],
    );
    let _ = py::write_text(g.path(), &text);
}

pub fn find_goal(name: &str) -> Option<Goal> {
    let key = py::strip(name).to_lowercase();
    goals()
        .into_iter()
        .find(|g| g.slug == key || g.title.to_lowercase() == key)
}

pub fn create_goal(title: &str, notes: &str, skills: &[String]) -> Goal {
    if let Some(mut g) = find_goal(title) {
        add_skills(&mut g, skills);
        return g;
    }
    let base = store::slugify(title);
    let mut slug = base.clone();
    let mut n = 2;
    while Path::new(&py::pjoin(&[&goals_dir(), &format!("{slug}.md")])).exists() {
        slug = format!("{base}-{n}");
        n += 1;
    }
    let g = Goal {
        slug,
        title: py::strip(title).into(),
        skills: unique(skills.to_vec()),
        created: store::today_real(),
        body: String::new(),
    };
    save_goal(&g, Some(notes));
    g
}

/// The skill a goal entry stands for: by slug, or by name.
pub fn match_skill<'a>(item: &str, skills: &'a [Skill]) -> Option<&'a Skill> {
    if let Some(s) = skills.iter().find(|s| s.slug == item) {
        return Some(s);
    }
    let low = item.to_lowercase();
    skills
        .iter()
        .find(|s| s.title.to_lowercase() == low || s.slug == low)
}

pub struct Entry<'a> {
    pub item: String,
    pub skill: Option<&'a Skill>,
    pub title: String,
}

pub fn resolve<'a>(g: &Goal, skills: &'a [Skill]) -> Vec<Entry<'a>> {
    g.skills
        .iter()
        .map(|x| {
            let s = match_skill(x, skills);
            Entry {
                item: x.clone(),
                skill: s,
                title: s.map(|s| s.title.clone()).unwrap_or_else(|| x.clone()),
            }
        })
        .collect()
}

pub fn add_skills(g: &mut Goal, items: &[String]) -> usize {
    let all = store::skills();
    let mut have: std::collections::HashSet<String> = resolve(g, &all)
        .iter()
        .map(|r| {
            r.skill
                .map(|s| s.slug.clone())
                .unwrap_or_else(|| r.item.to_lowercase())
        })
        .collect();
    let mut added = 0;
    for x in unique(items.to_vec()) {
        let s = match_skill(&x, &all);
        let key = s
            .map(|s| s.slug.clone())
            .unwrap_or_else(|| x.to_lowercase());
        if !have.contains(&key) {
            g.skills
                .push(s.map(|s| s.slug.clone()).unwrap_or(x.clone()));
            have.insert(key);
            added += 1;
        }
    }
    if added > 0 {
        save_goal(g, None);
    }
    added
}

pub fn remove_skill(g: &mut Goal, item: &str) -> bool {
    let keep: Vec<String> = g.skills.iter().filter(|x| *x != item).cloned().collect();
    if keep.len() == g.skills.len() {
        return false;
    }
    g.skills = keep;
    save_goal(g, None);
    true
}

pub fn mark_started(g: &mut Goal, item: &str, slug: &str) {
    g.skills = unique(g.skills.iter().map(|x| {
        if x == item {
            slug.to_string()
        } else {
            x.clone()
        }
    }));
    save_goal(g, None);
}

pub fn goals_for(slug: &str, gs: &[Goal], skills: &[Skill]) -> Vec<Goal> {
    gs.iter()
        .filter(|g| {
            resolve(g, skills)
                .iter()
                .any(|r| r.skill.map(|s| s.slug == slug).unwrap_or(false))
        })
        .cloned()
        .collect()
}

// ------------------------------------------------------------------ projects
pub const STATUSES: [&str; 3] = ["idea", "active", "done"];

#[derive(Clone, Debug)]
pub struct Project {
    pub skill: String,
    pub slug: String,
    pub title: String,
    pub status: String,
    pub link: String,
    pub uses: Vec<String>,
    pub created: String,
    pub body: String,
}

impl Project {
    pub fn path(&self) -> String {
        py::pjoin(&[
            &store::home(),
            "skills",
            &self.skill,
            "projects",
            &format!("{}.md", self.slug),
        ])
    }
    pub fn description(&self) -> String {
        body_notes(&self.body)
    }
    pub fn to_value(&self) -> Value {
        let mut m = Map::new();
        for (k, v) in [
            ("skill", &self.skill),
            ("slug", &self.slug),
            ("title", &self.title),
            ("status", &self.status),
            ("link", &self.link),
            ("created", &self.created),
            ("body", &self.body),
        ] {
            m.insert(k.into(), v.clone().into());
        }
        m.insert("uses".into(), self.uses.clone().into());
        m.insert("path".into(), self.path().into());
        m.insert("description".into(), self.description().into());
        Value::Object(m)
    }
}

fn projects_dir(skill: &str) -> String {
    py::pjoin(&[&store::home(), "skills", skill, "projects"])
}

pub fn load_project(skill: &str, slug: &str) -> Option<Project> {
    let text = py::read_text(py::pjoin(&[&projects_dir(skill), &format!("{slug}.md")])).ok()?;
    let f = fm::read(&text);
    let (_, body) = fm::split(&text);
    let status = fm::get_str(&f, "status", "idea");
    Some(Project {
        skill: skill.into(),
        slug: slug.into(),
        title: fm::get_str(&f, "title", slug),
        status: if STATUSES.contains(&status.as_str()) {
            status
        } else {
            "idea".into()
        },
        link: fm::get_str(&f, "link", ""),
        uses: unique(store::list_of(fm::get(&f, "uses")))
            .into_iter()
            .filter(|u| u != skill)
            .collect(),
        created: fm::get_str(&f, "created", ""),
        body,
    })
}

pub fn projects(skill: &str) -> Vec<Project> {
    let mut out: Vec<Project> = md_names(&projects_dir(skill))
        .iter()
        .filter_map(|n| load_project(skill, n))
        .collect();
    let order = |s: &str| match s {
        "active" => 0,
        "idea" => 1,
        _ => 2,
    };
    out.sort_by(|a, b| (order(&a.status), &a.created).cmp(&(order(&b.status), &b.created)));
    out
}

pub fn projects_using(slug: &str, skills: &[Skill]) -> Vec<Project> {
    skills
        .iter()
        .filter(|s| s.slug != slug)
        .flat_map(|s| projects(&s.slug))
        .filter(|p| p.uses.iter().any(|u| u == slug))
        .collect()
}

pub fn save_project(p: &Project, description: Option<&str>) {
    let path = p.path();
    if let Some(parent) = Path::new(&path).parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let text = with_body(&path, &p.title, description);
    let uses: Vec<String> = unique(p.uses.clone())
        .into_iter()
        .filter(|u| *u != p.skill)
        .collect();
    let text = fm::update(
        &text,
        &[
            ("title", Set::S(p.title.clone())),
            ("status", Set::S(p.status.clone())),
            ("link", Set::S(p.link.clone())),
            ("uses", Set::L(uses)),
            ("created", Set::S(p.created.clone())),
        ],
    );
    let _ = py::write_text(&path, &text);
}

pub fn create_project(
    skill: &str,
    title: &str,
    status: &str,
    link: &str,
    uses: &[String],
    description: &str,
) -> Project {
    let base = store::slugify(title);
    let mut slug = base.clone();
    let mut n = 2;
    while Path::new(&py::pjoin(&[&projects_dir(skill), &format!("{slug}.md")])).exists() {
        slug = format!("{base}-{n}");
        n += 1;
    }
    let p = Project {
        skill: skill.into(),
        slug,
        title: py::strip(title).into(),
        status: if STATUSES.contains(&status) {
            status.into()
        } else {
            "idea".into()
        },
        link: py::strip(link).into(),
        uses: uses.to_vec(),
        created: store::today_real(),
        body: String::new(),
    };
    save_project(&p, Some(description));
    p
}

pub fn delete_project(p: &Project) {
    let _ = std::fs::remove_file(p.path());
}
