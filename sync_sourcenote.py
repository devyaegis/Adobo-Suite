"""Check that every app ships the same sourcenote.py (the shared note format). --fix copies Adobo Write's to the others."""
import hashlib
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CANON = os.path.join(ROOT, "adobo-write", "verity", "sourcenote.py")
COPIES = [os.path.join(ROOT, "adobo", "folio", "sourcenote.py"),
          os.path.join(ROOT, "gisa", "sourcenote.py")]
DOCS = [os.path.join(ROOT, d, "SOURCE_NOTES.md") for d in ("adobo-write", "adobo", "gisa")]


def digest(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()[:12]


def main():
    fix = "--fix" in sys.argv
    ok = True
    for canon, copies in ((CANON, COPIES), (os.path.join(ROOT, "SOURCE_NOTES.md"), DOCS)):
        want = digest(canon)
        for c in copies:
            have = digest(c) if os.path.exists(c) else "missing"
            same = have == want
            print(f"{'ok ' if same else 'DIFF'} {os.path.relpath(c, ROOT)} ({have})")
            if not same:
                ok = False
                if fix:
                    shutil.copyfile(canon, c)
                    print(f"     fixed from {os.path.relpath(canon, ROOT)}")
    return 0 if ok or fix else 1


if __name__ == "__main__":
    sys.exit(main())
