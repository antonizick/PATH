# PATH — Learn Mode & Knowledge Ingestion Plan

> The missing pillar: after a curriculum is built, PATH must **compile, store, and
> serve actual teaching material** for self-paced study — sourced from AI
> generation, internet research (with vetted citations), AND user-uploaded
> documents — with the Professor docked alongside for in-context questions.
>
> **Status:** approved 2026-06-21. Build sequentially, Phase 0 → 5.
> **Doc location:** `/home/nick/dev/lucent/idea/PATH/LEARN_MODE_PLAN.md`

## 0. Two layers — do not conflate

| Layer | When | Who runs it |
|-------|------|-------------|
| **Build-time** | Now, constructing PATH | **Claude** models (Sonnet/Opus/Haiku) — the per-phase table below is *only* which Claude writes the code. Scaffolding, discarded once built. |
| **Run-time** | Every actual learning operation | **Local open-source models via Ollama only** — no Claude, no cloud. Private, on Nick's GPU. |

Run-time model router (configurable in Admin UI):

| Run-time job | Local model |
|--------------|-------------|
| Professor / deep reasoning | `qwen3.6:27b` |
| Curriculum gen, lesson compilation, fast tasks | `qwen3-30b-a3b` |
| Embeddings (ingestion + RAG retrieval) | `nomic-embed-text` |

The only run-time internet calls are the deliberate web-research fetches (Phase 4);
even the credibility *judgment* about those sources runs on a local model.

## 1. Vision

Three content sources feed one knowledge corpus per curriculum:

1. **AI-generated** — local model writes lessons from the curriculum + learner profile.
2. **Internet research** — PATH searches the web, fetches pages, scores source
   credibility, extracts, and cites.
3. **User uploads** — PDFs, MS Office (docx/pptx/xlsx), plain text/markdown, URLs.

Two new capabilities flow from that corpus:

- **Curriculum *from* sources** — "upload a flight-sim PDF → get a curriculum,"
  or "research effective stock trading → get a curriculum."
- **Learn Mode** — self-paced reading view over compiled, cited lessons, with the
  Professor available inline.

New flow: `onboarding → designer (scratch OR from-sources) → compile course →
LEARN (read self-paced + Professor inline) → tests`.

## 2. Current state (what exists today)

- Stack: FastAPI + SQLModel · Postgres (Docker :5433→5432) · SvelteKit · LanceDB
  (in stack, **not yet used**) · Ollama `:11434`. Backend :8110, frontend :8111.
- Backend models (`backend/app/models.py`): User, Curriculum, Session, Assessment,
  BulletinItem, Backup, ActivityLog, ModelConfig.
- `Curriculum.structure` is a JSON tree of `modules → lessons → objectives +
  resource pointers` — **a skeleton with no lesson bodies**.
- Routers: auth, onboarding, curriculum (`design/turn` chat + CRUD), professor
  (SSE Socratic chat), tests (MCQ gen), sessions, users, admin.
- Prompts in `backend/app/prompts.py`. Migrations: hand-rolled in
  `backend/app/migrations.py`. LLM calls via `backend/app/ollama_client.py`
  (`chat_with_meta`, `chat_stream`, `ModelRole`).
- Frontend routes: onboarding, designer, professor, tests, admin, settings, login.
- **Missing:** any teaching-content layer. This plan adds it.

## 3. Architecture

```
            ┌──────────── INGESTION ────────────┐
 uploads ──▶│ extract → chunk → embed (nomic) ──▶│──▶ LanceDB (vectors + meta)
 URLs ─────▶│   (pdf/docx/pptx/xlsx/url)         │        ▲   per-curriculum corpus
 web search▶│   credibility scoring (web only)  │        │
            └────────────────────────────────────┘        │
 Source table (Postgres): provenance, status, credibility, file path
                                                           │ retrieval (top-k)
   Designer ── grounds curriculum proposal ◀───────────────┤
   Lesson compiler ── RAG-grounds + cites lesson body ◀─────┤
   Professor ── RAG-grounds + cites answers ◀───────────────┘
```

- **Vector store:** LanceDB (already in stack, embedded — no new service).
- **Embeddings:** `nomic-embed-text` via Ollama (already installed).
- **Chunks** live in LanceDB keyed by `source_id` + `curriculum_id`; raw files on
  disk under the owner's storage quota (`User.storage_quota_mb` already exists).

## 4. Data model (Postgres additions)

```
Source        id, owner_id, curriculum_id?, origin(upload|web|generated),
              kind(pdf|docx|pptx|xlsx|txt|md|url|web_search),
              title, url?, file_path?, bytes,
              status(pending|extracting|chunked|embedded|failed),
              credibility(JSONB: score 0-1 + rationale + signals), error?,
              created_at, updated_at

Lesson        id, curriculum_id, module_idx, lesson_idx, title,
              body(markdown, Text), citations(JSONB: [{source_id, quote, url}]),
              model, version, status(pending|compiling|ready|failed),
              completed(bool), last_viewed_at, created_at, updated_at
              # lucent: single-owner ceiling — split content vs. per-user
              # progress when curricula become shareable/forkable

(LanceDB)     chunk table: vector, text, source_id, curriculum_id,
              module_idx?, lesson_idx?, ordinal, url?, credibility
```

## 5. Pipelines

**Ingestion (uploads/URLs):** store raw → extract text (pypdf/pdfplumber,
python-docx, python-pptx, openpyxl, trafilatura for URLs) → chunk (~800 tok,
overlap) → embed → LanceDB. Async with status on the `Source` row.

**Web research:** query → search (keyless `ddgs` first; SearXNG upgrade) → fetch
top-N (httpx) → **credibility score** (heuristics: HTTPS, domain reputation/TLD,
recency, author presence + a local LLM judge that returns score + rationale) →
drop low-confidence → extract (trafilatura) → chunk → embed → LanceDB tagged
`origin=web` with provenance.

