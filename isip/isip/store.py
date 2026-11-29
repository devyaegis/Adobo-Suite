"""Skills and curricula as plain Markdown in the Isip home (readable and editable in Obsidian).

  skills/<slug>/README.md       frontmatter (title, goal, level, tags, paths, repos, color, pinned, created) + text
  skills/<slug>/CURRICULUM.md   "## Module" headings and "- [ ] Lesson (~45m) ^l-ab12" checkboxes
  isip.json                     app settings (notes folders, GitHub user)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import unicodedata
from dataclasses import dataclass, field

from . import sourcenote as sn
from .activity import isip_home, pointer_file

PALETTE = ["#6f74e0", "#e0849f", "#4fa3d9", "#e3a15c", "#9b6fd6", "#3fb3a3", "#d46a6a", "#7d86c8"]
LEVELS = ["new", "beginner", "intermediate", "advanced"]


def home() -> str:
    return isip_home()


def ensure_home(path: str | None = None, remember: bool = True) -> str:
    """Create the Isip home and (with `remember`) point the other apps at it, so their activity lands here.
    ISIP_NO_POINTER=1 turns the pointer off (tests use it to leave your setup alone)."""
    h = path or home()
    remember = remember and not os.environ.get("ISIP_NO_POINTER")
    for d in ("skills", "activity", "reviews", ".cache"):
        os.makedirs(os.path.join(h, d), exist_ok=True)
    gi = os.path.join(h, ".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w", encoding="utf-8") as f:
            f.write(".cache/\n")
    if not remember:
        return h
    try:
        os.makedirs(os.path.dirname(pointer_file()), exist_ok=True)
        cur = open(pointer_file(), encoding="utf-8").read().strip() if os.path.exists(pointer_file()) else ""
        if os.path.normcase(os.path.abspath(cur or "")) != os.path.normcase(os.path.abspath(h)):
            with open(pointer_file(), "w", encoding="utf-8") as f:
                f.write(os.path.abspath(h))
    except OSError:
        pass
    return h


# ------------------------------------------------------------------ settings
def settings() -> dict:
    try:
        with open(os.path.join(home(), "isip.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(d: dict):
    with open(os.path.join(home(), "isip.json"), "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)


# ------------------------------------------------------------------ skills
def _list(v) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, str) and v.strip():
        return [x.strip() for x in v.split(",") if x.strip()]
    return []


def _bool(v) -> bool:
    return str(v).strip().lower() in ("true", "yes", "1", "on")


def folder_of(pattern: str) -> str:
    """A folder rule may be a glob (~/Vault/Stats/**): the folder is the part before the wildcard."""
    p = os.path.expanduser(pattern)
    for i, ch in enumerate(p):
        if ch in "*?[":
            return os.path.dirname(p[:i])
    return p


def slugify(title: str) -> str:
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:48] or "skill"


@dataclass
class Skill:
    slug: str
    title: str
    goal: str = ""
    level: str = "new"
    tags: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    repos: list[str] = field(default_factory=list)
    color: str = ""
    pinned: bool = False
    created: str = ""
    body: str = ""

    @property
    def notes(self) -> str:
        """The README text beyond the generated "# Title" + goal lines (empty until you write something)."""
        lines = self.body.strip().splitlines()
        if lines and lines[0].startswith("# "):
            lines = lines[1:]
        rest = "\n".join(lines).strip()
        return "" if rest == self.goal.strip() else rest

    @property
    def folder(self) -> str:
        return os.path.join(home(), "skills", self.slug)

    @property
    def home_dir(self) -> str:
        """Where this skill's new notes and files go. A skill whose work lives in its own repo or vault (its first
        folder that exists on this computer) gets an Isip/ folder inside it; otherwise its folder in the Isip home."""
        for p in self.paths:
            f = folder_of(p)
            if os.path.isdir(f):
                return os.path.join(f, "Isip")
        return self.folder

    @property
    def files_dir(self) -> str:
        """PDFs and other things to read that you add in the Workspace."""
        return os.path.join(self.home_dir, "files")

    @property
    def writing_dir(self) -> str:
        """Drafts and pages you write (Sulat or Obsidian)."""
        return os.path.join(self.home_dir, "writing")

    @property
    def notes_dir(self) -> str:
        """Source notes from Gisa and Pagbabasa, for this skill."""
        return os.path.join(self.home_dir, "notes")

    @property
    def workdirs(self) -> list[str]:
        """Every folder whose files count toward this skill: its own folder plus the folders you added."""
        return [self.folder] + self.paths

    @property
    def readme(self) -> str:
        return os.path.join(self.folder, "README.md")

    @property
    def curriculum_path(self) -> str:
        return os.path.join(self.folder, "CURRICULUM.md")


def load_skill(slug: str) -> Skill | None:
    path = os.path.join(home(), "skills", slug, "README.md")
    try:
        text = open(path, encoding="utf-8").read()
    except OSError:
        return None
    fm = sn.read_frontmatter(text)
    _, body = sn.split_frontmatter(text)
    return Skill(slug=slug, title=str(fm.get("title") or slug), goal=str(fm.get("goal") or ""),
                 level=str(fm.get("level") or "new"), tags=_list(fm.get("tags")), paths=_list(fm.get("paths")),
                 repos=_list(fm.get("repos")), color=str(fm.get("color") or ""), pinned=_bool(fm.get("pinned")),
                 created=str(fm.get("created") or ""), body=body)


def skills() -> list[Skill]:
    root = os.path.join(home(), "skills")
    out = []
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        s = load_skill(name)
        if s:
            out.append(s)
    for i, s in enumerate(out):
        if not s.color:
            s.color = PALETTE[i % len(PALETTE)]
    return out


def save_skill(s: Skill):
    os.makedirs(s.folder, exist_ok=True)
    text = open(s.readme, encoding="utf-8").read() if os.path.exists(s.readme) else ""
    if not text:
        text = f"# {s.title}\n\n{s.goal}\n"
    text = sn.update_frontmatter(text, {
        "title": s.title, "goal": s.goal, "level": s.level, "tags": s.tags, "paths": s.paths, "repos": s.repos,
        "color": s.color, "pinned": "true" if s.pinned else "false", "created": s.created})
    with open(s.readme, "w", encoding="utf-8") as f:
        f.write(text)


def ensure_dirs(s: Skill):
    """A skill's writing/, notes/ and files/ folders exist from the start, so they show up in Obsidian; a .gitkeep
    makes git (and so your other computer) keep them while they're still empty."""
    for d in (s.writing_dir, s.notes_dir, s.files_dir):
        try:
            os.makedirs(d, exist_ok=True)
            keep = os.path.join(d, ".gitkeep")
            if not os.listdir(d):
                open(keep, "w").close()
        except OSError:
            pass


def create_skill(title: str, goal: str = "", level: str = "new", tags=None) -> Skill:
    base = slugify(title)
    slug, n = base, 2
    while os.path.exists(os.path.join(home(), "skills", slug)):
        slug, n = f"{base}-{n}", n + 1
    existing = len(skills())
    s = Skill(slug=slug, title=title.strip(), goal=goal.strip(), level=level if level in LEVELS else "new",
              tags=_list(tags) or [slug], color=PALETTE[existing % len(PALETTE)], created=dt.date.today().isoformat())
    save_skill(s)
    if not os.path.exists(s.curriculum_path):
        with open(s.curriculum_path, "w", encoding="utf-8") as f:
            f.write(f"# {s.title}: curriculum\n\n## Getting started\n- [ ] Write down why you're learning this (~15m)\n")
        ensure_ids(s)
    ensure_dirs(s)
    return s


# ------------------------------------------------------------------ curriculum
LESSON = re.compile(r"^(\s*)- \[( |x|X)\] (.*?)\s*$")
LESSON_ID = re.compile(r"\s\^(l-[a-z0-9]+)$")
MINUTES = re.compile(r"\(~\s*(\d+(?:\.\d+)?)\s*(m|min|h|hr|hrs|hours?)\)", re.I)


@dataclass
class Lesson:
    id: str
    title: str
    done: bool
    minutes: int
    module: str
    line: int


@dataclass
class Module:
    title: str
    lessons: list[Lesson] = field(default_factory=list)

    @property
    def done(self) -> int:
        return sum(lsn.done for lsn in self.lessons)


def _minutes(text: str) -> int:
    m = MINUTES.search(text)
    if not m:
        return 0
    n = float(m.group(1))
    return int(n * 60) if m.group(2).lower().startswith("h") else int(n)


def parse_curriculum(text: str) -> list[Module]:
    modules: list[Module] = []
    cur = None
    for i, line in enumerate(text.splitlines()):
        if line.startswith("## "):
            cur = Module(line[3:].strip())
            modules.append(cur)
            continue
        m = LESSON.match(line)
        if not m or m.group(1):          # only top-level checkboxes are lessons; nested ones are sub-steps
            continue
        if cur is None:
            cur = Module("Lessons")
            modules.append(cur)
        rest = m.group(3)
        idm = LESSON_ID.search(" " + rest)
        lid = idm.group(1) if idm else ""
        title = LESSON_ID.sub("", " " + rest).strip()
        cur.lessons.append(Lesson(lid, MINUTES.sub("", title).strip(), m.group(2).lower() == "x",
                                  _minutes(title), cur.title, i))
    return modules


def read_curriculum(s: Skill) -> str:
    try:
        with open(s.curriculum_path, encoding="utf-8", newline="") as f:     # keep CRLF files CRLF
            return f.read()
    except OSError:
        return ""


def curriculum(s: Skill) -> list[Module]:
    return parse_curriculum(ensure_ids(s))


def ensure_ids(s: Skill) -> str:
    """Give every lesson a stable ^l-xxxx id (so ticks and quizzes survive edits made in Obsidian)."""
    text = read_curriculum(s)
    lines = text.split("\n")
    changed = False
    for i, line in enumerate(lines):
        m = LESSON.match(line.rstrip("\r"))
        if m and not m.group(1) and not LESSON_ID.search(" " + m.group(3)):
            cr = "\r" if line.endswith("\r") else ""
            lines[i] = line.rstrip("\r").rstrip() + f" ^l-{secrets.token_hex(3)}" + cr
            changed = True
    if changed:
        text = "\n".join(lines)
        with open(s.curriculum_path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    return text


def set_lesson(s: Skill, lesson_id: str, done: bool) -> Lesson | None:
    """Tick or untick one lesson. Only that checkbox changes; everything else in the file is kept."""
    text = ensure_ids(s)
    lines = text.split("\n")
    for i, line in enumerate(lines):
        m = LESSON.match(line.rstrip("\r"))
        if m and not m.group(1) and line.rstrip("\r").rstrip().endswith("^" + lesson_id):
            lines[i] = line.replace("- [ ]" if done else ("- [x]" if "- [x]" in line else "- [X]"),
                                    "- [x]" if done else "- [ ]", 1)
            with open(s.curriculum_path, "w", encoding="utf-8", newline="") as f:
                f.write("\n".join(lines))
            for mod in parse_curriculum("\n".join(lines)):
                for lsn in mod.lessons:
                    if lsn.id == lesson_id:
                        return lsn
    return None


def save_curriculum(s: Skill, text: str):
    with open(s.curriculum_path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\r\n", "\n"))
    ensure_ids(s)


def find_lesson(s: Skill, lesson_id: str) -> Lesson | None:
    for mod in curriculum(s):
        for lsn in mod.lessons:
            if lsn.id == lesson_id:
                return lsn
    return None
