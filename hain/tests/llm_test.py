"""Hain's Ollama client: Gisa's settings, think:false, streaming, the page guard on ask_source, paraphrase checks.
No Ollama needed (requests is faked)."""
import importlib
import json
import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
os.environ["USERPROFILE"] = os.environ["HOME"] = tmp            # a test ~/.gisa.json, never the real one
for k in ("OLLAMA_HOST", "RESEARCH_MODEL", "GISA_NUM_CTX", "HAIN_MODEL", "SULAT_MODEL", "VERITY_MODEL"):
    os.environ.pop(k, None)
with open(os.path.join(tmp, ".gisa.json"), "w") as f:
    json.dump({"host": "127.0.0.1:1234", "model": "qwen3.5:4b", "num_ctx": 12288}, f)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hain import llm  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


# ---- settings: ~/.gisa.json, then the environment
check(llm.HOST == "http://127.0.0.1:1234" and llm.DEFAULT_MODEL == "qwen3.5:4b" and llm.NUM_CTX == 12288,
      "reads host, model and num_ctx from ~/.gisa.json")
os.environ.update(OLLAMA_HOST="http://h:9", RESEARCH_MODEL="llama3.2", GISA_NUM_CTX="4096")
importlib.reload(llm)
check(llm.HOST == "http://h:9" and llm.DEFAULT_MODEL == "llama3.2" and llm.NUM_CTX == 4096,
      "OLLAMA_HOST / RESEARCH_MODEL / GISA_NUM_CTX override the file")
os.environ["HAIN_MODEL"] = "mistral"
importlib.reload(llm)
check(llm.DEFAULT_MODEL == "mistral", "HAIN_MODEL still picks Hain's own model")


# ---- the request: think:false, streamed, num_ctx shared with Gisa; a model without thinking is retried
class Resp:
    def __init__(self, status, lines, text=""):
        self.status_code, self.lines, self.text = status, lines, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def iter_lines(self):
        return iter(self.lines)


sent = []


def post(url, timeout=None, json=None, stream=False):
    sent.append(dict(json, _stream=stream))
    if json.get("think") is False and json["model"] == "old":
        return Resp(400, [], '{"error":"\\"old\\" does not support thinking"}')
    return Resp(200, [b'{"message":{"content":"Hel"}}', b"", b'{"message":{"content":"lo"}}', b'{"done":true}'])


llm.requests.post = post
ticks = []
out = llm.chat("hi", model="m", progress=ticks.append)
body = sent[-1]
check(out == "Hello" and ticks == [1, 2], "streamed answer joined, progress per token")
check(body["think"] is False and body["stream"] is True and body["_stream"] and body["options"]["num_ctx"] == 4096,
      "sends think:false, stream:true and Gisa's num_ctx")
sent.clear()
check(llm.chat("hi", model="old") == "Hello" and len(sent) == 2 and "think" not in sent[1],
      "a model without a thinking switch is asked again without it")


# ---- ask_source: the page guard
PASSAGES = [("203", "Measurements showed that street trees lowered surface temperatures by four degrees."),
            ("204", "Budgets for maintenance of urban trees fell by 12% after 2015.")]
answers = iter(["Street trees lowered surface temperatures by four degrees (p. 204). "
                "They cut it by 4°C (p. 203). The city planted oaks in 1990, (p. 7)"])
llm.chat = lambda *a, **k: next(answers)
got = llm.ask_source("how much cooler?", PASSAGES, "Trees", note="- “highlight” (p. 7)")
check("four degrees (p. 203)" in got, "ask_source: a claim on another passage's page gets that page")
check("4°C (p. ?)" in got, "ask_source: a unit the page doesn't have is marked")
check("(p. 7)" not in got and "oaks in 1990 (p. ?)" in got, "ask_source: a page from the notes isn't accepted")

# ---- paraphrase: near-verbatim output is retried once, then reported
SRC = ("Street trees lowered surface temperatures by four degrees in the test district during the summer months "
       "of the study period.")
check(llm.longest_shared_run(SRC, "In the test district during the summer months, trees helped") >= 8,
      "longest shared run counts words in a row")
check(llm.too_close(SRC, SRC) and not llm.too_close(SRC, "Shade from roadside planting cooled pavements by about "
                                                              "four degrees one summer, the measurements found."),
      "too_close: copy flagged, real paraphrase passes")
check(llm.trigram_overlap(SRC, "street trees lowered surface temperatures a lot") > 0.4, "trigram overlap")

calls = []


def fake_chat(prompt, system, model, progress=None):
    calls.append(system)
    return replies.pop(0)


llm.chat = fake_chat
replies = ["“" + SRC + "”", "Roadside planting cooled pavements by about four degrees one summer, the study found."]
out, ok = llm.paraphrase_checked(SRC, "m")
check(ok and out.startswith("Roadside") and calls == [llm.PARAPHRASER, llm.PARAPHRASE_AGAIN],
      "a near-verbatim paraphrase is retried once with a stricter instruction")
calls.clear()
replies = [SRC, SRC.replace("Street", "Urban")]
out, ok = llm.paraphrase_checked(SRC, "m")
check(not ok and len(calls) == 2, "still too close after the retry: reported, not passed as fine")
calls.clear()
replies = ["Roadside planting cooled pavements by about four degrees one summer, the study found."]
check(llm.paraphrase(SRC, "m").startswith("Roadside") and len(calls) == 1, "a good paraphrase: one call")

if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("llm_test ok")
