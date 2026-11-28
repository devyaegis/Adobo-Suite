"""Local LLM via Ollama (same setup as lightweight-research-ai-bot). Optional."""
from __future__ import annotations

import os

import requests

HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
if not HOST.startswith("http"):
    HOST = "http://" + HOST
DEFAULT_MODEL = os.environ.get("VERITY_MODEL", "llama3.2")

# Prompts adapted from the research bot's Llama-Writer Modelfile.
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


def chat(prompt: str, system: str = WRITER, model: str = DEFAULT_MODEL, timeout: int = 180) -> str:
    r = requests.post(f"{HOST}/api/chat", timeout=timeout, json={
        "model": model, "stream": False, "options": {"temperature": 0.3, "num_ctx": 8192},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    })
    r.raise_for_status()
    return r.json()["message"]["content"].strip()


def check_support(claim: str, passage: str, source: str, model: str = DEFAULT_MODEL) -> str:
    prompt = f"SENTENCE FROM THE PAPER:\n{claim}\n\nPASSAGE FROM {source}:\n{passage}"
    return chat(prompt, CHECKER, model)


def critique(text: str, model: str = DEFAULT_MODEL) -> str:
    return chat("Critique this passage in a short bulleted list, then give an improved version. "
                "Keep every citation exactly as written.\n\n" + text, WRITER, model)


PARAPHRASER = ("You paraphrase source passages for academic writing. Rewrite the passage in new words and a new "
               "sentence structure while keeping its exact meaning and any numbers. Do not add claims, opinions or "
               "quotation marks. Output only the paraphrase, one or two sentences, with no preamble.")
SOURCE_QA = ("You answer questions about one research source using only the numbered passages provided. Cite the "
             "page for every claim like (p. 12). If the passages don't contain the answer, say so plainly. "
             "Be concise.")


def paraphrase(text: str, model: str = DEFAULT_MODEL) -> str:
    out = chat(f"PASSAGE:\n{text}", PARAPHRASER, model)
    return out.strip().strip('"“”').strip()


def ask_source(question: str, passages: list[tuple[str, str]], title: str, model: str = DEFAULT_MODEL,
               note: str = "") -> str:
    ctx = "\n\n".join(f"[p. {label}] {text}" for label, text in passages)
    extra = f"\n\nMY NOTES ON THIS SOURCE:\n{note[:2500]}" if note else ""
    return chat(f"SOURCE: {title}\n\nPASSAGES:\n{ctx}{extra}\n\nQUESTION: {question}", SOURCE_QA, model)
