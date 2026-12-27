# AIVU Phase 06: deps.sh and the Incus fresh-install matrix

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 05 · **Branch:** `phase-06-deps-incus` · **Gate:** auto

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §7, §10.1 A4/A6, §10.2 R5; `docs/history/DEPLOYMENT_PLAN.md` §8 (dependency manifest), §9 Phase 5; ADR-0005, ADR-0007, ADR-0011 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 05. Owner questions: None.

## Goal
From a fresh Ubuntu 22.04/24.04, Debian 12, Fedora and Arch machine, `install.sh --steps=deps` produces a working backend venv (Python 3.12 via uv), `node_modules` from `npm ci`, Docker with Compose, ffmpeg/ffprobe, a verified Piper voice and Playwright Chromium — shown in throwaway Incus instances.

## Tasks
1. `deps.sh` (called by the `deps` step): package layers per family (apt, dnf, pacman), Docker CE + Compose plugin (or distro docker + compose), Node 22 LTS (NodeSource on apt/dnf, distro or mise elsewhere), uv (official installer, pinned version, checksum), ffmpeg, curl, lsof; nothing installed that is already present at an acceptable version; every action printed before it runs (S8).
2. App layer: `uv venv --python 3.12 backend/.venv`, install from the lock (Phase 02), `npm ci`, Piper voice download with checksum verification, `PLAYWRIGHT_BROWSERS_PATH=0` Chromium install with `--with-deps` where the distro supports it; record versions in `install.state.json`.
3. GPU support: detect the NVIDIA driver for the Ollama tier (Phase 07); do **not** install `nvidia-container-toolkit` by default (ADR-0017 removed the installer's XTTS/`gpu` branch); document the manual step for anyone enabling XTTS in Admin later.
4. `scripts/incus-matrix.sh`: launches `aivu-test-<distro>` instances (VMs where Docker-in-container is awkward), copies the working tree, runs `install.sh --yes --exposure=local --ai=none --steps=deps`, collects logs to `build/incus/`, deletes the instances. Reuse the existing Incus setup on the reference machine; do not change host networking.
5. Fix `./setup` to delegate to `deps.sh`'s app layer so there is one code path.

**Carried from Phase 05 (2026-12-22 15:24 CST):** the `deps` step stub is yours. Step contract (ADR-0021, `install/lib/runner.sh`): replace the stub pair in `install/lib/steps.sh`; `_do` returns 0 done, 1 failed with `FAIL=<key from install/FAILURES.md>` and a one-line `FAIL_DETAIL`, never 4 once built; answers are in `ANSWERS[...]`; machine-wide actions are listed in `step_is_global`. Prove the step with a scenario in `install/tests/` where it helps. Record tool versions in `VERSIONS[...]` (saved to `install.state.json`). Use `aivu_docker` (`install/lib/docker.sh`, runs through `sg docker` after a fresh group add) for every Docker call. `preflight.sh`'s hard gate still demands a host `python3.11`/`python3.12`, which fails on Arch (3.14 only) and newer Fedora although uv provides 3.12: relax that gate as part of this phase (its fixture test `no-python` changes with it). `--steps=deps --yes` needs no `--admin-email` (tested in `install/tests/flags.sh`).
## Out of scope
AI provider setup (07), services/units (09).

## Tests
Incus matrix green on the five images (attach the log summary to the Phase Log); shellcheck; dry-run transcript updated.

## Acceptance criteria
- All five fresh instances reach the app-layer checks (venv imports `app.main`, `npm run build` succeeds, `ffprobe -version`, voice file checksum ok).
- A second run on the same instance is a no-op.
- No change to the reference machine outside the repo and Incus instances it created and deleted.

## Phase-specific docs
docs/guides/INSTALL.md draft (per-distro notes), THIRD_PARTY_NOTICES (any new tool), CHANGELOG. Then the standard close-out checklist.
