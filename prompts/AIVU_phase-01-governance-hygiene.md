# AIVU Phase 01: Repository governance gap-fill and hygiene

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 00 · **Branch:** `phase-01-governance-hygiene` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §10.1 A5/A7, §10.3 S3/S10, §10.4; `docs/history/DEPLOYMENT_PLAN.md` §2 (repo residue) and §9 Phase 12 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 00. Owner questions: None.

## Goal
The repository is safe and legally ready to be read by a stranger: an AGPL-3.0-or-later licence with correct third-party notices, the standard community files, a secret scan that blocks commits, and none of the owner-specific residue from the old development host. README gets an honest interim rewrite (the full rewrite is Phase 15).

## Tasks
1. `LICENSE`: the verbatim AGPL-3.0 text (fetch from gnu.org, do not retype); `NOTICE` with copyright `Copyright (C) <year> Nick Antonizick and PATH contributors` (ask Nick if he wants a different holder line) and the AGPL network-use note.
2. `THIRD_PARTY_NOTICES.md`: licence audit of every direct dependency in `backend/requirements.txt` and `frontend/package.json` (read licences from installed metadata, `pip-licenses`/`license-checker` run once, not added as deps). Call out piper-tts (GPL-3.0-or-later), fpdf2 (LGPL-3.0), psycopg2 (LGPL with exceptions), the Piper voice model licences, XTTS-v2 weights (Coqui Public Model License, non-commercial, never vendored), Playwright's Chromium.
3. `CONTRIBUTING.md` (dev setup with `./setup`, `/phase` workflow pointer, Conventional Commits, DCO-style sign-off optional), `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1, contact = a placeholder Nick fills; ask), `CHANGELOG.md` (Keep a Changelog; `[Unreleased]` with the work since 2026-12-22 and a summary of pre-plan history), `.editorconfig`.
4. `.github/`: issue templates (bug, install problem with `preflight.sh` output, feature), PR template, `dependabot.yml` (pip, npm, github-actions, docker; weekly). CI itself is Phase 02.
5. Secret scanning: a `.pre-commit-config.yaml` with gitleaks (and trailing-whitespace/end-of-file basics); run `gitleaks detect` over the **full git history** and report findings to Nick before anything else if a real secret is found (do not rewrite history without his confirmation).
6. Remove owner-specific residue after grepping for imports/references: `.lucentrc`, `fix-login.sh`, `backend/verify_phase{2,3,4,5}.py`, `backend/MIGRATION_TEST_ACTIONS.md`, `backend/build_debug.py` (check `app/` imports it first; if used, keep and rename), `backend/backfill_ascii_diagrams.snapshot*.json` (data snapshots from the old host), stray screenshots like `pathsq.jpg` if unreferenced. Update code comments that cite `DEPLOYMENT_PLAN.md`/`LESSON_MEDIA_PLAN.md` to `docs/history/…`. Remove `idea/PORTS.md` / `idea/project-health.sh` / `/home/nick/dev` references everywhere outside `docs/history/`.
7. `.gitignore` / `.dockerignore`: add `.env.*` (keep `.env.example`), `install.state.json`, `backups/`, Playwright browsers inside the venv, `*.apkg`, Incus artefacts; check the backend Docker context excludes `.venv`, `voices/`, `media/`, `uploads/`, `lancedb/`.
8. `README.md` interim rewrite: what PATH is, status (pre-1.0, installer in progress), the current manual quick-start (`./setup`, `.env`, `./deploy.sh`) with generic paths, the configurable port block, a link to the plan. Remove the Lucent/`/home/nick` text and the false claim that the first UI registration becomes admin.
9. `SECURITY.md`: keep its content, add a reporting address placeholder (ask Nick: private email or GitHub private vulnerability reporting) and the supported-versions table (pre-1.0: main only).
10. `docs/AIVU_ARCHITECTURE.md`: skeleton from spec §3-4 (components, data flow, ports, provider layer, embedding spaces), to be kept in sync by later phases.

## Out of scope
CI workflows and test framework (Phase 02); the full README/INSTALL rewrite (Phase 15); any code behaviour change.

## Tests
`gitleaks detect` clean (or findings reported); `pre-commit run --all-files` passes; the existing test commands still pass with the same pre-existing failures (removing files must not break imports: `cd backend && .venv/bin/python -c 'import app.main'`).

## Acceptance criteria
- All files in spec §10.4 exist except CI (Phase 02).
- `grep -rIn 'home/nick\|lucent\|idea/PORTS' --exclude-dir=docs/history --exclude-dir=node_modules --exclude-dir=.venv .` finds only deliberate `# lucent:` simplification markers and the CLAUDE.md note.
- THIRD_PARTY_NOTICES lists every direct dependency with its licence, and every licence is AGPL-compatible or explicitly isolated (XTTS weights).

## Phase-specific docs
LICENSE, NOTICE, THIRD_PARTY_NOTICES.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md, CHANGELOG.md, SECURITY.md, README.md, docs/AIVU_ARCHITECTURE.md, .github/. Then the standard close-out checklist.
