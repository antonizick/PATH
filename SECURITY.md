# Security

This page says how a PATH install is protected, what it deliberately does not do yet, and how to report a problem. It is written for the person who installs and runs PATH. Each rule carries the label of the security baseline it implements (S1 to S10, [spec §10.3](docs/AIVU_SPECIFICATION.md#103-security-and-privacy-baseline-applies-to-every-phase)).

## Reporting a vulnerability

Please **do not open a public issue** for a security problem. Use GitHub's private vulnerability reporting: on the repository page choose **Security → Report a vulnerability**. Say what you found, how to reproduce it, and the version or commit (`git -C /opt/aivu describe --tags --always`). You should get an acknowledgement within a few days. This is a volunteer project, and there is no bug bounty.

| Version | Supported |
|---|---|
| the latest release, and `main` | yes |
| anything older | no: update with `./manage.sh update` |

## The short version

- An internet-facing PATH is a **metered AI endpoint** (someone who gets in can spend your AI budget) plus a **store of private material**. The defences follow from that.
- **One door.** On a server, Caddy on ports 80 and 443 is the only thing that listens on the network. Everything else listens on `127.0.0.1` only. On your own computer nothing listens on the network at all.
- **No default passwords.** The installer generates or asks for every secret. Nobody can register without an invitation.
- **Your keys stay put.** API keys live in `.env` (owner-only) or the database, are never shown again after you enter them, and are never logged.
- **Nothing phones home.** No telemetry, analytics or update checks.
- **Check it any time:** `./manage.sh health` re-tests these rules on a running install without changing anything.

## Scope: a dedicated machine

The server profiles assume **a machine that runs PATH and nothing else**: they set a firewall, system services and ports 80/443 for the whole machine. Do not run a server install on a shared workstation. The firewall allows only SSH, 80 and 443, and would cut off anything else running there. Ask first: *if this setting is wrong, does anything outside PATH break?*

The **Only this computer** install changes nothing machine-wide except the packages it needs. It adds no firewall rules, system services or users, and does not change Ollama's settings. It is the right choice for a computer you also use for other things.

## What runs, and where it listens (S1)

| Service | Port (default) | Listens on | Notes |
|---|---|---|---|
| **Caddy** (servers only) | 80, 443 | all addresses | **The one public listener.** HTTPS with a Let's Encrypt certificate (domain) or one from Caddy's own authority (IP; never added to the system's trust store). Sends `/api` and `/media` to the backend and everything else to the frontend; HTTP redirects to HTTPS; HSTS. |
| PATH backend (FastAPI) | 8110 | `127.0.0.1` | The installer never changes `BIND_HOST`. |
| PATH frontend (SvelteKit) | 8111 | `127.0.0.1` | On your own computer it also forwards `/api` and `/media` to the backend, so the browser sees one origin without Caddy. |
| PostgreSQL 16 (Docker) | 5433 | `127.0.0.1` | Published as `127.0.0.1:5433:5432`; the password is generated at install time. |
| Ollama (local AI only) | 11434 | `127.0.0.1` | Servers: pinned by a systemd drop-in, `/etc/systemd/system/ollama.service.d/aivu-loopback.conf`, printed before it is written. Your own computer: never changed (it may be shared with other programs). |
| XTTS (optional, advanced) | 8300 | `127.0.0.1` | Only if you start the Compose `gpu` profile yourself; the installer never does. An XTTS you start by hand outside Compose is your own responsibility: bind it to `127.0.0.1`. |

**Why the bind, not the firewall, is the control.** Docker publishes ports by inserting rules *before* ufw's, so a container published on `0.0.0.0` is reachable from the network whatever ufw says. That is why every PATH container is published on `127.0.0.1`, and why ufw is a second layer, not the protection a service relies on. Any new service is born loopback-bound; never publish one on all addresses "to get it working".

**Firewall (servers only).** ufw denies incoming traffic except SSH (every port your SSH server is configured for or listens on, read before ufw is enabled, so you are not locked out), 80 and 443. Each rule carries a `PATH:` comment, and `./manage.sh uninstall` removes them.

**Verified.** In throwaway VMs, a scan of all 65,535 TCP ports from another machine finds exactly 22, 80 and 443 open on both server types, and only 22 on an Only-this-computer install (and nothing at all on a desktop without SSH). Check 16 of `./manage.sh health` repeats this audit on the box. From another computer, `./verify.sh --remote https://your.server` scans every port and checks HTTPS; it needs only bash and curl.

### By install type

| | Only this computer (`local`) | Server (`server-ip`, `server-domain`) |
|---|---|---|
| Services | user service `aivu.service` (runs `deploy.sh serve`), started at login only if you said yes | system services `aivu-db`, `aivu-backend`, `aivu-frontend`, plus `caddy` |
| Runs as | you | the service user `aivu`: no login shell, writes only `backend/media`, `uploads`, `lancedb`, `voices`, `models` |
| Reachable from the network | no | Caddy on 80/443 only |
| Firewall | unchanged | ufw: SSH, 80, 443 |
| Service hardening | – | `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=full`, `ProtectHome` |
| `.env` | 0600, yours | 0600, read by systemd as root (`EnvironmentFile=`); the frontend service gets none of it |
| API docs (`/docs`, `/redoc`, `/openapi.json`) | on (handy while developing) | off (`ENABLE_API_DOCS=false`) |
| Narrated decks (`/media/decks/…`) | unguessable links | sign-in required (a short-lived `HttpOnly`, `Secure` cookie limited to `/media/`) |

One function in the installer (`origin_env` in `install/lib/services.sh`) derives the origin, the cookie flags, media sign-in, the API docs switch and `LOCAL_MODE` from your answer to question 1, so they cannot disagree. `./manage.sh exposure` changes them together with Caddy.

## Accounts and sign-in

- **No default credentials (S2).** The first admin is created by the installer from your answer (its password reaches the database through stdin, never a command line or a file it keeps). The installer refuses passwords shorter than 12 characters, common or default ones, and ones made from the email. `JWT_SECRET` and the database password are generated. The backend refuses to create an admin from a blank password, and accepts `changeme` only with `LOCAL_MODE=true` (a developer checkout).
- **Closed registration (S6).** Nobody can create an account without an invitation: a single-use link that expires (`./manage.sh invite create [--hours N]`, or **Admin → Invites**). Check 15 fails if registration is open (`ALLOW_OPEN_REGISTRATION=true`).
- **Lockout.** 10 failed sign-ins for one account within 15 minutes lock that account for the rest of the window (a password reset does not lift it); 30 from one address within 15 minutes lock that address; 10 failed two-factor codes within 15 minutes lock the second step. Attempts are counted in the database, so a restart does not reset them.
- **Two-factor sign-in (MFA).** Any user can turn on TOTP codes (an authenticator app) in **Settings**. Admins can require it for all admins or for everyone in **Admin → Settings**; a user without it is then guided through setup at their next sign-in.
- **Sessions.** Signing in issues a token valid for 48 hours. A disabled or deleted account is refused at once, on its next request, and so is every token of an account whose email an admin changed (the token names the address).
- **Email changes.** Only an admin can change an account's email (**Admin → Users**, or `./manage.sh user change-email` on the server). Addresses are stored in lower case and must be unique; each change is logged with the old and new address and who made it. Failed sign-ins are counted per address, so a change also clears that account's lockout count.
- **Roles.** `admin` and `user`. Admin routes check the role on the server.

### Account recovery (the admin CLI)

There is no email in PATH v1, so recovery is a command run on the server by someone with shell access (step by step, for strangers: [docs/guides/ACCOUNTS.md](docs/guides/ACCOUNTS.md)):

| Problem | Command (in the PATH folder) |
|---|---|
| Forgotten password | `./manage.sh user reset-password EMAIL`: prints a one-time link to the reset page, valid for 1 hour. Send it to the person yourself. |
| Lost authenticator | `./manage.sh user clear-mfa EMAIL`: they sign in with the password and enrol again. |
| Locked out of every admin account | `./manage.sh user create-admin EMAIL` (password on stdin) |
| Someone must lose access now | `./manage.sh user disable EMAIL`, or `./manage.sh user delete EMAIL` (asks you to type the email; keeps their data) |
| Someone's email changed or was mistyped | `./manage.sh user change-email OLD NEW`: signs them out; everything else stays. |
| Who has access | `./manage.sh user list` |

Whoever can run these commands can take over any account, so shell access to the server is the real admin credential: protect SSH with keys.

## Secrets and keys (S3)

- **`.env`** holds the database password, `JWT_SECRET` and any keys given at install time. It is created with mode 0600, never committed (`.gitignore`, plus a gitleaks secret scan in pre-commit and CI), and **not included in backups**: keep your own private copy.
- **Provider keys** (OpenRouter, OpenAI-compatible, Bedrock, premium voices) entered in **Admin** are stored in the database; keys in `.env` are the fallback. In the admin API they are **write-only**: no response, activity-log entry or log line contains one, only a "key is set" flag. Provider error messages are cleaned of keys before they are shown or logged. Tests check responses, activity logs and captured logs.
- **The installer** asks for keys with the screen hidden, passes them to PATH's own code through an environment variable (never a command-line argument, so not in `ps` or shell history), and writes them only to `.env` and the database, never to `install.state.json`, its log or the screen.
- **Changing the OpenAI-compatible server** (preset or address) without entering a new key **forgets the stored key**, so an OpenRouter key is never sent to some other server.
- **The base URL** of an OpenAI-compatible server is an admin-only setting and is *not* passed through the SSRF guard below (the one stated exception in S4), so that a server on this machine or your LAN works. It must be `http` or `https`.
- **OpenRouter attribution.** Requests to OpenRouter carry headers naming the project (`HTTP-Referer: https://github.com/antonizick/aivu`, `X-OpenRouter-Title: PATH`), never the user or the install. Set `OPENROUTER_APP_URL=` and `OPENROUTER_APP_TITLE=` to empty values to send none.

### AWS Bedrock IAM policy

The identity PATH uses needs exactly this (chat, embeddings, the model picker, and the Polly narration fallback). Add a `Resource` list to restrict models or regions:

```json
{ "Version": "2012-10-17",
  "Statement": [
    { "Sid": "PathBedrockModels", "Effect": "Allow",
      "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:Converse",
                 "bedrock:ConverseStream", "bedrock:ListFoundationModels", "bedrock:ListInferenceProfiles"],
      "Resource": "*" },
    { "Sid": "PathNarrationFallback", "Effect": "Allow", "Action": "polly:SynthesizeSpeech", "Resource": "*" } ] }
```

Prefer an IAM role on the machine to an access key. `cd backend && .venv/bin/python -m scripts.installer_ai iam-policy` prints the same policy.

## Cost control (S5)

Every account has **weekly AI budgets** that are counted *before* any provider is called, so they apply to every provider, local or hosted. The defaults per user per week are: 2 curriculum builds, 2 slide-deck builds, 2 video builds, 10 test generations and 100 tutor or designer turns, plus 8 GB of storage. They reset every Monday (UTC). **Admin accounts are exempt** (an admin is taken to be the owner paying the bill), so a stolen admin account is not capped: give admin rights sparingly and require MFA for admins. An admin changes the defaults in **Admin → Budget Defaults** and gives one user more or less in **Admin → Users**. A user who reaches a limit gets a clear message; nothing is charged.

A **premium narration voice** has its own daily cap (US$2.00 by default, `PREMIUM_VOICE_DAILY_CAP_USD`), kept in its own ledger. Once an admin sets one up, any user who builds slide decks can choose it (ADR-0042), so the cap is the limit on that spend; a user names only the vendor, and the build accepts only a voice from the offered list. At the cap, or if the ledger cannot be read, Piper speaks instead and nothing more is spent. Set a spending limit on the provider's side too (OpenRouter and AWS both offer one): PATH's budgets count calls, not your provider's invoice.

## Outbound connections (S4, S7)

- **The SSRF guard.** Every fetch of an address a user supplies (URL ingestion, web research, deck imagery) goes through `backend/app/net_fetch.py`, which refuses private, loopback, link-local and cloud-metadata addresses (such as `169.254.169.254`), IPv6 equivalents and `file://`, re-checks the address actually connected to (against DNS rebinding) and every redirect. Check 19 tests these cases offline on every health check.
- **What PATH contacts, and when:** your AI provider (if hosted) when someone uses AI; a premium voice service only if an admin turns it on; web pages only when a user asks for research or adds a URL, and, when a slide deck is built, **Wikimedia Commons** (`commons.wikimedia.org`, `upload.wikimedia.org`, `thumb.wikimedia.org`) and **Openverse** (`api.openverse.org`) for the deck's pictures (on by default, failures harmless, `LESSON_IMAGES_ENABLED=false` turns it off). Image searches send only short scene queries such as "red fox" or "server rack", chosen by the AI from the slide; never lesson text, names or user data. Search answers are cached on the server for 7 days in `backend/media/.imagery-cache/` (not served: `/media` refuses dot-entries). Optional Openverse API credentials (`OPENVERSE_CLIENT_ID`/`OPENVERSE_CLIENT_SECRET`) are sent only to Openverse's token endpoint and never logged. OpenRouter's public model list is read when an admin opens the model picker (cached for 24 hours).
- **No telemetry (S7).** No analytics, crash reports or update pings. `./manage.sh update` contacts your git remote only when you run it.

## Web protections

- The backend sends security headers on its responses: a Content-Security-Policy (`default-src 'self'`, `frame-ancestors 'none'`, `object-src 'none'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, a Referrer-Policy, and HSTS (honoured by browsers only over HTTPS).
- `/media` responses ask search engines to keep out (`X-Robots-Tag: noindex, nofollow, noarchive`), may be cached only privately, and send no referrer.
- Anonymous `/api/health` reports reachability only, never provider details, model names or errors (check 20).
- Origin and Referer headers are checked as CSRF defence on cookie-authenticated routes only, never as access control. The API itself uses bearer tokens, which browsers do not send on their own.
- The built frontend's own form-CSRF check is off (`svelte.config.js`): PATH has no SvelteKit form actions or `+server` endpoints, every POST that reaches the frontend is an `/api` call forwarded to the backend, and the backend authenticates it. Revisit this if form actions are ever added.
- Imported curricula (JSON) are parsed strictly: unknown fields, oversized files and malformed values are refused before anything is written.

## Machine-wide changes (S8)

Firewall rules, system services, ports 80/443, the service user, files in `/etc` and package installs happen **only through the installer**, on a machine you chose, and **each is printed before it happens**: the plan marks those steps, and each command is shown before it runs. They are tested in throwaway VMs, never on a developer's shared workstation. `./manage.sh uninstall` reverses them: it removes the services, the backup timer, the Caddy configuration (restoring your earlier `Caddyfile.before-aivu`), PATH's ufw rules and the service user.

## Your data (S9)

- **Backups.** `./manage.sh backup` writes one bundle holding every user's data, including password hashes and any stored provider keys. Bundles and their folder are readable only by their owner (0600 / 0700) and are **not encrypted**: keep them on an encrypted disk, or encrypt them (`gpg -c`) before they leave the machine. They do not contain `.env`. A weekly backup is scheduled by the installer. **Admin → Backups** shows bundle names and sizes to admins and never reads the files.
- **Data-loss guards.** Restore and uninstall delete data only after you type the word `DELETE` (`--confirm=DELETE` in scripts; `--yes` alone never deletes data). An update takes a backup first. Restore refuses a damaged bundle (checksums) or one from a newer PATH.
- **Uploads and generated media** live in `backend/uploads` and `backend/media`, written by the service user only on servers.
- **Rotating the database password.** `POSTGRES_PASSWORD` only seeds a new, empty database; changing it later does not change the password of an existing one. To rotate it: `docker exec path-db psql -U path -d path -c "ALTER ROLE path WITH PASSWORD '<new>';"`, then put the new password in `.env` (`POSTGRES_PASSWORD` and inside `DATABASE_URL`) and restart PATH.
- **Rotating `JWT_SECRET`** (for example after a leak): put a new random value in `.env` (`openssl rand -hex 32`) and restart PATH. Everyone has to sign in again.

## Third parties and licences (S10)

Every dependency is AGPL-3.0-compatible and listed with its licence in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Python packages are installed from a hash-pinned lock file, and the uv binary, the narration voices and the vendor repository keys are checked against pinned SHA-256 sums or fingerprints. A mismatch stops the install; nothing is trusted silently.

A **premium voice** (off until an admin turns it on) sends the text of each narrated slide to OpenRouter or ElevenLabs. Every OpenRouter request demands a zero-data-retention route with data collection denied, and Piper speaks when no such route exists. A direct ElevenLabs account falls under ElevenLabs' own terms, which Admin → Narration states.

## Not done yet (known limits)

These are deliberate gaps in v1. Plan around them:

| Limit | What it means | What to do |
|---|---|---|
| **No email** (no SMTP) | No self-service "forgot password" and no invitation emails. A reset request made directly against the API writes its token to the backend log, readable only by whoever can read the server's logs. | Use `./manage.sh user reset-password` and send the link yourself; send invite links yourself. |
| **No token revocation** | A sign-in token stays valid for its 48 hours even after a password change. Disabling or deleting the account does end it at once. | Disable the account, or rotate `JWT_SECRET` (signs everyone out). |
| **Backups are not encrypted** | A stolen bundle exposes everything in it. | Encrypted disk, or `gpg -c` before copying elsewhere. |
| **Decks on your own computer** | On Only this computer, deck files are served at unguessable links without a sign-in check (nothing else can reach that port). | Use a server install to share PATH with others. |
| **Diagnostics name your setup** | The health check's output and the logs carry no keys or passwords, but can name the host, ports, models and an AWS account id. | Remove what you consider private before posting output in an issue. |
| **The fixed-window lockout** | An attacker can try just under the threshold once per 15-minute window. | Use long passwords and MFA (admins can require it). |

A full threat model and a review of these limits are part of the v1.0 hardening phase.
