# Sarsa

*A GitHub for learning skills. Part of the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite). Formerly Isip.*

Sarsa treats each skill you're learning like a repo. It has a goal, a curriculum of small lessons, and a history of
everything you did for it. Every study session, finished lesson, quiz, page read, word written and commit is a
contribution, so you get the green-square chart and the streaks. It also shows where your effort actually goes, and
Gisa, the local AI, drafts your curriculum, quizzes you and reviews your week.

Sarsa runs on your computer and opens in its own window or your browser. Nothing is uploaded.

![Sarsa's profile: life areas, guided sessions and the contribution chart](../docs/screenshots/sarsa-profile.png)

## What it does
- **Profile:** a year of contributions, current and longest streak, your pinned skills, a "Where your learning goes"
  bar (effort per skill and per kind of work), and a monthly activity feed. Click a day to see what you did.
- **Skills:** each one has a goal, level, tags and progress, plus a 12-week sparkline.
- **Workspace:** every skill's files in one place, with all the Adobo tools a click away:
  - PDFs and books to read: **Read** opens them in Kulo; **Analyse** has Gisa write a source note,
    tagged for the skill.
  - Papers and drafts: **Write** opens them in Hain; **New draft** starts one.
  - Source notes from Kulo, Gisa and your Obsidian vault: open them in Obsidian or Hain.

  Drop files onto the page to add them to the skill's own `files/` folder. Anything in that folder, or in the
  folders you add in the skill's Settings, counts toward that skill automatically.
- **Obsidian:** every skill has `writing/`, `notes/` and `files/` folders from the start. Pages you link in Obsidian
  show up in a skill's Writing list: pages the skill links to, pages that link to it (`[[CS 101]]`), and notes named
  after one of its lessons. **+** next to Writing starts a page, opened in Obsidian or Hain.
- **Graph:** your skills and Obsidian pages as nodes, your `[[wikilinks]]` and skill membership as connections, like
  Obsidian's graph view. Switch between *Skills* and *Whole vault*, or open a skill's local graph from its page. Drag,
  zoom, search; click a skill to open it, a page to open it in Obsidian.
- **Sync to GitHub:** the sync button (top bar, or Settings) commits your learning vault and any repo a skill writes
  into, pulls what your other computer pushed, and pushes. If both computers changed the same lines, it stops and
  says which files; nothing is overwritten.
- **Focus check-in and guided sessions:** tell Sarsa how you feel today, and start a timed session for your next
  lesson with one click. Finishing logs the time and can mark the lesson done.
- **Curriculum:** modules and lessons as checkboxes. **Draft with Gisa** writes one from your goal, level, hours a week
  and the source notes you already have. You can edit it in the app or in Obsidian.
- **Quick log:** press **L** anywhere. *Study* logs time on a skill; *Life* ticks today's habits, logs numbers and adds journal lines for your life areas. For study, pick minutes and (optionally) a lesson. From a terminal:
  `python -m sarsa log statistics 40 "chapter 3 exercises"`.
- **Insights:** points per week, what kind of work, which app, time per module.
- **Evaluate:** Gisa writes short-answer quizzes for a lesson or module and grades them. A module's mastery is 60%
  lessons done plus 40% best quiz.
- **Weekly reviews:** your week in numbers plus Gisa's notes and three next lessons, saved as Markdown.
- **Inbox:** reading and writing that didn't match a skill. Assign it once and tick "always" to set up a folder rule.

### Recall: remember what you read
**Recall** (top bar) turns your highlights into spaced review. Every highlight in your source notes is a card:
Kulo's exported highlights, or `> a quote (p. 12)` lines you write yourself. Each card hides one key word. Recall it,
press **Show**, then pick **Again**, **Hard**, **Good** or **Easy**. Cards you know come back after longer and longer
gaps (2 days, then about 6, then weeks); cards you forgot come back tomorrow. This is the SM-2 schedule that Anki
uses. Up to 10 new cards join each day. Each answer is an event in your activity log, so your progress syncs like
everything else and never conflicts. Filter by skill with **Only**.

### Life areas: notebooks for the rest of your life
Not everything you want to keep track of has a curriculum. A **life area** (Notebooks → *New life area*) is a notebook
for a part of your life, such as Health, Money, Relationships, Career, Home or Mind. Instead of lessons, it has:
- **Trackers**, one per line in its Settings:
  - `Workout | habit | mon wed fri`: a yes/no habit, optionally only on some days.
  - `Sleep | number h | >= 7`: a number, with an optional unit and goal.
  - `Energy | scale 1-5`: a rating.
- **Today:** tick habits and log numbers on the area's page, or straight from the profile.
- **Last 4 weeks:** each habit's streak and hit rate, and each number as a line against its goal.
- **A journal:** one Markdown file a month in `skills/<area>/journal/`. Write there from Sarsa or in Obsidian, under a
  `## 2026-12-13` heading.
- **Daily notes:** `sleep:: 7.5` or `workout:: yes` in an Obsidian daily note (`Daily/2026-12-13.md`, or the folder
  set as `daily_dir` in `sarsa.json`) counts as if you'd logged it in Sarsa. A tracker's value for a day is the last
  one recorded, so logging it twice never counts twice.
- **Private by default:** a private notebook is never sent to Gisa (weekly reviews leave it out). You can turn this
  off in its Settings.

Life areas live next to skills in `skills/<slug>/` (marked `kind: area` in their README), so they sync, open in
Obsidian and fill your contribution chart the same way.

### Where contributions come from
| From | What counts | Points |
|---|---|---|
| Sarsa | study time · lessons · quizzes | 1 per 15 min · 3 · 1–4 by score |
| [Kulo](../kulo) | pages read (8+ s on screen) · highlights saved · notes exported | 1 per 10 pages · ¼ each · 2 |
| [Hain](../hain) | words added when you save | 1 per 250 words |
| [Gisa](../gisa) | source notes | 2 |
| Git | your commits in repos linked to a skill (local folders or `github:owner/name`) | 1 each |
| Recall | a highlight reviewed | ¼ |
| Life areas | a habit done · a number logged · a journal entry | 1 · ½ · 1 |

A day's colour is relative to your own year (quartiles of your active days, like GitHub). A quiet week still shows
up, and your busiest day is always the darkest green.

Activity is matched to a skill by:
1. the skill it was logged for;
2. the skill's **folders** (anything you read or write inside them);
3. the **tags** in a source note's frontmatter (`tags:` or `skills:`).

Everything else lands in the Inbox.

## Install & run
**New to all of this?** Start from [Sahog](../sahog): a ready-made
Obsidian vault that the suite's installer connects to Sarsa and the other apps for you.

Sarsa needs **Python 3.10+**. The AI features also need [Ollama](https://ollama.com) with `ollama pull llama3.2`;
everything else works without it. If you use the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite), its installer sets Sarsa up
for you. These steps are for Sarsa on its own.

### Windows 10 / 11
In **PowerShell** (install Git and Python first if needed: `winget install Git.Git` and
`winget install Python.Python.3.12`, then open a new PowerShell):
```powershell
cd $HOME
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/sarsa
powershell -ExecutionPolicy Bypass -File .\install.ps1 -WithTools    # or without -WithTools for Sarsa alone
.\run.bat
```

### Linux
```bash
sudo apt install python3 python3-venv git libxcb-cursor0     # Ubuntu / Debian / Mint
sudo dnf install python3 git xcb-util-cursor                 # Fedora
sudo pacman -S --needed python git xcb-util-cursor           # Arch / CachyOS / Manjaro
cd ~
git clone https://github.com/devyaegis/Adobo-Suite.git Adobo
cd Adobo/sarsa
./install.sh --with-tools        # or just ./install.sh for Sarsa alone
./run.sh
./install-desktop.sh             # optional: add Sarsa to your app menu (--autostart to start it at login)
```

### With all the Adobo tools
`--with-tools` (Windows: `install.ps1 -WithTools`) also installs [Kulo](../kulo), [Hain](../hain) and
[Gisa](../gisa), which sit next to Sarsa in the suite, into Sarsa's `.venv`. With the suite's own installer you don't
need this: Sarsa finds the apps next to it on its own. Settings shows which tools Sarsa found.

Sarsa opens at <http://127.0.0.1:5077>. Running it again while it's open just shows the page. Stop it with Ctrl+C.

**Updating:** `git pull`, then run the installer again.

## Your data
Your data is plain files in `~/Sarsa` (or the folder you choose with `--home`):
```
skills/<skill>/README.md       goal, tags, folders, repos (frontmatter) + your own notes
skills/<skill>/CURRICULUM.md   "## Module" and "- [ ] Lesson (~45m) ^l-ab12" lines; the ^l-… ids keep your progress
skills/<skill>/files/          the skill's PDFs and drafts (the Workspace's own folder)
skills/<skill>/notes/          source notes Gisa writes for the skill (unless you set a notes folder)
skills/<skill>/quizzes/        every graded quiz
activity/<computer>.jsonl      one event per line, one file per computer
reviews/2026-W48.md            weekly reviews
```
**Several computers:** keep the folder in your Obsidian vault or a git repo and start Sarsa with
`--home <folder>` once on each computer. Each computer writes its own activity file, so syncing never conflicts.
The other Adobo apps find the folder through `~/.config/adobo/sarsa-home`, which Sarsa writes when it starts.

## Tests
```bash
python tests/sarsa_test.py
python tests/areas_test.py
python tests/recall_test.py
python tests/workspace_test.py
python tests/vault_sync_test.py
python tests/graph_test.py
```

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md). Free to use, study, change and share for personal, study, research and
other noncommercial purposes. Commercial use needs a written agreement with the author: open an issue at
[devyaegis/Adobo-Suite](https://github.com/devyaegis/Adobo-Suite/issues) to ask.
