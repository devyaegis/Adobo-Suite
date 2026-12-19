"""Gisa: the local LLM via Ollama. Optional.

Uses the same settings as the Gisa command line: ~/.gisa.json ("host", "model", "num_ctx"), overridden by
$OLLAMA_HOST, $RESEARCH_MODEL and $GISA_NUM_CTX ($HAIN_MODEL picks a model for Hain alone). Sharing num_ctx with Gisa
matters: Ollama reloads the model whenever it changes."""
from __future__ import annotations

import json
import os
import re

import requests

from . import pageguard


def _config() -> dict:
    for name in (".gisa.json", ".research-bot.json"):          # (before the rename to Gisa)
        try:
            with open(os.path.join(os.path.expanduser("~"), name), encoding="utf-8") as f:
                cfg = json.load(f)
            return cfg if isinstance(cfg, dict) else {}
        except (OSError, ValueError):
            continue
    return {}


def _num_ctx(cfg: dict) -> int:
    try:
        return int(os.environ.get("GISA_NUM_CTX") or cfg.get("num_ctx") or 8192)
    except (TypeError, ValueError):
        return 8192


_CFG = _config()
HOST = (os.environ.get("OLLAMA_HOST") or _CFG.get("host") or "http://127.0.0.1:11434").rstrip("/")
if not HOST.startswith("http"):
    HOST = "http://" + HOST
DEFAULT_MODEL = (os.environ.get("HAIN_MODEL") or os.environ.get("SULAT_MODEL") or os.environ.get("VERITY_MODEL")
                 or os.environ.get("RESEARCH_MODEL") or _CFG.get("model") or "llama3.2")
NUM_CTX = _num_ctx(_CFG)

# Prompts adapted from Gisa's Llama-Writer Modelfile.
WRITER = ("You are an elite technical writer and research analyst. Be direct. Identify structural weaknesses, "
          "logical leaps and fluff. Tone: authoritative, objective, clear. No corporate buzzwords or clichés. "
          "Never start with filler like 'Sure'.")
CHECKER = ("You are a careful research assistant who checks citations. You are given a sentence from a paper and a "
           "passage from the source it cites. Decide if the passage supports the sentence. Answer on the first line "
           "with exactly one of: SUPPORTED, PARTLY SUPPORTED, NOT SUPPORTED. Then give one or two short sentences "
           "explaining why, quoting the key words from the passage.")


def models() -> list[str]:
    try:
        r = requests.get(f"{HOST}/api/tags", timeout=2)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]
    except Exception:
        return []


def describe_error(err: Exception) -> str:
    """A short, human message for a failed Ollama request."""
    if isinstance(err, requests.ConnectionError):
        return f"Ollama isn't running at {HOST}. Start it with “ollama serve”."
    if isinstance(err, requests.Timeout):
        return "Ollama took too long to answer. Try a smaller model or a shorter selection."
    if isinstance(err, requests.HTTPError) and err.response is not None:
        try:
            detail = str(err.response.json().get("error", ""))
        except ValueError:
            detail = ""
        if err.response.status_code == 404:
            return (f"{detail or 'That model is not installed'}. Install it with “ollama pull” and the model's name, "
                    "or pick another model in the Gisa tab.")
        return f"Ollama returned an error ({err.response.status_code}){': ' + detail if detail else ''}."
    return str(err) or err.__class__.__name__


