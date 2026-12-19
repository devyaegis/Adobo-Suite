"""Gisa, the local AI (Ollama), inside Sarsa: curricula, quizzes and weekly reviews. Nothing leaves your computer."""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import urllib.error
import urllib.request

HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
if not HOST.startswith("http"):
    HOST = "http://" + HOST
MODEL = os.environ.get("SARSA_MODEL", "llama3.2")

TEACHER = ("You are Gisa, a patient, rigorous tutor inside a personal learning app. Be concrete and brief. "
           "Never invent sources: only cite readings you were given.")


class AIError(RuntimeError):
    pass


def describe_error(err: Exception) -> str:
    if isinstance(err, urllib.error.HTTPError):
        if err.code == 404:
            return f"The model isn't downloaded yet. Run:  ollama pull {MODEL}"
        return f"Ollama answered with an error ({err.code})."
    if isinstance(err, (urllib.error.URLError, ConnectionError, TimeoutError)):
        return "Gisa (Ollama) isn't running. Install it from https://ollama.com, then run:  ollama pull " + MODEL
    return str(err)


def chat(prompt: str, system: str = TEACHER, timeout: int = 240, fmt: str | None = None, num_ctx: int = 0,
         max_tokens: int = 0) -> str:
    opts = {"temperature": 0.3, **({"num_ctx": num_ctx} if num_ctx else {}),
            **({"num_predict": max_tokens} if max_tokens else {})}
    body = {"model": MODEL, "stream": False, "options": opts, "keep_alive": "15m",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if fmt:
        body["format"] = fmt
    req = urllib.request.Request(f"{HOST}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return (json.load(r).get("message") or {}).get("content", "").strip()
    except Exception as e:  # noqa: BLE001
        raise AIError(describe_error(e)) from e


def _json(text: str):
    """The first JSON value in a reply (models sometimes wrap it in prose or code fences)."""
    text = re.sub(r"```(?:json)?", "", text)
    for opener, closer in (("{", "}"), ("[", "]")):
        i, j = text.find(opener), text.rfind(closer)
        if i != -1 and j > i:
            try:
                return json.loads(text[i:j + 1])
            except ValueError:
                continue
    return None


# ------------------------------------------------------------------ curriculum
def clean_curriculum(text: str, title: str) -> str:
    """Keep only "## Module" headings and "- [ ] Lesson (~Nm)" lines (plus short notes), whatever the model wrote."""
    out = [f"# {title}: curriculum", ""]
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if re.match(r"^#{2,3}\s+\S", s):
            out += ["", "## " + re.sub(r"^#{2,3}\s+", "", s).strip("*: ")]
        elif re.match(r"^([-*]|\d+[.)])\s+(\[[ xX]\]\s+)?\S", s) and not line.startswith(("    ", "\t")):
            item = re.sub(r"^([-*]|\d+[.)])\s+(\[[ xX]\]\s+)?", "", s).replace("**", "")
            if not re.search(r"\(~\s*\d", item):
                item += " (~45m)"
            out.append(f"- [ ] {item} ^l-{secrets.token_hex(3)}")
        elif s and len(out) > 2 and out[-1].startswith("- [ ]") and len(s) < 300:
            out.append("  " + s.lstrip("-* "))
    text = "\n".join(out).strip() + "\n"
    text = re.sub(r"\n{3,}", "\n\n", text)
    if "- [ ]" not in text:
        raise AIError("Gisa's draft had no lessons in it. Try again, or write a few lessons yourself.")
    return text


def draft_curriculum(title: str, goal: str, level: str, hours: float, sources: list[str], done: list[str]) -> str:
    src = "\n".join(f"- {s}" for s in sources[:25]) or "(none yet)"
    known = "\n".join(f"- {d}" for d in done[:40]) or "(nothing yet)"
    prompt = f"""Design a curriculum for learning: {title}
Goal: {goal or 'become solid in ' + title}
Current level: {level}. Time available: about {hours:g} hours per week.
Readings the learner already has (use them where they fit, by exact title):
{src}
Already completed (don't repeat):
{known}

Write 4 to 7 modules that build on each other. Under each, 3 to 6 small lessons someone can finish in one sitting.
Format exactly like this, nothing else:
## Module title
- [ ] Lesson title: what to do, concretely (~45m)
  Reading: <title from the list above, only if relevant>
End each module with a practice or project lesson."""
    return clean_curriculum(chat(prompt), title)


# ------------------------------------------------------------------ a skill from a link
PLAN_CTX = 8192      # the same size when warming up and when asking, so Ollama doesn't load the model twice


def warm(num_ctx: int = PLAN_CTX) -> None:
    """Load the model in the background (on a CPU that takes seconds) while a link is still being read."""
    body = {"model": MODEL, "prompt": "", "keep_alive": "15m", "options": {"num_ctx": num_ctx}}
    req = urllib.request.Request(f"{HOST}/api/generate", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})

    def go():
        try:
            urllib.request.urlopen(req, timeout=120).close()
        except Exception:  # noqa: BLE001  (Gisa not running: the real request will say so)
            pass
    threading.Thread(target=go, daemon=True).start()


def _clean_list(v, limit: int) -> list[str]:
    out = []
    for x in v if isinstance(v, list) else []:
        x = re.sub(r"\s+", " ", str(x.get("title", "") if isinstance(x, dict) else x)).strip(" -*•.")
        if x and len(x) <= 80 and x.lower() not in {o.lower() for o in out}:
            out.append(x)
    return out[:limit]


def plan_from_page(page_title: str, url: str, text: str, role: str = "") -> dict:
    """What a page recommends a beginner learn, as {skill, goal, role, key_skills, curriculum (Markdown)}."""
    prompt = f"""A learner saved this web page or video because it recommends how beginners should learn something.
Page: {page_title or '(untitled)'} ({url or 'pasted text'})
{('The learner is working toward becoming: ' + role) if role else ''}
--- page text (or the video's description and what it says) ---
{text[:14000]}
--- end ---

Read what the page or video (and any commenters) recommend most, then reply as JSON:
{{"skill": "the main skill to learn, a short name like SQL or Excel",
  "goal": "one sentence: what the learner will be able to do",
  "role": "the job the page is about, like Data analyst, or empty if none",
  "key_skills": ["other skills or tools the page itself says are needed, one to three words each, not sentences"],
  "modules": [{{"title": "module name",
               "lessons": [{{"title": "a concrete step",
                            "resource": "exact name of a book, course, site or tool the page recommends, or empty"}}]}}]}}
Use only what the page recommends; never invent resources or skills. Each lesson is a concrete step to study or practise
(never a caption or greeting copied from the video). Give each resource the page names its own lesson, in the order
the page or video presents them; reels often list their resources as text on screen.
3 to 6 modules that build on each other, 2 to 6 lessons each, ending with a small project."""
    data = _json(chat(prompt, fmt="json", num_ctx=PLAN_CTX, max_tokens=1200, timeout=420))
    if not isinstance(data, dict):
        raise AIError("Gisa couldn't read a plan out of that page. Try again, or paste the most useful part.")
    skill = re.sub(r"\s+", " ", str(data.get("skill") or "")).strip()[:80] or (page_title or "New skill")[:80]
    lines = []
    for m in data.get("modules") if isinstance(data.get("modules"), list) else []:
        if not isinstance(m, dict) or not str(m.get("title", "")).strip():
            continue
        lines.append(f"## {str(m['title']).strip()}")
        for lsn in m.get("lessons") if isinstance(m.get("lessons"), list) else []:
            if isinstance(lsn, str):          # "step | resource", the short form asked for
                step, _, res = lsn.partition("|")
                lsn = {"title": step, "resource": res}
            if not isinstance(lsn, dict) or not str(lsn.get("title", "")).strip():
                continue
            try:
                mins = min(max(int(float(lsn.get("minutes") or 45)), 5), 480)
            except (TypeError, ValueError):
                mins = 45
            lines.append(f"- [ ] {str(lsn['title']).strip()} (~{mins}m)")
            res = str(lsn.get("resource") or "").strip()
            if res and res.lower().strip("()") not in ("empty", "none", "n/a", "leave out if none"):
                lines.append(f"  Resource: {res}")
        lines.append("")
    role_out = re.sub(r"\s+", " ", str(data.get("role") or "")).strip()[:80]
    if role_out.lower() in ("empty", "none", "n/a", "null"):
        role_out = ""
    return {"skill": skill, "goal": str(data.get("goal") or "").strip()[:240],
            "role": role or role_out, "key_skills": [k for k in _clean_list(data.get("key_skills"), 12)
                                                     if k.lower() != skill.lower()],
            "curriculum": clean_curriculum("\n".join(lines), skill)}


# ------------------------------------------------------------------ quizzes
def make_quiz(skill: str, lesson: str, context: str, n: int = 5) -> list[str]:
    prompt = f"""Skill: {skill}
Lesson: {lesson}
Material the learner studied (may be empty):
{context[:6000] or '(none)'}

Write {n} short-answer questions that check real understanding of this lesson (explain, apply, compare;
not trivia). Reply as JSON: {{"questions": ["...", "..."]}}"""
    data = _json(chat(prompt, fmt="json"))
    qs = data.get("questions") if isinstance(data, dict) else data if isinstance(data, list) else None
    if not qs:
        raise AIError("Gisa couldn't write a quiz this time. Try again.")
    return [str(q).strip() for q in qs if str(q).strip()][:n]


def grade_quiz(skill: str, lesson: str, questions: list[str], answers: list[str], context: str) -> dict:
    qa = "\n".join(f"Q{i + 1}: {q}\nA{i + 1}: {a or '(no answer)'}" for i, (q, a) in enumerate(zip(questions, answers)))
    prompt = f"""Skill: {skill}. Lesson: {lesson}.
Reference material (may be empty):
{context[:5000] or '(none)'}

Grade each answer from 0 to 2 (0 wrong or missing, 1 partly right, 2 right and well explained) and give one
sentence of feedback each, then one sentence on what to review next.
{qa}

Reply as JSON: {{"grades": [{{"score": 0, "feedback": "..."}}], "next": "..."}}"""
    data = _json(chat(prompt, fmt="json"))
    grades = data.get("grades") if isinstance(data, dict) else None
    if not isinstance(grades, list) or not grades:
        raise AIError("Gisa couldn't grade this attempt. Your answers are kept; try again.")
    items = []
    for i in range(len(questions)):
        g = grades[i] if i < len(grades) and isinstance(grades[i], dict) else {}
        try:
            sc = min(max(int(float(g.get("score", 0))), 0), 2)
        except (TypeError, ValueError):
            sc = 0
        if not (answers[i] if i < len(answers) else "").strip():
            sc = 0
        items.append({"score": sc, "feedback": str(g.get("feedback", "")).strip()})
    total = sum(x["score"] for x in items) / (2 * len(items))
    return {"grades": items, "score": round(total, 2), "next": str(data.get("next", "")).strip()}


# ------------------------------------------------------------------ weekly review
def weekly_review(stats: str) -> str:
    prompt = f"""Here is one learner's week in numbers:
{stats}

Write a short weekly review in Markdown with three sections:
### What went well
### What slipped
### Next week
Be specific to the numbers (name skills and lessons). Under "Next week", list exactly three lessons to do,
chosen from the "next up" lessons given. Under 200 words."""
    return chat(prompt)
