"""The Adobo tools, opened from Isip's workspace: Pagbabasa (read PDFs), Sulat (write), Gisa (PDF -> source note).

Isip looks for them in two places:
  - the Adobo suite: isip/ sits next to pagbabasa/, sulat/ and gisa/ and shares the suite's .venv;
  - a standalone Isip: tools/Pagbabasa, tools/Sulat, tools/Gisa (install.sh --with-tools / install.ps1 -WithTools).
ADOBO_ROOT=<folder> points Isip at a suite somewhere else.
Only these three programs are ever started, and only with a file that is inside one of your skills' folders.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field

ISIP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # .../isip (the project folder)
TOOLS = {
    "pagbabasa": {"label": "Pagbabasa", "does": "Read, highlight and annotate PDFs",
                  "dirs": ("pagbabasa", "Pagbabasa"), "marker": os.path.join("pagbabasa", "__init__.py")},
    "sulat": {"label": "Sulat", "does": "Write papers; cite and check sources",
              "dirs": ("sulat", "Sulat"), "marker": os.path.join("sulat", "__init__.py")},
    "gisa": {"label": "Gisa", "does": "Turn a PDF into a source note with an AI summary",
             "dirs": ("gisa", "Gisa"), "marker": "research_note.py"},
}
READ_EXT = (".pdf", ".epub", ".xps", ".oxps", ".cbz")
WRITE_EXT = (".docx", ".md", ".markdown", ".txt")


@dataclass
class Tool:
    key: str
    label: str
    does: str
    folder: str = ""
    python: str = ""

    @property
    def ready(self) -> bool:
        return bool(self.folder and self.python)


def _roots() -> list[str]:
    roots = []
    if os.environ.get("ADOBO_ROOT"):
        roots.append(os.path.abspath(os.path.expanduser(os.environ["ADOBO_ROOT"])))
    roots += [os.path.dirname(ISIP_DIR), os.path.join(ISIP_DIR, "tools")]
    return roots


def _python(root: str, gui: bool) -> str:
    """The suite's (or Isip's) virtual environment, else the Python running Isip."""
    for venv in (os.path.join(root, ".venv"), os.path.join(ISIP_DIR, ".venv")):
        if os.name == "nt":
            exe = os.path.join(venv, "Scripts", "pythonw.exe" if gui else "python.exe")
            if os.path.isfile(exe):
                return exe
        elif os.path.isfile(os.path.join(venv, "bin", "python")):
            return os.path.join(venv, "bin", "python")
    return sys.executable


def find() -> dict[str, Tool]:
    out = {}
    for key, info in TOOLS.items():
        t = Tool(key, info["label"], info["does"])
        for root in _roots():
            for d in info["dirs"]:
                folder = os.path.join(root, d)
                if os.path.isfile(os.path.join(folder, info["marker"])):
                    t.folder = folder
                    suite = root if root != os.path.join(ISIP_DIR, "tools") else ISIP_DIR
                    t.python = _python(suite, gui=key != "gisa")
                    break
            if t.folder:
                break
        out[key] = t
    return out


def _spawn(cmd: list[str], cwd: str, log: str | None = None, env: dict | None = None) -> subprocess.Popen:
    kw = {"cwd": cwd, "stdin": subprocess.DEVNULL}
    out = open(log, "w", encoding="utf-8") if log else subprocess.DEVNULL
    kw["stdout"] = kw["stderr"] = out
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kw["start_new_session"] = True            # keeps running if Isip stops
    return subprocess.Popen(cmd, env=dict(os.environ, PYTHONIOENCODING="utf-8", **(env or {})), **kw)


def open_in(tool: Tool, path: str | None = None, env: dict | None = None) -> subprocess.Popen:
    """Open Pagbabasa or Sulat, optionally with a file; `env` tells it which skill's folders to use."""
    if not tool.ready:
        raise RuntimeError(f"{tool.label} isn't installed next to Isip.")
    module = {"pagbabasa": "pagbabasa", "sulat": "sulat"}[tool.key]
    return _spawn([tool.python, "-m", module] + ([path] if path else []), tool.folder, env=env)


def open_uri(uri: str):
    """Hand a link (obsidian://…) to the operating system, which opens the app registered for it."""
    if os.name == "nt":
        os.startfile(uri)                                    # noqa: S606 - local app link, built by Isip
    elif sys.platform == "darwin":
        subprocess.Popen(["open", uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


@dataclass
class Job:
    id: str
    pdf: str
    skill: str
    log: str
    proc: subprocess.Popen
    started: float = field(default_factory=time.time)

    @property
    def done(self) -> bool:
        return self.proc.poll() is not None

    @property
    def ok(self) -> bool:
        return self.done and self.proc.returncode == 0

    def tail(self, n: int = 3) -> str:
        try:
            with open(self.log, encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f if ln.strip()]
            return "\n".join(lines[-n:])
        except OSError:
            return ""


JOBS: dict[str, Job] = {}


def analyse(tool: Tool, pdf: str, notes: str, skill: str, tags: list[str], logdir: str, use_ai: bool = True) -> Job:
    """Run Gisa on one PDF in the background; the note lands in `notes`, tagged for the skill."""
    if not tool.ready:
        raise RuntimeError("Gisa isn't installed next to Isip.")
    os.makedirs(logdir, exist_ok=True)
    jid = uuid.uuid4().hex[:10]
    log = os.path.join(logdir, f"gisa-{jid}.log")
    cmd = [tool.python, "research_note.py", pdf, "--notes", notes, "--no-save"]
    for t in tags:
        cmd += ["--tag", t]
    if not use_ai:
        cmd.append("--no-ai")
    job = Job(jid, pdf, skill, log, _spawn(cmd, tool.folder, log))
    JOBS[jid] = job
    return job


def jobs_for(skill: str) -> list[Job]:
    return sorted((j for j in JOBS.values() if j.skill == skill), key=lambda j: -j.started)
