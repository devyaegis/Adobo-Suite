"""Skills and curricula as plain Markdown in the Sarsa home (readable and editable in Obsidian).

  skills/<slug>/README.md       frontmatter (title, goal, level, tags, paths, repos, color, pinned, created) + text;
                                a life area adds kind: area, trackers and private (see areas.py)
  skills/<slug>/CURRICULUM.md   "## Module" headings and "- [ ] Lesson (~45m) ^l-ab12" checkboxes
  sarsa.json                     app settings (notes folders, GitHub user)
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
from .activity import sarsa_home, pointer_file

PALETTE = ["#6f74e0", "#e0849f", "#4fa3d9", "#e3a15c", "#9b6fd6", "#3fb3a3", "#d46a6a", "#7d86c8"]
LEVELS = ["new", "beginner", "intermediate", "advanced"]


def home() -> str:
    return sarsa_home()


def ensure_home(path: str | None = None, remember: bool = True) -> str:
    """Create the Sarsa home and (with `remember`) point the other apps at it, so their activity lands here.
    SARSA_NO_POINTER=1 turns the pointer off (tests use it to leave your setup alone)."""
    h = path or home()
    remember = remember and not os.environ.get("SARSA_NO_POINTER")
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
def settings(raw: bool = False) -> dict:
    """sarsa.json. Relative notes folders (e.g. "Sources") resolve against the Obsidian vault that holds the Sarsa
    home (or the home itself), so one sarsa.json works on every computer the vault is cloned to."""
    path = os.path.join(home(), "sarsa.json")
    if not os.path.exists(path):
        path = os.path.join(home(), "isip.json")              # the settings file before the rename
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}
    if not raw and isinstance(d.get("notes_dirs"), list):
        d["notes_dirs"] = [resolve_dir(x) for x in d["notes_dirs"] if str(x).strip()]
    return d


def base_dir() -> str:
    """Where relative paths in sarsa.json start: the vault containing the Sarsa home, else the home."""
    h = os.path.abspath(home())
    p = h
    while True:
        if os.path.isdir(os.path.join(p, ".obsidian")):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return h
        p = parent


def resolve_dir(d) -> str:
    d = os.path.expanduser(str(d).strip())
    return os.path.normpath(d if os.path.isabs(d) else os.path.join(base_dir(), d))


def save_settings(d: dict):
    with open(os.path.join(home(), "sarsa.json"), "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)


# ------------------------------------------------------------------ skills
def _list(v) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, str) and v.strip():
        return [x.strip() for x in v.split(",") if x.strip()]
    return []


def _list_lines(v) -> list[str]:
    """Like _list, but a single string is one item (tracker lines contain commas)."""
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [v.strip()] if isinstance(v, str) and v.strip() else []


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
    kind: str = "skill"                  # skill (a curriculum to learn) | area (a part of life to keep track of)
    trackers: list[str] = field(default_factory=list)      # areas: "Sleep | number h | >= 7" (areas.parse)
    private: bool = False                # kept out of everything sent to Gisa

    @property
    def is_area(self) -> bool:
        return self.kind == "area"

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
        folder that exists on this computer) gets a Sarsa/ folder inside it (an Isip/ folder made before the rename keeps being used); otherwise its folder in the Sarsa home."""
        for p in self.paths:
            f = folder_of(p)
            if os.path.isdir(f):
                old = os.path.join(f, "Isip")
                return old if os.path.isdir(old) and not os.path.isdir(os.path.join(f, "Sarsa")) else os.path.join(f, "Sarsa")
        return self.folder

    @property
    def files_dir(self) -> str:
        """PDFs and other things to read that you add in the Workspace."""
        return os.path.join(self.home_dir, "files")

    @property
    def writing_dir(self) -> str:
        """Drafts and pages you write (Hain or Obsidian)."""
        return os.path.join(self.home_dir, "writing")

    @property
    def notes_dir(self) -> str:
        """Source notes from Gisa and Kulo, for this skill."""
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
                 created=str(fm.get("created") or ""), body=body,
                 kind="area" if str(fm.get("kind") or "").lower() == "area" else "skill",
                 trackers=_list_lines(fm.get("trackers")), private=_bool(fm.get("private")))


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
    keys = {"title": s.title, "goal": s.goal, "level": s.level, "tags": s.tags, "paths": s.paths, "repos": s.repos,
            "color": s.color, "pinned": "true" if s.pinned else "false", "created": s.created}
    if s.is_area:                        # a skill's README keeps exactly the keys it always had
        keys.update(kind="area", trackers=s.trackers, private="true" if s.private else "false")
    elif s.private:
        keys["private"] = "true"
    text = sn.update_frontmatter(text, keys, remove=() if s.private or s.is_area else ("private",))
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


