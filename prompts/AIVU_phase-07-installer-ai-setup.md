# AIVU Phase 07: Installer AI provider setup and validation

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 04, Phase 06 · **Branch:** `phase-07-installer-ai-setup` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §10.1 A3, §10.2 R1/R2, §10.3 S3/S5; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 6; ADR-0004, ADR-0009 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phases 04 and 06. Owner questions: Owner questions 2 and 3 are answered (ADR-0015, ADR-0016).

> **From Phase 03 (ADR-0023):** precedence is "a value set in the `model_config` row wins; an empty field inherits `.env`" for every router field. Writing the row directly (old Phase 0 item 2(b)) is this phase's job: write the chosen values into the row so they are durable, and keep `.env` as the seed. The database exists and is migrated once the backend has started once (`init_db()` runs Alembic), or run `cd backend && .venv/bin/python -c 'from app.database import init_db; init_db()'`.

## Goal
Each answer to Q2 produces a box whose router resolves to models that are present and answer: local models are installed and sized to the hardware, hosted keys are validated with a real chat **and** a real embedding call, and the choice is written where the app reads it.

## Tasks
1. Ollama path: install Ollama if absent (official method per distro), pin it to loopback on server profiles per the S-4 ADR (drop-in authored for targets only, never applied to the reference machine), choose the tier from the catalogue and the detected VRAM/RAM, say so when downgrading, pull with progress, warn loudly when a GPU exists without a driver. If Ollama already runs (e.g. a desktop with its own unit), reuse it and record `PATH_OLLAMA_UNIT` when it is a user unit.
2. OpenRouter / OpenAI-compatible path: prompt for key (and base URL for custom), validate with a 5-token chat and one embedding (or the ADR-0009 embedder), fetch the model inventory (Phase 04) and offer per lane the Best value pick (default), the Best quality pick, or "choose another" (a numbered, searchable terminal list with price and context window); show indicative costs; write to `model_config`.
3. Bedrock path: region + keys or IAM role detection; validate `converse` and embeddings; print the exact IAM policy including `polly:SynthesizeSpeech`.
4. 'Decide later': working config with lanes unset; the UI shows a clear first-run banner pointing to Admin → Model Router (Phase 11 polishes it).
5. Cross-check: every model the router resolves is present (verify check 18) before the step reports success.

**Carried from Phase 05 (2026-12-22 15:24 CST):** the `ai` step stub is yours. Step contract (ADR-0021, `install/lib/runner.sh`): replace the stub pair in `install/lib/steps.sh`; `_do` returns 0 done, 1 failed with `FAIL=<key from install/FAILURES.md>` and a one-line `FAIL_DETAIL`, never 4 once built; answers are in `ANSWERS[...]`; machine-wide actions are listed in `step_is_global`. Prove the step with a scenario in `install/tests/` where it helps. Q2's answer is `ANSWERS[ai]` (`local`, `openrouter`, `bedrock`, `openai` or `none`) and `ANSWERS[skip_models]`; keys are asked inside the step and never written to `install.state.json`. Per ADR-0020, write the `OLLAMA_HOST=127.0.0.1:11434` drop-in on **server profiles only** (`ANSWERS[profile]` starts with `server-`), printed before writing; on `local` never change Ollama's bind.

**Carried from Phase 04 (2026-12-22 16:17 CST):**
- **Router fields to write** (all in `model_config`, an empty field inherits `.env`, ADR-0023): `provider_professor|fast|embed` (`ollama | bedrock | openai_compat`, embed also `fastembed`), `openai_compat_preset` (`openrouter | openai | custom`), `openai_compat_base_url` (blank = preset URL), `openai_compat_api_key`, `openai_compat_model_professor|fast|embed` (blank = the Best value pick), `fastembed_model`. `.env` names: `OPENAI_COMPAT_*`, `OPENROUTER_API_KEY`, `FASTEMBED_MODEL`, `FASTEMBED_CACHE_DIR`; the embed lane's env provider is `BEDROCK_PROVIDER_EMBED` (despite the prefix). Q2 `openrouter` → preset `openrouter`; `openai` → preset `openai`, or `custom` with the base URL the user types.
- **Embeddings for hosted answers (ADR-0009, accepted):** set `provider_embed=fastembed`. It needs no key; the 65 MB model downloads on first use into `backend/models/fastembed`, so pre-download it in the step (`cd backend && .venv/bin/python -c 'from app.providers.cpu_embed import CpuEmbedProvider; CpuEmbedProvider().embed("warm up", "BAAI/bge-small-en-v1.5")'`), which also validates it. Offer the provider's own embeddings only as an advanced choice.
- **Validation:** reuse the backend instead of re-implementing HTTP in bash. `app.providers.openai_compat.OpenAICompatProvider(base_url, key, preset).health()` never raises; `chat_with_meta([...], model, options={"num_predict": 5})` raises `OpenAICompatError` with a redacted, actionable message (401 key, 402 credits, 404 model, 429 rate). Map those to `install/FAILURES.md` keys. `backend/scripts/provider_smoke.py` checks every configured lane.
- **Inventory and picks:** `app.providers.inventory.inventory(provider, lane)` returns `models` (with `capable`, `reason`, `price_in/out` per 1M, `context`, `badges`, `estimates`), `picks` and `suggested` (Best value, already filtered to listed models). The terminal list should show `capable` models only. Hosted picks are still `provisional` (owner question 8); say "provisional" next to them as the Admin picker does.
- **Tiers:** `install/model-tiers.tsv` now carries `professor fast embed professor_tok_s fast_tok_s note` after the four columns `tier_lookup` reads; pull the tier's three models from those columns (extend `tier_lookup` or read the row again). The 8 GB row is measured (`qwen3:8b` / `qwen3:4b-instruct` / `nomic-embed-text`, 8.0 GB); the 12 GB and 24 GB rows are registry-verified but not measured. `backend/app/providers/tiers.py` has the same parser (`tier_for`, `detect_vram_mb`) if Python is handier.
## Out of scope
Narration engines (08); service units (09).

## Tests
Unit tests for tier selection; Incus run with `--ai=ollama --skip-models` + a tiny model pull (≤ 1 GB) on one image; mocked hosted validation; one live OpenRouter validation if Nick provides a key.

## Acceptance criteria
- Each Q2 answer passes verify checks 6, 7, 13, 18 (manual equivalents until Phase 10) or names exactly what is missing.
- Tier choice on the reference machine's hardware profile (8 GB) selects the measured set.

## Phase-specific docs
docs/guides/INSTALL.md (AI choices, costs), SECURITY.md (IAM policy, key handling), CHANGELOG. Then the standard close-out checklist.
