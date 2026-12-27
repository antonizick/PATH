# CLAUDE.md — PATH

## Project Mode (lightweight Lucent context)

You are working on **PATH**, a project under Nick's `idea/` folder.
Full Lucent identity, LTMemory, and reminders are **not** loaded in this mode —
that context only attaches when Claude is launched from `/home/nick/dev/lucent`.

You still owe Nick the non-negotiable behaviors:

### 1. Voice box — every response

```
curl -X POST http://localhost:8001/speak \
  -H "Content-Type: application/json" \
  -d '{"text": "your message"}'
```

Send voice **before** text. Brief, conversational. Same message in voice and text.

### 2. Daily note — every response

Append to `/home/nick/dev/lucent/memory/YYYY-MM-DD.md` (today's date).
Log substantive work only: decisions, progress, blockers. Not transcripts.

Format:

```
## [HH:MM] Short headline
- What you did
- Decisions made
- Next step (if any)
```

### 3. Model recommendation — session start + any task shift

At session start, and again whenever the work shifts to a different task/feature,
proactively state whether the active model fits it — don't wait to be asked.
Sonnet = default for routine engineering/chat/most work. Opus = deep architecture,
ambiguous design, heavy judgment calls. Haiku = high-volume/low-stakes, mechanical
edits. Goal: highest-quality output at the least-powerful (cheapest) model that
delivers it — give a one-line reason with the recommendation. If the current model
already fits, a quick confirmation is enough; don't skip the check.

### 4. Text — respond in Claude Code

Same content as the voice message (or expanded with detail).

---

## Project context

- **Planning doc:** `planning.md` (in this dir, comprehensive) + Lucent-side
  summary `memory/aivu_planning.md`.
- **What PATH is:** a personal, local-first Personalized Adaptive Training Hub — Curriculum Designer,
  Socratic AI Professor, and adaptive FSRS testing. Dark-first academic UI.
- **Working dir:** this directory and below
- **Stay in scope:** do not modify `/home/nick/dev/lucent/memory/` (other than the daily note)
  or other `idea/<project>/` directories unless explicitly asked.

### Ports — reserved block (deconfliction is mandatory)
| Port | Service |
|------|---------|
| 8110 | backend (FastAPI/SQLModel) |
| 8111 | frontend (SvelteKit) |
| 8112 | image-gen (ComfyUI) — RESERVED, Phase 1 |
| 5433 | PostgreSQL (Docker host→5432) |

Shared (NOT PATH-owned): Ollama `:11434`, XTTS `:8300`. LanceDB is embedded.
Future PATH web services: 8113–8119. **Never bind a new port without updating
both `idea/PORTS.md` and `idea/project-health.sh` — keep them in sync.**

### Stack
FastAPI + SQLModel · PostgreSQL (Docker) · SvelteKit · LanceDB (embedded) ·
Docker Compose · standalone JWT auth (RBAC: Admin/User).

### Runtime model router (per-role provider, configurable in Admin UI)
Each lane (`ModelRole.professor` / `.fast` / `.embed`) picks a **provider**
independently — `ollama` (local) or `bedrock` (hosted) — in Admin → Model
Router. **Production runs all three on Bedrock:**

| Lane | Model | Used for |
|------|-------|----------|
| **Professor** | Claude Sonnet 5 | Socratic tutor chat, deep from-sources curriculum synthesis, essay grading, lesson-content writing |
| **Fast** | Amazon Nova Lite | Curriculum-design chat + JSON finalize, short-answer grading, MCQ/test generation, onboarding chat, research credibility judge |
| **Embed** | Titan Text Embeddings V2 | Vectorizes sources/curricula/lessons into LanceDB (RAG) |

Essay grading and lesson-writing run on **Professor**, not Fast, despite being
"fast-lane-shaped" tasks: a live A/B test (2026-07-23) showed Nova Lite matches
Sonnet/Haiku on *bounded* tasks (fixed-schema JSON, concept-keyed grading) but
missed planted factual errors and over-scored a wrong answer on *open-judgment*
prose evaluation. Split is per call-site (`role=ModelRole.professor` vs
`.fast`), not a router feature. Full rationale + task table: `planning.md`
"Runtime model router".

Ollama defaults (local dev fallback): `qwen3.6:27b` (Professor, Q4_K_M ~17 GB —
fits 24 GB VRAM), `qwen3-30b-a3b` (Fast, 3B-active MoE), `nomic-embed-text`
(Embed). Do **not** assume the Llama 70B from the original spec — it does not
fit 24 GB.

**Provider layer** (`backend/app/providers/`): `base.py` (LLMProvider Protocol +
`ChatResult`/`ModelRole`), `ollama.py`, `bedrock.py` (Converse/ConverseStream,
per-family reasoning defaults + admin extra-fields override, `_reasoning_defaults`/
`_request_fields`/`BedrockEmptyOutputError`), `router.py` (role→provider+model
resolution, DB→env precedence, 10 s cache, `bedrock_role_overrides`,
`configured_embed`/`legacy_embed`).
`ollama_client.py` is a back-compat shim over the router — call sites still pass
only a `role`. Bedrock creds are optional (boto3 default chain → IAM on EC2).
Every lane also has an Admin → Model Router → Advanced override: raw JSON
merged into Converse's `additionalModelRequestFields` + a max-tokens ceiling —
the escape hatch for a new model's reasoning toggle without a code change. A
model that burns its whole token budget on hidden reasoning and returns no
visible text raises `BedrockEmptyOutputError` (actionable message) instead of
failing silently.

**Embeddings are dimension-aware** (`vectorstore.py`): the LanceDB table is keyed
by `(provider, model, dim)`; the legacy nomic/768 space keeps the `chunks` table
name. Switching the embed model takes effect **immediately** — queries and new
ingestion use the configured ("active") space at once. Chunks stored under the
previous ("legacy") model migrate **lazily, per source, on first query**
(`backfill.py`): a source is re-embedded only when a query actually needs it, so
sources nobody touches again cost nothing. This is safe because every retrieval
call site is scoped by `curriculum_id` or `source_id`, so the exact slice a query
needs is known before the search runs — **keep it that way; an unscoped search
would have no slice to migrate.** Migration state is the data itself (a source
with rows in the active space is migrated), which holds only because each source
is written in a single `store_rows` call. Sources over `_INLINE_MAX_CHUNKS` (2000)
migrate in a background thread instead of blocking the triggering request.
Admin → Model Router has two optional escape hatches: **Migrate everything now**
(eager drain) and **Migrate + delete old space** (drain then reclaim, refuses if
anything is unmigrated).

## Code Philosophy

Before writing code, stop at the first rung that holds:

1. Does this need to exist at all? (YAGNI) → skip it, say so
2. Stdlib does it? → use it
3. Native platform feature covers it? → use it
4. Already-installed dependency solves it? → use it
5. Can it be one line? → one line
6. Only then: the minimum code that works

Rules:
- No unrequested abstractions, no boilerplate "for later"
- Deletion over addition. Boring over clever. Fewest files possible
- Shortest working diff wins
- Mark intentional simplifications: `# lucent: <ceiling>, <upgrade path>`
- Non-trivial logic leaves ONE runnable check (assert/test). No frameworks unless asked
- Never simplify away: trust-boundary validation, data-loss handling, security, accessibility

Output: code first, then at most 3 short lines — what was skipped, when to add it.

## Output Style

Drop filler (just/really/basically), pleasantries (sure/certainly), hedging.
Fragments OK. Short synonyms. Pattern: `[thing] [action] [reason]. [next step].`

Full prose for: security warnings, irreversible action confirmations,
ambiguous multi-step sequences, user confusion.

Commits: conventional format, ≤50 char subject, imperative mood, why over what.

## What's NOT loaded in this mode

- Lucent identity files (`lucentIdent.md`, `userIdent.md`)
- Long-term memory (`LTMemory.md`)
- Active reminders
- Priority email alerts
- Daily note tail (you'll read it directly when needed)

If you need any of the above, switch back: `cd /home/nick/dev/lucent && claude`.
