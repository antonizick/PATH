# PATH — Personalized Adaptive Training Hub — Planning

**Purpose:** A personal, local-first Personalized Adaptive Training Hub for self-directed adult learners.
Three integrated parts: (1) collaborative **Curriculum Designer**, (2) an always-on
1:1 Socratic **AI Professor**, (3) **Adaptive Testing** with FSRS-style spaced
repetition. User-owned private data; optional public, forkable Bulletin Board.
Local-first (Ollama + 24 GB VRAM), optional EC2.

**Type:** full (multi-service)
**Status:** **Phase 0 MVP verified 2026-06-13; Phase 1 ~90% complete as of 2026-06-25.**
Full stack runs locally (backend :8110, Postgres :5433, frontend :8111). **Working
today:** auth/RBAC, conversational onboarding, the **unified Curriculum Designer**
(describe + ingest materials + web research in one flow) with **Spitball Ideas
brainstorming mode**, **resource ingestion** (PDF/URL/file → extract → summarize;
async upload) with **web research + credibility scoring**, **LanceDB RAG**, grounded
**streaming Professor** with `[N]` citations, **Learn Mode** (RAG lesson compilation
with design-time source attribution wired into retrieval), **MCQ + short answer +
essay testing** (LLM-graded for SA/essay with rubric breakdown), **FSRS-5 spaced
repetition** engine with review UI and auto-card creation from test submissions —
all validated against live Ollama models. Coding test type **removed** (security
concerns). **Not yet:** multi-modal Professor, Bulletin Board/community.

---

## Confirmed decisions (2026-06-13 kickoff)

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Session scope | **Environment only** | Clean, reviewable foundation before any build |
| Database | **PostgreSQL in Docker** | Multi-user RBAC, concurrency, JSON columns for versioned curricula |
| Service reuse | **Reuse Ollama + XTTS** | No duplicate model loads; saves VRAM and ports |
| Frontend | **SvelteKit** | Lightweight, great DX for reactive dark-academic UI |
| Professor model | **`qwen3.6:27b`** (Q4_K_M, 17.4 GB) | Fits 24 GB VRAM at full GPU speed — the planned Llama 70B (~40 GB) would not |
| Embeddings | **`nomic-embed-text`** | Already installed; matches plan's recommendation |
| Fast lane | **`qwen3-30b-a3b`** (3B active MoE) | Optional high-throughput model for curriculum/test generation |
| Vector store | **LanceDB (embedded)** | No server/port; ideal local-first RAG; pairs with Postgres |
| Auth | **Standalone JWT (PATH-owned)** | Self-contained RBAC, portable to EC2, no coupling to Lucent Auth |
| Image gen | **Deferred to Phase 1** (lean ComfyUI) | Multi-modal is a Phase 1 feature; pick backend then |

> **Hardware reality flagged & resolved:** the source plan named Llama 3.1 70B as the
> Professor. At Q4_K_M that is ~40 GB and will not fit in 24 GB VRAM (Ollama would
> CPU-offload → single-digit tok/s, killing the live-dialogue UX). Substituted the
> already-installed `qwen3.6:27b`, which fits in VRAM with headroom for context.

---

## Architecture

```
                         ┌────────────────────────────┐
  Browser  ◄──────────►  │ SvelteKit frontend  :8111  │
                         └──────────────┬─────────────┘
                                        │ REST/SSE
                         ┌──────────────▼─────────────┐
                         │ FastAPI + SQLModel  :8110  │  JWT auth, RBAC,
                         │  model router · orchestr.  │  file storage, admin
                         └───┬─────────┬─────────┬────┘
                             │         │         │
            ┌────────────────▼──┐ ┌────▼─────┐ ┌─▼───────────────┐
            │ PostgreSQL  :5433 │ │ LanceDB  │ │ Ollama  :11434  │ (shared)
            │ (Docker)          │ │ embedded │ │ qwen3.6:27b     │
            └───────────────────┘ │ (vectors)│ │ qwen3-30b-a3b   │
                                   └──────────┘ │ nomic-embed-text│
            ┌──────────────────┐               └─────────────────┘
            │ XTTS  :8300      │ (shared, Phase 1+)
            │ ComfyUI :8112    │ (RESERVED, Phase 1)
            └──────────────────┘
```

