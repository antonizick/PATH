# AIVU Phase 10: verify.sh: the definition of working

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 07, Phase 08, Phase 09 · **Branch:** `phase-10-verify-suite` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §8 (the check table), §10.3; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 9 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phases 07, 08, 09. Owner questions: None.

> **From Phase 03:** check 2 is `cd backend && .venv/bin/python -m app.schema_check` (exit 0/1; `PROBLEM:` and `note:` lines; also checks the Alembic head), already shown by `./deploy.sh health`. Reuse `app.schema_check.compare()` in `backend/app/verify/`. Check 13 can follow `tests/test_router_precedence.py` (row write, then resolve every field).

> **From Phase 09 (2026-12-22 17:46 CST, ADR-0030):** unit names: `local` = user unit `aivu.service` (`systemctl --user`, `journalctl --user -u aivu`); servers = `aivu-db`, `aivu-backend`, `aivu-frontend` + `caddy`. `./deploy.sh health` already checks backend ping and the frontend over HTTP; `./deploy.sh up` starts the installed unit (no dependency install, no PID files). The origin settings come from `install/lib/services.sh` `origin_env` (check 17 can compare `.env` with its output for the stored answers). Server installs: `/docs`, `/redoc`, `/openapi.json` 404 (`ENABLE_API_DOCS=false`), decks need sign-in (`MEDIA_AUTH_REQUIRED=true`, cookie `Secure`). `scripts/incus-services.sh` already has an off-instance port scan, a deck/cookie check, reboot and HTTPS checks you can lift into the verify suite or drive it from. The `verify` step stub is still in `install/lib/steps.sh`.

## Goal
One command proves an install can teach and is safe: every check in spec §8 runs, each prints a concrete fix when it fails, and each has been seen to fail for its real cause.

## Tasks
1. `verify.sh` (bash front, Python checks in `backend/app/verify/` reusing app code: schema_check, router, embed, TTS, deck build, ingest/retrieve, SSRF, health disclosure). Output: one line per check (pass/fail/skip with reason), exit code = failures, `--json` for CI.
> **From Phase 08 (2026-12-22 17:35 CST):** the narration check (spec check 8) should call `python -m app.narration_setup voice` (offline, no database; prints `OK piper <voice> <seconds>s` or `FAIL <key>|<detail>`), and add a premium line when `provider_speech` is `openrouter`/`elevenlabs`: key present, preset `openrouter` for the OpenRouter lane, today's spend against the cap (`tts_health()['premium']`), without making a billed request. The deck-build check is `backend/tests/test_deck_browser.py` (marker `browser`, fails without Chromium); the voice list and its checksums are `backend/app/piper_voices.py` and `install/voices.sha256`.
2. Profile awareness: check 16 (off-box ports) and 17 (origin/cookie) only on server profiles, run from a second Incus instance; check 14 throughput floor taken from the tier catalogue.
3. Fold the existing standalone checks (health disclosure, SSRF asserts in `net_fetch.py`, invite registration, media auth) into the suite.
4. Wire `install.sh`'s final step and `./manage.sh health` to it.
5. Failure drills: for each check, break the real cause (stop Postgres, remove the voice, wrong model name, open registration, publish 5433 on 0.0.0.0 in Incus, …) and confirm the message fixes it. Record the drill table in the Phase Log.

**Carried from Phase 05 (2026-12-22 15:24 CST):** the `verify` step stub is yours (task 4). Step contract (ADR-0021, `install/lib/runner.sh`): replace the stub pair in `install/lib/steps.sh`; `_do` returns 0 done, 1 failed with `FAIL=<key from install/FAILURES.md>` and a one-line `FAIL_DETAIL`, never 4 once built; answers are in `ANSWERS[...]`; machine-wide actions are listed in `step_is_global`. Prove the step with a scenario in `install/tests/` where it helps.

**Carried from Phase 04 (2026-12-22 16:17 CST):** lanes can now be `openai_compat` (one server per install) and the embed lane `fastembed` (in-process CPU embedder, no service). Router and embed checks: `router.resolve_provider_model(role)` gives the real model (a blank `openai_compat_model_*` resolves to the Best value pick); `router.openai_compat_health()` never raises; `embed_provider_for(p).embed(...)` covers all four embed providers. Check 18 ("every resolved model is present") for `openai_compat` means "listed by the server's `/models`" (`inventory.inventory("openai_compat", lane)["models"]`), and for `fastembed` "model downloaded" (`backend/models/fastembed`). `backend/scripts/provider_smoke.py` already runs one chat, one JSON call and one embedding per configured provider; reuse it. Check 14's throughput floor: the tier catalogue's `professor_tok_s` / `fast_tok_s` columns (`app.providers.tiers.catalogue()`), measured for CPU and 8 GB only.
## Out of scope
CI install matrix (16).

## Tests
Suite green on the reference machine's local instance (in its worktree copy) and on each Incus profile; drill table complete.

## Acceptance criteria
- All 20 checks implemented with fixes; each seen to fail for its real cause.
- `install.sh` ends with the suite and its summary.

## Phase-specific docs
docs/guides/TROUBLESHOOTING.md (seeded from the check fixes), CHANGELOG. Then the standard close-out checklist.
