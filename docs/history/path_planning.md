# PATH — Lucent-side Planning Summary

**Project:** PATH (Personalized Adaptive Training Hub) — `idea/PATH/`
**Full plan:** `idea/PATH/planning.md` (authoritative; this is the Lucent-side pointer).
**Kickoff:** 2026-06-13. **Status:** environment scaffolded, no app code yet.

## What it is
Personal, local-first Personalized Adaptive Training Hub: (1) collaborative Curriculum Designer,
(2) always-on Socratic AI Professor, (3) adaptive FSRS spaced-repetition testing.
User-owned private data; optional forkable Bulletin Board. Dark-first academic UI.

## Confirmed decisions (2026-06-13)
- **Scope this session:** environment only (folder, CLAUDE.md, planning, ports).
- **DB:** PostgreSQL in Docker (multi-user RBAC).
- **Frontend:** SvelteKit. **Backend:** FastAPI + SQLModel.
- **Vector store:** LanceDB (embedded, no port).
- **Auth:** standalone JWT in PATH (RBAC Admin/User), portable to EC2.
- **Service reuse:** share Ollama (:11434) + XTTS (:8300); don't duplicate.
- **Image gen:** deferred to Phase 1 (ComfyUI on reserved :8112).
- **Professor model:** `qwen3.6:27b` (Q4_K_M, ~17 GB) — **not** Llama 70B
  (~40 GB, won't fit 24 GB VRAM). Fast lane `qwen3-30b-a3b`; embeddings
  `nomic-embed-text`. All already installed in Ollama.

## Port block (in `idea/PORTS.md` + `idea/project-health.sh`)
8110 backend · 8111 frontend · 8112 image-gen (Phase 1) · 5433 Postgres ·
8113–8119 reserved. Shared: Ollama 11434, XTTS 8300. LanceDB embedded.

## Phases + build-model recommendation (which Claude builds it)
- **Phase 0 — MVP (4–6 wk):** auth, onboarding, basic Curriculum + Professor,
  MCQ, Docker. **Opus 4.8** (architecture), Sonnet for CRUD.
- **Phase 1 — depth:** full test engine, FSRS/SRS, ingestion, multi-modal.
  **Opus 4.8** for SRS engine; Sonnet for ingestion/SD; Haiku boilerplate.
- **Phase 2 — community/admin:** Bulletin Board, Admin UI, viz. **Sonnet 4.6**;
  Opus for fork/detach integrity; Haiku UI scaffolding.
- **Phase 3 — polish/exports:** accessibility, PDF/MD/Anki/JSON export.
  **Sonnet 4.6**; Haiku for a11y CSS.

## Next step
Phase 0 MVP. Launch in project mode: `cd idea/PATH && claude`.
