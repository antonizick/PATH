# Troubleshooting PATH

**Contents:** [The health check](#the-health-check) · [The checks, one by one](#the-checks) · [When the installer stops](#when-the-installer-stops) · [Common problems](#common-problems) · [Platform notes](#platform-notes) · [The demo course](#the-demo-course) · [Still stuck](#still-stuck)

## The health check

Start with the health check. It tests everything PATH needs, one line per check, and every failed line ends with the fix:

```bash
./manage.sh health          # or ./verify.sh, from the folder PATH is installed in
```

```
  ✓  1 Postgres accepts a connection: Postgres 16.16 on 127.0.0.1:5433
  ✗  6 Model router answers a real prompt: fast lane (ollama qwen3:4b-instrukt): Client error '404 Not Found' …
         fix: ollama pull qwen3:4b-instrukt   (or pick an installed model in Admin → Model Router)
  – 14 Professor throughput floor: needs check 6 to pass
```

`✓` passed, `✗` failed (its `fix:` line says what to do), `–` skipped (the reason is on the line; often "needs check N", which means fix check N first). Fix the **first** failure, then run the health check again. The exit code is the number of failed checks, and `./verify.sh --json` prints the same as JSON. The health check changes nothing on your install, so you can run it whenever you like.

Commands in the fixes depend on how PATH was installed. They are printed for your install; for reference:

| | Desktop (`local`) | Server (`server-ip`, `server-domain`) | Developer checkout |
|---|---|---|---|
| start | `systemctl --user start aivu` | `sudo systemctl start aivu-db aivu-backend aivu-frontend` | `./deploy.sh up` |
| restart | `systemctl --user restart aivu` | `sudo systemctl restart aivu-backend aivu-frontend` | `./deploy.sh restart` |
| logs | `journalctl --user -u aivu -e` | `sudo journalctl -u aivu-backend -e` | `./deploy.sh logs` |

After changing `.env`, restart PATH: the running services read it only when they start.

## The checks

Each section below gives what the failed line says, the usual causes and the fix. The fixes were checked by breaking each cause on purpose (Phase 10 drills).

### 1 Postgres accepts a connection
- **"nothing accepts connections on 127.0.0.1:PORT"**: the database container is not running. Start PATH (table above; on a server `sudo systemctl start aivu-db`). If it will not start, `docker logs path-db` (or the `DB_CONTAINER` name in `.env`) says why.
- **"Postgres refused the password in .env"**: `.env` was replaced or edited. The database keeps the password it was created with: put that one back in `POSTGRES_PASSWORD` and `DATABASE_URL` (from a backup of `.env`).
- **"port N answers, but not as PATH's Postgres"**: another program has the port. `ss -ltnp 'sport = :N'` names it; stop it, or reinstall on other ports with `bash install.sh --port-base=8210`.

### 2 Schema matches the models
- **"missing column …" / "database is at revision X, code expects Y"**: PATH was updated but the backend has not restarted since; it migrates the database when it starts. Restart it, then run the health check again. If a problem stays after a restart, the backend log says which migration failed; restore the latest backup (`./manage.sh restore <bundle>`, see [`BACKUP.md`](BACKUP.md)) rather than editing tables by hand.

### 3 Backend answers /api/ping
- **"nothing answers"**: PATH is stopped or the backend crashed at start. Start PATH; if it stops again, the logs name the error (often a wrong value in `.env`).
- **"accepts the connection but does not answer (hung)"**: restart PATH.

### 4 Frontend serves HTML
- **"nothing answers"**: start PATH; read the logs if it stops again.
- **"accepts the connection but does not answer (hung)"**: restart PATH.
- **"answered HTTP 500"**: the built frontend is broken. `./deploy.sh build --force`, then restart.

### 5 Admin login
- **"there is no active admin account"**: `./manage.sh user create-admin you@example.com` (it asks for a password).
- **"signing in as … gave HTTP 401"**: wrong password, or the account is locked after failed attempts. `./manage.sh user reset-password EMAIL` for a forgotten password; a lock lifts by itself about 15 minutes after the failures stop ([ACCOUNTS.md](ACCOUNTS.md)).
- **"the backend refused a token"**: `JWT_SECRET` in `.env` changed but the backend still runs with the old one. Restart PATH (everyone signs in again).

### 6 Model router answers a real prompt · 18 Every router-resolved model is present
- **"is not installed in Ollama" / "404 Not Found"**: the model name is wrong or the model was removed. `ollama pull NAME`, or pick an installed model in **Admin → Model Router**.
- **"Ollama is not answering" / "Connection refused"**: Ollama is stopped or `OLLAMA_BASE_URL` in `.env` is wrong. Start Ollama (`systemctl start ollama`, or your desktop's Ollama service).
- **OpenRouter / OpenAI-compatible: "401" or "403"**: the key is wrong, expired or out of credit. Fix it in **Admin → Model Router** or `OPENROUTER_API_KEY` in `.env`, then restart.
- **"is not offered by the provider"**: the model was retired; pick another from the list in **Admin → Model Router**.
- **Bedrock**: the credentials or the IAM policy; **Admin → Model Router → Bedrock** prints the policy PATH needs.
- Skipped with **"no AI provider set up yet"**: you chose *Decide later* in the installer. Choose one in **Admin → Model Router**.

### 7 Embeddings have the expected dimension · 12 A document ingests and retrieves
- **"failed: 404"**: the embed model is not installed (`ollama pull nomic-embed-text`) or its name is wrong.
- **"returns N dimensions, the vector store expects M"**: the embed lane points at another model than the one your sources were stored with. Pick it again in **Admin → Model Router** (sources then move to the new model the first time they are searched).
- **"… is not writable by …"** (check 12): `chmod -R u+w backend/lancedb`; on a server the folder must belong to the service user: `sudo chown -R aivu: /opt/aivu/backend/lancedb`.
- **"retrieval ranked the wrong chunk first"**: the embed model gives poor vectors (for example a chat model chosen as the embed lane). Choose the tier's embed model.

### 8 Narration speaks · 11 A deck builds and plays offline
- **"Piper voice …: … is missing" / "does not match its pinned checksum"**: download and check it again: `cd backend && .venv/bin/python -m app.narration_setup voice` (needs the internet once; on a server run it as the `aivu` user).
- **"produced silence" / "only N s of audio"**: the voice file is damaged; the same command replaces it.
- **"the premium voice … is selected but has no key"**: every deck falls back to Piper. Add the key in **Admin → Narration**, or switch back to Piper.
- **"Chromium is missing"** (check 11): `PLAYWRIGHT_BROWSERS_PATH=0 backend/.venv/bin/playwright install chromium` (or `bash deps.sh`).
- **"N failed request(s)"** (check 11): the deck tried to load something from the network. Update PATH and report it.

### 9 ffmpeg and ffprobe present
Install ffmpeg: `sudo apt install ffmpeg`, `sudo dnf install ffmpeg-free` or `sudo pacman -S ffmpeg` (or `bash deps.sh`).

### 10 Disk headroom ≥ 2 GB
Free space on the disk named (`df -h PATH`): old exports in `backend/media/exports`, unused Ollama models (`ollama list`, `ollama rm NAME`), `docker system prune`.

### 13 Resolved config matches the choice
- **"X resolves to …, expected …"**: in **Admin → Model Router** a field that is set wins over `.env`; an empty field inherits `.env` (ADR-0023). Set the lane there, or clear it to use `.env`.
- **"you chose … in the installer but the … lane uses …"**: the lanes were changed after installing. If that was on purpose, nothing is wrong with PATH, but `bash install.sh --reconfigure` records the new choice.
- **"after a model_config write the fast lane still resolves to …"**: a defect in PATH; restart the backend and report it.

### 14 Professor throughput floor
**"N tok/s … (floor F)"** with less than 100% in GPU memory: the model runs on the CPU, so lessons take minutes. `nvidia-smi` should list `ollama`, and `ollama ps` should say `100% GPU`. Install Ollama's GPU build (Arch: `ollama-cuda`; elsewhere Ollama's own installer), close other programs using the GPU, or choose a smaller tier in **Admin → Model Router**.

### 15 Registration closed, protected routes 401
- **"registration is open"**: anyone who finds the address can make an account. Set `ALLOW_OPEN_REGISTRATION=false` in `.env`, restart, and invite people with `./manage.sh invite create`.
- **"… answered 200, not 401"** or **"registration without a valid invite was accepted"**: an access check is missing; update PATH and report it (SECURITY.md).
- **"a deck file without the viewing cookie answered 200"** (servers): set `MEDIA_AUTH_REQUIRED=true` in `.env` and restart, or run `./manage.sh exposure`.

### 16 Only 22/80/443 reachable from outside (servers)
- **"Docker publishes on every address: …"**: Docker's published ports bypass the ufw firewall. Publish on loopback only (`"127.0.0.1:PORT:PORT"` in `docker-compose.yml`, or `docker run -p 127.0.0.1:PORT:PORT`), then recreate the container (`sudo systemctl restart aivu-db` for PATH's database).
- **"listening on all addresses besides SSH/80/443"**: `sudo ss -ltnp` names the program; bind it to `127.0.0.1`. Only Caddy may listen publicly.
- **"the ufw firewall is not active"**: `sudo ufw enable` (the installer's rules allow SSH, 80 and 443).
- From another computer, `./verify.sh --remote https://your.host` scans every port and checks the HTTPS origin and the health answer; it needs only bash and curl there, and the scan takes one to five minutes depending on that computer (it never runs more processes than the machine allows).

### 17 Origin coherence (API, cookie, deck hand-off)
Decks that open blank or ask you to sign in again usually fail here.
- **"FRONTEND_ORIGIN=… (your answers give …)"** or **"MEDIA_COOKIE_SECURE=… but PATH is served over …"**: `.env` and the way PATH is reached disagree. `./manage.sh exposure` rewrites them together (and Caddy).
- **"…/api/ping answered 404"**: the API is not on the page's address. Servers: `./manage.sh exposure` rewrites Caddy; desktop: restart PATH.

### 19 SSRF guard fails closed
**"the guard allowed …"**: `backend/app/net_fetch.py`, which stops PATH from fetching private addresses such as cloud credentials, was changed. Restore it (`git diff backend/app/net_fetch.py`, `git checkout backend/app/net_fetch.py`) and update PATH.

### 20 Anonymous health leaks nothing; no /docs on servers
- **"anonymous /api/health shows …"**: update PATH; anonymous callers must learn reachability only.
- **"/docs answers on a server install"**: set `ENABLE_API_DOCS=false` in `.env` and restart.

## When the installer stops

When a step fails, the installer prints what exactly went wrong, then a **Why** and a **Fix** line, and offers **retry**, **skip** or **abort**. Fix the cause in another terminal and choose retry. Abort (or Ctrl-C) is safe: your answers and finished steps are saved in `install.state.json`, and running `bash install.sh` again continues at the failed step. A skipped step is listed at the end with the command that runs it later (for example `bash install.sh --steps=ai`).

The Why and Fix lines come from [`install/FAILURES.md`](../../install/FAILURES.md); each key there has a section below. The step names are `deps` (system packages and PATH's own), `ai`, `narration`, `services` (start PATH), `exposure` (HTTPS and firewall, servers only), `admin`, `demo` and `verify` (this health check).

### network
*A download or a connection to the internet failed.*
- Check the machine is online: `curl -I https://github.com`. Behind a proxy, export `https_proxy` (and `HTTPS_PROXY`) before running the installer; apt, dnf, Docker and npm each have their own proxy settings too.
- A corporate firewall must allow HTTPS to github.com, download.docker.com, deb.nodesource.com (Ubuntu, Debian), pypi.org and files.pythonhosted.org, registry.npmjs.org, huggingface.co (the voice), ollama.com and registry.ollama.ai (local models), and openrouter.ai or your AI provider.
- Mirrors fail now and then: retry after a minute.

### permission
*The installer needed administrator rights (sudo) and did not get them.*
- Run it as a user who can use `sudo` (check with `sudo -v`), from a terminal so sudo can ask for your password. It never needs to run as root, though root works too.
- `sudo: a terminal is required` means it was started without a terminal (from a script or cron): use `--yes` with a user who has passwordless sudo, or run it in a terminal.
- On a server, `/opt/aivu` must belong to you before you clone into it: `sudo chown "$USER": /opt/aivu`.

### location
*PATH is in a folder that its service user cannot read.* The step's line says `the service user aivu cannot read <folder>`.

A server install (answer 1 or 2) runs PATH as the system user `aivu`, and Ubuntu 21.04 and newer make home folders private (mode 0750), so `aivu` cannot open a clone in `~/aivu`. Since Phase 16g the installer catches this right after question 1 and offers to move PATH; you see this failure only if the folder changed after that (its permissions were tightened, say). Trying again cannot help, so the installer offers only skip or abort.

- Move PATH and continue: from the PATH folder, run `bash install.sh --move-to=/opt/aivu`. Your answers, `.env` and data come along, and the old folder is kept ([INSTALL.md](INSTALL.md#if-you-cloned-path-somewhere-else)).
- Or keep PATH where it is as an **Only this computer** install: `bash install.sh --reconfigure` and answer 3.

### "the service user aivu cannot read /home/… (a folder inside a home directory?); install PATH in /opt/aivu"
This is the same problem as [location](#location), as installers before Phase 16g reported it: in step 4, after the slow steps, with a Fix line about `sudo` that did not apply and a retry that failed the same way every time. Get the new version and run it again from the same folder; it offers to move PATH and continues from where it stopped:

```bash
cd ~/aivu
git pull
bash install.sh
```

That run gives the data folders the old installer had handed to `aivu` back to you, so you can keep or delete `~/aivu` freely. If you would rather do that by hand (or moved PATH yourself):

```bash
sudo chown -R "$USER": ~/aivu/backend/media ~/aivu/backend/uploads ~/aivu/backend/lancedb ~/aivu/backend/voices ~/aivu/backend/models
```

### package
*A required program is missing and could not be installed.*
- The detail line names the package. Install it yourself (`sudo apt install NAME`, `sudo dnf install NAME`, `sudo pacman -S NAME`), then retry.
- Ubuntu/Debian: `sudo apt update` first, and make sure `universe` is enabled on Ubuntu (`sudo add-apt-repository universe`).
- Arch: `sudo pacman -Syu` first if the package database is old (a 404 from a mirror means exactly that).
- An unsupported system (not Ubuntu, Debian, Fedora or Arch) stops here; see [INSTALL](INSTALL.md#macos-and-windows-wsl2-best-effort).

### port
*Another program is already using a port PATH needs.*
- PATH needs 8110 (backend), 8111 (frontend) and 5433 (database) on `127.0.0.1`, and on servers 80 and 443. `sudo ss -ltnp 'sport = :8111'` names the program holding one.
- Stop that program, or install on other ports: `bash install.sh --port-base=8210` uses 8210 and 8211. If the database port 5433 is the one taken, set `DB_PORT=5443` (any free port) in `.env`, which the failed attempt has created, and retry.
- On a server, another web server (Apache, nginx) on 80/443 must be stopped or removed: Caddy is PATH's way in.

### docker-group
*Docker is installed, but your user cannot use it yet.*
- `sudo usermod -aG docker $USER`, then retry. The installer uses the new group at once, so you do not need to log out, but other terminals you already have open do until you log in again.
- `docker info` showing "permission denied … docker.sock" in a fresh terminal means the same.

### disk
*There is not enough free disk space to continue.*
- `df -h .` shows what is free where PATH lives. PATH needs about 4 GB, plus the models for local AI (4 to 21 GB, in Ollama's folder, usually `/usr/share/ollama` or `~/.ollama`).
- Free space: `docker system prune` (unused images), `sudo apt clean` / `sudo dnf clean all` / `sudo pacman -Sc`, `ollama rm MODEL` for models you do not use.

### gpu-driver
*An NVIDIA GPU was found, but its driver is not working.*
- `nvidia-smi` must list the GPU. If it says "command not found" or "couldn't communicate with the NVIDIA driver", install your distribution's NVIDIA driver (Ubuntu: `sudo ubuntu-drivers install`; Fedora: RPM Fusion's `akmod-nvidia`; Arch: `nvidia` or `nvidia-open`) and reboot.
- Secure Boot can block the driver: enrol its key, or turn Secure Boot off.
- Or answer yes to continue on the CPU (slow), or choose a hosted AI instead.

### provider-auth
*The AI or voice provider refused the key or account details.*
- Paste the key again: no spaces or line breaks, the whole key. OpenRouter keys start with `sk-or-`.
- The account needs credit (OpenRouter: openrouter.ai → Credits) or access to the chosen model (Bedrock: the model must be enabled for your account in that region, and the identity needs the [IAM policy](../../SECURITY.md#aws-bedrock-iam-policy)).
- An OpenAI-compatible server: check the address ends in `/v1` and the server is running.
- Or choose *Decide later* and set it in **Admin → Model Router**, which shows the provider's own error.

### verify
*A step finished, but checking its result failed.*
- For the last step (the health check), each failed check printed its fix: [the checks](#the-checks) above explain each. Fix it, then `./manage.sh health`; once it is clean, retry the step or run `bash install.sh` again.
- For another step, the detail line says what did not check out (for example "the backend did not become healthy"): the logs (`journalctl --user -u aivu -e`, or `sudo journalctl -u aivu-backend -e` on a server) say why.

### unknown
*Something unexpected went wrong.*
- Retry once. If it fails again, run `./manage.sh health` and look at the logs, then open an issue with both ([Still stuck](#still-stuck)).

## Common problems

### The page does not open
- **On this computer:** is PATH running? `systemctl --user status aivu` (or `./manage.sh`). Start it with `systemctl --user start aivu`. The address is `http://localhost:8111` (another port if you used `--port-base`).
- **On a server:** use `https://` and the address the installer printed. `sudo systemctl status caddy aivu-backend aivu-frontend` shows what runs. A cloud provider's firewall must allow 80 and 443 too.
- **It starts, then stops a few seconds later, and the log shows `ModuleNotFoundError`:** the Python packages are older than the code (an update added one). `./deploy.sh serve` installs changed packages itself when it starts; if that fails (no network, `uv` not on the service's PATH), run `./deploy.sh sync` or `./deps.sh app`, then start PATH again.
- **`systemctl --user status aivu` says `failed (Result: timeout)` after a stop:** PATH was stopped while a slide deck or lesson compile was running, and the stop ran out of time. Since 2026-12-24 the backend gives up on an unfinished build after 30 seconds, so this should not happen; on an older install, `systemctl --user reset-failed aivu`, then start PATH again (OCC shows the card as Distressed until then). Rebuild the deck that was interrupted.
- **From another machine to an "Only this computer" install:** that is by design: it is not reachable from anywhere else. Change it with `./manage.sh exposure`.

### The browser warns about the certificate
- **IP address install:** expected once per browser, because Caddy signs the certificate itself. Accept it. Use a domain to avoid it.
- **Domain install:** the Let's Encrypt certificate may not be ready. `sudo journalctl -u caddy -e` shows why. Usually the domain does not point at this server yet (`getent hosts your.domain`), or port 80 is blocked in front of it. Caddy retries by itself.

### I forgot the admin password, or lost my authenticator
In the PATH folder, as the user who installed PATH and with PATH running: `./manage.sh user reset-password EMAIL` prints a one-time link (valid 1 hour) to set a new password. `./manage.sh user list` shows the admin's email. `./manage.sh user clear-mfa EMAIL` removes two-factor sign-in. If no admin is left at all, use `./manage.sh user create-admin EMAIL` (password on stdin). Step by step in [Passwords and account recovery](ACCOUNTS.md).

### "Too many attempts" when signing in
After 10 failed sign-ins for one account in 15 minutes, the account is locked. The lock lifts by itself about 15 minutes after the failed attempts stop. **Resetting the password does not lift it**, and neither does restarting PATH ([details](ACCOUNTS.md#too-many-attempts)).

### Answers are slow
- **Local models:** check 14 of the health check says whether the model runs on the GPU. The first answer after a pause loads the model (several seconds). On an 8 GB GPU the Professor and fast models take turns in memory, so switching between the Tutor and tests adds a few seconds. A hosted provider (OpenRouter) is faster on most hardware.
- **Building a course or compiling lessons** takes minutes on any provider: it runs in the background, so keep working.

### "Weekly budget reached"
The account used its weekly AI budget for that kind of work (for example two curriculum builds). It resets on Monday (UTC), or an admin raises it in **Admin → Users** ([user guide](USER-GUIDE.md#budgets-and-quotas)).

### A deck plays without sound, or asks me to sign in
- No sound: check the browser tab is not muted, then check 8 (narration) of the health check.
- Asked to sign in, or a blank deck on a server: check 17 (origin coherence); `./manage.sh exposure` sets the address, the cookie and Caddy together. This often follows a change of address (IP to domain) made by hand.

### Export Video fails with "exit status 8"
ffmpeg 9 removed an option older PATH versions used, so every export failed (fixed 2026-12-24). Update PATH (`./manage.sh update`) or restart it after pulling. If an export still fails, the message now ends with ffmpeg's own reason; `ffmpeg -version` tells you which ffmpeg PATH is using.

A slide with no narration ("13 slides but 12 narration segments") no longer stops an export: since 2026-12-24 it stays on screen for 4 seconds of silence. Deleting and rebuilding presentations is not needed for that.

### Research or URL ingestion fails
PATH refuses addresses on private networks and cloud metadata addresses on purpose (the SSRF guard). Public pages that block automated readers or need a sign-in cannot be fetched: download the page or PDF and upload it instead.

### My decks have no pictures
Pictures are optional: a deck builds without them whenever they cannot be found, and keeps its text layouts. About a third of the slides should carry one. If none do:
- **Turned off?** `LESSON_IMAGES_ENABLED=false` in `.env` disables pictures (restart PATH after changing `.env`).
- **No internet from the server?** Building a deck contacts `commons.wikimedia.org`, `upload.wikimedia.org`, `thumb.wikimedia.org` and `api.openverse.org`. A proxy or firewall that blocks them gives decks without pictures; the log says "image source … skipped for the rest of this build" once per build.
- **Rate limits.** Openverse allows only 10 anonymous searches a day, so PATH searches Wikimedia Commons first. For heavy use, register for free Openverse API credentials and set `OPENVERSE_CLIENT_ID` and `OPENVERSE_CLIENT_SECRET` in `.env`. A refused source is remembered until it allows searches again.
- **Nothing fitting.** For each slide the AI may judge that no candidate fits; the slide then stays text-only. This is deliberate: no picture is better than a wrong one.
- Existing decks keep the pictures they were built with. **Rebuild** a deck to get new ones; repeated searches come from a 7-day cache.

### "(trapped) error reading bcrypt version" and a traceback
Printed by `./manage.sh user …` and at backend start: the password library (passlib) reading the version of the newer `bcrypt` it uses. It is harmless; the command's last line says whether it worked ("Created administrator …").

### I changed `.env` and nothing happened
Restart PATH: the services read `.env` only when they start (`systemctl --user restart aivu`, or `sudo systemctl restart aivu-backend aivu-frontend` on a server). Changes to how PATH is reached need `./manage.sh exposure`, not a hand edit.

## Platform notes

- **Ubuntu 22.04 / 24.04, Debian 12:** Docker and Node come from their vendors' repositories, whose signing keys are checked against fingerprints pinned in `deps.sh`. A "fingerprint mismatch" means a vendor rotated its key: report it instead of working around it. Debian needs `iptables` for Docker; the installer installs it.
- **Fedora:** if Docker has no build for a brand-new release yet, the installer uses Fedora's `moby-engine`. Fedora's Node must be 22 or newer.
- **Arch, Omarchy:** run `sudo pacman -Syu` before installing if the system has not been updated recently. With local models, the installer installs `ollama-cuda` when an NVIDIA driver is present. An Ollama you run yourself is reused, and the installer never changes its settings.
- **Running PATH after you log out (this computer):** a user service stops at logout. `sudo loginctl enable-linger $USER` keeps it running, together with `--start-at-login`.
- **Servers behind NAT or a cloud firewall:** open 80 and 443 there; ufw on the server is already set.
- **WSL2 and macOS:** not supported. See [INSTALL](INSTALL.md#macos-and-windows-wsl2-best-effort) for the best-effort steps. On WSL2, systemd must be on, or the services do not start.

## The demo course

- **"N of 4 sources are not embedded yet"** after `./manage.sh demo install` or the installer's `demo` step: no embedding model was reachable (a "Decide later" install, or Ollama not running). The lessons, deck and test work anyway; only the AI tutor cannot cite the demo yet. Set up AI (Admin → Model Router, or the bar at the top of the page), then run `./manage.sh demo install` again.
- **"the demo deck could not be built"**: the deck is narrated with Piper on this machine. Check 8 and 9 of `./manage.sh health` (Piper voice, ffmpeg) say what is missing; fix that and run `./manage.sh demo install` again. "No space left on device" means free disk space first.
- **"there is no admin account yet"**: create one (`./manage.sh user create-admin you@example.com`, password on stdin), or give the course to another account with `--email`.
- **On a server, "Run this as the user who installed PATH"**: `./manage.sh demo` reads `.env` and then runs as the service user `aivu`, so run it as the admin who installed PATH (it uses `sudo`).
- `./manage.sh demo remove` takes the demo away completely; other courses and accounts are not touched.

## Still stuck

Run `./verify.sh --json > health.json` and `./deploy.sh logs` (or the logs command for your install), and open an issue with both (CONTRIBUTING.md). The health output carries no keys or passwords, but it can name your host, ports, models and (Bedrock) cloud account: remove what you consider private first.
