# Sahog

*The starter for the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite): a learning setup you own, with an Obsidian
vault as the backend, the Adobo Suite apps as the frontend, and GitHub to keep it in sync.*

This repository **is** an Obsidian vault. Setup installs the Adobo Suite apps beside it and connects them, so everything
you read, write and learn ends up here as plain Markdown:

| App | What it does | Where its work lands |
|---|---|---|
| **Sarsa** | Your learning hub. Skills with goals, curricula, quizzes and a contribution chart with streaks | `Sarsa/` |
| **Kulo** | PDF reader. Highlight, then export highlights with page numbers | the skill's `notes/` |
| **Gisa** | Local AI (Ollama). Turns a PDF into a source note with a summary and key findings | `Sources/` |
| **Hain** | Word processor for research writing, with citations from your source notes | the skill's `writing/` |
| **Obsidian** | Reads all of it: links, search, graph | the whole vault |

## Start

1. On GitHub, press **Use this template**, then **Create a new repository**. Make it private: it will hold your notes.
2. Clone your new repository and run setup in it.

   **Windows** (needs [Git](https://git-scm.com) and [Python 3.10+](https://www.python.org/downloads/) with
   "Add python.exe to PATH" ticked):
   ```powershell
   git clone https://github.com/<you>/<your-repo>.git my-learning
   cd my-learning
   powershell -ExecutionPolicy Bypass -File setup.ps1
   start.bat
   ```

   **Linux / macOS** (needs git and Python 3.10+; on Debian/Ubuntu also `sudo apt install python3-venv libxcb-cursor0`,
   on Arch `sudo pacman -S xcb-util-cursor`):
   ```sh
   git clone https://github.com/<you>/<your-repo>.git my-learning
   cd my-learning
   ./setup.sh
   ./start.sh
   ```
3. Sarsa opens in your browser. Open the same folder in [Obsidian](https://obsidian.md) with **Open folder as vault**.
4. Work through the pinned skill, **Adobo Basics**. It's a short tour of the whole loop, and it fills your first squares.

For Gisa's AI features (curriculum drafts, quizzes, weekly reviews, source notes), install
[Ollama](https://ollama.com) and run `ollama pull llama3.2`. Everything else works without it.

## What's in here

```
Sarsa/                 Sarsa's data: plain files, readable in Obsidian
  sarsa.json           settings (notes folders are relative to this vault, so it works on every computer)
  skills/<skill>/     README.md (goal, tags, links), CURRICULUM.md (lessons), notes/, writing/, files/
  activity/           what you did, one file per computer, so syncing never conflicts
  reviews/            weekly reviews
Sources/              one note per source (article, book, PDF), shared by Kulo, Gisa and Hain
Notes/                your own notes and concepts
Daily/                daily notes
Templates/            Source note, Concept note, Daily note
.starter/             setup helpers
.adobo/               the apps (created by setup, not synced; hidden from Obsidian)
```

Source notes follow one shared format: see [SOURCE_NOTES.md](https://github.com/devyaegis/Adobo-Suite/blob/main/SOURCE_NOTES.md).
Each app only rewrites its own marked block, so your own writing in a note is never touched.

## Sync between computers

Press **Sync** in Sarsa (or commit and push as usual). It commits this vault, pulls, and pushes. On another computer:
clone your repository, run setup, done. Your progress, notes and curricula come with it.

## Updating the apps

Run setup again. It pulls the latest Adobo and reinstalls. Your vault is not touched.

To use an Adobo you already have, point setup at it: `ADOBO_DIR=~/Adobo ./setup.sh`
(Windows: `$env:ADOBO_DIR="$HOME\Adobo"` before running `setup.ps1`).

## Make it yours

- Archive **Adobo Basics** when you're done (the skill's **Settings** tab in Sarsa), and delete the example note in `Sources/`.
- Start skills with **New skill**. A skill can point at folders and repos you already have; its notes then go there.
- The Obsidian settings here are a minimal start. Add any plugins and themes you like; they aren't synced by default
  (see `.gitignore`).

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md). Free to use, study, change and share for personal, study, research and
other noncommercial purposes. Commercial use needs a written agreement with the author: open an issue at
[devyaegis/Adobo-Suite](https://github.com/devyaegis/Adobo-Suite/issues) to ask.
