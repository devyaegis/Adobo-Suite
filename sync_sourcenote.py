"""Check that every app ships the same shared files: sourcenote.py (the note format), activity.py (Sarsa's learning
events), SOURCE_NOTES.md, pageguard.py (the AI page check) and adobo_theme.py (the Qt apps' look). --fix copies the
canonical one (Hain's; Sarsa's for activity.py, Gisa's for pageguard.py, Kulo's for adobo_theme.py) to the others."""
import hashlib
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CANON = os.path.join(ROOT, "hain", "hain", "sourcenote.py")
COPIES = [os.path.join(ROOT, "kulo", "kulo", "sourcenote.py"),
          os.path.join(ROOT, "gisa", "sourcenote.py"), os.path.join(ROOT, "sarsa", "sarsa", "sourcenote.py")]
ACTIVITY = os.path.join(ROOT, "sarsa", "sarsa", "activity.py")
ACTIVITY_COPIES = [os.path.join(ROOT, d, "activity.py") for d in (os.path.join("kulo", "kulo"),
                                                                  os.path.join("hain", "hain"), "gisa")]
DOCS = [os.path.join(ROOT, d, "SOURCE_NOTES.md") for d in ("hain", "kulo", "gisa")]
GUARD = os.path.join(ROOT, "gisa", "pageguard.py")          # AI page-citation check, used by Gisa and Hain
GUARD_COPIES = [os.path.join(ROOT, "hain", "hain", "pageguard.py")]
THEME = os.path.join(ROOT, "kulo", "kulo", "adobo_theme.py")        # the suite's Qt look (Sarsa's colours)
THEME_COPIES = [os.path.join(ROOT, "hain", "hain", "desktop", "adobo_theme.py")]


def digest(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()[:12]


def main():
    fix = "--fix" in sys.argv
    ok = True
    for canon, copies in ((CANON, COPIES), (ACTIVITY, ACTIVITY_COPIES), (os.path.join(ROOT, "SOURCE_NOTES.md"), DOCS),
                          (GUARD, GUARD_COPIES), (THEME, THEME_COPIES)):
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