def archive_skill(s: Skill) -> str:
    """Take a skill off your list without deleting anything: its folder moves to <home>/archive/. Move it back into
    skills/ to restore it. Logged activity stays in your history."""
    root = os.path.join(home(), "archive")
    os.makedirs(root, exist_ok=True)
    dest, n = os.path.join(root, s.slug), 2
    while os.path.exists(dest):
        dest, n = os.path.join(root, f"{s.slug}-{n}"), n + 1
    os.replace(s.folder, dest)
    return dest


def create_area(title: str, goal: str = "", trackers=None, private: bool = True) -> Skill:
    """A life-area notebook: trackers and a journal instead of a curriculum."""
    base = slugify(title)
    slug, n = base, 2
    while os.path.exists(os.path.join(home(), "skills", slug)):
        slug, n = f"{base}-{n}", n + 1
    s = Skill(slug=slug, title=title.strip(), goal=goal.strip(), tags=[slug],
              color=PALETTE[len(skills()) % len(PALETTE)], created=dt.date.today().isoformat(), kind="area",
              trackers=[str(t).strip() for t in (trackers or []) if str(t).strip()], private=private)
    save_skill(s)
    ensure_dirs(s)
    return s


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


# ------------------------------------------------------------------ editing without ids
# You never have to see or type a lesson id: the page edits lessons by id for you, and Markdown you edit by hand is
# shown without ids; when you save it, each lesson gets its old id back by matching its title.

def strip_ids(text: str) -> str:
    """The curriculum as you'd write it: no ^l-… ids."""
    return "\n".join(LESSON_ID.sub("", line.rstrip("\r")) if LESSON.match(line.rstrip("\r")) else line.rstrip("\r")
                     for line in text.split("\n"))


def _norm_title(t: str) -> str:
    return re.sub(r"\s+", " ", MINUTES.sub("", t)).strip().lower()


def save_curriculum_text(s: Skill, text: str):
    """Save Markdown typed by hand. Lessons keep their id (and so their history) when their title still matches."""
    old: dict[str, list[str]] = {}
    for mod in parse_curriculum(read_curriculum(s)):
        for lsn in mod.lessons:
            old.setdefault(_norm_title(lsn.title), []).append(lsn.id)
    out = []
    for line in text.replace("\r\n", "\n").split("\n"):
        m = LESSON.match(line)
        if m and not m.group(1) and not LESSON_ID.search(" " + m.group(3)):
            ids = old.get(_norm_title(m.group(3)))
            if ids:
                line = line.rstrip() + " ^" + ids.pop(0)
        out.append(line)
    save_curriculum(s, "\n".join(out))


def _lines(s: Skill) -> list[str]:
    return ensure_ids(s).replace("\r\n", "\n").split("\n")


def _write_lines(s: Skill, lines: list[str]):
    with open(s.curriculum_path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(lines))
    ensure_ids(s)


