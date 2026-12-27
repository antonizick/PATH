# AIVU: PATH Specification

> **Amendments override earlier sections.** Section 10 (Amendments) was written at the Phase 00 planning session and supersedes any conflicting text in sections 1-9 and in the historical documents they cite.

PATH (Personalized Adaptive Training Hub; code name and repo name **AIVU**) is a local-first, self-hosted learning platform for self-directed adult learners. This specification is assembled from the project's own documents as they stood at commit `45eabf4` (2026-12-22): `README.md`, `docs/history/planning.md` (product plan), `docs/history/DEPLOYMENT_PLAN.md` (the "stranger installs it" plan, phases 0-13) and `docs/history/DEPLOYMENT_PLAN_AUDIT.md`. Sections 1-9 restate them with formatting fixes only. Where a section summarises a long historical section instead of copying it, the historical section is **incorporated by reference** and named exactly (ADR-0002).

---

## 1. Purpose

A personal, local-first Personalized Adaptive Training Hub with three integrated parts:

1. a collaborative **Curriculum Designer**,
2. an always-available 1:1 Socratic **AI Professor**,
3. **Adaptive Testing** with FSRS-style spaced repetition.

User-owned private data. An optional public, forkable Bulletin Board. Local-first (Ollama), optional hosted AI (AWS Bedrock) and optional cloud deployment.

**Learning-science foundations** (user-selectable, combinable): Socratic + Constructivist · Bloom's Taxonomy progression · Feynman + Retrieval Practice · Mastery Learning (80-90 % threshold) · Deliberate Practice + Desirable Difficulties · Spaced Repetition (FSRS) + Interleaving.
**Professor guardrails:** prefer Socratic questioning; flag uncertainty ("I'm not entirely confident here…"); cite sources for external knowledge.

**Success metrics (3-6 months of use):** 70-85 % long-term retention on retests · ≥ 65 % curriculum completion · reported confidence increase · admin/learner NPS ≥ 70.

## 2. What works today (verified 2026-12-22 on the reference machine)

- Auth + RBAC (Admin/User), MFA (TOTP), invite-only registration, login lockout, admin recovery CLI (`./manage.sh user …`, `./manage.sh invite`).
- Conversational onboarding → Learning Profile.
- **Unified Curriculum Designer**: one conversation that describes, ingests materials and researches the web; readiness-gated interview; model-proposed, user-gated web research; deep synthesis with per-lesson source attribution and credibility; **Spitball Ideas** brainstorming mode.
- **Resource ingestion**: PDF/URL/file → extract → summarise → embed; async uploads; SSRF-safe fetching (`net_fetch.py`).
- **LanceDB RAG**, dimension-aware embedding spaces with lazy per-source migration.
- **Streaming Socratic Professor** with `[N]` citations and uncertainty flags.
- **Learn Mode**: RAG-compiled lessons (async compile, regenerate, progress), KaTeX.
- **Lesson media**: narrated slide decks (Piper CPU TTS bundled; XTTS and Polly optional), deck imagery, video export (Playwright + ffmpeg).
- **Adaptive Testing**: MCQ (deterministic grading), short answer and essay (LLM-graded, rubric breakdown); retake/scramble/regenerate; mastery vector feeds SRS.
- **FSRS-5 spaced repetition** with interleaving and a stats dashboard; `/progress` charts.
- Exports: Markdown + PDF for curricula and test results.
- Admin panel: users, quotas, per-user weekly AI budgets, model router (per-lane provider, advanced overrides, embed migration), activity and curriculum-operation logs, announcements.
- Security already landed (old plan Phase 1/2): closed registration, rate limiting, security headers, 48 h JWT, SSRF guard (S-1), redacted anonymous `/api/health` (S-2), loopback-bound Postgres.
- `preflight.sh` (old plan Phase 3): read-only host detection.

**Not yet:** an installer, a service lifecycle, TLS/exposure, a verification suite, backups, light theme/accessibility modes, Anki export, Bulletin Board, multi-modal Professor (ComfyUI image generation, code-execution display).

