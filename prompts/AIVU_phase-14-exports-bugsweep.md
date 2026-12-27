# AIVU Phase 14: Anki and JSON export/import, known-bug sweep

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 03 · **Branch:** `phase-14-exports-bugsweep` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §9 (exports, known follow-ups), §10.1 A2, §10.3 S10 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 03 (and Phase 11's onboarding/designer quality notes if it closed). Owner questions: None.

## Goal
Learners can take their material with them (Anki decks from review cards, full JSON export that PATH can import back), and the known small-model and reliability issues carried from the old plan are fixed or explicitly deferred.

## Tasks
1. Anki export: review cards/test questions per curriculum to `.apkg` (genanki or equivalent; check licence is AGPL-compatible), with sources in the note fields; endpoint + button.
2. JSON export/import: a versioned schema for a curriculum with lessons, sources metadata, tests and (optionally) the user's SRS state; import into another PATH as a new curriculum owned by the importer; validate strictly (trust boundary).
3. Known bugs: research-proposal reliability on small models (`<RESEARCH>` proposals), multi-source finalize confidence validation under load, onboarding/designer issues noted in Phase 11, anything new in the issue tracker; each fixed with a test or deferred with a reason.
4. Re-check the essay/short-answer grading quality on the 8 GB tier models with the planted-error fixture; if the small Professor misses errors, surface that limitation in the UI (grading confidence note) rather than hide it.

## Out of scope
Bulletin Board import/fork (post-v1).

## Tests
Round-trip JSON export→import test; `.apkg` opens in Anki (manual check, screenshot) and passes a structural test; regression tests for each fixed bug.

## Acceptance criteria
- Anki export and JSON round-trip work.
- Every carried follow-up is fixed (with test) or deferred in the plan with a reason.

## Phase-specific docs
API_REFERENCE.md (export/import endpoints), docs/guides/USER-GUIDE.md, CHANGELOG. Then the standard close-out checklist.

> **From Phase 11 (2026-12-22 22:53 CST): onboarding and designer on the 8 GB tier** (`qwen3:8b` Professor, `qwen3:4b-instruct` fast, scripted learner via the API; transcript summary in the Phase 11 Phase Log). Fix or defer each, with a test:
> 1. **Designer build flattens the curriculum.** The finalize call (fast lane, JSON mode, temperature 0.6) returned a module whose lessons were missing (a lesson emitted as a module: `{"title", "objectives", "resources", "uid"}` with no `lessons` key) and a first module titled like its only lesson, one objective each, although the previous interview turn had produced a good 2 × 2-3 draft. Nothing validates the structure before the UI offers to save it. Candidates: validate (every module has ≥ 1 lesson with ≥ 1 objective) and retry once with the error; fall back to the last well-formed `<CURRICULUM>` draft from the conversation; consider the Professor lane for finalize on small tiers.
> 2. **Onboarding repeats itself and invents profile fields.** It asked the learning-style question twice (once after the learner had answered), ignored the stated goal ("we're focusing on how you learn"), and the saved profile carried `pedagogy: ["Socratic questioning"]` and `pace: "moderate"`, neither said by the learner.
> 3. **Designer readiness ignores what is known.** Readiness started with `goals: false` and `level: false` although the first message and the profile stated both; the interview re-asked the level.
> 4. **The Professor on `qwen3:8b` cites nothing.** Asked about the demo course, it answered from the retrieved chunks (correct figures from Ebbinghaus) but with no `[N]` markers and no References section, despite the prompt; one sentence contradicted itself ("required 33.4 % of the original effort, i.e. the saving was 33.4 %").
> 5. **API robustness:** `POST /api/curricula/design/turn` with `finalize: true` and a message list ending in an assistant turn returns 500 (Ollama: "Failed to initialize samplers" in JSON mode). The UI always appends a user turn, so only API clients hit it; return 422 or append the instruction server-side.
