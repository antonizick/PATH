# Installing PATH

This guide takes you from a fresh machine to a working PATH. If you only want PATH on your own Linux computer, the three commands in the [README](../../README.md#install) are enough. Read on for servers, unattended installs, the questions in detail, and what the installer changes on your machine.

**Contents:** [Before you start](#before-you-start) · [Your own computer](#on-your-own-computer) · [A server with an IP address](#on-a-server-reached-by-its-ip-address) · [A server with a domain name](#on-a-server-reached-by-a-domain-name) · [Unattended installs](#unattended-installs) · [The five questions](#the-five-questions-in-detail) · [What gets installed](#what-gets-installed-and-where) · [GPUs](#gpus) · [macOS and WSL2](#macos-and-windows-wsl2-best-effort) · [After installing](#after-installing)

## Before you start

| | Needed |
|---|---|
| **System** | Ubuntu 22.04 or 24.04 (desktop or server), Debian 12, Fedora (current release), or Arch / an Arch-based system such as Omarchy. 64-bit x86. |
| **Memory and disk** | 4 GB of memory and 5 GB of free disk space with a hosted AI. Local models need 8 GB of memory or more, plus 4 to 21 GB for the models ([README](../../README.md#choosing-the-ai)). |
| **Account** | A normal user who can use `sudo`. The installer asks for your sudo password only for system packages and, on servers, system-wide settings, and prints each such command before it runs. |
| **Network** | Internet access while installing: HTTPS to github.com, download.docker.com, pypi.org, registry.npmjs.org, huggingface.co (the voice), and your distribution's package mirrors. With local models, also ollama.com. |
| **For a server** | Nothing else listening on ports 80 and 443. For a domain: a DNS record pointing at the server, and ports 80 and 443 open in any cloud firewall in front of it. |
| **For hosted AI** | An account and API key with OpenRouter, AWS (Bedrock) or another OpenAI-compatible service, or choose *Decide later*. |

To check a machine without changing anything, run `./preflight.sh` in the PATH folder after cloning. It reports the system, memory, disk, GPU and ports.

## On your own computer

This is the **Only this computer** install (`local`): PATH runs as your user, listens only on this computer, and nothing else on the machine changes beyond the packages it needs. Clone it anywhere you like; a folder in your home directory is fine.

**1. Install git** if your system does not have it yet:

<!-- doc-run: git-apt -->

```bash
sudo apt update && sudo apt install -y git
```

On Fedora: `sudo dnf install -y git`. On Arch, update first, because the installer never upgrades your whole system for you:

<!-- doc-run: git-pacman -->

```bash
sudo pacman -Syu --needed --noconfirm git
```

**2. Get PATH and run the installer:**

<!-- doc-run: local-install -->

```bash
git clone https://github.com/antonizick/aivu.git
cd aivu
bash install.sh
```

Answer **3) Only this computer** to question 1 (it is the suggested answer when you are at a desktop). The installer also asks whether PATH should start when you log in; the default is no, in which case you start it with `./manage.sh` or `systemctl --user start aivu`.

When it finishes, open **http://localhost:8111** and sign in with the email and password you gave. The address uses a different port if you chose one with `--port-base`.

Per distribution:

- **Ubuntu, Debian:** Docker comes from Docker's own repository, Node 22 from NodeSource. The installer checks both signing keys against fingerprints pinned in `deps.sh` before apt may trust them.
- **Fedora:** Docker comes from Docker's repository; if Docker has no build for your release yet, Fedora's own `moby-engine` is used. Node is Fedora's `nodejs`, which must be 22 or newer (current releases are).
- **Arch, Omarchy:** everything from the official repositories (`docker`, `docker-compose`, `nodejs-lts-jod`, `ffmpeg`). If your package database is stale and a download fails, run `sudo pacman -Syu` and run the installer again.

PATH runs as your user, so it stops when you log out. To keep it running without anyone logged in (a home server in a cupboard, say), run `sudo loginctl enable-linger $USER` and install with `--start-at-login`. The installer never changes that machine-wide setting for you.

## On a server reached by its IP address

This is the **This machine's IP address** install (`server-ip`). PATH gets HTTPS with a certificate from Caddy's own authority, a firewall that allows only SSH, 80 and 443, and a service user `aivu` that owns its data. Each browser shows a warning the first time it visits, because no public authority signs a certificate for a bare IP address; accept it once. If you can, use a domain name instead.

PATH lives in `/opt/aivu` on servers. A server install runs PATH as the system user `aivu`, not as you, so it keeps running when nobody is logged in and cannot touch your files. That user must be able to read PATH's folder, and it cannot read inside home directories: Ubuntu 21.04 and newer create them private (mode 0750). Run this as a normal user with `sudo` (or as root):

<!-- doc-run: server-install -->

```bash
sudo apt update && sudo apt install -y git
sudo mkdir -p /opt/aivu && sudo chown "$USER": /opt/aivu
git clone https://github.com/antonizick/aivu.git /opt/aivu
cd /opt/aivu
bash install.sh
```

Answer **2) This machine's IP address** to question 1. The installer shows the address it found; if the server has several, the one shown is the address of its default route. When it finishes, open `https://<that address>`.

### If you cloned PATH somewhere else

If you cloned into your home folder (the README's first block does) and answer 1 or 2, the installer stops right after question 1, before it installs anything, explains why, and offers to move PATH:

```text
PATH has to move before a server install
  A server install runs PATH as its own system user, `aivu`, so it keeps
  running when you log out. That user cannot read PATH where it is now:
    /home/sam has mode 750, so other users (the service user too) cannot open it; Ubuntu keeps home folders private.
...
Move PATH to /opt/aivu and continue there? [Y/n]:
```

Say yes, and it creates `/opt/aivu` (with `sudo`, printed first), puts the same commit of PATH there with the same `origin`, carries your answers, `.env` and data, rebuilds the Python environment and the frontend there (they hold absolute paths), and carries on. The database is a Docker volume, so it stays where it is. Your old folder is kept, with a `MOVED-TO-opt-aivu.txt` note in it; delete it whenever you like. Local changes you had not committed are listed and not copied. `--move-to=DIR` picks another folder (it must be readable by other users too, such as `/srv/aivu`).

With `--yes` the installer never moves anything on its own: it stops before the first step and prints the command to run, which is your command plus `--move-to=/opt/aivu`. `--dry-run` shows the offer and changes nothing.

To move it yourself instead, which comes to the same thing:

```bash
sudo mkdir -p /opt/aivu && sudo chown "$USER": /opt/aivu
git clone ~/aivu /opt/aivu && git -C /opt/aivu remote set-url origin "$(git -C ~/aivu remote get-url origin)"
cp -p ~/aivu/.env /opt/aivu/ 2>/dev/null
cd /opt/aivu && bash install.sh
```

The installer then asks the questions again. If PATH already held courses there, copy `backend/media`, `uploads`, `lancedb`, `voices` and `models` across too (the automatic move does all of this for you).

The same applies when you change an **Only this computer** install in your home folder into a server with `./manage.sh exposure`: answering 1 or 2 offers the move, and the server install then runs from `/opt/aivu`.

Before the install starts, the plan marks the steps that change the whole machine (packages, the `aivu` user, system services, Caddy, the firewall), and each command is printed before it runs. The firewall keeps every port your SSH server is configured for open, so you do not lock yourself out.

## On a server reached by a domain name

The **domain name** install (`server-domain`) is the same as the IP install, with a free Let's Encrypt certificate that every browser trusts and that Caddy renews by itself.

1. **Point the name at the server first:** create an `A` record (and `AAAA` for IPv6) for, say, `path.example.com` with your DNS provider. Wait until `getent hosts path.example.com` on the server prints the server's address.
2. **Open ports 80 and 443** in any firewall in front of the server (your cloud provider's security group). Let's Encrypt checks the domain over port 80.
3. Run the same commands as for the IP install above, and answer **1) A domain name I own**, then type the name. The installer checks that the name points at this machine and warns you if it does not.

When it finishes, open `https://path.example.com`. If the certificate is not ready yet (Let's Encrypt can take a minute), `journalctl -u caddy -e` shows Caddy's progress.

You can move between the three kinds of install at any time with `./manage.sh exposure`, for example from an IP address to a domain once you have one. Links to existing decks keep working.

## Unattended installs

`--yes` answers every question from flags, or from the defaults where a flag is missing. Useful for scripts and cloud-init:

```bash
bash install.sh --yes --admin-email=you@example.com
```

That is an **Only this computer** install with *Decide later* for the AI, Piper, the demo course, and a generated admin password that is printed once at the end. More examples:

```bash
# A server on its IP address, with OpenRouter (the key comes from the environment, never a flag)
AIVU_AI_KEY='sk-or-...' bash install.sh --yes --exposure=ip --ai=openrouter --admin-email=you@example.com

# A server on a domain, with local models, the admin password read from a file
bash install.sh --yes --exposure=domain:path.example.com --ai=local \
  --admin-email=you@example.com --admin-password-file=/root/path-admin-password
```

| Flag | Meaning |
|---|---|
| `--exposure=local` / `ip` / `domain:HOST` | Question 1 |
| `--ai=local` / `openrouter` / `bedrock` / `openai` / `none` | Question 2 (`ollama`, `openai-compatible` and `later` also work) |
| `--admin-email=EMAIL`, `--admin-password-file=FILE` | Question 3; required with `--yes` |
| `--narration=piper` / `openrouter` / `elevenlabs` | Question 4 |
| `--with-demo` / `--no-demo` | Question 5 |
| `--skip-models` | Do not download local models now (Admin → Model Router shows what is missing) |
| `--start-at-login` / `--no-start-at-login` | Only this computer: start PATH when you log in |
| `--port-base=N` | Backend on port N, frontend on N+1 (default 8110), for a second PATH on one machine |
| `--app-dir=DIR` | Where PATH lives (default: the folder you run it from) |
| `--move-to=DIR` | Move PATH to DIR first (answers, `.env` and data come along; the old folder is kept), then go on there. Needed with `--yes` when a server install starts from a home folder |
| `--dry-run` | Ask, show the plan, change nothing |
| `--steps=a,b` | Run only some steps: `deps ai narration services exposure admin demo verify` |
| `--reconfigure` | Ask the questions again and redo the setup |
| `--uninstall` | Remove PATH ([BACKUP.md](BACKUP.md#uninstall)) |

Keys for hosted services are read from the environment so they never appear in `ps` or your shell history:

| Choice | Environment |
|---|---|
| OpenRouter | `AIVU_AI_KEY` (or `OPENROUTER_API_KEY`) |
| Other OpenAI-compatible | `AIVU_AI_BASE_URL`, and `AIVU_AI_KEY` if the server needs one |
| AWS Bedrock | an IAM role on the machine, `~/.aws`, or `AIVU_AWS_ACCESS_KEY` and `AIVU_AWS_SECRET_KEY` |
| Premium voice | `AIVU_NARRATION_KEY` (or `OPENROUTER_API_KEY` / `ELEVENLABS_API_KEY`) |

Without a key the step stops and says so instead of guessing. `bash install.sh --help` prints every flag.

## The five questions in detail

### 1. How will people reach PATH?

| Answer | Install type | What runs | Address |
|---|---|---|---|
| **A domain name I own** | `server-domain` | Three system services under the service user `aivu`: `aivu-db` (Postgres in Docker), `aivu-backend`, `aivu-frontend`. **Caddy** in front with a Let's Encrypt certificate. **ufw** allowing only SSH, 80 and 443. | `https://<your domain>` |
| **This machine's IP address** | `server-ip` | The same, with a certificate from Caddy's own authority (a one-time browser warning). Caddy's authority is never added to the system's trust store. | `https://<the IP>` |
| **Only this computer** | `local` | One user service, `~/.config/systemd/user/aivu.service`, running `./deploy.sh serve` from your folder: Postgres (Docker), the backend and the built frontend. No service user, no firewall change. | `http://localhost:8111` |

Every PATH service listens on `127.0.0.1` only. On servers, Caddy on ports 80 and 443 is the only way in. On servers, the interactive API docs (`/docs`) are off, narrated decks need you to be signed in, and cookies are `Secure`. Details in [SECURITY.md](../../SECURITY.md).

### 2. How should PATH think?

The installer sets up your choice and checks it with **real calls** before it reports success. Keys are typed with the screen hidden and stored only in `.env` (readable by its owner only) and the database.

| Choice | What the installer does |
|---|---|
| **Local models** | Reuses a running Ollama, or installs it (Arch: pacman; elsewhere Ollama's official install script, after saying what it will do). Picks the model set for your video memory from `install/model-tiers.tsv`, steps down and says why when memory is short, warns if a GPU has no working driver, and downloads the models with progress. On servers Ollama is pinned to `127.0.0.1:11434`; on your own computer its settings are never changed. |
| **OpenRouter** | Asks for the key, checks it with a short request, then lets you take **Best value** (the default), **Best quality**, or any model from a searchable list with price and context size, separately for the Professor and the fast lane. Searching your sources runs inside PATH on the CPU (a 65 MB model, downloaded once). The picks are marked *provisional* until PATH's own measurement has run with a real key. |
| **AWS Bedrock** | Uses the credentials already on the machine (environment, `~/.aws`, an IAM role) or asks for an access key, checks a real chat and embedding call, and prints the IAM policy the identity needs (also in [SECURITY.md](../../SECURITY.md#aws-bedrock-iam-policy)). |
| **Other OpenAI-compatible** | Like OpenRouter, for any address (OpenAI, LM Studio, vLLM, llama.cpp). The key is optional for a server on this machine. |
| **Decide later** | Sets up everything else. Admins see a bar in PATH ("PATH cannot think yet") that links to **Admin → Model Router**. |

Hosted providers bill per use; every account has a weekly AI budget ([user guide](USER-GUIDE.md#budgets-and-quotas)).

### 3. Admin account

Your email and a password of at least 12 characters that is not common, a default, or made from your email. It is asked twice and never saved by the installer (only its hash, in the database). With `--yes` and no `--admin-password-file`, a strong password is generated and shown once at the end: write it down. Registration stays closed; you invite everyone else. Write down the email too. If you forget the password later, `./manage.sh user reset-password EMAIL` in the PATH folder prints a reset link ([ACCOUNTS.md](ACCOUNTS.md)).

### 4. Narration voice

**Piper** (default): free, offline, a clear synthetic voice, nothing leaves the machine. A **premium voice** through OpenRouter or ElevenLabs sounds natural and costs about $0.04 to $0.40 per deck, with a daily cap (US$2 by default). It sends the text of each slide to that company, and Piper speaks whenever it cannot. See [NARRATION.md](NARRATION.md).

### 5. Demo course

*How Memory Works: Learning That Sticks*: three short lessons with a narrated deck, a five-question test and three review cards, built on this machine without any AI. Remove it later with `./manage.sh demo remove`.

## What gets installed, and where

The dependency step (`deps.sh`, run by the installer or by hand) installs only what is missing, and prints every command before it runs it.

| What | From | Notes |
|---|---|---|
| curl, git, lsof, ffmpeg (with ffprobe) | your distribution's packages | Fedora: `ffmpeg-free` |
| Docker Engine + Compose plugin | Docker's repository (Ubuntu, Debian, Fedora); Arch's `docker`, `docker-compose`, `docker-buildx` | Your user joins the `docker` group; the installer uses it at once, so you do not have to log out. |
| Node 22 or newer + npm | NodeSource (Ubuntu, Debian); Fedora's `nodejs`; Arch's `nodejs-lts-jod` | An existing Node 22+ is kept. |
| uv 0.14.0 | GitHub release, SHA-256 checked | Into `~/.local/bin`; an existing uv 0.5+ is kept. |
| Python 3.12 | uv | Your system Python does not matter. |
| Python packages | `backend/requirements.lock` (hash-checked) | Into `backend/.venv` |
| Frontend packages | `npm ci` from `frontend/package-lock.json` | Into `frontend/node_modules` |
| Chromium | Playwright, into the venv | Builds decks and videos; plus the system libraries it needs |
| Narration voice | HuggingFace | SHA-256 checked against `install/voices.sha256` |
| Ollama and models (local AI only) | ollama.com / Arch's `ollama` | Models in Ollama's own folder |
| Caddy, ufw (servers only) | Caddy's apt repository (pinned key) or the distribution's `caddy`; the distribution's `ufw` | |

`./deps.sh plan` shows what it would do on your machine; `./deps.sh check` exits 0 when everything is in place.

What lives where after an install:

| Path | What it is |
|---|---|
| `<PATH folder>/.env` | All settings and secrets (database password, sign-in secret, keys). Mode 0600. Keep a private copy; backups do not include it. |
| `<PATH folder>/install.state.json` | Your answers and which steps finished (no secrets). Lets the installer resume and update. |
| `backend/media`, `backend/uploads`, `backend/lancedb` | Decks, uploaded files, the search index. With the database, this is your data. |
| Docker volume `path_pgdata` | The database (`DB_VOLUME` in `.env`). |
| `backups/` | Backup bundles (`BACKUP_DIR`). |
| `~/.config/systemd/user/aivu.service` | The service on your own computer |
| `/etc/systemd/system/aivu-*.service`, `/etc/caddy/Caddyfile` | The services and Caddy on servers (the old Caddyfile is kept as `Caddyfile.before-aivu`) |

## GPUs

The installer reads your NVIDIA driver version to choose the local model tier, and checks that the driver works (`nvidia-smi`). It does not install a driver: install your distribution's NVIDIA driver and reboot before installing PATH if you want local models on the GPU. Without a working driver, local models run on the CPU, slowly, and the installer says so.

PATH runs no GPU containers, so `nvidia-container-toolkit` is not needed. Only the optional XTTS voice (Admin, advanced) needs it: follow NVIDIA's guide "Installing the NVIDIA Container Toolkit", then `sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker`.

AMD and Intel GPUs: Ollama may use them, but PATH has not been measured on them. The installer picks the CPU tier; choose a larger model in **Admin → Model Router** if yours is faster.

## macOS and Windows (WSL2): best effort

Neither is supported or tested. They may work like this:

- **WSL2 (Ubuntu inside Windows):** turn systemd on first (in `/etc/wsl.conf` add `[boot]` and `systemd=true`, then run `wsl --shutdown` in Windows and reopen Ubuntu). Then run the same commands as [on your own computer](#on-your-own-computer) inside the WSL Ubuntu: the installer treats it as Ubuntu and installs Docker Engine inside WSL. Open `http://localhost:8111` in a Windows browser. PATH stops when WSL shuts down.
- **macOS:** the installer refuses to run. Install Docker Desktop, then with Homebrew `brew install node@22 ffmpeg git uv`. Clone PATH, copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` (and the same password inside `DATABASE_URL`), `JWT_SECRET` and `ADMIN_EMAIL`. Create the venv with `cd backend && uv venv --python 3.12 .venv && uv pip install -p .venv/bin/python -r requirements.lock`, then run `cd ../frontend && npm ci`. Create the admin with `./manage.sh user create-admin you@example.com` and run `./deploy.sh serve --dev` in a terminal. There are no services, timers, HTTPS or deck video on macOS.

## After installing

- **Check it:** `./manage.sh health` runs the 20 checks (the installer ran them too); every failure prints its fix. Skipped checks say why; with *Decide later*, the five AI checks skip until you choose a provider.
- **On a server, check from outside:** on another computer with bash and curl, copy `verify.sh` from the PATH folder and run `./verify.sh --remote https://your.server` to scan every port and check HTTPS.
- **Back up:** a weekly backup is already scheduled. Run `./manage.sh backup` once now, and copy the file somewhere else, together with a copy of `.env` ([BACKUP.md](BACKUP.md)).
- **Start using it:** the [user guide](USER-GUIDE.md) starts with the first five minutes.
- **Locked out?** PATH sends no email, so passwords are reset from the PATH folder: `./manage.sh user reset-password EMAIL` ([ACCOUNTS.md](ACCOUNTS.md)).
- **Logs:** `./deploy.sh logs`, or `journalctl --user -u aivu` (your own computer) and `sudo journalctl -u aivu-backend -u aivu-frontend -u aivu-db -u caddy` (servers).
- **Optional launchers** (never run by the installer): `scripts/desktop-entry.sh add` puts PATH in your desktop's app menu; `scripts/occ-card.sh add` adds a card to Omarchy Control Center.

If the installer stops or a check fails, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md). To update later, run `./manage.sh update` ([UPGRADING.md](UPGRADING.md)).

## Developers: a checkout without services

`./deps.sh` installs the system tools, and `./setup` creates `.env` and runs only the application layer (`./deps.sh app`: venv, `npm ci`, Chromium, the voice). `./deploy.sh serve --dev` runs PATH in the foreground with hot reload. See [CONTRIBUTING.md](../../CONTRIBUTING.md).
