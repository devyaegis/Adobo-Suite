"""Goals (the role you're working toward, e.g. Data analyst) and projects under skills, as Markdown in the Sarsa home.

  goals/<slug>.md                     frontmatter (title, skills, created) + notes. `skills` lists the key skills:
                                      a skill's slug once you've started it, its plain name while it's only planned.
  skills/<slug>/projects/<p>.md       frontmatter (title, status, link, uses, created) + description. The folder's
                                      skill is the project's main skill; `uses` lists the other skills it drew on.
"""
from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass, field

from . import sourcenote as sn
from . import store


def _with_body(path: str, title: str, notes: str | None) -> str:
    """The file's text, with its body replaced by "# Title" + notes when notes are given (or the file is new).
    The frontmatter, including keys you added in Obsidian, stays as it is."""
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    if text and notes is None:
        return text
    fm, _ = sn.split_frontmatter(text)
    body = f"# {title}\n\n{(notes or '').strip()}".rstrip() + "\n"
    return (f"---\n{fm}\n---\n" if fm is not None else "") + body


# ------------------------------------------------------------------ goals
@dataclass
class Goal:
    slug: str
    title: str
    skills: list[str] = field(default_factory=list)
    created: str = ""
    body: str = ""

    @property
    def path(self) -> str:
        return os.path.join(goals_dir(), self.slug + ".md")

    @property
    def notes(self) -> str:
        lines = self.body.strip().splitlines()
        if lines and lines[0].startswith("# "):
            lines = lines[1:]
        return "\n".join(lines).strip()


def goals_dir() -> str:
    return os.path.join(store.home(), "goals")


def _unique(items) -> list[str]:
    seen, out = set(), []
    for x in items:
        x = str(x).strip()
        if x and x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    return out


def load_goal(slug: str) -> Goal | None:
    try:
        text = open(os.path.join(goals_dir(), slug + ".md"), encoding="utf-8").read()
    except OSError:
        return None
    fm = sn.read_frontmatter(text)
    _, body = sn.split_frontmatter(text)
    return Goal(slug=slug, title=str(fm.get("title") or slug), skills=_unique(store._list(fm.get("skills"))),
                created=str(fm.get("created") or ""), body=body)


def goals() -> list[Goal]:
    d = goals_dir()
    names = sorted(n[:-3] for n in os.listdir(d) if n.endswith(".md")) if os.path.isdir(d) else []
    return [g for g in (load_goal(n) for n in names) if g]


def save_goal(g: Goal, notes: str | None = None):
    os.makedirs(goals_dir(), exist_ok=True)
    text = _with_body(g.path, g.title, notes)
    text = sn.update_frontmatter(text, {"title": g.title, "skills": g.skills or [], "created": g.created})
    with open(g.path, "w", encoding="utf-8") as f:
        f.write(text)


def find_goal(name: str) -> Goal | None:
    key = name.strip().lower()
    for g in goals():
        if key in (g.slug, g.title.lower()):
            return g
    return None


def create_goal(title: str, notes: str = "", skills=()) -> Goal:
    existing = find_goal(title)
    if existing:
        add_skills(existing, skills)
        return existing
    base = store.slugify(title)
    slug, n = base, 2
    while os.path.exists(os.path.join(goals_dir(), slug + ".md")):
        slug, n = f"{base}-{n}", n + 1
    g = Goal(slug=slug, title=title.strip(), skills=_unique(skills), created=dt.date.today().isoformat())
    save_goal(g, notes)
    return g


def _match(item: str, by_slug: dict) -> object | None:
    """The skill a goal entry stands for: by slug, or by name (a planned skill you've since created yourself)."""
    if item in by_slug:
        return by_slug[item]
    low = item.lower()
    for s in by_slug.values():
        if low in (s.title.lower(), s.slug):
            return s
    return None


def add_skills(g: Goal, items) -> int:
    """Add key skills (slugs or plain names), skipping ones the goal already has. Returns how many were added."""
    by = {s.slug: s for s in store.skills()}
    have = {r["skill"].slug if r["skill"] else r["item"].lower() for r in resolve(g, by)}
    added = 0
    for x in _unique(items):
        s = _match(x, by)
        key = s.slug if s else x.lower()
        if key not in have:
            g.skills.append(s.slug if s else x)
            have.add(key)
            added += 1
    if added:
        save_goal(g)
    return added


