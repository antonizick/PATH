# AIVU Phase 11: Demo course and first-run experience

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 10 · **Branch:** `phase-11-demo-first-run` · **Gate:** review

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §5 Q5, §10.1 A2; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 10 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 10. Owner questions: Ask Nick to approve the demo topic and outline before building it (Gate review).

## Goal
Within a minute of finishing the install, a new owner can click something and hear PATH teach, and every empty screen tells them what to do next.

## Tasks
1. Choose and draft the demo curriculum (short, broadly useful, licence-clean sources: public domain or CC-BY, attributed): 2-3 lessons, a handful of sources, one pre-built narrated deck and a short test. Ask Nick to approve the topic/outline.
2. Seed format in `install/demo/` (JSON + media), idempotent `./manage.sh demo install|remove`, used by Q5/`--with-demo` and by verify check 11 in CI.
3. First-run experience (Phase 07 note: choosing "Decide later" writes no AI settings, so an unconfigured router is exactly the state the banner must detect; `backend/scripts/installer_ai.py cross-check` is a ready-made "every lane present" test): admin banner when any lane is unset or a model is missing (links to Admin → Model Router with the hardware suggestion); invite-a-user hint; empty states on Learn, Review, Tests, Sources.
4. Onboarding sanity on the small (8 GB tier) models: run the conversational onboarding and the designer once end to end, note quality issues for Phase 14.

**Carried from Phase 05 (2026-12-22 15:24 CST):** the `demo` step stub is yours; it is in the step list only when `ANSWERS[demo]` is `yes` (Q5, `--with-demo`/`--no-demo`). Step contract (ADR-0021, `install/lib/runner.sh`): replace the stub pair in `install/lib/steps.sh`; `_do` returns 0 done, 1 failed with `FAIL=<key from install/FAILURES.md>` and a one-line `FAIL_DETAIL`, never 4 once built; answers are in `ANSWERS[...]`; machine-wide actions are listed in `step_is_global`. Prove the step with a scenario in `install/tests/` where it helps.
**Carried from Phase 10 (2026-12-22 19:26 CST, ADR-0031):** `./verify.sh` (`./manage.sh health`, the installer's last step) is the suite; the `demo` step runs before `verify`. Check 11 builds its **own** deck from `backend/app/verify/deck.py` (no demo needed), so the demo course is not a prerequisite of verify; a first-run banner can call `./verify.sh --json` (or `installer_ai.py cross-check` for the AI lanes alone) to show what still needs setting up. A "Decide later" install skips the AI checks with a reason (`_ai_pending` in `checks.py`).
## Out of scope
Bulletin Board (post-v1).

## Tests
`--with-demo` Incus install lands on a populated Learn screen; demo deck plays; remove is clean.

## Acceptance criteria
- A `--with-demo` install shows the demo course with a playable narrated deck.
- Nick approved the demo content.

## Phase-specific docs
docs/guides/USER-GUIDE.md (first steps), CHANGELOG. Then the standard close-out checklist.

> **From Phase 08 (2026-12-22 17:35 CST):** build the demo deck's audio with Piper (`tts.synthesize(..., engine="piper")`, the default `en_GB-cori-medium` voice, CC BY 4.0: credit it in the demo's notices) so it works offline and never needs a key; `backend/tests/test_deck_browser.py` shows the whole build-and-play pipeline from a fixed spec with no model call. The deck is stored with its audio, so playing it costs nothing even when a premium voice is later switched on.
