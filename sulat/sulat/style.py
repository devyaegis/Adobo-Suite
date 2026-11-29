"""Heuristic writing-style signals sometimes associated with AI-generated text.

These are NOT proof of anything. Human writing can score high and AI text can score low.
"""
from __future__ import annotations

import re
import statistics

from .text import sentences, tokenize

STOCK = [
    "delve", "delves", "delving", "tapestry", "testament to", "it is important to note", "it's important to note",
    "it is worth noting", "in today's", "ever-evolving", "ever-changing", "in conclusion", "furthermore",
    "moreover", "additionally", "plays a crucial role", "plays a vital role", "pivotal", "multifaceted",
    "navigate the", "navigating the", "landscape", "realm", "underscore", "underscores", "fostering", "holistic",
    "nuanced", "seamless", "seamlessly", "leverage", "leveraging", "in summary", "shed light", "a myriad of",
    "embark", "intricate", "paramount", "comprehensive", "showcasing", "resonate", "dynamic interplay",
]
STOCK_RE = re.compile(r"\b(" + "|".join(re.escape(p) for p in STOCK) + r")\b", re.I)


def _ramp(x, lo, hi):
    """0 at lo, 1 at hi (works for lo > hi too)."""
    if lo == hi:
        return 0.0
    return max(0.0, min(1.0, (x - lo) / (hi - lo)))


def analyze_style(text: str) -> dict:
    words = tokenize(text)
    n = len(words)
    if n < 150:
        return {"score": None, "level": "n/a", "note": "Need at least 150 words.", "signals": []}

    lens = [len(tokenize(text[s:e])) for s, e in sentences(text)]
    lens = [x for x in lens if x >= 3]
    cv = statistics.pstdev(lens) / statistics.mean(lens) if len(lens) >= 4 else 0.5

    paras = [len(tokenize(p)) for p in re.split(r"\n\s*\n", text)]
    paras = [p for p in paras if p >= 20]
    pcv = statistics.pstdev(paras) / statistics.mean(paras) if len(paras) >= 4 else 0.5

    hits = [m.group(1).lower() for m in STOCK_RE.finditer(text)]
    stock_rate = len(hits) * 1000 / n
    dash_rate = text.count("—") * 1000 / n

    signals = [
        {"name": "Sentence-length variation", "value": round(cv, 2), "weight": 0.35, "risk": _ramp(cv, 0.7, 0.3),
         "help": "Humans tend to mix short and long sentences (higher = more varied)."},
        {"name": "Stock phrases per 1,000 words", "value": round(stock_rate, 1), "weight": 0.35,
         "risk": _ramp(stock_rate, 1, 8), "help": "Phrases common in chatbot output.",
         "examples": sorted(set(hits))[:12]},
        {"name": "Paragraph-length variation", "value": round(pcv, 2), "weight": 0.15, "risk": _ramp(pcv, 0.6, 0.25),
         "help": "Very uniform paragraph sizes are a weak signal."},
        {"name": "Em dashes per 1,000 words", "value": round(dash_rate, 1), "weight": 0.15,
         "risk": _ramp(dash_rate, 1, 6), "help": "Frequent em dashes are a weak signal."},
    ]
    score = round(100 * sum(s["risk"] * s["weight"] for s in signals))
    for s in signals:
        s["risk"] = round(s["risk"], 2)
    level = "low" if score < 35 else "moderate" if score < 60 else "high"
    return {"score": score, "level": level,
            "note": "Heuristic only. Not evidence of AI use; never use it alone to make a decision.",
            "signals": signals}