def remove_skill(g: Goal, item: str) -> bool:
    keep = [x for x in g.skills if x != item]
    if len(keep) == len(g.skills):
        return False
    g.skills = keep
    save_goal(g)
    return True


def mark_started(g: Goal, item: str, slug: str):
    """A planned key skill was created: store its slug so renaming the skill later keeps the link."""
    g.skills = _unique(slug if x == item else x for x in g.skills)
    save_goal(g)


def resolve(g: Goal, by_slug: dict) -> list[dict]:
    out = []
    for x in g.skills:
        s = _match(x, by_slug)
        out.append({"item": x, "skill": s, "title": s.title if s else x})
    return out


def goals_for(slug: str, gs: list[Goal], by_slug: dict) -> list[Goal]:
    return [g for g in gs if any(r["skill"] and r["skill"].slug == slug for r in resolve(g, by_slug))]


# ------------------------------------------------------------------ projects
STATUSES = ["idea", "active", "done"]


@dataclass
class Project:
    skill: str               # the main skill's slug (the folder it lives in)
    slug: str
    title: str
    status: str = "idea"
    link: str = ""
    uses: list[str] = field(default_factory=list)
    created: str = ""
    body: str = ""

    @property
    def path(self) -> str:
        return os.path.join(store.home(), "skills", self.skill, "projects", self.slug + ".md")

    @property
    def description(self) -> str:
        lines = self.body.strip().splitlines()
        if lines and lines[0].startswith("# "):
            lines = lines[1:]
        return "\n".join(lines).strip()


def _projects_dir(skill: str) -> str:
    return os.path.join(store.home(), "skills", skill, "projects")


def load_project(skill: str, slug: str) -> Project | None:
    try:
        text = open(os.path.join(_projects_dir(skill), slug + ".md"), encoding="utf-8").read()
    except OSError:
        return None
    fm = sn.read_frontmatter(text)
    _, body = sn.split_frontmatter(text)
    status = str(fm.get("status") or "idea")
    return Project(skill=skill, slug=slug, title=str(fm.get("title") or slug),
                   status=status if status in STATUSES else "idea", link=str(fm.get("link") or ""),
                   uses=[u for u in _unique(store._list(fm.get("uses"))) if u != skill],
                   created=str(fm.get("created") or ""), body=body)


def projects(skill: str) -> list[Project]:
    d = _projects_dir(skill)
    names = sorted(n[:-3] for n in os.listdir(d) if n.endswith(".md")) if os.path.isdir(d) else []
    out = [p for p in (load_project(skill, n) for n in names) if p]
    order = {"active": 0, "idea": 1, "done": 2}
    return sorted(out, key=lambda p: (order[p.status], p.created), reverse=False)


def projects_using(slug: str, skills) -> list[Project]:
    """Projects under other skills that list this one in `uses`."""
    return [p for s in skills if s.slug != slug for p in projects(s.slug) if slug in p.uses]


def save_project(p: Project, description: str | None = None):
    os.makedirs(os.path.dirname(p.path), exist_ok=True)
    text = _with_body(p.path, p.title, description)
    text = sn.update_frontmatter(text, {"title": p.title, "status": p.status, "link": p.link,
                                        "uses": [u for u in _unique(p.uses) if u != p.skill], "created": p.created})
    with open(p.path, "w", encoding="utf-8") as f:
        f.write(text)


def create_project(skill: str, title: str, status: str = "idea", link: str = "", uses=(), description: str = "") -> Project:
    base = store.slugify(title)
    slug, n = base, 2
    while os.path.exists(os.path.join(_projects_dir(skill), slug + ".md")):
        slug, n = f"{base}-{n}", n + 1
    p = Project(skill=skill, slug=slug, title=title.strip(), status=status if status in STATUSES else "idea",
                link=link.strip(), uses=list(uses), created=dt.date.today().isoformat())
    save_project(p, description)
    return p


def delete_project(p: Project):
    os.remove(p.path)