**Curriculum from sources:** ingest first, then designer retrieves over the new
corpus and proposes a grounded module/lesson tree (same `<CURRICULUM>` contract).

**Lesson compilation (RAG):** per lesson, retrieve top-k chunks across corpus →
generate body grounded in them → emit inline citations + references list. Thin
corpus → optionally trigger web research to fill the gap, then re-retrieve.

**Professor (RAG):** retrieve over the same corpus; answers cite sources; receives
the current lesson as context when docked in Learn Mode.

## 6. Phased plan (build-time Claude model per phase)

> Model rationale: **Sonnet** for well-scoped wiring that mirrors existing
> `curriculum.py`/`professor.py` patterns. **Opus** for the judgment-heavy bits —
> pedagogy/citation prompts, retrieval quality, credibility assessment,
> document→curriculum synthesis. **Haiku** for mechanical UI states/components.
> Every phase ends with at least one runnable check (project code philosophy).

### Phase 0 — Source storage + extraction (no AI yet) · **Sonnet**
- `Source` model + migration; multipart upload + URL ingest endpoints.
- Per-type text extraction (pdf/docx/pptx/xlsx/txt/md/url).
- Disk storage honoring `storage_quota_mb`.
- Frontend: upload UI + source list with live status.
- **Acceptance:** upload a PDF and a .docx via the UI → both appear in the source
  list with extracted-text length shown; URL ingest extracts article text; oversize
  upload rejected with a clear message.

### Phase 1 — Vector layer: chunk + embed + retrieve · **Sonnet**
- Chunker, Ollama embedding client, LanceDB table + retrieval helper.
- Wire ingestion → embedding (async) with status transitions.
- `/api/search?curriculum_id=&q=` debug endpoint returning top-k chunks.
- **Acceptance:** after ingesting a source, `/api/search` returns relevant chunks
  ranked by similarity; `Source.status` advances pending→…→embedded.

### Phase 2 — Learn Mode core: RAG lesson compiler + reading UI · **Sonnet build + Opus prompt/RAG pass**
- `Lesson` model; `LECTURE_SYSTEM` prompt (grounded, cited).
- `routers/learn.py`: `compile/{curriculum_id}` (idempotent, per-lesson RAG),
  `list`, `read`, `progress`.
- `/learn` route: tree nav + reading pane + citations + **docked Professor**
  (passes current-lesson context); Professor gains RAG grounding + citations.
- **Opus** tunes the lecture/citation prompt and retrieval quality.
- **Acceptance:** compile a curriculum → every lesson has a stored markdown body
  with citations to real ingested chunks; `/learn` renders the tree + lessons +
  progress; Professor answers cite sources.

### Phase 3 — Curriculum *from* sources · **Opus prompt + Sonnet wiring**
- Designer "from materials" mode: ingest → propose grounded curriculum tree.
- **Acceptance:** upload a flight-sim PDF → designer proposes a coherent curriculum
  whose modules/lessons trace back to the document.

### Phase 4 — Internet research + credibility validation · **Opus judgment + Sonnet plumbing**
- Web search (`ddgs` → SearXNG path), fetch, extract, credibility scoring.
- "Research this topic" action in designer + auto gap-fill during compile.
- **Acceptance:** "effective stock trading" research returns sources with
  credibility scores + rationale; low-confidence sources excluded; resulting
  lessons cite the vetted sources.

### Phase 5 — Polish: async jobs, quotas, source mgmt, re-compile · **Sonnet + Haiku**
- Background job + progress streaming for long ingest/compile/research.
- Quota enforcement, source CRUD, per-lesson regenerate, error/empty states.
- **Acceptance:** long operations show live progress; quota enforced; sources
  deletable (cascades to chunks); a single lesson regenerates without re-compiling
  the course.

## 7. New dependencies

Python: `pypdf` (or `pdfplumber`), `python-docx`, `python-pptx`, `openpyxl`,
`trafilatura`, `httpx` (present), `ddgs`, `lancedb`. Frontend: a markdown renderer
for the reading pane.

## 8. Decisions made (recommendations, not blockers)

- **Web search provider:** start with keyless `ddgs` (zero setup, fits local-first);
  upgrade path to self-hosted **SearXNG** if quality/rate-limits demand. SearXNG
  would need a port → **reserve 8113** and update `idea/PORTS.md` +
  `idea/project-health.sh` (mandate). No new port until then.
- **Generation model at run-time:** fast model (`qwen3-30b-a3b`) for batch volume;
  per-lesson "deepen with Professor model" (`qwen3.6:27b`) option.
- **Credibility:** heuristic + local-LLM score surfaced to the user *with
  rationale* — guidance, never asserted as ground truth.

## 9. Risks

- **Hallucinated citations** — cite only retrieved chunks; show the source list;
  never fabricate references.
- **Web research latency/reliability** — async + cache; degrade to generated-only.
- **Office/PDF extraction edge cases** (scanned PDFs, complex layouts) — OCR out of
  scope; flag unextractable sources rather than failing silently.
- **VRAM** — embeddings + 27B professor + 30B generation must be sequenced, not
  concurrent, on the 24 GB card.

## 10. Build orchestration

- Built by Claude **subagents launched with a per-phase model override** — Nick
  does **not** switch models from the CLI. Opus orchestrates; each phase runs in a
  fresh subagent (own context window) that reads this doc as the source of truth.
- Phases are sequential (each depends on the prior). Review between phases.
- Subagents stay in scope: only `idea/PATH/`; never broad-kill processes; never
  start/stop shared long-running services; install Python deps into
  `backend/.venv`.