def chat(prompt: str, system: str = WRITER, model: str = DEFAULT_MODEL, timeout: int = 180, progress=None) -> str:
    """The model's answer, streamed: progress(tokens_so_far) is called as it writes (from the calling thread)."""
    body = {"model": model, "stream": True, "think": False,      # thinking models answer much faster without it
            "options": {"temperature": 0.3, "num_ctx": NUM_CTX},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    r = requests.post(f"{HOST}/api/chat", timeout=timeout, json=body, stream=True)
    if r.status_code == 400 and "think" in r.text:              # a model without a thinking switch
        body.pop("think")
        r = requests.post(f"{HOST}/api/chat", timeout=timeout, json=body, stream=True)
    r.raise_for_status()
    return read_stream(r.iter_lines(), progress)


def read_stream(lines, progress=None) -> str:
    """Join Ollama's streamed reply (one JSON object per line)."""
    parts = []
    for line in lines:
        if not line or not line.strip():
            continue
        d = json.loads(line)
        if d.get("error"):
            raise RuntimeError(f"Ollama: {d['error']}")
        piece = (d.get("message") or {}).get("content", "")
        if piece:
            parts.append(piece)
            if progress:
                progress(len(parts))
        if d.get("done"):
            break
    return "".join(parts).strip()


def check_support(claim: str, passage: str, source: str, model: str = DEFAULT_MODEL) -> str:
    prompt = f"SENTENCE FROM THE PAPER:\n{claim}\n\nPASSAGE FROM {source}:\n{passage}"
    return chat(prompt, CHECKER, model)


def critique(text: str, model: str = DEFAULT_MODEL) -> str:
    return chat("Critique this passage in a short bulleted list, then give an improved version. "
                "Keep every citation exactly as written.\n\n" + text, WRITER, model)


PARAPHRASER = ("You paraphrase source passages for academic writing. Rewrite the passage in new words and a new "
               "sentence structure while keeping its exact meaning and any numbers. Do not add claims, opinions or "
               "quotation marks. Output only the paraphrase, one or two sentences, with no preamble.")
PARAPHRASE_AGAIN = (PARAPHRASER + " Your first attempt reused the passage's wording. This time use entirely different "
                    "words and a different sentence structure: never repeat more than three words in a row from the "
                    "passage, except names, numbers and technical terms.")
SOURCE_QA = ("You answer questions about one research source using only the passages marked [p. N]. Cite the "
             "page for every claim like (p. 12), from the [p. N] marker of the passage it comes from. Keep numbers "
             "and units exactly as the passage writes them. The reader's notes are context only: never cite them. "
             "If the passages don't contain the answer, say so plainly. Be concise.")

# a paraphrase this close to its source is still the source's wording
MAX_RUN = 8              # words in a row shared with the passage
MAX_TRIGRAMS = 0.4       # share of the paraphrase's word trigrams found in the passage


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:['’][a-z]+)?", text.lower())


def longest_shared_run(a: str, b: str) -> int:
    """The longest run of words that a and b share, in order."""
    x, y = _words(a), _words(b)
    best, prev = 0, [0] * (len(y) + 1)
    for i in range(1, len(x) + 1):
        cur = [0] * (len(y) + 1)
        for j in range(1, len(y) + 1):
            if x[i - 1] == y[j - 1]:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def trigram_overlap(source: str, text: str) -> float:
    """Share of text's word trigrams that also occur in source."""
    def grams(w):
        return {tuple(w[i:i + 3]) for i in range(len(w) - 2)}
    mine = grams(_words(text))
    return len(mine & grams(_words(source))) / len(mine) if mine else 0.0


def too_close(source: str, paraphrase_text: str) -> bool:
    return (longest_shared_run(source, paraphrase_text) >= MAX_RUN
            or trigram_overlap(source, paraphrase_text) > MAX_TRIGRAMS)


def _unquote(out: str) -> str:
    return out.strip().strip('"“”').strip()


def paraphrase_checked(text: str, model: str = DEFAULT_MODEL, progress=None) -> tuple[str, bool]:
    """(paraphrase, ok). ok is False when even a second, stricter attempt stays near-verbatim."""
    out = _unquote(chat(f"PASSAGE:\n{text}", PARAPHRASER, model, progress=progress))
    if not out or not too_close(text, out):
        return out, True
    out = _unquote(chat(f"PASSAGE:\n{text}", PARAPHRASE_AGAIN, model, progress=progress)) or out
    return out, not too_close(text, out)


def paraphrase(text: str, model: str = DEFAULT_MODEL, progress=None) -> str:
    return paraphrase_checked(text, model, progress)[0]


def ask_source(question: str, passages: list[tuple[str, str]], title: str, model: str = DEFAULT_MODEL,
               note: str = "", progress=None) -> str:
    ctx = "\n\n".join(f"[p. {label}] {text}" for label, text in passages)
    extra = (f"\n\nMY NOTES ON THIS SOURCE (context only, not evidence: don't cite them):\n{note[:2500]}"
             if note else "")
    answer = chat(f"SOURCE: {title}\n\nPASSAGES:\n{ctx}{extra}\n\nQUESTION: {question}", SOURCE_QA, model,
                  progress=progress)
    # every cited page must be one of the passages' (PDF) pages and hold the claim; else it moves or becomes p. ?
    pages: dict[str, str] = {}
    for label, text in passages:
        pages[str(label)] = (pages.get(str(label), "") + " " + text).strip()
    return pageguard.guard(pageguard.tidy(answer), list(pages.items()))
