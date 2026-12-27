# AIVU Phase 03: Alembic migrations and configuration correctness

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 02 · **Branch:** `phase-03-migrations-config` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §10.2 R3/R4, §10.3 S9; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 0 (item 2(b), item 4), §9 Phase 9 note on check 2 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 02. Owner questions: Owner question 1 is answered (2026-12-22 14:17 CST): the alpha build exists on a WSL instance on a Windows machine that is currently offline. Treat it as a real pre-Alembic install that will be upgraded later: adoption must never drop data, and you cannot test against it directly, so build the pre-Alembic fixture from older commits (the alpha predates `45eabf4`; also try the oldest commit whose schema differs) and document the upgrade steps for it in `docs/guides/UPGRADING.md` (draft).

## Goal
Schema changes become safe and checkable: Alembic owns the schema, existing databases (the live instance here, and any older install) are adopted without data loss, the `InFailedSqlTransaction` bug is gone, and the backend reads its configuration the same way no matter how it is started.

## Tasks
1. Add Alembic (`backend/alembic/`, `alembic.ini`), autogenerate a **baseline** revision from `SQLModel.metadata`, and review it by hand (types, indexes, unique constraints, server defaults).
2. Adoption logic at startup (`app/database.py` or a `migrate` entry point): empty DB → `upgrade head`; DB without `alembic_version` → run the legacy `migrations.py` column adds **once, each in its own transaction with `ADD COLUMN IF NOT EXISTS`**, compare the live schema to the baseline, `stamp` the baseline only if they match, otherwise stop with an actionable message listing the differences; DB with `alembic_version` → `upgrade head`. Then delete the old `migrations.py` calls.
3. `backend/app/schema_check.py`: compares live tables/columns to the models; used by verify check 2 (Phase 10) and by `./manage.sh health`.
4. Test the adoption on (a) a fresh DB, (b) a dump of a DB created by the pre-Alembic code (create it from `45eabf4` in a scratch volume), (c) a deliberately drifted DB. **Back up the live `path_pgdata` with `pg_dump` before pointing anything at it**, then adopt the live instance and confirm users/curricula counts are unchanged.
5. Config: `Settings` finds the repo-root `.env` explicitly (absolute path from the package location, overridable with `AIVU_ENV_FILE`), so `uvicorn` started by hand, by systemd or by `deploy.sh` reads the same values; keep env vars taking precedence over the file.
6. Close old Phase 0 item 2(b) and item 4's leftovers (read them in the history file): DB-vs-env precedence for every router field, with a test that writes a `model_config` row and checks the resolved config (feeds verify check 13).
7. Remove the remaining hardcoded port strings in user-facing text (e.g. `frontend/src/routes/learn/+page.svelte` 'port 8110').

## Out of scope
Backup/restore tooling (Phase 12); new features; provider work (Phase 04).

## Tests
Pytest for the three adoption scenarios and the precedence matrix; startup log of the live instance shows no migration warnings.

## Acceptance criteria
- Fresh install, pre-Alembic DB and drifted DB behave as specified (tests).
- The live instance was backed up, adopted, and still has the same row counts; its log has no `Migration warning`.
- `cd backend && .venv/bin/uvicorn app.main:app` without `deploy.sh` reads the repo `.env`.

## Phase-specific docs
docs/AIVU_ARCHITECTURE.md (migrations), CONTRIBUTING.md (how to add a revision), CHANGELOG, ADR (adoption rule). Then the standard close-out checklist.