### Port map (registered in `idea/PORTS.md` + `idea/project-health.sh`)
| Port | Service | Notes |
|------|---------|-------|
| 8110 | Backend (FastAPI) | PATH anchor |
| 8111 | Frontend (SvelteKit) | |
| 8112 | Image-gen (ComfyUI/SD) | RESERVED — Phase 1 |
| 5433 | PostgreSQL | Docker host→5432 |
| 11434 | Ollama | **shared**, not PATH-owned |
| 8300 | XTTS | **shared**, not PATH-owned |
| 8113–8119 | reserved | future PATH web services |

LanceDB is embedded (no port).

### Runtime model router (configurable in Admin UI)
Each of the three lanes (`ModelRole.professor` / `.fast` / `.embed`) picks a
**provider** independently — `ollama` (local) or `bedrock` (hosted) — per lane,
in Admin → Model Router. Production currently runs all three on Bedrock:

| Lane | Model (Bedrock) | Used for |
|------|------------------|----------|
| **Professor** | Claude Sonnet 5 (`us.anthropic.claude-sonnet-5`) | Socratic tutor chat (`professor.py`) · deep curriculum synthesis from uploaded sources (`curriculum.py` from-sources path) · essay grading (`tests.py _grade_essays`) · lesson-content writing (`learn.py`) |
| **Fast** | Amazon Nova Lite (`amazon.nova-lite-v1:0`) | Curriculum-designer interview chat + JSON finalize (`curriculum.py design_turn`) · short-answer grading (`tests.py _grade_short_answers`) · MCQ/test generation · onboarding chat · web-research credibility judge (`research.py llm_score`) |
| **Embed** | Amazon Titan Text Embeddings V2 (`amazon.titan-embed-text-v2:0`) | Vectorizes sources/curricula/lessons into LanceDB for retrieval (RAG) |

**Why essay grading and lesson-writing sit on Professor, not Fast:** a live
A/B test on this account (2026-07-23) showed Nova Lite matches Sonnet/Haiku on
*bounded* tasks (fixed-schema JSON, concept-keyed short-answer grading) but
has a real gap on *open-judgment* tasks — it missed two planted factual errors
in a confident, well-written essay and scored the wrong answer higher than a
correct one; it also under-tracked conversational readiness state in the
curriculum-design chat. Lesson-writing is the same risk class (open prose
synthesis grounded in retrieved chunks, not a checkable schema), so it got the
same treatment by analogy rather than a direct test. The split is per
call-site (`role=ModelRole.professor` vs `.fast`), not a router feature —
cheap to move a task either direction if evidence changes.

Every lane can also carry an **Advanced override** (Admin → Model Router):
raw JSON merged into Converse's `additionalModelRequestFields`, plus a
per-lane max-output-tokens ceiling — the escape hatch for any model's
reasoning/thinking toggle without a code change. See `providers/bedrock.py`
`_reasoning_defaults` / `_request_fields` / `BedrockEmptyOutputError`: a model
that spends its whole token budget on hidden reasoning and returns no visible
text now raises a specific, actionable error instead of a silent empty result.

**Ollama defaults** (local dev / on-prem fallback, unchanged from Phase 0):
| Role | Default model | When |
|------|---------------|------|
| Professor (deep reasoning, Socratic dialogue) | `qwen3.6:27b` | Classroom Mode, hard reasoning |
| Fast tasks (curriculum gen, test gen, summaries) | `qwen3-30b-a3b` | High-throughput generation |
| Embeddings (RAG, resource search) | `nomic-embed-text` | Ingestion + retrieval |

