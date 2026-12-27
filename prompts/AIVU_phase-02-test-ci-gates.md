# AIVU Phase 02: Test harness, toolchain pinning and CI quality gates

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 01 · **Branch:** `phase-02-test-ci-gates` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §10.2 R5, §10.3; `docs/history/DEPLOYMENT_PLAN.md` §15.1 'Watch out' (pre-existing failures) and audit P1-10/P1-11 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 01. Owner questions: None.

## Goal
One command, `make check`, tells any contributor whether the tree is healthy, and GitHub Actions runs it on every push. The existing standalone `backend/test_*.py` scripts become a pytest suite without losing what they assert; known pre-existing failures are fixed or explicitly marked.

## Tasks
1. Move `backend/test_*.py` into `backend/tests/` and make them collectable by pytest (keep each script's assertions; add a `conftest.py` with a fake LLM provider fixture and a throwaway Postgres fixture using a unique database on the dev Postgres or `testcontainers`-free Docker run on a free port). Mark tests that need live models `@pytest.mark.live` and Playwright ones `@pytest.mark.browser`; default run excludes `live`.
2. `backend/requirements-dev.txt` (pytest, pytest-asyncio if needed, ruff, httpx test client deps); pin `piper-tts` exactly (it is `>=` today); add a `uv pip compile`-generated lock or hash-pinned `requirements.lock` and document how to update it.
3. Toolchain pinning: `.python-version` = 3.12; `backend/Dockerfile` to `python:3.12-slim` (ADR-0011); `frontend/.nvmrc` / `engines` = Node 22 LTS; add `@types/node` to fix the pre-existing `vite.config.ts` `process` error.
4. Fix or triage the pre-existing failures named in the Phase 00 log: `test_media_auth.py` 'admin must retain access' (diagnose; fix if the bug is real, else document), svelte-check's 28 a11y warnings (count them; leave the fixes to Phase 13 but stop new ones: `svelte-check --threshold error` in CI).
5. `Makefile` with `check` (ruff check + format check, pytest, shellcheck on `*.sh` and `setup`, `npm run check`, `npm run build`, gitleaks), `test`, `lint`, `fmt`. Make `ruff` pass with a sane config (format the code in a separate commit `style: ruff format` so the diff is reviewable).
6. `.github/workflows/ci.yml`: Postgres 16 service, Python 3.12 via uv, Node 22, `make check`; cache uv and npm; run on push and PR. Keep it under ~10 minutes.
7. Record a baseline: test counts, durations, and any test still skipped and why.

**Carried from Phase 01 (2026-12-22 14:37 CST):** with a scratch Postgres (own port, schema from `init_db()`), `backend/test_*.py` has 7 failures identical to `main` before Phase 01: `test_admin_recovery` (naive vs aware datetime, 500), `test_fast_model_name` (CLAUDE.md no longer names `qwen3-30b-a3b`), `test_lesson_media` (`fake_build_spec()` lacks `detail_level`), `test_media_rebuild` (`other` undefined), `test_phase1` (`vectorstore.EMBED_DIM` gone), `test_phase2a_loopback` (expects literal `127.0.0.1:5433:5432`, compose now uses `${DB_PORT}`), `test_tts` (xtts-down assertion). Many tests need a database and fail without one. `npm run check` reports 2 errors, both `process` in `vite.config.ts` (missing `@types/node`). `backend/app/providers/router.py:168` has an invalid escape in a docstring (SyntaxWarning). Make `make check` start its own scratch database.

## Out of scope
Installer and verify.sh (later phases); fixing a11y warnings (Phase 13); Alembic (Phase 03).

## Tests
`make check` passes locally in the worktree and in CI (link the green run in the Phase Log).

## Acceptance criteria
- `make check` green locally and on GitHub Actions.
- Every old `test_*.py` assertion still runs (count before/after recorded).
- No test touches the live instance's database (`path_pgdata`) or ports 8130/8131/5434.

## Phase-specific docs
CONTRIBUTING.md (how to run checks), README (badge), docs/AIVU_ARCHITECTURE.md (test layout). Then the standard close-out checklist.
