# AIVU Phase 09: Service lifecycle, built frontend, Caddy/TLS and exposure

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 03, Phase 06 · **Branch:** `phase-09-services-exposure` · **Gate:** review

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §5 profiles, §6, §10.2 R6/R7/R9, §10.3 S1/S8; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 8, §4.1, §6.3; ADR-0012, ADR-0013 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phases 03 and 06 (and 05's S-4 ADR). Owner questions: None.

## Goal
PATH survives reboots and is reachable exactly as the user chose: `local` installs run as user units on loopback; server installs run as system units behind one Caddy origin with Let's Encrypt (domain) or a self-signed certificate (IP), `ufw` as defence in depth, and `./manage.sh exposure` can switch later without breaking decks. The reference machine's live instance moves onto the installer-managed `local` path without data loss.

## Tasks
1. Built frontend: `npm run build` + `node build` for server profiles and the default `local` run (`deploy.sh serve --dev` keeps Vite hot reload); Caddy (or the Node server on `local`) proxies `/api` and `/media` so there is one origin.
2. Units: server = system units (`aivu-backend`, `aivu-frontend`, Postgres via compose, `EnvironmentFile=/opt/aivu/.env`, user `aivu`, logs to journal); local = `~/.config/systemd/user/aivu.service` running `deploy.sh serve` (not enabled at login unless the user says yes at install). PID files in `/tmp` are retired.
3. Caddy config generator for domain (Let's Encrypt; staging/Pebble CA in tests) and IP (internal CA, one-sentence browser-warning explanation); the origin triple (`PUBLIC_API_BASE`, `FRONTEND_ORIGIN`, `MEDIA_COOKIE_SECURE`) set from one function; backend/frontend loopback-bound behind it; `/docs` off on server profiles (old S-2 half).
4. `ufw` default-deny inbound + 22/80/443 on server profiles only, with the comment that Docker-published ports bypass it.
5. `./manage.sh exposure` re-runs Q1 and reconfigures Caddy, the origin triple and cookie flags together; existing deck links keep working (test).
6. Optional launcher helper (R9): `scripts/desktop-entry.sh` (a `.desktop` file) and `scripts/occ-card.sh` that writes a marked OCC block only when `occ` is installed (model it on YTPL2's `scripts/occ-card.sh`), never called by default.
7. Migrate the reference machine: back up `path_pgdata`, switch the OCC card to the installer's local-profile entry point if it changed, keep ports 8130/8131/5434 and the volume, verify healthy in OCC, update OSMods "PATH in OCC" and its README entry.

**Carried from Phase 01 (2026-12-22 14:37 CST):** `frontend/vite.config.ts` hardcodes `allowedHosts: ['.ts.net']`; replace it with a configured allowed-hosts setting (see also Phase 17).

**Carried from Phase 05 (2026-12-22 15:24 CST):** the `services`, `exposure` (server profiles only) and `admin` step stubs are yours; the admin account needs the database up, so `admin` runs after `services`. Step contract (ADR-0021, `install/lib/runner.sh`): replace the stub pair in `install/lib/steps.sh`; `_do` returns 0 done, 1 failed with `FAIL=<key from install/FAILURES.md>` and a one-line `FAIL_DETAIL`, never 4 once built; answers are in `ANSWERS[...]`; machine-wide actions are listed in `step_is_global`. Prove the step with a scenario in `install/tests/` where it helps. The admin password is in `ADMIN_PASSWORD` (memory only, never saved; generated under `--yes`), the email in `ANSWERS[admin_email]`, ports from `ANSWERS[port_base]` (backend N, frontend N+1). ADR-0020: backend and frontend run natively on every profile; Postgres is the only container. The compose `app` profile publishes `8110:8110` on all interfaces; bind it to `127.0.0.1` while you are in `docker-compose.yml` (S1).

**Carried from Phase 07 (2026-12-22 17:25 CST, ADR-0028):** the `ai` step runs *before* `services` and has already written the router settings (and any provider key) into `<app>/.env`, mode 0600, merging by key. Your `services` step must **merge into that `.env`, never recreate or truncate it** (keep every key you did not set). Once Postgres is up and migrated, run `cd backend && AIVU_ENV_FILE=<app>/.env .venv/bin/python -m scripts.installer_ai apply-db --env-file <app>/.env`, which copies the AI settings into the `model_config` row (exit 0 = written); `DATABASE_URL` must be in `.env` first, because the helper refuses to write the code-default database (port 5433). When the `ai` answer is `none` there is nothing to apply. `PATH_OLLAMA_UNIT` may already be in `.env` (a desktop's `--user` Ollama): keep it. Server profiles: the `ai` step already pinned Ollama to loopback with a drop-in; do not undo it, and verify check 16 should show `:11434` loopback-only.
**Carried from Phase 06 (2026-12-22 16:00 CST):** `deps.sh` leaves the app layer ready: `backend/.venv` (Python 3.12, hash-locked), `frontend/node_modules`, Chromium inside the venv and the Piper voice in `backend/voices/`, all owned by the user who ran the installer. `uv` lives in that user's `~/.local/bin`, so units must start the backend with `backend/.venv/bin/python` and never rely on `uv` or the installer user's PATH; a dedicated service user (system units) needs ownership or read access to those folders. Docker group membership was added for the installing user only. `install.state.json` `versions` records the tool versions.
**Carried from Phase 08 (2026-12-22 17:39 CST, ADR-0029):** like `ai`, the `narration` step has already merged its settings into `<app>/.env` (0600): `PIPER_VOICE`, `SPEECH_PROVIDER`, `PIPER_AUTO_DOWNLOAD` (`false` on server profiles: keep it) and, when a premium key was proved, `SPEECH_MODEL_*`, `SPEECH_VOICE_*` and `OPENROUTER_API_KEY`/`ELEVENLABS_API_KEY`. Keep them when you write `.env`. A bare `model_config` row inherits these (ADR-0023), so `apply-db` needs nothing for narration. The default Piper voice is now `en_GB-cori-medium`: when you migrate this laptop, the live instance (whose Speech lane is a bare row inheriting `.env`) switches to it on its next start, downloading and checksum-verifying it on first use (`PIPER_AUTO_DOWNLOAD` is true on `local`); download it first with `backend/.venv/bin/python -m app.narration_setup voice`. Server profiles need the chosen voice present before the service starts, and `backend/voices/` readable by the service user. Migration `0004` (premium voice columns and the ledger table `speech_spend`) runs at startup like the others.

## Out of scope
verify.sh (10); backup/update (12).

## Tests
Incus: domain profile against a Pebble ACME CA, IP profile, local profile; reboot each; off-instance port scan shows only 22/80/443 on server profiles; exposure switch domain → IP → domain with a deck still playing.

## Acceptance criteria
- Server profiles in Incus: HTTPS works, survives reboot, port scan 22/80/443 only, `/docs` 404.
- `manage.sh exposure` round-trip without manual edits or broken decks.
- The live laptop instance is installer-managed, healthy in OCC, same data (row counts), OSMods updated.

## Phase-specific docs
docs/guides/INSTALL.md (profiles, exposure), SECURITY.md (service inventory), docs/AIVU_ARCHITECTURE.md (deployment), OSMods note + README, CHANGELOG, ADRs. Then the standard close-out checklist.
