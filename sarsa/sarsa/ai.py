"""Gisa, the local AI (Ollama), inside Sarsa: curricula, quizzes and weekly reviews. Nothing leaves your computer."""
from __future__ import annotations

import json
import os
import re
import secrets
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


def chat(prompt: str, system: str = TEACHER, timeout: int = 240, fmt: str | None = None) -> str:
    body = {"model": MODEL, "stream": False, "options": {"temperature": 0.3},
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
