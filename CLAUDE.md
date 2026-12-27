# PATH (AIVU): Agent Instructions

These rules apply to every AI agent working in this repository. They are **mandatory**.

## What this project is
PATH (Personalized Adaptive Training Hub; code name and repo **AIVU**) is a self-hosted, local-first AI tutor: a conversational Curriculum Designer with web research and source ingestion, a streaming Socratic AI Professor grounded by RAG with `[N]` citations, Learn Mode lessons with narrated slide decks, and adaptive testing with FSRS-5 spaced repetition. The goal of the current plan is that **anybody can download, install and use it** (installer, hardening, verification, lifecycle, docs, everyday polish). Stack: FastAPI + SQLModel (Python 3.12, `backend/`), SvelteKit + adapter-node (`frontend/`), PostgreSQL 16 in Docker, LanceDB (embedded), Piper TTS (bundled), Playwright + ffmpeg for video, model router over Ollama / AWS Bedrock / OpenAI-compatible + OpenRouter (being added). Entry points: `./setup`, `./deploy.sh [up|serve|health|stop|restart]`, `./manage.sh`, `preflight.sh`; `install.sh`, `deps.sh`, `verify.sh` are being built.

## Naming and timestamps (mandatory)
- **Project prefix: `AIVU`.** Project documents are named `AIVU_<NAME>` (`AIVU_IMPLEMENTATION_PLAN.md`, `docs/AIVU_DECISIONS.md`, `prompts/AIVU_phase-NN-<slug>.md`…) so they can be told apart from other projects' documents without their path. Any new project-specific document gets the prefix. `CLAUDE.md`, `README.md`, `LICENSE`, `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md` and the like keep their conventional names.
- **Timestamps everywhere a date is recorded** (Phase Log, ADRs, amendments, owner questions, vault log, "Last updated"): `YYYY-MM-DD HH:MM TZ`, from `date '+%Y-%m-%d %H:%M %Z'` at the moment you write it. Never a bare date, never guessed.

## Source-of-truth documents (read before working)
| File | Purpose |
|---|---|
| `docs/AIVU_SPECIFICATION.md` | Canonical spec. **The Amendments section overrides earlier sections.** |
| `AIVU_IMPLEMENTATION_PLAN.md` | Phase table, status, owner questions, phase log. **Keep it accurate.** |
| `prompts/AIVU_shared-instructions.md` | Conventions and close-out checklist for every phase |
| `prompts/AIVU_phase-NN-*.md` | The prompt for the phase you are executing (start sessions with `/phase`) |
| `docs/AIVU_DECISIONS.md` | ADR log; append, never rewrite |

## Mandatory documentation upkeep
Documentation is part of the deliverable. A phase is **not complete** until all of the following are done:
1. `AIVU_IMPLEMENTATION_PLAN.md`: set the phase's status as icon plus word (`🔄 In progress` when you start; `✅ Complete` or `⛔ Blocked` at the end) and add a timestamped Phase Log entry whose **first bullet is the Timeline** (`started` = the claim commit's time, `finished` = `date` as your last step, `merged`, any `blocked` interval; format in the plan's Phase Log header), then built, deviations, follow-ups, tests. **`🔄 In progress` must be committed to `main` before any other work** (the claim protocol in `prompts/AIVU_shared-instructions.md` §1a), because parallel agents read the status from `main`. A status that exists only on a phase branch or in a worktree does not count.
2. `CHANGELOG.md`: add entries under `[Unreleased]`.
3. Update every affected document: README, SECURITY, `docs/AIVU_ARCHITECTURE.md`, guides, THIRD_PARTY_NOTICES, `.gitignore` / `.dockerignore`.
4. `docs/AIVU_DECISIONS.md`: add an ADR for any non-trivial choice or deviation. If the spec changes, add an amendment.
5. **Later phase prompts:** if your work changes an assumption a later prompt relies on, edit that prompt.
6. The Obsidian project note `/home/nick/Documents/02 Projects/AIVU Implementation Plan.md`: update the status table (icons), the `updated:` field and add a timestamped log line.
7. Any host OS change must also be documented in `/home/nick/Documents/04 Resources/OSMods/` (read its README first).

