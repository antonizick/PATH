# AIVU Phase 12: Backup, scheduled backups, restore, update, uninstall

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 03, Phase 09 · **Branch:** `phase-12-backup-update-uninstall` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §10.1 A2 (scheduled backups), §10.2 R10, §10.3 S9; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 11 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phases 03 and 09. Owner questions: None.

> **From Phase 03:** the backend migrates itself at start (`app/migrate.py`: upgrade, or adopt a pre-Alembic database; it stops with a list of differences rather than guess). "Migrate" in update = start the new backend (or call `init_db()`) after the backup, then `python -m app.schema_check`. `docs/guides/UPGRADING.md` is a draft of the manual steps (backup with `pg_dump -Fc`, restore with `pg_restore --clean --if-exists`), including the WSL alpha section; turn it into `./manage.sh update`.

> **From Phase 09 (2026-12-22 17:46 CST, ADR-0030):** what uninstall must undo: `local` = `~/.config/systemd/user/aivu.service` (and its enable link); servers = `/etc/systemd/system/aivu-{db,backend,frontend}.service`, the system user `aivu` (home `/var/lib/aivu`), `/etc/caddy/Caddyfile` when it carries the `# Managed by PATH's installer` line (restore `Caddyfile.before-aivu` if present; disable Caddy only if PATH enabled it), and the ufw rules commented `PATH: …` (leave ufw itself enabled unless the owner says otherwise; never drop the SSH rule). Container and volume names come from `DB_CONTAINER` / `DB_VOLUME` in `.env`. Update must stop and start through `./deploy.sh stop|up` (systemd), and rebuild the frontend with `./deploy.sh build` (it also runs inside `deploy.sh serve`). Backup timers can reuse the units' `EnvironmentFile=` pattern; the data dirs the service user writes are `backend/media`, `uploads`, `lancedb`, `voices`, `models`.

## Goal
The owner's data survives: backups are automatic and restorable onto a fresh box, updates back up first and migrate safely, and uninstall never deletes curricula without an explicit, separate confirmation.

## Tasks
1. `./manage.sh backup`: `pg_dump -Fc`, tars of media/uploads/lancedb, `meta.json` (checksums, PATH version, Alembic revision, active embed space `(provider, model, dim)`), retention setting; give the existing `Backup` model meaning (list in Admin).
2. Scheduled backups: systemd timer (system on servers, `--user` on local), default weekly, configurable in `.env` and visible in Admin.
3. `./manage.sh restore <bundle>`: refuses a populated DB unless confirmed; restores the embed-space metadata; runs `alembic upgrade head` after.
4. Update: `install.sh` on an existing install detects it, backs up, `git pull` to the tracked tag/branch, reinstalls changed deps, migrates, restarts, runs verify.
5. Uninstall: stops and removes units, containers and venv; asks separately (typing `DELETE`) before removing the DB volume and data paths; prints exactly what it will delete.

**Carried from Phase 05 (2026-12-22 15:24 CST):** `install.sh --uninstall` currently prints "not built yet" and exits 2 (`main` in `install.sh`); wire it to your uninstall. An existing `install.state.json` means "resume" today (`describe_resume`); the update path (task 4) must tell a finished install (no step left to do) from an unfinished one. State format: ADR-0021.
**Carried from Phase 10 (2026-12-22 19:26 CST, ADR-0031):** "runs verify" = `bash verify.sh` from the install folder as the installing user (exit code = failed checks; `--json` for a machine-readable result; `AIVU_VERIFY_ADMIN_PASSWORD` in the environment, never argv, for a real sign-in). It never changes data, so update can run it before and after. On a server the installing user cannot write `backend/lancedb` (owned by `aivu`); check 12 then uses a scratch store and checks the owner, so a restore must give the data dirs back to `aivu` or check 12 fails with `sudo chown -R aivu: …`. `scripts/incus-services.sh` shows how to run the suite in a VM (`verify_in`) and off-box (`verify_remote`).
## Out of scope
Cloud/object storage backups (deferred).

## Tests
Backup on one Incus instance → restore on a fresh one → verify suite green incl. checks 11 and 12; update from the previous tag; uninstall keeps data when declined.

## Acceptance criteria
- Cross-instance restore passes verify.
- Uninstall cannot delete data without typing DELETE.
- Update takes a backup first (log shows it).

## Phase-specific docs
docs/guides/UPGRADING.md, docs/guides/BACKUP.md (or a section), CHANGELOG. Then the standard close-out checklist.

> **From Phase 11 (2026-12-22 22:53 CST, ADR-0032):** on a server the data directories (`backend/media`, `backend/lancedb`, …) belong to the service user `aivu`, which **cannot read `.env`** (mode 600; systemd reads it as root). A `manage.sh` command that writes data as `aivu` must pass the settings through the environment and set `AIVU_ENV_FILE=/dev/null`: see `cmd_demo` in `manage.sh` and `demo_py` in `install/lib/steps.sh` (values read with `env_get`, never argv; `HOME` set to the service user's). The demo course (`./manage.sh demo install|remove`) is ordinary data (a curriculum, its deck under `media/decks/<id>/`, its vectors), so backups include it and nothing special is needed; uninstall needs no demo step.
