# AIVU Phase 05: install.sh spine: questions, step runner, state, flags

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 02 · **Branch:** `phase-05-installer-spine` · **Gate:** review

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §5, §10.1 A3/A4, §10.2 R6/R8, §10.3 S2/S8; `docs/history/DEPLOYMENT_PLAN.md` §5 (exact question wording), §9 Phase 4, §6.2 S-4; ADR-0012 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 02 (Phase 03/04 may run in parallel; read their logs if they closed). Owner questions: Owner question 3 is answered (2026-12-22 14:17 CST): Nick asked for a best-guess judgement of good cost with very decent quality. The planning decision (ADR-0016): **OpenRouter with the Best value preset is the recommended answer**; **Local models is recommended instead when the detected tier is ≥ 24 GB VRAM** (decent quality at no cost); on 8-16 GB GPUs Local is offered as the free, private option with a one-line quality note (smaller models grade open-ended answers less reliably). Revisit only if Phase 04's measurements contradict it, and record that in an ADR.

## Goal
`install.sh` exists as a readable, testable spine: preflight, the five questions (Q2 amended for the four providers and hardware tiers), profile derivation, a step runner with retry/skip/abort and resumable state, every flag, and a final summary — proven by dry-run transcripts before it ever touches a machine.

## Tasks
1. `install.sh` + `install/lib/*.sh`: run `preflight.sh` first (reuse its detection), derive the profile from Q1, keep `install.state.json` (0600) with answers, completed steps and versions.
2. Question text in one file (`install/questions.txt` or heredocs) based on the history §5 wording; Q2 rewritten per A3: Local models (with the detected tier and download size), OpenRouter, AWS Bedrock, Other OpenAI-compatible server, Decide later; mark the recommended one per ADR-0016. Q3 refuses weak/default passwords (S2). Q4 becomes **Narration voice** per ADR-0017: Piper (default, voice selectable) · premium voice through OpenRouter (ElevenLabs etc.) · ElevenLabs with your own key; asked on every host (no GPU needed).
3. Step runner: each step = check / do / verify, idempotent, prints what it is doing, on failure offers retry / skip / abort with a one-line cause and fix from the **failure taxonomy** (write it as a table in `install/FAILURES.md`: network, permission, missing package, port busy, Docker group, disk, GPU driver, provider auth); skipped steps re-reported in the summary. Docker group handled with `sg docker` so no logout is needed.
4. Flags: everything in spec §5 plus `--dry-run` and `--steps=` for tests; `--yes` makes every question take its flag value or default and never prompts.
5. Decide S-4 (R8) and record an ADR: how a containerised backend reaches a loopback-only Ollama on server profiles (or why server profiles run the backend natively).
6. Profile branches as stubs that later phases fill: `deps` (06), `ai` (07), `narration` (08), `services`/`exposure` (09), `verify` (10), `demo` (11).
7. Dry-run harness `install/tests/` with a mocked step library producing four transcripts: success, retried step, resumed after interruption, aborted. Commit the transcripts as golden files.

## Out of scope
Actually installing packages (06), provider validation (07), Caddy/units (09).

## Tests
Golden-transcript tests in `make check`; shellcheck clean; `--yes` with every flag combination parses (table-driven test).

## Acceptance criteria
- The four transcripts read clearly to someone who has never seen PATH (Nick reviews them: Gate review).
- A re-run after a simulated interruption resumes at the right step.
- S-4 decided in an ADR.

## Phase-specific docs
install/FAILURES.md, README (installer status), docs/AIVU_ARCHITECTURE.md (installer), CHANGELOG, ADR. Then the standard close-out checklist.
