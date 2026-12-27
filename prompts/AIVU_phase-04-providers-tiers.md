# AIVU Phase 04: OpenAI-compatible + OpenRouter provider and hardware-aware model tiers

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 03 · **Branch:** `phase-04-providers-tiers` · **Gate:** review

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §4, §10.1 A3, §10.2 R1/R2, §10.3 S3/S4/S5; ADR-0004, ADR-0009 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 03. Owner questions: Owner question 2 is answered (2026-12-22 14:17 CST): the MeetingMaster3 model. Read `~/Work/MeetingMaster3/docs/MM3_DECISIONS.md` ADR-0042 and ADR-0056 and its `src/meetingmaster3/llm/` (`pricing.py`, `recommendations.py`, `cloud_recommendations.yaml`, `bedrock_models.yaml`) and the model check `templates/model_check.py` before designing; reuse the approach (and code where it fits; same owner, compatible licence) rather than inventing a new one.

> **From Phase 03 (ADR-0022/0023):** schema changes need an Alembic revision in `backend/alembic/versions/` (CONTRIBUTING "Schema changes"); `tests/test_migrations.py` fails if models and revisions disagree. New `ModelConfig` columns that have a `.env` counterpart default to `""` (or `None`) so a bare row inherits `.env`; resolve them in `providers/router.py` `_model_config()`, show the resolved value in `admin.py` `_router_config()`, and add a row to `FIELDS` in `tests/test_router_precedence.py`.

## Goal
PATH can think with an OpenRouter key, any OpenAI-compatible server, Ollama sized to the hardware, or Bedrock, chosen per lane in the Admin UI; a hosted-only install can still embed; and a catalogue says which local models fit which hardware.

## Tasks
1. `backend/app/providers/openai_compat.py` implementing the `LLMProvider` Protocol: chat, streaming (SSE), JSON mode (`response_format` with a fallback to prompt-enforced JSON + `llm_parse`), reasoning-field handling (strip/hide thinking content the way `bedrock.py` handles it), embeddings (`/v1/embeddings`) where available, `health()` (list models). Use `httpx` with timeouts; no new SDK dependency unless clearly better (check licence).
2. OpenRouter preset: base URL `https://openrouter.ai/api/v1`, `HTTP-Referer`/`X-Title` headers per OpenRouter's current docs (verify them), model picker fed by its model list, prices shown per lane. Store the API key in the DB like Bedrock keys (redacted in every response/log, S3) with env fallback (`OPENAI_COMPAT_*`, `OPENROUTER_API_KEY`).
3. Router and Admin → Model Router UI: provider choice per lane (`ollama | bedrock | openai_compat`), base URL/key fields, preset selector (OpenRouter / OpenAI / custom), Test button per lane (5-token chat + one embedding). Budgets (S5) apply to the new provider.
4. Hosted-only embeddings (ADR-0009): evaluate provider embeddings, Bedrock Titan and an in-process CPU embedder (e.g. fastembed); measure quality on a small retrieval fixture, latency, install size and licence; decide, implement the default, update ADR-0009 to Accepted.
5. Model tier catalogue `install/model-tiers.toml` (or JSON): tiers CPU-only, ~8 GB, ~12-16 GB, ≥ 24 GB, each with Professor/fast/embed models, download sizes and expected tok/s; verify every model name exists in the Ollama library at the time (do not copy names from memory). Seed the 8 GB tier with the measured reference-machine set. Expose it to the Admin UI ("suggested for your hardware").
6. **Model inventory and picker (owner question 2, MM3 ADR-0042 pattern):** a model inventory per provider pulled **on demand and occasionally** (when the picker is first opened, an admin Refresh button, and at most once a day in the background; no polling while idle): OpenRouter `/models` with live prices and context length, the OpenAI-compatible server's `/v1/models`, Ollama `/api/tags`, a dated Bedrock price table in a data file. One capability filter decides which models suit each lane (text in/out, JSON/tool support where needed, context window large enough for the lane's biggest call); hidden ones show under "Show all" with the reason.
7. **Recommendations from measurements, never from price alone:** a dated data file (`install/model-recommendations.yaml` or under `backend/app/providers/`) with **Best value** and **Best quality** picks per provider and lane, measured on PATH's own tasks (a Professor Socratic turn, a lesson write, MCQ generation JSON, essay grading against a planted-error fixture; reuse the 2026-07-23 A/B fixture if it can be found in `docs/history/`, otherwise build a small one) with cost per typical lesson build and per Professor chat. A recommended id no longer listed is dropped. Best value is pre-selected.
8. **The dropdown:** Admin → Model Router (and the installer, Phase 07) shows a searchable list of every capable model with price (input/output per 1M tokens), context window, a per-lane cost estimate, and the Best value / Best quality badges; the user may pick any model.
9. Extend `backend/scripts/provider_smoke.py` for the new provider.

**Carried from Phase 05 (2026-12-22 15:24 CST):** `install/model-tiers.tsv` is a placeholder the installer's Q2 reads through `tier_lookup` in `install/lib/questions.sh` (tier id, min VRAM MB, label, download GB; only the measured 8 GB row is filled). Replace it with your catalogue, or point `tier_lookup` at the catalogue's data file, and keep the Q2 text in `install/questions.txt` true. `preflight.sh --json` now reports `gpu.vram_mb`. If your measurements move the ADR-0016 threshold, update `local_recommended` too.
## Out of scope
Installer prompts and key validation UX (Phases 05/07); narration providers.

## Tests
Unit tests with a fake OpenAI-compatible server (streaming, JSON mode, errors, empty output); a `@pytest.mark.live` test against the local Ollama's OpenAI-compatible endpoint (`/v1`) so CI-free verification costs nothing; one manual OpenRouter run with Nick's key if he provides one (never commit it).

## Acceptance criteria
- A lane set to `openai_compat` pointing at the local Ollama `/v1` runs Professor chat, test generation and embeddings end to end.
- An OpenRouter lane works with a real key (or is blocked on Nick providing one, recorded).
- Keys never appear in API responses, logs or activity records (test).
- ADR-0009 decided with measurements; tier catalogue verified.

## Phase-specific docs
docs/AIVU_ARCHITECTURE.md (provider layer), .env.example, API_REFERENCE.md (admin model-router fields), SECURITY.md (key storage), CHANGELOG, ADRs. Then the standard close-out checklist.
