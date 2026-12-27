# AIVU Phase 16: CI install matrix and network-posture job

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 10 · **Branch:** `phase-16-ci-install-matrix` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §8, §10.1 A4/A6; `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 13 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 10 (and 11 for the demo fixture if closed). Owner questions: None.

## Goal
Every push proves PATH still installs and works: clean-container installs on Ubuntu 22.04 and 24.04 run the full verification suite, a tiny-model Ollama run proves routing, a second container proves the network posture, and the local Incus matrix covers the other distros before releases.

## Tasks
1. `.github/workflows/install.yml`: `--yes --ai=none --exposure=local` and `--yes --ai=ollama` with one tiny model on ubuntu-22.04 and ubuntu-24.04 runners; verify suite with `--json` uploaded as an artefact; Playwright installed so check 11 runs.
2. Network-posture job: bring up the server profile in containers, assert check 16 from a second container.
3. Optional Bedrock/OpenRouter jobs gated on repository secrets (skipped when absent, never failing forks).
4. `scripts/incus-matrix.sh --all` covers Debian 12, Fedora and Arch with the full suite; documented as the pre-release gate.
5. Keep CI time reasonable (cache, tiny models); document how to run each job locally.

**Carried from Phase 05 (2026-12-22 15:24 CST):** `--yes` defaults to exposure local, AI none, Piper and a demo course, and needs `--admin-email` whenever the admin step runs (ADR-0021). Exit codes: 0 done, 1 preflight failed, 2 bad flags, 3 stopped, 130 interrupted.
**Carried from Phase 06 (2026-12-22 16:00 CST):** `scripts/incus-matrix.sh` already exists (five distros, `--steps=deps`, `--distro=`, `--keep`, logs in `build/incus/`, a normal `aivu` user with passwordless sudo, run twice to prove the no-op, in-VM app-layer checks). Extend it with the profiles and answers, rather than rewriting it. Image names are the `images:` `/cloud` VM variants (Incus instance names cannot contain dots). Fedora uses `fedora/43/cloud`.
**Carried from Phase 09 (2026-12-22 17:46 CST, ADR-0030):** `scripts/incus-services.sh ip|domain|local` proves the three install types on Ubuntu 24.04 VMs (HTTPS with Pebble as the ACME CA for the domain, reboot, off-instance port scan, `manage.sh exposure` round trip with a deck); logs in `build/incus-services/`. Fold its scenarios into `incus-matrix.sh` (profiles per distro) rather than keeping two scripts. VMs need 5 GiB (preflight wants 4 GB).

**Carried from Phase 10 (2026-12-22 19:26 CST, ADR-0031):** `./verify.sh --json` prints `{profile, failed, passed, skipped, checks:[{id,name,status,detail,fix,seconds}]}` and exits with the number of failures; `PLAYWRIGHT_BROWSERS_PATH=0` (verify.sh's default) means the venv's Chromium (`make setup` now installs it). With `--ai=none` the AI checks (6, 7, 12, 14, 18) skip; check 14 also skips for models without a measured speed in `install/model-tiers.tsv` (a tiny CI model has none), and check 16 is server-only. For task 2, `verify.sh --remote https://HOST [--ssh-port=N]` needs only bash and curl on the second container and runs the off-box checks 16, 17 and 20 (full TCP scan); `scripts/incus-services.sh` already runs it from a probe instance, plus `--drills` (published DB port, API docs on, wrong cookie flag, full disk).
## Out of scope
Release automation (18).

## Tests
Workflows green on GitHub (links in the Phase Log); Incus `--all` green.

## Acceptance criteria
- Install workflow green on both Ubuntu versions with the full suite.
- Network-posture job fails when a service is published on 0.0.0.0 (drill).

## Phase-specific docs
CONTRIBUTING.md (CI), README badges, CHANGELOG. Then the standard close-out checklist.

> **From Phase 11 (2026-12-22 22:53 CST, ADR-0032):** `--yes` runs the `demo` step (Piper deck built on the runner, ~10-15 s; the sources stay unembedded with `--ai=none`, which is reported, not a failure); pass `--no-demo` for a job that must not include it. The demo is **not** check 11's fixture (check 11 builds its own deck). To prove the demo in CI, run `./manage.sh demo status --json` (`installed`, `decks_ready: 1`) after the install. `scripts/incus-services.sh <scenario> --demo` adds the demo checks (API, the deck played in Chromium offline and through the media hand-off, remove and reinstall); fold that flag into `incus-matrix.sh` with the scenarios.

> **From Phase 12 (2026-12-22 23:35 CST, ADR-0033):** `scripts/incus-lifecycle.sh` (two Ubuntu 24.04 VMs: backup on one, restore on a fresh one with verify green, update from tag v1.0.0 to v1.0.1, uninstall that keeps data) is Ubuntu-only; extend the matrix to the other four distros where the CI budget allows (the lifecycle library is distro-neutral; only `deps` differs). `install/tests/lifecycle.sh` is already in `make check`.

> **From Phase 15 (2026-12-23 08:19 CST, ADR-0036):** `scripts/incus-docs.sh ubuntu|arch` follows README + INSTALL literally (the blocks after `<!-- doc-run: NAME -->` markers run verbatim, the installer answered on stdin) and records `docs/media/install-ubuntu-2404.cast`; keep it as the docs gate (it is separate from the matrix on purpose: it tests the guide's text, not flags). Its Ubuntu user PATH lacks `/usr/sbin` (Debian's default), which is how the ufw-detection defect was found; give the matrix's Debian run a normal user's PATH too. `make docs` (`scripts/doc_check.py`) is in `make check`, so CI runs it.
