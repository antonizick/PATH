# AIVU Phase 08: Narration voices (Piper, OpenRouter, ElevenLabs) and deck parity

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 04, Phase 06 · **Branch:** `phase-08-narration-decks` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §10.1 A9, §10.3 S3/S5/S10; ADR-0017; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 7 and §12 items 11-12; audit P1-6, P1-11 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 06 (and Phase 04 for the OpenRouter client and key storage). Owner questions: Owner question 4 is answered (2026-12-22 14:17 CST): the Lucent2 operating model. Read `~/Work/Lucent2/docs/LU2_DECISIONS.md` ADR-0227 and ADR-0229 first and mirror their rules (default voice, opt-in premium voice, zero-data-retention routing, separate cap, Piper fallback, privacy sentence beside the switch).

> **From Phase 03 (ADR-0022/0023):** schema changes need an Alembic revision in `backend/alembic/versions/` (CONTRIBUTING "Schema changes"); `tests/test_migrations.py` fails if models and revisions disagree. New `ModelConfig` columns that have a `.env` counterpart default to `""` (or `None`) so a bare row inherits `.env`; resolve them in `providers/router.py` `_model_config()`, show the resolved value in `admin.py` `_router_config()`, and add a row to `FIELDS` in `tests/test_router_precedence.py`. **From Phase 04:** a revision that adds columns also lists them in `ADDED_COLUMNS` (see `0003_openai_compat_provider.py`, CONTRIBUTING), or the pre-Alembic adoption tests fail.

## Goal
A fresh install can build a narrated slide deck and play it with the voice the owner chose: Piper by default (voice selectable, works offline on any host), or a premium voice through OpenRouter (ElevenLabs and other vendors) or ElevenLabs directly with the user's own key. A premium voice has its own spending cap and falls back to Piper on any failure, and the deck test can no longer pass by skipping.

> **From Phase 04 (2026-12-22 16:17 CST):** the OpenRouter key lives in `model_config.openai_compat_api_key` (write-only in the API; `.env` fallback `OPENROUTER_API_KEY`, resolved in `router._model_config()` only when the preset is `openrouter`); reuse `router.compat_provider()` / `OpenAICompatProvider` (headers, retries, redaction) rather than a second client. A stored key is forgotten when the admin changes the OpenAI-compatible server (ADR-0025), so check the preset is `openrouter` before using it for voices. Prices: `OpenAICompatProvider.list_models()` + `openai_compat.parse_pricing` (USD per 1M); inventory cache pattern in `app/providers/inventory.py`.

## Tasks
1. Piper (default): a small curated voice list (languages/accents, sizes, licences) selectable in Admin → Speech and at install; chosen voice fetched and checksum-verified at install, `PIPER_AUTO_DOWNLOAD` off on server profiles, ffmpeg/ffprobe asserted; speed (length scale) configurable.
2. Premium voice through OpenRouter (ADR-0017, Lucent2 ADR-0227/0229 pattern): off until the owner turns it on; uses the OpenRouter key from Phase 04; requests require zero data retention and deny data collection (no such route → Piper); voice/model picker with prices from the inventory; audition button; per-day (or per-deck) cap separate from the LLM budgets, Piper at the cap; a privacy sentence beside the switch stating exactly what text is sent.
3. ElevenLabs direct (user's own key): same switch, cap and fallback; voice list from the ElevenLabs API; key stored redacted like other keys (S3); note in the UI that ElevenLabs' own retention terms apply.
4. Fallback and caching: any failure, timeout or cap → Piper for that segment, logged; deck narration audio is stored with the deck (generated once), so playback never re-bills.
5. XTTS and Polly: no longer offered by the installer (ADR-0017). Keep the existing code paths working in Admin → Speech as advanced options; if either becomes a maintenance burden, propose removal in an ADR rather than deleting it here.
6. Deck pipeline: make `test_deck_export` run under the Phase 02 `browser` marker with the venv's Playwright and fail (not skip) when Chromium is missing; assert zero failed requests offline; imagery may be zero.
7. Engine-selection UX text for the installer's narration question and Admin → Speech (what Piper sounds like, what a premium voice adds, what it costs per typical deck, what leaves the machine).

**Carried from Phase 01 (2026-12-22 14:37 CST):** the default Piper voice `en_GB-alan-medium` (`backend/app/config.py`) is "All rights reserved, not licensed for commercial use" per its MODEL_CARD (see `THIRD_PARTY_NOTICES.md`). Choose a default whose licence allows commercial use, or state the restriction at the voice picker.

**Carried from Phase 05 (2026-12-22 15:24 CST):** the `narration` step stub is yours. Step contract (ADR-0021, `install/lib/runner.sh`): replace the stub pair in `install/lib/steps.sh`; `_do` returns 0 done, 1 failed with `FAIL=<key from install/FAILURES.md>` and a one-line `FAIL_DETAIL`, never 4 once built; answers are in `ANSWERS[...]`; machine-wide actions are listed in `step_is_global`. Prove the step with a scenario in `install/tests/` where it helps. Q4's answer is `ANSWERS[narration]` (`piper`, `openrouter`, `elevenlabs`); its text is in `install/questions.txt` (block `q4`): keep it in step with your engine-selection UX text (task 7).
**Carried from Phase 06 (2026-12-22 16:00 CST):** `deps.sh` downloads the settings' default voice and checks `install/voices.sha256` (one `sha256sum` line per file); a voice with no line there is only checked for presence. Add the lines for every voice you offer (and update `THIRD_PARTY_NOTICES.md`). `deps.sh` reads the voice name and folder from `settings.piper_voice` / `piper_voices_path`, so a changed default needs no change there.

## Out of scope
Demo deck content (11); verify.sh wiring (10).

## Tests
Browser-marked deck test green in the worktree; Incus image builds a deck with Piper offline; unit tests for cap, fallback and zero-retention routing with a fake TTS server; one live OpenRouter voice deck if Nick provides a key (record cost).

## Acceptance criteria
- A no-GPU instance builds a complete narrated deck with Piper: correct slide count, non-silent audio, plays offline, zero failed requests.
- With a premium voice on, a deck builds in that voice; killing the network mid-build or hitting the cap finishes the deck in Piper.
- Keys never appear in responses or logs.
- Removing Chromium makes the deck test fail, not skip.

## Phase-specific docs
docs/guides (narration), THIRD_PARTY_NOTICES (voices), CHANGELOG. Then the standard close-out checklist.