> Note: 27b (~17 GB) and 30b-a3b (~19 GB) won't co-reside in 24 GB; Ollama swaps on
> demand. Accept swap latency, or pin one model and route all calls to it. Make the
> swap behavior configurable.

### Core data models
`User` (profile, learning prefs, role, quota) · `Curriculum` (versioned JSON +
resources, granularity, pedagogy, published flag) · `Session` (Professor
interactions, notes) · `Assessment` (templates, results, performance vectors) ·
`BulletinItem` (refs Curriculum, ratings, forks, detached after publish) ·
`Backup` (automated, versioned).

---

## Phases & build-model recommendations

> "Build model" = which **Claude** model should implement that phase. Runtime LLMs
> (Ollama) are listed separately per phase. Mix models within a phase: Opus for
> architecture/algorithms, Sonnet for standard CRUD/UI, Haiku for boilerplate.

### Phase 0 — MVP (4–6 weeks)
**Build model: Opus 4.8** (greenfield architecture, schema, auth, Ollama integration,
Docker). Drop to **Sonnet 4.6** for routine CRUD endpoints once patterns are set.
- [x] Docker Compose: backend, frontend, Postgres; `.env` local/EC2 split (`LOCAL_MODE`)
- [x] `deploy.sh`: one-command setup, auto port-detect + suggest, Ollama/XTTS health check
- [x] Standalone JWT auth + RBAC (Admin/User), user profile + learning prefs
- [x] Guided conversational **onboarding** → Learning Profile (split chat / live profile)
- [x] **Curriculum Designer** (unified): one conversation that describes, ingests
  attached materials, and researches the web together — readiness-gated interview,
  hybrid model-proposed web research, deep synthesis with per-lesson source attribution
  + credibility. See `CURRICULUM_UNIFY_PLAN.md`.
