"""Dahon vs PyMuPDF on the suite's real jobs, each in a fresh process (so loading the library counts, as it does
when you run Gisa or open a PDF). Median of several runs.
Run from the suite folder:  python dahon/tests/bench.py <book.pdf> [more.pdf ...]
"""
import json
import os
import statistics
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUNS = int(os.environ.get("BENCH_RUNS", 3))

JOB = r'''
import sys, time, os, json
t0 = time.perf_counter()
lib, job, path = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path[:0] = [os.path.join(ROOT, "dahon"), os.path.join(ROOT, "sarsa"), os.path.join(ROOT, "gisa"), os.path.join(ROOT, "hain")]
if lib == "dahon":
    import dahon
    sys.modules["pymupdf"] = dahon
else:
    import pymupdf
from sarsa import sourcenote as sn
if job == "gisa: read a whole PDF":
    import research_note as rn
    out = rn.page_texts(path)
elif job == "gisa: is it a scan?":
    import research_note as rn
    out = rn.is_scan(path)
elif job == "citation details":
    out = sn.guess_from_pdf(path).title
elif job == "export highlights":
    out = len(sn.pdf_annotations(path))
elif job == "hain: import a PDF":
    from hain import text
    out = len(text.extract_text(open(path, "rb").read(), os.path.basename(path)))
elif job == "page numbers":
    import pymupdf as m
    with m.open(path) as d:
        out = sn.page_labels(d)
print(json.dumps(time.perf_counter() - t0))
'''.replace("ROOT", repr(ROOT))

JOBS = ["gisa: read a whole PDF", "gisa: is it a scan?", "citation details", "export highlights",
        "hain: import a PDF", "page numbers"]


def annotated_copy(src: str) -> str:
    """The PDF with a highlight on every 10th page, for the export job (made with PyMuPDF)."""
    import pymupdf
    out = os.path.join(tempfile.mkdtemp(), "annotated.pdf")
    with pymupdf.open(src) as doc:
        for i in range(0, doc.page_count, 10):
            page = doc[i]                              # PyMuPDF: keep the page alive while annotating it
            words = page.get_text("words")
            if len(words) > 6:
                r = pymupdf.Rect(words[2][:4]) | pymupdf.Rect(words[5][:4])
                a = page.add_highlight_annot(r)
                a.set_info(content="a comment")
                a.update()
        doc.save(out)
    return out


def run(lib: str, job: str, path: str) -> float:
    times = []
    for _ in range(RUNS):
        r = subprocess.run([sys.executable, "-c", JOB, lib, job, path], capture_output=True, text=True, timeout=600)
        if r.returncode:
            raise SystemExit(f"{lib} / {job} failed:\n{r.stderr}")
        times.append(json.loads(r.stdout.strip().splitlines()[-1]))
    return statistics.median(times)


def main(paths: list[str]):
    rows = []
    for path in paths:
        ann = annotated_copy(path)
        for job in JOBS:
            p = ann if job == "export highlights" else path
            m, d = run("pymupdf", job, p), run("dahon", job, p)
            rows.append((os.path.basename(path)[:28], job, m, d))
            print(f"{rows[-1][0]:28} {job:24} PyMuPDF {m:6.3f}s  Dahon {d:6.3f}s  {'Dahon' if d < m else 'PyMuPDF'} "
                  f"{max(m, d) / max(min(m, d), 1e-9):.1f}x faster", flush=True)
    wins = sum(1 for *_, m, d in rows if d < m)
    print(f"\nDahon faster in {wins} of {len(rows)} jobs")


if __name__ == "__main__":
    main(sys.argv[1:])
