"""Start the original (Python) Sarsa the way rust-anything records it: port from $PORT, data from fixture/home in the
working directory, date pinned. The Rust build is started the same way, so both answer the same requests."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["SARSA_HOME"] = os.path.abspath(os.environ.get("SARSA_HOME") or os.path.join("fixture", "home"))
os.environ["SARSA_PORT"] = os.environ.get("PORT", "5077")
os.environ.setdefault("SARSA_TODAY", "2026-11-29")
os.environ["SARSA_NO_BROWSER"] = "1"
os.environ["SARSA_NO_POINTER"] = "1"
os.environ.setdefault("OLLAMA_HOST", "http://127.0.0.1:9")          # Gisa off: AI routes answer with their error

from sarsa.__main__ import main  # noqa: E402

sys.exit(main(["serve"]))
