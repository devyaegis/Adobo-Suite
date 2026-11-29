# Isip

*A GitHub for learning skills. Part of [Adobo](https://github.com/devyaegis/Adobo).*

Isip treats each skill you're learning like a repo. It has a goal, a curriculum of small lessons, and a history of
everything you did for it. Every study session, finished lesson, quiz, page read, word written and commit is a
contribution, so you get the green-square chart and the streaks. It also shows where your effort actually goes, and
Gisa, the local AI, drafts your curriculum, quizzes you and reviews your week.

Isip runs on your computer and opens in your browser. Nothing is uploaded.

## What it does
- **Profile:** a year of contributions, current and longest streak, your pinned skills, a "Where your learning goes"
  bar (effort per skill and per kind of work), and a monthly activity feed. Click a day to see what you did.
- **Skills:** each one has a goal, level, tags and progress, plus a 12-week sparkline.
- **Curriculum:** modules and lessons as checkboxes. **Draft with Gisa** writes one from your goal, level, hours a week
  and the source notes you already have. You can edit it in the app or in Obsidian.
- **Quick log:** press **L** anywhere, pick minutes and (optionally) a lesson. From a terminal:
  `python -m isip log statistics 40 "chapter 3 exercises"`.
- **Insights:** points per week, what kind of work, which app, time per module.
- **Evaluate:** Gisa writes short-answer quizzes for a lesson or module and grades them. A module's mastery is 60%
  lessons done plus 40% best quiz.
- **Weekly reviews:** your week in numbers plus Gisa's notes and three next lessons, saved as Markdown.
- **Inbox:** reading and writing that didn't match a skill. Assign it once and tick "always" to set up a folder rule.

### Where contributions come from
| From | What counts | Points |
|---|---|---|
| Isip | study time · lessons · quizzes | 1 per 15 min · 3 · 1–4 by score |
| [Pagbabasa](https://github.com/devyaegis/Pagbabasa) | pages read (8+ s on screen) · highlights saved · notes exported | 1 per 10 pages · ¼ each · 2 |
| [Sulat](https://github.com/devyaegis/Sulat) | words added when you save | 1 per 250 words |
| [Gisa](https://github.com/devyaegis/Gisa) | source notes | 2 |
| Git | your commits in repos linked to a skill (local folders or `github:owner/name`) | 1 each |

A day's colour is relative to your own year (quartiles of your active days, like GitHub). A quiet week still shows
up, and your busiest day is always the darkest green.

Activity is matched to a skill by:
1. the skill it was logged for;
2. the skill's **folders** (anything you read or write inside them);
3. the **tags** in a source note's frontmatter (`tags:` or `skills:`).

Everything else lands in the Inbox.

## Install & run
Isip needs **Python 3.10+**. The AI features also need [Ollama](https://ollama.com) with `ollama pull llama3.2`;
everything else works without it. If you use [Adobo](https://github.com/devyaegis/Adobo), its installer sets Isip up
for you. These steps are for Isip on its own.

### Windows 10 / 11
In **PowerShell** (install Git and Python first if needed: `winget install Git.Git` and
`winget install Python.Python.3.12`, then open a new PowerShell):
```powershell
cd $HOME
git clone https://github.com/devyaegis/Isip.git
cd Isip
powershell -ExecutionPolicy Bypass -File .\install.ps1
.\run.bat
```

### Linux
```bash
sudo apt install python3 python3-venv git      # Ubuntu / Debian / Mint
sudo dnf install python3 git                   # Fedora
sudo pacman -S --needed python git             # Arch / CachyOS / Manjaro
cd ~
git clone https://github.com/devyaegis/Isip.git
cd Isip
./install.sh
./run.sh
```

Isip opens at <http://127.0.0.1:5077>. Running it again while it's open just shows the page. Stop it with Ctrl+C.

**Updating:** `git pull`, then run the installer again.

## Your data
Your data is plain files in `~/Isip` (or the folder you choose with `--home`):
```
skills/<skill>/README.md       goal, tags, folders, repos (frontmatter) + your own notes
skills/<skill>/CURRICULUM.md   "## Module" and "- [ ] Lesson (~45m) ^l-ab12" lines; the ^l-… ids keep your progress
skills/<skill>/quizzes/        every graded quiz
activity/<computer>.jsonl      one event per line, one file per computer
reviews/2026-W48.md            weekly reviews
```
**Several computers:** keep the folder in your Obsidian vault or a git repo and start Isip with
`--home <folder>` once on each computer. Each computer writes its own activity file, so syncing never conflicts.
The other Adobo apps find the folder through `~/.config/adobo/isip-home`, which Isip writes when it starts.

## Tests
```bash
python tests/isip_test.py
```
