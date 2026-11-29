"""Check that every app ships the same shared files: sourcenote.py (the note format), activity.py (Isip's learning
events) and SOURCE_NOTES.md. --fix copies the canonical one (Sulat's, Isip's for activity.py) to the others."""
import hashlib
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CANON = os.path.join(ROOT, "sulat", "sulat", "sourcenote.py")
COPIES = [os.path.join(ROOT, "pagbabasa", "pagbabasa", "sourcenote.py"),
          os.path.join(ROOT, "gisa", "sourcenote.py"), os.path.join(ROOT, "isip", "isip", "sourcenote.py")]
ACTIVITY = os.path.join(ROOT, "isip", "isip", "activity.py")
ACTIVITY_COPIES = [os.path.join(ROOT, d, "activity.py") for d in (os.path.join("pagbabasa", "pagbabasa"),
                                                                  os.path.join("sulat", "sulat"), "gisa")]
DOCS = [os.path.join(ROOT, d, "SOURCE_NOTES.md") for d in ("sulat", "pagbabasa", "gisa")]


def digest(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()[:12]


def main():
    fix = "--fix" in sys.argv
    ok = True
    for canon, copies in ((CANON, COPIES), (ACTIVITY, ACTIVITY_COPIES), (os.path.join(ROOT, "SOURCE_NOTES.md"), DOCS)):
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