def _lesson_block(lines: list[str], lesson_id: str) -> tuple[int, int] | None:
    """[start, end) of a lesson line and the indented lines under it."""
    for i, line in enumerate(lines):
        m = LESSON.match(line)
        if m and not m.group(1) and line.rstrip().endswith("^" + lesson_id):
            j = i + 1
            while j < len(lines) and lines[j].startswith((" ", "\t")) and lines[j].strip():
                j += 1
            return i, j
    return None


def _module_range(lines: list[str], title: str) -> tuple[int, int] | None:
    """[start, end) of a "## title" section: its heading up to the next heading."""
    for i, line in enumerate(lines):
        if line.startswith("## ") and line[3:].strip() == title:
            j = i + 1
            while j < len(lines) and not lines[j].startswith("## "):
                j += 1
            return i, j
    return None


def _lesson_line(title: str, minutes: int | None, done: bool = False) -> str:
    title = re.sub(r"\s+", " ", MINUTES.sub("", title)).strip()
    return f"- [{'x' if done else ' '}] {title}" + (f" (~{minutes}m)" if minutes else "")


def edit_lesson(s: Skill, lesson_id: str, title: str, minutes: int | None) -> bool:
    lines = _lines(s)
    b = _lesson_block(lines, lesson_id)
    if not b or not title.strip():
        return False
    done = LESSON.match(lines[b[0]]).group(2).lower() == "x"
    lines[b[0]] = _lesson_line(title, minutes, done) + f" ^{lesson_id}"
    _write_lines(s, lines)
    return True


def delete_lesson(s: Skill, lesson_id: str) -> bool:
    lines = _lines(s)
    b = _lesson_block(lines, lesson_id)
    if not b:
        return False
    del lines[b[0]:b[1]]
    _write_lines(s, lines)
    return True


def move_lesson(s: Skill, lesson_id: str, step: int) -> bool:
    """Swap a lesson with its neighbour inside the same module (step -1 = up, +1 = down)."""
    lines = _lines(s)
    b = _lesson_block(lines, lesson_id)
    if not b:
        return False
    mods = parse_curriculum("\n".join(lines))
    for mod in mods:
        ids = [x.id for x in mod.lessons]
        if lesson_id in ids:
            k = ids.index(lesson_id) + step
            if not 0 <= k < len(ids):
                return False
            o = _lesson_block(lines, ids[k])
            first, second = (o, b) if step < 0 else (b, o)
            a_lines, b_lines = lines[first[0]:first[1]], lines[second[0]:second[1]]
            lines[first[0]:second[1]] = b_lines + lines[first[1]:second[0]] + a_lines
            _write_lines(s, lines)
            return True
    return False


def add_lesson(s: Skill, module: str, title: str, minutes: int | None) -> bool:
    if not title.strip():
        return False
    lines = _lines(s)
    r = _module_range(lines, module)
    if not r:
        return False
    end = r[1]
    while end > r[0] + 1 and not lines[end - 1].strip():      # after the module's last line, before blank lines
        end -= 1
    lines.insert(end, _lesson_line(title, minutes))
    _write_lines(s, lines)
    return True


def add_module(s: Skill, title: str) -> bool:
    title = title.strip().lstrip("#").strip()
    if not title or _module_range(_lines(s), title):
        return False
    lines = _lines(s)
    while lines and not lines[-1].strip():
        lines.pop()
    lines += ["", f"## {title}", ""]
    _write_lines(s, lines)
    return True


def rename_module(s: Skill, old: str, new: str) -> bool:
    new = new.strip().lstrip("#").strip()
    lines = _lines(s)
    r = _module_range(lines, old)
    if not r or not new or (new != old and _module_range(lines, new)):
        return False
    lines[r[0]] = f"## {new}"
    _write_lines(s, lines)
    return True


def delete_module(s: Skill, title: str) -> bool:
    lines = _lines(s)
    r = _module_range(lines, title)
    if not r:
        return False
    del lines[r[0]:r[1]]
    _write_lines(s, lines)
    return True