- [x] **Professor Mode** (basic): Socratic chat over a curriculum via `qwen3.6:27b` (SSE streaming)
- [x] **MCQ testing** (basic): auto-generate (JSON mode) + deterministic grading + mastery vector
- [x] Dark-first UI shell (#0A0A0A / silver #C0C0C0 / navy glow #00BFFF, applied subtly)
- **Runtime:** `qwen3.6:27b` (Professor), `qwen3-30b-a3b` (gen), `nomic-embed-text`

> **Build notes (2026-06-13):** verified end-to-end with live models. Env gotcha:
> this box's `docker-compose` v1.29.2 is broken (docker-py `ssl_version` arg) and
> the Compose v2 plugin isn't installed — `deploy.sh` detects either, and Postgres
> can also be run via `docker run` (see README). Admin model-router config is
> process-local in Phase 0 (persisted in Phase 2). Email validation relaxed to
> accept `.local` addresses (the bootstrap admin is `admin@path.local`).

> **Build notes (2026-06-22):** Curriculum Designer unified into a single
> conversation-driven screen (Describe + Provide-materials + Research-web were three
> separate modes). 5 phases, all live-verified — see `CURRICULUM_UNIFY_PLAN.md`. Also
> fixed a critical RAG regression: lancedb 0.33 changed `list_tables()` to a paginated
> object, so `name in db.list_tables()` was always False — every embed and every
> retrieval was silently broken until `vectorstore` switched to open-or-create-by-exception.
> **Logging system** added: activity logs (user actions) + structured curriculum operation logs
> (timing, LLM metrics, errors) in Admin Panel with filtering by user email/name and curriculum.
> See `LOGGING.md` for full documentation.

### Phase 1 — Depth: testing engine, SRS, ingestion, multi-modal
**Build model: Opus 4.8** for the **SRS/FSRS engine + adaptive scheduler** (algorithmically
tricky, performance-vector math). **Sonnet 4.6** for resource ingestion pipeline and
Stable Diffusion integration (well-trodden). **Haiku 4.5** for parsing/boilerplate.
- [x] Full test engine: **MCQ** (generate + deterministic grade + mastery vector),
  **short answer** (LLM-generated + LLM-graded with keyword matching), **essay**
  (rubric-based LLM grading with per-criterion breakdown). Coding test type
  **removed** (security concerns); diagram labeling deferred.
- [x] FSRS-5 SRS engine: ReviewCard model, due-card endpoints, MCQ-based review
  with auto-grading, stats dashboard. Cards auto-upserted from test submissions.
  **Interleaving** implemented: round-robin across curricula so adjacent review
  cards test different topics (on by default, toggleable in UI).
- [x] Resource ingestion: PDF/URL/file → extract → summarize (map-reduce) → import.
  Upload ingest is **async** (background extract→chunk→embed; client polls). Web
  research with **credibility scoring** + accept/reject review for vetted sources.
- [x] LanceDB RAG over ingested resources (embed → store → retrieve; powers both
  Professor grounding and Learn Mode lesson compilation)
- [ ] Multi-modal Professor: LaTeX, code execution, **ComfyUI** image gen (:8112)
  — **not started**
- [x] **"Spitball Ideas" mode** in Designer: brainstorming chat with dedicated
  system prompt, separate from structured readiness-gated design. "Graduate to
  Design" button carries brainstorm context into the full Designer flow.
- [x] **Learn Mode** (not in the original plan — added): self-paced RAG lesson
  compilation (async, with status/cancel/regenerate), grounded markdown lessons with
  `[N]` citations, lesson serving + per-lesson progress tracking
- [x] **Professor RAG grounding**: retrieves curriculum chunks, cites `[N]`, flags
  uncertainty, falls back to ungrounded reasoning on an empty corpus
- **Runtime:** + ComfyUI image gen, + XTTS for spoken Professor *(both still deferred)*

### Phase 2 — Community & Admin
**Build model: Sonnet 4.6** (standard CRUD, moderation, admin tables). Escalate to
**Opus 4.8** only for the **fork/detach data-integrity model** (published curricula
must be independent, attributable). **Haiku 4.5** for list/table UI scaffolding.
- [ ] Bulletin Board: publish, search, rate, fork-with-attribution (detached records)
- [x] Admin UI: users, storage quotas, activity logs, **curriculum operation logs** (Phase 1.5)
  - User management with role/quota control
  - Activity log viewer (user actions with email/name, not ID#)
  - Curriculum operation logs with detailed timing, LLM metrics, error tracking
  - Filtering by user, operation type, status — see `LOGGING.md`
- [ ] Scheduled/auto backups
- [ ] Bulletin moderation queue
- [ ] Advanced progress visualizations (mastery heatmaps, retention curves)

### Phase 3 — Polish, accessibility, exports
**Build model: Sonnet 4.6** for export formats; **Haiku 4.5** for accessibility CSS /
theme passes; **Opus 4.8** only if SRS-state export hits tricky edge cases.
- [ ] Light theme + Visibility Boost (larger fonts, max contrast)
- [ ] Accessibility modes
- [ ] Export: PDF, Markdown, **Anki**, JSON
- [ ] Final UX polish

---

## Learning-science foundations (user-selectable, combinable)
Socratic + Constructivist · Bloom's Taxonomy progression · Feynman + Retrieval
Practice · Mastery Learning (80–90% threshold) · Deliberate Practice + Desirable
Difficulties · Spaced Repetition (FSRS) + Interleaving.
**Professor guardrails:** prefer Socratic questioning; flag uncertainty
("I'm not entirely confident here…"); cite sources for external knowledge.

## Risks & mitigations
- **VRAM/perf on 24 GB** → 27b Professor (fits) + model router + quantization.
- **Professor hallucinations** → guardrails + citation prompts + user feedback loop.
- **Ingestion quality** → robust local parsing + mandatory user review step.
- **Model swap latency** (27b ↔ 30b-a3b) → make routing/pinning configurable.

## Success metrics (3–6 months)
70–85% long-term retention on retests · ≥65% curriculum completion · reported
confidence increase · Admin/learner NPS ≥70.

## System prompts (to implement)
- **Curriculum co-creation:** "You are an expert curriculum architect… ask about
  goals, granularity, pedagogy mix, resources; ingest uploads; output structured JSON."
- **Professor:** "You are a {personality} AI Professor. Use Socratic questioning;
  flag uncertainty; cite sources; adapt to Learning Profile + current curriculum."
- **Test generation:** "Generate high-quality {types} on {topic} at {Bloom level};
  include plausible distractors; align with selected pedagogy."

## Known follow-ups & tech debt (updated 2026-06-25)

### Resolved
1. ~~**Per-lesson attribution wiring**~~ — RESOLVED 2026-06-25. Learn Mode now
   boosts retrieval using design-time `source_refs`.
2. ~~**Coding test type**~~ — REMOVED 2026-06-25 (security concerns with code
   execution sandbox). Enum value deleted.
3. ~~**FSRS/SRS scheduler**~~ — RESOLVED 2026-06-25. Full FSRS-5 engine with
   review UI, auto-card creation, and interleaved scheduling.
4. ~~**Test type variety**~~ — RESOLVED 2026-06-25. Short answer + essay added
   alongside MCQ, with LLM-based grading.

### Open
1. ~~**Pre-existing type bug:**~~ RESOLVED 2026-06-25. Added `mfa_enabled` to
   frontend `User` interface.
2. ~~**Dashboard type bug:**~~ RESOLVED 2026-06-25. Null-guarded `showConfirmDelete`
   before passing to `confirmDelete()`.
3. **Confidence validation:** live finalize has only been exercised with one small
   upload. Run a multi-source + credibility-scored *web* source finalize to confirm
   end-to-end under load.
4. ~~**Research/URL ingest still synchronous:**~~ RESOLVED 2026-06-25. URL ingest
   now uses BackgroundTasks (same as uploads). Research uses async job with
   progress polling (`/research/async` + `/research/job/{id}`). Sync endpoint
   retained for backward compat.
5. **Research-proposal reliability:** `qwen3.5` proposes `<RESEARCH>` only once
   readiness is complete; the manual research box is the deterministic fallback.

## Next steps (2026-06-25)

### Phase 1 remaining (~5%)
- [x] **LaTeX rendering** (2026-06-25): KaTeX integration via shared
  `$lib/markdown.ts` renderer. `$$...$$` display and `$...$` inline math
  in lessons, Professor chat, ChatPanel, and test results. KaTeX CSS loaded
  globally in root layout.
- **Multi-modal Professor remaining:** code execution display (read-only — no
  sandbox), ComfyUI image generation (:8112).

### Phase 2 priorities
- Bulletin Board: publish, search, rate, fork curricula with attribution
- Scheduled/auto backups
- [x] **Progress visualizations** (2026-06-25): `/progress` page with Chart.js —
  score trend line chart, topic mastery horizontal bars, Bloom's taxonomy radar,
  SRS cards by curriculum stacked bar, retention/stability/difficulty summary.
  Data sourced from existing `/api/tests/stats` + `/api/srs/stats` endpoints.

### Phase 3
- Light theme + accessibility modes
- Anki export format
- Final UX polish pass

## Reference
- Source spec: PATH Executive Summary & Vision (provided 2026-06-13).
- Unified Designer build log: `CURRICULUM_UNIFY_PLAN.md`. Learn Mode: `LEARN_MODE_PLAN.md`.
- API surface: `API_REFERENCE.md`. Lucent-side summary: `memory/aivu_planning.md`.
- Tech stack: FastAPI + SQLModel · PostgreSQL · SvelteKit · LanceDB · Docker Compose.

