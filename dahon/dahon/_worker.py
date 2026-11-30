"""A Dahon worker process: reads a pickled job on stdin, runs it with the same page code, writes pickled results.
Started by dahon._parallel for long documents; not meant to be run by hand."""
import pickle
import sys


def main():
    job = pickle.load(sys.stdin.buffer)
    from dahon import Document, _run_job
    src = job["src"]
    doc = Document(stream=src, password=job["password"]) if isinstance(src, bytes) else Document(src, password=job["password"])
    try:
        out = _run_job(doc, job["job"], job["pages"])
    finally:
        doc.close()
    sys.stdout.buffer.write(pickle.dumps(out, protocol=pickle.HIGHEST_PROTOCOL))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