## 3. Architecture

```
  Browser ◄──► SvelteKit frontend (:8111 default)
                    │ REST / SSE (Vite proxy in dev; single origin behind Caddy on servers)
               FastAPI + SQLModel backend (:8110 default)
               JWT auth, RBAC, model router, jobs, media, admin
          ┌──────────┼──────────────┬───────────────────┐
   PostgreSQL 16   LanceDB        Model providers       Narration
   (Docker,        (embedded,     Ollama (local) /      Piper (bundled) /
   :5433 default)  dimension-     Bedrock (hosted)      XTTS (GPU, optional) /
                   keyed tables)                        Polly (AWS, optional)
```

**Stack:** FastAPI + SQLModel · PostgreSQL 16 (Docker) · SvelteKit (adapter-node) · LanceDB (embedded) · Docker Compose · standalone JWT auth.

**Core data models:** `User` (profile, learning prefs, role, quota) · `Curriculum` (versioned JSON + resources) · `Session` (Professor interactions) · `Assessment`/test results · `ReviewCard` (FSRS) · `Backup` (model exists, no routes) · `ModelConfig` (router config persisted in DB) · activity and operation logs.

**Default port block:** backend 8110, frontend 8111, Postgres 5433 (host → container 5432), 8112 reserved for image generation. Configurable via `.env` (`BACKEND_PORT`, `FRONTEND_PORT`, `DB_PORT`) since commit `45eabf4`.

## 4. Runtime model router

Each lane (`ModelRole.professor` / `.fast` / `.embed`) picks a **provider** independently in Admin → Model Router; DB config takes precedence over `.env`.

| Lane | Used for |
|---|---|
| **Professor** | Socratic tutor chat, deep from-sources curriculum synthesis, essay grading, lesson-content writing |
| **Fast** | Curriculum-design chat + JSON finalize, short-answer grading, MCQ/test generation, onboarding chat, research credibility judge |
| **Embed** | Vectorises sources/curricula/lessons into LanceDB |

Essay grading and lesson writing run on Professor because an A/B test (2026-07-23) showed a small fast model misses planted factual errors in open-judgment prose. The split is per call-site.

Provider layer: `backend/app/providers/` — `base.py` (`LLMProvider` Protocol, `ChatResult`, `ModelRole`), `ollama.py`, `bedrock.py` (Converse/ConverseStream, reasoning defaults, admin extra-fields override, `BedrockEmptyOutputError`), `router.py` (role → provider + model, DB → env precedence, 10 s cache). `ollama_client.py` is a back-compat shim.

Embeddings are dimension-aware: LanceDB tables keyed by `(provider, model, dim)`; switching the embed model takes effect immediately and old chunks migrate lazily per source on first query (`backfill.py`). **Every retrieval must stay scoped by `curriculum_id` or `source_id`.**

Ollama defaults (written for a 24 GB GPU): `qwen3.6:27b` Professor, `qwen3-30b-a3b` fast, `nomic-embed-text` embed.

## 5. Deployment target experience (from `docs/history/DEPLOYMENT_PLAN.md` §1, §4, §5)

**Objective:** anyone with a fresh machine runs a few commands, answers five questions and ends up with a working PATH: an admin account, working AI, working narration, working presentations, no further configuration.

```bash
git clone https://github.com/antonizick/aivu.git /opt/aivu   # location per profile, see §10 R6
cd /opt/aivu
bash install.sh
```

`install.sh` detects the OS and what is present, asks the questions, installs what is missing, brings the stack up (behind TLS on servers), verifies it end to end, and prints the URL, the login and next steps. Every step is idempotent, reports itself and offers retry / skip / abort; skipped steps are re-reported in the summary; `install.state.json` makes re-runs resume.

