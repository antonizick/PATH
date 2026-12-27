# PATH

[![CI](https://github.com/antonizick/aivu/actions/workflows/ci.yml/badge.svg)](https://github.com/antonizick/aivu/actions/workflows/ci.yml)
[![Install](https://github.com/antonizick/aivu/actions/workflows/install.yml/badge.svg)](https://github.com/antonizick/aivu/actions/workflows/install.yml)

**PATH (Personalized Adaptive Training Hub) is an AI tutor you run yourself.** Tell it what you want to learn. It plans a course with you and writes the lessons from sources you trust. It reads each lesson aloud as a narrated slide deck, answers your questions like a patient professor, tests you, and brings topics back just before you would forget them. Your courses, notes and progress stay on your own machine.

![The Learn screen with the demo course open at lesson 1](docs/images/learn.png)

## What it does

- **Curriculum Designer.** A conversation that turns "I want to understand X" into modules and lessons. It asks about your goal and level, uses the PDFs, web pages and files you attach, and can research the web for credible sources (you approve each search).
- **AI Professor (the Tutor).** A one-to-one tutor that answers from *your* sources, lists the passages it used, and says when it is unsure. Pick its style: direct answers, or Socratic questions that draw the answer out of you (also encouraging, rigorous or playful).
- **Learn.** Lessons written from your sources, each with a narrated slide deck (▶ Slides) and a video export. The voice is Piper: free, private, offline. A premium voice is optional, capped and paid for with your own key.
- **Tests and review.** Multiple choice, short answer and essay tests, graded with explanations. Your results feed **spaced repetition** (FSRS-5), so the **Review** screen shows each topic again just before you would forget it.
- **Take it with you.** Export a course as Markdown, PDF, an **Anki** deck or **JSON** (which another PATH can import). Back up and restore everything with one command.
- **For the person who runs it.** Invite-only accounts, two-factor sign-in, a weekly AI budget for each user, light and dark themes with a Visibility Boost mode, and one command each to check health, back up, update or uninstall. No telemetry, ever.

| | |
|---|---|
| ![A narrated slide deck playing](docs/images/deck.png) | ![The Tutor answering a question about the demo course](docs/images/tutor.png) |
| ![A spaced-review card](docs/images/review.png) | ![The Curriculum Designer conversation](docs/images/designer.png) |

## What you need

- **A computer running Linux.** Supported: Ubuntu 22.04 or 24.04 (desktop or server), Debian 12, Fedora, and Arch (including Omarchy). macOS and Windows (WSL2) need manual setup and are not supported ([INSTALL](docs/guides/INSTALL.md#macos-and-windows-wsl2-best-effort)).
- **4 GB of memory and 5 GB of free disk space** with a hosted AI. Local models need 8 GB of memory or more, plus their download (below).
- **A user account that can use `sudo`.** The installer uses it to install packages such as Docker, and prints each command before it runs.
- **An internet connection while installing.** After that PATH runs offline, unless you choose a hosted AI or a premium voice.
- **An AI to do the thinking.** The installer asks which one you want. You can also install now and decide later.

### Choosing the AI

PATH needs a language model to talk, write lessons and grade answers. You choose it in the installer (question 2) and can change it at any time in **Admin → Model Router**.

| Choice | Good for | Cost | Privacy |
|---|---|---|---|
| **OpenRouter** (recommended) | Everyone, on any hardware. One account reaches hundreds of hosted models; PATH picks a measured *Best value* model for you. | Pay per use. With the *Best value* model a written lesson costs about **$0.002** and a tutor answer under **$0.001**, so a busy month costs cents. *Best quality* costs about 20 times as much (about $0.045 per lesson). | Lesson text and your questions go to the model's provider. |
| **Local models** (Ollama) | A machine with an NVIDIA GPU. Free and fully private. | Free. Downloads 4 to 21 GB of models, sized to your GPU's memory. | Nothing leaves your machine. |
| **AWS Bedrock** | People who already use AWS. | Pay per use, billed by AWS. | Stays within your AWS account. |
| **Another OpenAI-compatible server** | OpenAI, LM Studio, vLLM or a llama.cpp server you already run. | Whatever that server charges. | Depends on the server. |
| **Decide later** | Trying the installer first. | Free. | Nothing is sent. The demo course plays, but nothing new can be written until you choose. |

How local models fit your hardware (the installer picks the tier for you):

| Your GPU | Models | Download | Speed and quality |
|---|---|---|---|
| none (CPU only) | `qwen3:4b-instruct`, `qwen3:1.7b` | 4.1 GB | Works, but a lesson takes minutes. A hosted AI is the better choice. |
| about 8 GB (for example RTX 2070, 3060 Ti, 4060) | `qwen3:8b`, `qwen3:4b-instruct` | 8.0 GB | Good tutoring. Essay grading misses some errors, and PATH says so on the result. Measured at 43 tokens/s on our reference laptop. |
| 12 to 16 GB | `qwen3:14b`, `qwen3:4b-instruct` | 12.1 GB | Better writing and grading. |
| 24 GB or more | `qwen3.6:27b`, `qwen3:4b-instruct` | 20.5 GB | Close to the hosted models. Local is the recommended choice here. |

Every tier also uses `nomic-embed-text` (274 MB) to search your sources. Hosted choices search with a small model built into PATH instead, so they need no GPU at all. Prices were read from OpenRouter on 2026-12-23 and will change; the installer and the model picker show the current ones. An admin sets a weekly AI budget for each account ([user guide](docs/guides/USER-GUIDE.md#budgets-and-quotas)).

## Install

Pick the block for where PATH will run: your own computer, or a server that other people reach.

### On your own computer

Ubuntu, Debian, Fedora or Arch, in a terminal. Clone it anywhere; a folder in your home directory is fine.

<!-- doc-run: quickstart -->

```bash
git clone https://github.com/antonizick/PATH.git
cd PATH
bash install.sh
```

Answer **3) Only this computer** to question 1 (it is the suggested answer at a desktop). When it finishes, open **http://localhost:8111**, sign in, and press **▶ Slides** on the demo lesson.

### On a server

Ubuntu 22.04 or 24.04, reached by a domain name or by its IP address. A server install runs PATH as its own system user, `aivu`, so it keeps running when you log out. That user cannot read folders inside home directories, so PATH lives in `/opt/aivu`:

<!-- doc-run: quickstart-server -->

```bash
sudo apt update && sudo apt install -y git
sudo mkdir -p /opt/aivu && sudo chown "$USER": /opt/aivu
git clone https://github.com/antonizick/aivu.git /opt/aivu
cd /opt/aivu
bash install.sh
```

Answer **1) A domain name I own** or **2) This machine's IP address** to question 1. PATH gets HTTPS and a firewall; open `https://` and the name or address when it finishes. **[docs/guides/INSTALL.md](docs/guides/INSTALL.md)** has the details, unattended installs (`--yes`) and notes for each distribution.

Already cloned into your home folder and chose a server answer? The installer notices right after question 1 and offers to move PATH to `/opt/aivu` for you, with your answers. Nothing is installed before you say yes.

### The questions

The installer looks at your machine, asks **five questions**, installs what is missing and starts PATH. Then it checks the whole system end to end and prints the address to open.

1. **How will people reach PATH?** Only this computer, this machine's IP address, or a domain name. The last two set up HTTPS and a firewall.
2. **How should PATH think?** One of the AI choices above.
3. **Admin account:** your email and a password of at least 12 characters. Nobody else can sign up; you invite people.
4. **Narration voice:** Piper (free, offline) or a premium voice with your own key.
5. **Demo course?** Say yes: it gives you a narrated course to try in the first minute.

The install takes 5 to 20 minutes, mostly downloads (longer with local models: they are 4 to 21 GB). If a step fails, the installer says why and how to fix it, and offers retry, skip or abort (only skip or abort when trying again cannot help). Running `bash install.sh` again continues where it stopped.

A recording of a complete install on a fresh Ubuntu 24.04 server is in [`docs/media/install-ubuntu-2404.cast`](docs/media/install-ubuntu-2404.cast). Play it in a terminal with `asciinema play docs/media/install-ubuntu-2404.cast`, or in the [asciinema web player](https://docs.asciinema.org/manual/player/).

## After installing

Run these from the PATH folder:

| Command | What it does |
|---|---|
| `./manage.sh health` | Checks everything PATH needs (20 checks); every failure prints its fix. Run it first when something is wrong. |
| `./manage.sh` | A menu: status, start, stop, restart, logs, health, change how PATH is reached. |
| `./manage.sh user reset-password EMAIL` | Forgotten password (yours too): prints a one-time reset link. PATH sends no email, so this is how accounts are recovered ([ACCOUNTS.md](docs/guides/ACCOUNTS.md)). |
| `./manage.sh invite create` | Makes a single-use invite link for a new user (or use **Admin → Invites**). |
| `./manage.sh backup` | Saves everything (database, decks, uploads, search index) in one file. A weekly backup is already scheduled. |
| `./manage.sh update` | Updates to the newest release. It backs up first and checks everything afterwards. |
| `./manage.sh exposure` | Changes how people reach PATH (this computer, an IP address or a domain). |
| `./manage.sh uninstall` | Removes PATH. Your data is deleted only if you type `DELETE`. |
| `./manage.sh help` | Lists every command. |

## Guides

- **[Install](docs/guides/INSTALL.md):** each platform, servers with HTTPS, unattended installs, what gets installed and where.
- **[User guide](docs/guides/USER-GUIDE.md):** first steps, designing a course, the Tutor, lessons and decks, tests, review, exports, and the admin's jobs (users, AI, budgets).
- **[Passwords and account recovery](docs/guides/ACCOUNTS.md):** forgotten passwords (the admin's too), a lost authenticator, "too many attempts", no admin left.
- **[Troubleshooting](docs/guides/TROUBLESHOOTING.md):** every health-check failure and installer error, with its fix.
- **[Backups, restore, update, uninstall](docs/guides/BACKUP.md)** and **[Upgrading](docs/guides/UPGRADING.md)**.
- **[Narration voices](docs/guides/NARRATION.md):** Piper voices, premium voices, costs and privacy.
- **[Security](SECURITY.md):** what runs, what listens, where secrets live, and how to report a problem.

## For developers

PATH is FastAPI + SQLModel (Python 3.12, `backend/`), SvelteKit (`frontend/`), PostgreSQL 16 in Docker, LanceDB for search, Piper for narration, and Playwright with ffmpeg for decks and video. Each AI "lane" (Professor, fast, embed) picks its provider separately.

- To run from a checkout without installing services: `./deps.sh` (system tools), `./setup` (creates `.env`, the Python venv and the frontend packages), then `./deploy.sh serve --dev` for hot reload. A `.env` made this way (from `.env.example`) assumes the 24 GB local set, `qwen3.6:27b` and `qwen3:30b-a3b` on Ollama; change `MODEL_PROFESSOR` / `MODEL_FAST` or pick in Admin → Model Router. See [CONTRIBUTING.md](CONTRIBUTING.md); `make check` runs every test and lint.
- [`docs/AIVU_ARCHITECTURE.md`](docs/AIVU_ARCHITECTURE.md) (how it fits together), [`API_REFERENCE.md`](API_REFERENCE.md), [`LOGGING.md`](LOGGING.md).
- Project records: [`docs/AIVU_SPECIFICATION.md`](docs/AIVU_SPECIFICATION.md), [`docs/AIVU_DECISIONS.md`](docs/AIVU_DECISIONS.md) (decision log), [`AIVU_IMPLEMENTATION_PLAN.md`](AIVU_IMPLEMENTATION_PLAN.md), [`CHANGELOG.md`](CHANGELOG.md). `docs/history/` holds earlier plans (read-only).

## Licence

PATH is licensed under the **GNU Affero General Public License v3.0 or later** ([`LICENSE`](LICENSE), [`NOTICE`](NOTICE)). If you run a modified PATH for other people over a network, you must offer them its source code. The licences of everything PATH uses are in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Contributions are welcome under the [Code of Conduct](CODE_OF_CONDUCT.md).
