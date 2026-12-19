# Sahog

*The starter for the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite): a learning setup you own, with an Obsidian
vault as the backend, the Adobo Suite apps as the frontend, and GitHub to keep it in sync.*

This folder **is** an Obsidian vault. The suite's `new-vault` script copies it and connects every app to it, so everything
you read, write and learn ends up here as plain Markdown:

| App | What it does | Where its work lands |
|---|---|---|
| **Sarsa** | Your learning hub. Skills with goals, curricula, quizzes and a contribution chart with streaks | `Sarsa/` |
| **Kulo** | PDF reader. Highlight, then export highlights with page numbers | the skill's `notes/` |
| **Gisa** | Local AI (Ollama). Turns a PDF into a source note with a summary and key findings | `Sources/` |
| **Hain** | Word processor for research writing, with citations from your source notes | the skill's `writing/` |
| **Obsidian** | Reads all of it: links, search, graph | the whole vault |

## Start

1. Install the Adobo Suite (see its [README](../README.md#install)): clone
   `https://github.com/devyaegis/Adobo-Suite.git`, then run `install.ps1` (Windows) or `./install.sh` (Linux/macOS).
2. From the suite's folder, make your vault anywhere you like:
   ```powershell
   powershell -ExecutionPolicy Bypass -File new-vault.ps1 "$HOME\Documents\My Learning"     # Windows
   ```
   ```sh
   ./new-vault.sh ~/Documents/my-learning                                                    # Linux / macOS
   ```
   This copies this folder, makes it a git repository and connects Sarsa, Kulo, Hain and Gisa to it.
3. Start Sarsa with `start.bat` (Windows) or `./start.sh` inside your vault. It opens in your browser. Open the same
   folder in [Obsidian](https://obsidian.md) with **Open folder as vault**.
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
.adobo/               the apps, when setup installs them for you (not synced; hidden from Obsidian)
```

Source notes follow one shared format: see [SOURCE_NOTES.md](https://github.com/devyaegis/Adobo-Suite/blob/main/SOURCE_NOTES.md).
Each app only rewrites its own marked block, so your own writing in a note is never touched.

## Sync between computers

Make a **private** repository on GitHub for your vault and add it once:
`git -C <your vault> remote add origin https://github.com/<you>/<your-vault>.git`. From then on, **Sync** in Sarsa
commits the vault, pulls, and pushes.

On another computer, clone your vault repository and run `setup.ps1` (Windows) or `./setup.sh` in it. Setup installs
the Adobo Suite into the vault's hidden `.adobo/` folder and connects it; to use a suite you already cloned instead,
set `ADOBO_DIR` first (`ADOBO_DIR=~/Adobo ./setup.sh`, or `$env:ADOBO_DIR="$HOME\Adobo"` on Windows).
Your progress, notes and curricula come with the vault.

## Updating the apps

`git pull` in the suite's folder, then run its installer again (or run your vault's setup again if setup installed
the suite for you). Your vault is not touched.

## Make it yours

- Archive **Adobo Basics** when you're done (the skill's **Settings** tab in Sarsa), and delete the example note in `Sources/`.
- Keep track of the rest of your life with **New life area**: Health, Money, Relationships and more, each with
  habits, numbers and a journal. The daily note template has a `## Life` section: `sleep:: 7.5` there counts too.
- Start skills with **New skill**. A skill can point at folders and repos you already have; its notes then go there.
- The Obsidian settings here are a minimal start. Add any plugins and themes you like; they aren't synced by default
  (see `.gitignore`).

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md). Free to use, study, change and share for personal, study, research and
other noncommercial purposes. Commercial use needs a written agreement with the author: open an issue at
[devyaegis/Adobo-Suite](https://github.com/devyaegis/Adobo-Suite/issues) to ask.