**Profiles** (derived from question 1): `server-domain` (containers + Caddy + Let's Encrypt, systemd), `server-ip` (same, self-signed certificate), `local` (native backend + frontend, Postgres in Docker, loopback only, no TLS), plus the `gpu` modifier (XTTS container). Both server profiles are one code path differing only in certificate. `./manage.sh exposure` changes the choice later.

**The five questions** (exact wording in `docs/history/DEPLOYMENT_PLAN.md` §5, incorporated by reference; Q2 is amended in §10 A3): Q1 how people reach PATH (domain / IP / only this computer, with a DNS pre-check); Q2 how PATH thinks (AI provider); Q3 admin account (no default password ever reaches a running install); Q4 better narration (XTTS, only if a GPU and driver are detected; non-commercial model licence stated); Q5 demo course.

**Flags:** `--exposure=domain:HOST|ip|local` · `--ai=…` · `--yes` · `--admin-email=` / `--admin-password-file=` · `--skip-models` · `--with-demo` / `--no-demo` · `--port-base=N` · `--app-dir=DIR` · `--reconfigure` · `--uninstall`.

**Scope and non-goals:** one PATH instance per host; not hosted SaaS, not Kubernetes, not multi-instance, not Windows-native, not air-gapped; **no telemetry, ever**. A fresh install is a blank tenant: nothing from any development machine travels.

## 6. Security posture (from `docs/history/DEPLOYMENT_PLAN.md` §6, incorporated by reference)

An internet-reachable PATH is a metered AI endpoint plus an authenticated media store. Rules carried forward:
- Exactly one public listener (Caddy) on server profiles; every other service binds loopback, and new services inherit the rule. Docker port publishing bypasses `ufw`, so the bind is the control and `ufw` is defence in depth.
- Registration closed by default (invites); login lockout; per-user AI budgets; security headers; SSRF guard on every outbound fetch; anonymous health payload redacted.
- Origin/Referer headers are CSRF defence on cookie routes only, never access control.
- Account recovery is the admin CLI in v1 (no SMTP).
- Open findings at handover: S-2's `/docs` half and full `/media` gating; S-4 (compose `app` profile reaches Ollama via the Docker bridge, incompatible with a loopback-only Ollama); S-6 (dev server exposed on the old alpha funnel, accepted for that host only).
- **Development hosts are not deployment targets** (old §4.1): machine-global hardening (firewall, system units, ports 80/443, system users, `/etc`) is authored for the installer and verified on disposable targets, never applied to a developer's shared workstation.

## 7. Install layout and dependency carriage (from `docs/history/DEPLOYMENT_PLAN.md` §7, §8, incorporated by reference)

The installer creates the service user, the directory tree, `.env` (mode 0600), the database volume, units, and the data paths (`backend/media/`, `backend/uploads/`, `backend/lancedb/`). Dependencies are installed by the platform's package manager where possible, pinned, verified; the install requires internet; the only runtime network fetches are user-initiated (research, URL ingest) plus deck imagery (on by default, every failure non-fatal).

## 8. Definition of "working": the verification suite (from `docs/history/DEPLOYMENT_PLAN.md` §9 Phase 9)

| # | Check | A failure means |
|---|---|---|
| 1 | Postgres accepts a connection | container down / port taken |
| 2 | Schema matches the models (every table and column) | schema drift |
| 3 | Backend `/api/ping` 200 | backend not up |
| 4 | Frontend serves HTML | build failed |
| 5 | Admin login succeeds | bootstrap failed |
| 6 | Model router answers a real 5-token prompt | provider missing or denied |
| 7 | Embeddings return a vector of the expected dimension | embed lane misconfigured |
| 8 | Narration synthesises 2 s of non-silent audio via the configured engine | voice missing / engine down |
| 9 | ffmpeg + ffprobe present | media pipeline will fail later |
| 10 | Disk headroom ≥ 2 GB | builds will fail mid-way |
| 11 | A deck builds end to end (slides, non-silent audio, offline playback, zero failed requests) | presentation pipeline broken |
| 12 | A document ingests and retrieves | embed lane or vector store dead |
| 13 | Resolved config matches what the user chose, re-checked after a `model_config` write | precedence defect |
| 14 | Professor-lane throughput floor (tok/s) | model silently on CPU |
| 15 | Registration closed; unauthenticated protected route 401s | auth regression |
| 16 | From off-box only 22/80/443 answer (server profiles) | `ufw`-bypass trap |
| 17 | Origin coherence (API from served origin, cookie `Secure` matches scheme, media hand-off) | split-origin deck 401s |
| 18 | Every router-resolved model is present | model name drift |
| 19 | SSRF fails closed (metadata IP, loopback, rebinding, redirects) | credential theft risk |
| 20 | Anonymous `/api/health` leaks nothing; `/docs` absent on servers | provider-internals disclosure |

## 9. Product roadmap carried from `docs/history/planning.md`

- Phase 2 (product): Bulletin Board (publish, search, rate, fork with attribution, detached records), moderation queue, scheduled backups.
- Phase 3 (product): light theme + Visibility Boost, accessibility modes, exports (PDF, Markdown, **Anki**, JSON), final UX polish.
- Multi-modal Professor: LaTeX (done), code-execution display (read-only), ComfyUI image generation.
- Known follow-ups: confidence validation of multi-source finalize under load; research-proposal reliability on small models.

---

## 10. Amendments (v1.0, 2026-12-22 13:50 CST)

These amendments supersede conflicting text in the earlier sections and in `docs/history/`. Each amendment that records a decision has an entry in `docs/AIVU_DECISIONS.md`.

### 10.1 Decisions confirmed by the project owner (2026-12-22 13:47 CST)

| ID | Topic | Decision |
|---|---|---|
| A1 | Prefix and method | Project prefix **AIVU**. The old `DEPLOYMENT_PLAN.md` phase scheme is retired; its remaining work is re-planned as AIVU phases 01-18 (ADR-0001, ADR-0002). |
| A2 | v1 scope | **Install + everyday polish.** v1 = installer, hardening, verification, lifecycle, docs, plus what a stranger hits daily: light theme and accessibility modes, scheduled backups, Anki and JSON export, known-bug sweep. **Bulletin Board, moderation and ComfyUI image generation are deferred past v1** (ADR-0003). |
| A3 | AI providers | Keep Ollama and Bedrock; add a generic **OpenAI-compatible** provider (base URL + API key: OpenAI, LM Studio, vLLM, llama.cpp server, …) and a first-class **OpenRouter** preset on top of it (OpenRouter was not supported before). Q2 offers: Local models (Ollama, sized to the detected hardware) · OpenRouter · AWS Bedrock · Other OpenAI-compatible server · Decide later (ADR-0004). |
| A4 | Platforms | **Ubuntu 22.04/24.04 servers** (all three profiles) **plus the `local` profile on Linux desktops with Docker**: Ubuntu/Debian, Fedora, Arch (incl. Omarchy, verified on the reference machine). macOS and WSL2 documented best-effort, unsupported (ADR-0005). |
| A5 | Licence | **AGPL-3.0-or-later** for PATH's own code. Compatible with piper-tts (GPL-3.0-or-later) and fpdf2 (LGPL-3.0). XTTS-v2 model weights are non-commercial (Coqui CPML) and stay an opt-in download, never vendored (ADR-0006). |
| A6 | Verification targets | Fresh-machine installs are verified in **throwaway Incus VMs/containers on the reference machine** (zero cost, repeatable). Let's Encrypt is exercised against a staging/test ACME CA (e.g. Pebble) inside the lab. No cloud account required (ADR-0007). |
| A8 | Alpha instance (answered 2026-12-22 14:17 CST) | The alpha build lives on an offline WSL instance on a Windows machine. It is a real pre-Alembic install that must upgrade without data loss later; it cannot be tested directly, so Phase 03 uses fixtures built from older commits (ADR-0014). |
| A9 | Model inventory and picker (answered 2026-12-22 14:17 CST) | As in MeetingMaster3 (its ADR-0042): pull each provider's model inventory on demand and occasionally (first open, admin Refresh, at most daily), filter to capable models, recommend **Best value** and **Best quality** from PATH's own measurements (never price alone), pre-select Best value, and offer a searchable dropdown of every capable model with price and context window (ADR-0015). |
| A10 | Recommended AI answer (answered 2026-12-22 14:17 CST) | Nick's brief: good cost with very decent quality. Recommended: **OpenRouter, Best value preset**; **Local models** recommended instead when the GPU has ≥ 24 GB VRAM; on 8-16 GB, Local is offered as the free, private option with a quality note (ADR-0016). |
| A11 | Narration voices (answered 2026-12-22 14:17 CST) | The Lucent2 operating model (its ADR-0227/0229): **configurable Piper by default** (voice and speed selectable, offline); optional **premium voice through OpenRouter** (ElevenLabs and others, zero-data-retention routes only) or **ElevenLabs with the user's own key**; separate spending cap; any failure or the cap falls back to Piper. The installer's Q4 becomes "Narration voice" on every host; XTTS and Polly are no longer offered by the installer (kept as advanced Admin options) (ADR-0017). |
| A7 | Legacy docs | Owner-specific history moves **unchanged** to `docs/history/` (done in Phase 00); README and `CLAUDE.md` are rewritten for strangers; nothing is deleted (ADR-0008). |

### 10.2 Technical refinements

- **R1 Hardware-aware local models.** The 24 GB-only Ollama defaults (`qwen3.6:27b` ≈ 17 GB) do not run on common GPUs; the reference machine has 8 GB. The installer and Admin → Model Router get a **model tier catalogue** keyed by detected VRAM/RAM (CPU-only, ~8 GB, ~12-16 GB, ≥ 24 GB), each tier naming a Professor, fast and embed model and its download size. Verified tier on the reference machine (8 GB RTX 2070): `qwen3:8b` / `qwen3:4b-instruct` / `nomic-embed-text` (Professor 11.6 s cold, fast 3.7 s, embed 0.5 s, 2026-12-22). The catalogue lives in one data file so it can be updated without code changes. Phase 04 builds it; exact model names and sizes are verified then, never copied from memory.
- **R2 Embeddings without Ollama.** A hosted-only install (OpenRouter, Bedrock, OpenAI-compatible) still needs an embed lane. Options to evaluate in Phase 04: the provider's own embeddings endpoint where it exists; Bedrock Titan; or an in-process CPU embedder (e.g. fastembed/ONNX) so no Ollama is needed. `Proposed` ADR-0009; Phase 04 decides with measurements.
- **R3 Schema migrations.** `migrations.py` runs idempotent `ALTER`s that swallow exceptions; the first "already exists" error aborts the transaction and **later columns are silently skipped on an older database** (observed as `InFailedSqlTransaction` warnings at every start, 2026-12-22). Phase 03 adopts **Alembic** with a baseline that stamps existing databases without data loss, so `update` can promise safe upgrades and verification check 2 becomes a real check (ADR-0010).
- **R4 Config loading.** `Settings(env_file=".env")` resolves relative to the process CWD (`backend/`), so values only arrive through `deploy.sh`'s `set -a; source .env`. Phase 03 makes the backend find the repo-root `.env` explicitly; units use `EnvironmentFile=`.
- **R5 Python and Node pinning.** Host Pythons vary (the reference machine ships 3.14, too new for several pins). The installer provisions **Python 3.12 via uv** (`uv venv --python 3.12`) on every platform, and Node 22 LTS via the distro/NodeSource or mise. The Docker image moves from 3.11 to 3.12 to match (ADR-0011).
- **R6 Install location per profile.** Server profiles: `/opt/aivu`, service user `aivu`, system units. `local` profile: the user's clone (any directory), **systemd `--user` units**, no service user, no sudo except package installs and Docker group membership (ADR-0012).
- **R7 Built frontend.** Server profiles run `npm run build` + `node build` behind Caddy; `local` may run the built server too (default) with hot reload only in a dev mode. `./deploy.sh serve` (foreground supervisor, `45eabf4`) stays the local-profile entry point for systemd and OCC-like launchers.
- **R8 S-4 resolution belongs to Phase 05.** The compose `app` profile reaches Ollama through the Docker bridge, incompatible with a loopback-pinned Ollama. Phase 05 decides (candidates: host networking for the backend container, a bridge-only Ollama bind, or native backend on servers) and records an ADR.
- **R9 Desktop launcher integration is optional and generic.** The installer can write a `.desktop` entry and a user unit; integrations with a specific dashboard (e.g. OCC on the reference machine) live in an optional helper script, never in the default flow.
- **R10 Version and update channel.** Semantic versioning starting at `1.0.0`; `install.sh` on an existing install updates from the git tag/branch it was installed from, backing up first.
- **R11 S-4 resolved (Phase 05, 2026-12-22 15:24 CST, ADR-0020).** Every installer profile runs backend and frontend as native systemd units; Postgres is the only container. Ollama therefore stays loopback-only: on server profiles the `ai` step pins it with a drop-in (printed first, S8); on `local` the installer never changes Ollama's bind. §5's "containers + Caddy" for server profiles reads "native units + a Postgres container + Caddy". The compose `app` profile is a developer convenience the installer does not use.
- **R12 Installer spine (Phase 05, 2026-12-22 15:24 CST, ADR-0021).** Flags added to §5: `--narration=piper|openrouter|elevenlabs`, `--dry-run`, `--steps=`. `--yes` defaults: exposure local, AI none, Piper, demo yes, generated admin password shown once; it needs `--admin-email` when the admin step runs. `install.state.json` never holds a secret. Q4 is the narration question of A11; the `gpu` profile modifier is gone (ADR-0017).
- **R13 Providers and tiers built (Phase 04, 2026-12-22 16:17 CST).** R2 is resolved: hosted-only installs embed with the built-in CPU embedder `fastembed` (`BAAI/bge-small-en-v1.5`), measured equal or better than Ollama's `nomic-embed-text` on a retrieval fixture (ADR-0009). The OpenAI-compatible provider uses one server per install, chosen per lane (ADR-0025). R1's catalogue is `install/model-tiers.tsv`, read by the installer and Admin (ADR-0026). §4's fast default `qwen3-30b-a3b` is not an Ollama library name; it is `qwen3:30b-a3b`. ADR-0016's 24 GB threshold stands. Inventory details in ADR-0027.
- **R14 Narration built (Phase 08, 2026-12-22 17:35 CST, ADR-0029).** A11 as built: Piper by default with a checksum-pinned list of eight licence-labelled voices (default `en_GB-cori-medium`, CC BY 4.0, replacing `en_GB-alan-medium`, which is not licensed for commercial use); the premium voice is two more values of the Speech lane (`openrouter`, `elevenlabs`), off until chosen, every OpenRouter request zero-retention with data collection denied, a separate daily cap in its own ledger (default US$2.00), per-segment Piper fallback, audio generated once and stored with the deck. Verification check 8 may therefore speak with Piper even when a premium voice is selected. The narrated-deck test is a `browser`-marker test that fails, not skips, without Chromium.
- **R15 Services and exposure built (Phase 09, 2026-12-22 17:45 CST, ADR-0030).** R6/R7 as built: `local` = user unit `aivu.service` running `deploy.sh serve` with the **built** frontend, which forwards `/api` and `/media` to the backend itself (one origin without Caddy); server profiles = service user `aivu`, system units `aivu-db` (Compose), `aivu-backend`, `aivu-frontend`, Caddy as the one public listener, ufw default-deny + SSH/80/443. One function (`origin_env`) derives `FRONTEND_ORIGIN`, the media cookie's `Secure` flag, media auth, `ENABLE_API_DOCS` and `LOCAL_MODE` from Q1; `./manage.sh exposure` changes them with Caddy. The first admin is created by the installer (`create-admin`, password on stdin), never from a default password (S2). The IP profile's certificate comes from Caddy's internal authority, which is never added to the system trust store (S8).
- **R16 Verification suite built (Phase 10, 2026-12-22 19:26 CST, ADR-0031).** §8 as built: `./verify.sh` (also `./manage.sh health` and install.sh's last step) runs the 20 checks from `backend/app/verify/`, one line each with a fix, exit code = failures, `--json` for CI. Clarifications to §8: check 5 signs in with the admin password when one is given (the installer) and otherwise proves a session signed with the install's secret through the served origin; check 14 applies to an Ollama Professor with a measured speed in the tier catalogue, floor half that speed; check 16 is an on-box audit (public listeners, Docker-published ports, ufw) plus `./verify.sh --remote https://HOST` from another machine; check 17 runs on every profile. The suite never changes the install's data or configuration.
- **R17 Demo course and first run built (Phase 11, 2026-12-22 22:52 CST, ADR-0032).** Q5 as built: `--with-demo` (the `--yes` default) installs *How Memory Works: Learning That Sticks* (approved by the owner, Owner question 9) from `install/demo/`: three hand-written lessons with citations into four public-domain sources (Ebbinghaus 1885/1913, James 1890 and 1899), a narrated deck for lesson 1 built at install time with Piper `en_GB-cori-medium` (no model call, offline), a five-question test and three new review cards, owned by the installer's admin. It needs no AI provider; the sources are embedded when the embed lane works and otherwise later by `./manage.sh demo install` (idempotent; `remove` and `status` too). Clarification to §5 Q5 and the legacy plan: the demo is **not** check 11's fixture; check 11 builds its own deck (R16). First run: admins see a setup bar while any AI lane is unset or its model missing (`GET /api/admin/setup-status`, the check 18 lane test) and then a one-time invite hint; Learn, Tests, Review and Sources have empty states.
- **R18 Backup, restore, update and uninstall built (Phase 12, 2026-12-22 23:35 CST, ADR-0033).** A2/R10/S9 as built: `./manage.sh backup` writes one 0600 bundle (`pg_dump -Fc`, tars of media/uploads/lancedb, `meta.json` with SHA-256s, PATH version, Alembic revision, active embed space); a weekly timer (`aivu-backup.timer`, system on servers, `--user` on this computer; `BACKUP_SCHEDULE`, `BACKUP_KEEP`, `BACKUP_DIR` in `.env`) keeps the newest 8; Admin → Backups lists them. `./manage.sh restore <bundle>` verifies checksums, refuses a bundle from a newer PATH, asks for the typed word `DELETE` before replacing data, and runs `alembic upgrade head`. `./manage.sh update` (also `bash install.sh` on a finished install) backs up first, moves to the newest release tag of the same major (or fast-forwards its branch), re-runs the installer's dependency and service steps, checks the schema and runs `verify.sh`. `./manage.sh uninstall` (also `install.sh --uninstall`) prints what it removes and keeps, and deletes the database volume and data folders only after a separate typed `DELETE`.
- **R19 Server installs move out of unreadable folders (Phase 16g, 2026-12-26 23:57 CST, ADR-0046, ADR-0047).** Amends R6 and R15: a server answer (`ip`, `domain`) from a folder the service user `aivu` could not read (a home folder: Ubuntu 21.04+ makes them 0750) is caught right after question 1, on fresh runs, resumes and `./manage.sh exposure`, before the plan or any step. The installer explains why and offers to move PATH to `/opt/aivu` (`--move-to=DIR` for another readable folder): the same commit and `origin`, the answers, `.env` and data come along, the venv and frontend are rebuilt there, the old folder is kept with a `MOVED-TO-*.txt` note, and the run continues in the new folder. `--yes` never moves without `--move-to`: it stops (exit 3) with the command. `--dry-run` shows the offer. The late check in the services step remains, as failure key `location` (no retry offered). README shows separate commands for your own computer and for a server.

### 10.3 Security and privacy baseline (applies to every phase)

- **S1 Loopback by default.** Every service binds `127.0.0.1` unless it is the single public listener (Caddy) on a server profile. New services are born loopback-bound.
- **S2 No default credentials in a running install.** Admin password, JWT secret and Postgres password are generated or supplied at install time; `changeme`/`dev-secret-change-me` are rejected outside development.
- **S3 Secrets at rest.** `.env` mode 0600; provider API keys stored in the DB are redacted in every API response and log; never committed. A pre-commit and CI secret scan (gitleaks) enforces this.
- **S4 Outbound fetches** go through `net_fetch.py` (SSRF guard: private ranges, metadata IPs, DNS rebinding, redirects). New provider base URLs supplied by an admin are the only exception and are admin-only settings.
- **S5 Cost control.** Per-user weekly AI budgets stay on for hosted providers; the installer prints indicative costs and the budget defaults.
- **S6 Closed registration** (invites) by default; login lockout; MFA available.
- **S7 No telemetry.** No analytics, no phone-home, no update pings without the admin asking.
- **S8 Machine-global changes** (firewall, system units, ports 80/443, users, `/etc`, package installs) happen only through the installer on a target the user chose, are printed before they happen, and are verified in Incus, never on a shared development workstation.
- **S9 Data-loss guards.** Uninstall and restore ask separately before deleting the database volume or data paths and require typing `DELETE`; updates take a backup first.
- **S10 Licences.** New dependencies must be AGPL-3.0-compatible (MIT, BSD, Apache-2.0, LGPL, GPL-3.0, MPL-2.0); recorded in `THIRD_PARTY_NOTICES.md`.

### 10.4 Repository and publication requirement (mandatory)

The project lives in a single Git repository (`github.com/antonizick/aivu`, currently **private**) that is ready to publish on GitHub. It must contain and keep accurate: README, LICENSE, NOTICE, THIRD_PARTY_NOTICES, SECURITY, CONTRIBUTING, CODE_OF_CONDUCT, CHANGELOG, .gitignore, .dockerignore, .editorconfig, .github/ (CI, templates, Dependabot), and docs/. Private data never gets committed; `.gitignore` and a pre-commit secret scan enforce this. Making the repo public or publishing a release requires Nick's explicit confirmation in the release phase.

### 10.5 Owner questions (status as of 2026-12-22 13:50 CST)

1. **Answered 2026-12-22 14:17 CST (A8).** Is the old WSL alpha instance (Bedrock, tailnet funnel, described in `docs/history/DEPLOYMENT_PLAN.md` §6.3.1) still live with real users whose data must survive the Alembic baseline? Proposed default: assume yes; the baseline stamps existing databases and never drops data. Needed by Phase 03.
2. **Answered 2026-12-22 14:17 CST (A9).** OpenRouter default models per lane (cost vs quality). Proposed default: Phase 04 measures candidates against OpenRouter's live model list and proposes one cheap and one quality preset; Nick confirms. Needed by Phase 04.
3. **Answered 2026-12-22 14:17 CST (A10).** Which Q2 answer is "(Recommended)"? Proposed default: Local models when a supported GPU (≥ 8 GB VRAM) is detected, otherwise OpenRouter. Needed by Phase 05.
4. **Answered 2026-12-22 14:17 CST (A11).** Offer XTTS (non-commercial model licence) in the installer at all? No: the Lucent2 voice model replaces it. Proposed default: yes, opt-in, GPU-only, with the licence stated at the prompt. Needed by Phase 08.
5. **Deferred 2026-12-22 14:17 CST: TBD, keep private for now.** Make the repo public and publish v1.0.0 at release? Needed by Phase 18 (asked in-session).
6. **Decided (A6).** Disposable verification targets: Incus on the reference machine.
7. **Decided (old plan §12, carried).** No SMTP in v1; account recovery via admin CLI.
