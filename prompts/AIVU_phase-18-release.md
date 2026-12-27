# AIVU Phase 18: Release v1.0.0 and publication

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 17 · **Branch:** `phase-18-release` · **Gate:** review

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §10.4, §10.2 R10, owner question 5 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 17. Owner questions: Owner question 5 (2026-12-22 14:17 CST): **TBD; keep the repo private for now.** Tag the release in the private repo; ask Nick in-session before making it public or publishing a GitHub release, and expect the answer may still be no.

## Goal
PATH 1.0.0 is tagged with honest release notes and a final report, the reference machine runs the released version, and — only if Nick confirms — the repository is public with a GitHub release.

## Tasks
1. Set the version (backend `app` version, frontend `package.json`, `install.sh`), finalise `CHANGELOG.md` with a timestamped `[1.0.0]` heading.
2. `docs/AIVU_FINAL-REPORT.md`: what was built, deviations, metrics (perf, test counts, scanner results), post-v1 backlog (Bulletin Board, ComfyUI, SMTP reset, offline bundle, GHCR images), and the generated timeline block (markers filled by `scripts/phase_timeline.py`; never a hand-drawn chart).
3. Final Incus matrix + CI green on the release commit; tag `v1.0.0` (annotated) and push the tag.
4. Update the reference machine's instance to the release via the update path; OCC card healthy; OSMods updated.
5. Ask Nick: make `antonizick/aivu` public? publish a GitHub release with notes? Do neither without an explicit yes in this session.

## Out of scope
Post-v1 features.

## Tests
Release-commit CI and Incus matrix green; verify suite green on the reference machine after update.

## Acceptance criteria
- Tag v1.0.0 pushed; final report with generated timeline committed.
- Reference machine on 1.0.0, healthy.
- Publication done only with Nick's explicit confirmation (or recorded as declined).

## Phase-specific docs
CHANGELOG.md, docs/AIVU_FINAL-REPORT.md, README (version), OSMods note, vault note. Then the standard close-out checklist.

> **From Phase 15 (2026-12-23 08:19 CST, ADR-0036):** the README's AI cost figures (OpenRouter Best value ~$0.002 per lesson, Best quality ~$0.045) were read from OpenRouter on 2026-12-23: refresh them, and drop "provisional" wording, when owner question 8's eval has run. Re-record the install cast with `scripts/incus-docs.sh ubuntu` on the release tag so it shows the released version, and re-take `docs/images/` if the UI changed.

> **From Phase 16 (ADR-0037):** the pre-release gate is `scripts/incus-matrix.sh --all --services` (five distros, full install and verification suite, then the Ubuntu server scenarios), plus the green `ci.yml` and `install.yml` runs on the release commit (link both in the final report). The hosted-AI jobs of `install.yml` are skipped without the repository secrets (`OPENROUTER_API_KEY`, `AIVU_AWS_ACCESS_KEY`, `AIVU_AWS_SECRET_KEY`); say so in the report rather than counting them as passed.

> **From planning of Phases 16a/16b (2026-12-23 22:11 CST, ADR-0039):** the final report covers the two inserted phases (admin email change; embed and premium-voice picks, filters and Nick's voice review). If owner question 8 is still open at release, list the provisional embed and voice picks among the known limits.