## Risk rule (mandatory)
Sessions may run with bypassed permissions. **If an action looks high-risk, irreversible or a bad idea, stop and ask Nick instead of doing it.** In an interactive session, ask. In a hands-off session (`/phase NN --auto` or `PHX_AUTO=1`, started by PhaseHypervisor), block the phase with the question recorded (block-with-question, `prompts/AIVU_shared-instructions.md` §1b). Examples: deleting data you did not create, touching another project's files outside the scope your prompt names, changing system-wide config not covered by the prompt, spending money beyond a stated cap, making a repo public, publishing a release, force-pushing shared history.

## Engineering rules
- Stay within the phase's scope; record out-of-scope findings as follow-ups in the Phase Log.
- Tests, lint and type checks must pass before a phase closes. Run `make check` (ruff lint and format, pytest on a scratch Postgres, shellcheck, svelte-check at error level, frontend build, gitleaks); it must be green. Tests never use the live database or ports.
- Never commit secrets, personal data, private recordings, model weights or `.env` files.
- Follow the security and privacy baseline in the spec's Amendments.
- Pin and lock dependencies, and check licences before adding one.
- Git: branch `phase-NN-<slug>` in its own worktree `../aivu-phase-NN`; the main checkout stays on `main`. Conventional Commits, commit at checkpoints. **Git authority (standing instruction from Nick):** commit, merge, push and create **private** GitHub repos without asking, at checkpoints and at close-out. Only making a repo **public**, publishing a GitHub **release**, or force-pushing shared history needs Nick's explicit confirmation (in hands-off mode: block-with-question). If an action looks high-risk or a bad idea, stop and ask anyway.
- Reference machine: HP Omen laptop (`omen`), Arch + Omarchy (kernel 7.3, Hyprland), NVIDIA RTX 2070 Max-Q **8 GB**, 12 threads, 31 GiB RAM, Docker 29 + Compose v5, system Python 3.14 (use uv's 3.12), Node 26 via mise, uv 0.13, Incus (disposable test VMs; ADR-0007). **A live PATH instance runs here** from `~/Work/aivu` as OCC card `path` (`occ-path.service`, ports 8130/8131/5434, volume `path_pgdata`, models `qwen3:8b`/`qwen3:4b-instruct`/`nomic-embed-text` on the shared `prometheus-ollama.service`; ADR-0013, OSMods "PATH in OCC"). Do not break it, never drop `path_pgdata`, and never stop or restart Ollama (shared with Prometheus and Open WebUI) without telling Nick. Use the phase worktree with **its own ports and database** (e.g. `--port-base` or a scratch `.env`) for tests.

## Architecture invariants (carried from the legacy CLAUDE.md; keep them true)
- **Development hosts are not deployment targets** (spec §6, `docs/history/DEPLOYMENT_PLAN.md` §4.1). Machine-global changes (firewall, system units, ports 80/443, system users, `/etc`, Ollama drop-ins) are authored for the installer and verified in Incus, never applied to this laptop. Before any hardening change ask: (1) if wrong, does anything outside PATH break? (2) does it do the same job here as on a tenant?
- **Loopback by default** for every service; Docker port publishing bypasses `ufw`, so the bind is the control.
- **Model router:** call sites pass only a `role` (`ModelRole.professor` / `.fast` / `.embed`); provider and model come from `backend/app/providers/router.py` (DB → env precedence). Essay grading and lesson writing stay on Professor.
- **Embeddings are dimension-aware** (`vectorstore.py`, `backfill.py`): every retrieval call stays scoped by `curriculum_id` or `source_id`, and each source is written in a single `store_rows` call. An unscoped search breaks lazy migration.
- **Outbound fetches** go through `net_fetch.py` (SSRF guard). Never call `httpx` directly on a user-supplied URL.
- **Code philosophy:** YAGNI → stdlib → platform feature → existing dependency → one line → minimum code. No unrequested abstractions; deletion over addition. Mark intentional simplifications `# lucent: <ceiling>, <upgrade path>` (kept for history; new ones may use `# aivu:`). Non-trivial logic leaves one runnable check. Never simplify away trust-boundary validation, data-loss handling, security or accessibility.
