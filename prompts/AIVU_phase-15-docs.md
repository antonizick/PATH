# AIVU Phase 15: Documentation for strangers

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 10, Phase 11, Phase 12 · **Branch:** `phase-15-docs` · **Gate:** review

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §5, §6, §10.1 A4/A5, §10.3; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 12 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phases 10, 11, 12 (and 13/14 if closed). Owner questions: None.

## Goal
A stranger succeeds without reading source: the README gets them from clone to a teaching PATH, the guides cover each platform and profile, every verify failure maps to a fix, and SECURITY.md states the real posture.

## Tasks
1. `README.md`: what PATH is (screenshots), hardware/AI choices in plain language (local tiers vs OpenRouter vs Bedrock, indicative costs), the few-command quick-start, links. First five minutes matter most.
2. `docs/guides/INSTALL.md` per platform (Ubuntu server domain/IP, Ubuntu/Debian/Fedora/Arch desktop local, best-effort macOS/WSL2), `TROUBLESHOOTING.md` (from the failure taxonomy and verify fixes), `UPGRADING.md`, `USER-GUIDE.md` (designer, Professor, Learn, tests, review, exports, admin, budgets).
3. `SECURITY.md` in full: service inventory, loopback rule, key storage, IAM policy, budgets, closed registration, MFA, recovery CLI, deferred items (SMTP reset, JWT revocation), how to report.
4. Record an install with asciinema (Incus instance) and link it.
5. Docs lint: every command in the guides executed once in Incus (note which); links checked.

**Carried from Phase 05 (2026-12-22 15:24 CST):** `install/FAILURES.md` is the installer's failure taxonomy, read at run time for the Why/Fix lines; TROUBLESHOOTING expands each key, so keep the keys in step. The four golden transcripts in `install/tests/golden/` show the installer's exact wording.
**Carried from Phase 10 (2026-12-22 19:26 CST):** `docs/guides/TROUBLESHOOTING.md` exists, seeded with every verify check's failure lines and fixes (checked by the Phase 10 drills) and the install-type command table; complete it (installer keys from `install/FAILURES.md`, platform notes) rather than starting over. `./verify.sh --list` prints each check's default fix; the real fix lines are in `backend/app/verify/checks.py`. README now points at `./manage.sh health` first.
## Out of scope
Release notes (18).

## Tests
Link check; commands executed; a fresh reader test (ask Nick, or follow the README literally in a new Incus instance).

## Acceptance criteria
- Following README + INSTALL literally on a fresh Incus Ubuntu and Arch instance yields a working PATH.
- SECURITY.md covers spec §6 and §10.3.

## Phase-specific docs
README.md, SECURITY.md, docs/guides/*, docs/AIVU_ARCHITECTURE.md, CHANGELOG. Then the standard close-out checklist.

> **From Phase 11 (2026-12-22 22:53 CST, ADR-0032):** `docs/guides/USER-GUIDE.md` exists with **First steps** (sign in, the "cannot think yet" bar, the demo course and `./manage.sh demo`, first own course, invites); extend it rather than rewrite. `TROUBLESHOOTING.md` has a demo section. The demo course (*How Memory Works*) is a good subject for the README screenshots and the recorded install (`--with-demo` is the `--yes` default).

> **From Phase 12 (2026-12-22 23:35 CST, ADR-0033):** `docs/guides/BACKUP.md` exists (backup, schedule, restore, update, uninstall, moving machines) and `UPGRADING.md` points to `./manage.sh update`. Phase 15 turns UPGRADING into the finished guide (keep the manual steps for installs not made by `install.sh`), links BACKUP.md from INSTALL, README and the user guide, and adds "back up before you try the model switch" where it fits. Bundles are not encrypted and do not hold `.env`; the guide says so.
> **From Phase 14 (2026-12-22 23:55 CST, ADR-0034):** `docs/guides/USER-GUIDE.md` now has "Taking your material with you" (Export Anki, Export JSON with progress, Import on the Dashboard) and "When an answer looks too sure" (the grading confidence note). Keep both accurate in the final guide; the README feature list should mention the Anki and JSON export and import.
