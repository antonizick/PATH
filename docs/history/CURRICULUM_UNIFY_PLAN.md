# Curriculum Designer — Unified Build Flow (Plan)

> **Status (2026-06-22): Phases 1–5 complete and live-verified.** All four build
> phases plus cleanup are done. NOTE: the original Phase 5 line about "retiring the
> redundant from-sources front door" was stale — Phases 3–4 made `design/from-sources`
> the unified synthesis engine `finalize()` depends on, so it was kept, not removed.


Merge the three siloed modes (Describe / From-materials / Research-web) into **one
conversation-driven screen**. The dialogue is the spine; materials upload is always
present; web research is model-proposed + user-gated (hybrid). Finalize runs one
synthesis that weaves all three into a curriculum with **per-lesson source attribution**.

Decisions locked with Nick (2026-06-21):
- **Orchestration:** hybrid — model proposes research, user confirms. Upload dock
  sits on the screen at all times; user can drop materials any moment.
- **Citations:** per-lesson source attribution (source_id, title, url, credibility).
- **Sequencing:** ship the unified screen first against existing endpoints, then
  collapse the backend behind it.

Engines that stay untouched: `research.py` (search/score/SSRF), `source_feed`
(prepare_sources / map-reduce), embeddings, ingest pipeline. This is rewiring.

---

## Target screen

```
┌─────────────────────────────┬───────────────────┐
│  CHAT (dialogue spine)      │  LIVE PREVIEW     │
│  • digs until readiness     │  firms up as you  │
│    checklist filled         │  talk; per-lesson │
│  • inline research proposal:│  source badges +  │
│    "[Research][Skip]"       │  credibility once │
├─────────────────────────────┤  synthesized      │
│  📎 ATTACH MATERIALS (always)│                   │
│  drop doc → "how should I    │                   │
│  use this?" → per-src dir.   │                   │
└─────────────────────────────┴───────────────────┘
```

---

## Phase 1 — Unified screen, against existing endpoints
**Goal:** one screen replaces the radio toggle; ships UX immediately, no backend refactor.

- Single layout: chat + persistent attach dock + preview. Kill `mode` radio.
- Upload dock: drop file → existing source-ingest endpoint, **async**, inline status.
  On ready, PATH nudges "how should I use this?" → user reply captured as a chat msg.
- Research: manual "Research this" affordance inside chat → existing `researchTopic`;
  show accepted/rejected with scores. (Model-initiated proposal lands in Phase 3.)
- Finalize: client bridges collected `source_ids` + guidance into existing
  `from-sources`, or `design/turn` finalize. Temporary glue.

**Runtime model:** unchanged (fast for chat).
**Build model — Sonnet.** Scoped Svelte/state work, mechanical.
**Done when:** describe + upload + research all happen on one screen and yield a curriculum.

---

## Phase 2 — Readiness checklist + deeper clarification
**Goal:** make the chat dig 6–7 rounds before it will finalize.

- Rewrite `CURRICULUM_SYSTEM` with an explicit readiness checklist: goals, current
  level, target depth, time budget, scope boundaries, pedagogy mix. Rule: do **not**
  emit `<CURRICULUM>` until the checklist is satisfied or the user forces finalize.
- Emit a lightweight `<READINESS>` signal (e.g. `4/6`) the UI shows as a progress hint.
- Fallback: if the local model won't emit the signal reliably, derive readiness
  heuristically (turn count + keyword coverage) so the UX never blocks.

**Runtime model:** fast (`qwen3-30b`) for the dialogue.
**Build model — Opus.** Prompt behavior-tuning against a flaky local model is iterative/judgment-heavy.
**Done when:** a cold start reliably asks ≥5 distinct clarifying questions before offering to finalize; readiness shown in UI.

---

## Phase 3 — Unified orchestration backend (collapse the endpoints)
**Goal:** `design/turn` becomes the orchestrator; the three front doors become one accumulating thread. Delivers the true hybrid.

- New turn contract: payload carries `attached_source_ids`, per-source **directions**,
  and accepted `research_source_ids`. Server assembles context each turn: conversation
  + attached-source summaries (reuse `prepare_sources` / map-reduce) + vetted web text.
- Research-proposal protocol: model emits `<RESEARCH query="…">` → UI gates
  `[Research][Skip]` → on confirm, run `research.py`, append accepted sources to the
  next turn's context. (Same `<TOKEN>` + JSON pattern already used for `<CURRICULUM>`.)
- Per-source direction capture: free-text, stored as a tagged chat message — simplest,
  no schema churn.

**Runtime model:** fast for turns; mind context budget when many sources attach.
**Build model — Opus.** Architectural refactor of `curriculum.py` + the orchestration protocol; highest-judgment phase.
**Done when:** one session interleaves dialogue + an uploaded doc (with direction) + a model-proposed-and-confirmed web research in a single thread.

---

## Phase 4 — Unified synthesis + per-lesson attribution
**Goal:** replace single-shot `from-sources` with one synthesis weaving dialogue intent + directed materials + vetted web → cited curriculum.

- New synthesis prompt (built from `CURRICULUM_FROM_SOURCES`, drops the
  "don't ask follow-up questions" framing; consumes the full accumulated context).
- **Schema additive change:** each lesson gains
  `sources: [{source_id, title, url, credibility}]`. Optional/additive so existing
  saved curricula still render. Credibility score flows from `research.py` → lesson badge.
- Preview shows per-lesson source badges + scores.
- VRAM discipline preserved: map step (fast) completes **before** the deep pass — never
  hold fast + professor models concurrently.

**Runtime model:** deep (`qwen3.6:27b` professor) for synthesis quality.
**Build model — Opus.** Synthesis prompt + grounding rules + attribution plumbing.
**Done when:** finalized curriculum carries ≥1 attributed source per lesson where material existed; scores visible; thin-source honesty preserved (no fabricated modules).

---

## Phase 5 — Polish, async hardening, deprecate old paths  ✅ DONE
**Goal:** clean up, remove dead code, sync docs.

- ✅ Async ingest: `POST /api/sources/upload` now returns immediately (status=extracting)
  and runs extract→chunk→embed in a FastAPI BackgroundTask with its own DB session
  (mirrors `learn.py`). New `GET /api/sources/{id}` lets the client poll to terminal.
  A 200-page PDF no longer freezes the chat. (URL ingest + research stay synchronous —
  explicit actions, not the inline chat-attach path.)
- ✅ Dead radio-mode code: already removed in Phase 1 (designer was fully rewritten);
  nothing left to delete. `design/from-sources` is KEPT — it's the synthesis engine.
- ✅ Docs: this plan + `planning.md` + `API_REFERENCE.md` updated. `FRONTEND_TODO.md`
  left as-is (it's MFA/user-management scoped, unrelated to the designer).
  Ports/health unchanged — no new ports bound.

**Build model — Sonnet.** Mechanical cleanup + docs.
**Done when:** ✅ async upload non-blocking, no regressions (self-checks + svelte-check green), docs synced.

---

## Open risks / validate-live
- **Context/VRAM budget** for unified synthesis with many sources — map-reduce mitigates;
  confirm on the 24 GB card with a realistic multi-source session.
- **Local-model token reliability** (`<RESEARCH>`, `<READINESS>`) — every protocol token
  needs a graceful fallback so the UX never depends on perfect emission.
- **Migration** — older curricula lack per-lesson `sources`; keep the field optional.

## Suggested order
1 → 2 → 3 → 4 → 5. Phases 1–2 deliver visible value before the refactor; 3–4 are the
heavy lift (Opus); 5 is cleanup. 1 and 2 are independent and could run in parallel.
