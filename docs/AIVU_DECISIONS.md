# AIVU: Architecture Decision Log

Lightweight ADRs. Append new decisions at the bottom, and never rewrite history: to reverse a decision, add a new entry that supersedes the old one. Every phase that makes a non-trivial technical choice adds an entry here. Timestamps are `YYYY-MM-DD HH:MM TZ` from `date '+%Y-%m-%d %H:%M %Z'`; a status change (for example `Proposed` → `Accepted`, or `Superseded by ADR-00NN`) is noted in the entry with its own timestamp.

Decisions made before this log existed (2026-06 to 2026-08) are recorded in `docs/history/DEPLOYMENT_PLAN.md` §12 and `docs/history/planning.md` "Confirmed decisions"; they stand unless an entry here supersedes them.

| ID | Timestamp | Decision | Status | Phase |
|---|---|---|---|---|
| ADR-0001 | 2026-12-22 13:50 CST | Adopt the phased-project method with prefix AIVU | Accepted | 00 |
| ADR-0002 | 2026-12-22 13:50 CST | Spec incorporates the old deployment plan by reference; its phase scheme is retired | Accepted | 00 |
| ADR-0003 | 2026-12-22 13:50 CST | v1 scope: install + everyday polish; Bulletin Board and ComfyUI deferred | Accepted | 00 |
| ADR-0004 | 2026-12-22 13:50 CST | Add an OpenAI-compatible provider with a first-class OpenRouter preset | Accepted | 00 |
| ADR-0005 | 2026-12-22 13:50 CST | Supported platforms: Ubuntu servers + Linux desktops (local profile) | Accepted | 00 |
| ADR-0006 | 2026-12-22 13:50 CST | Licence PATH under AGPL-3.0-or-later | Accepted | 00 |
| ADR-0007 | 2026-12-22 13:50 CST | Verify fresh installs in Incus on the reference machine | Accepted | 00 |
| ADR-0008 | 2026-12-22 13:50 CST | Archive owner-specific docs to docs/history/ unchanged | Accepted | 00 |
| ADR-0009 | 2026-12-22 13:50 CST | Embeddings for hosted-only installs: built-in CPU embedder (fastembed, bge-small-en-v1.5) | Accepted (2026-12-22 16:17 CST) | 04 |
| ADR-0010 | 2026-12-22 13:50 CST | Adopt Alembic for schema migrations | Accepted | 03 |
| ADR-0011 | 2026-12-22 13:50 CST | Python 3.12 via uv everywhere; Docker image to 3.12 | Accepted | 00 |
| ADR-0012 | 2026-12-22 13:50 CST | Install location and unit type per profile | Accepted | 00 |
| ADR-0013 | 2026-12-22 13:50 CST | Local deployment on the reference machine: ports, models, OCC card | Accepted | 00 |
| ADR-0014 | 2026-12-22 14:19 CST | The offline WSL alpha build is a real upgrade target | Accepted | 03 |
| ADR-0015 | 2026-12-22 14:19 CST | Model inventory, measured Best value/Best quality picks and a priced dropdown (MM3 pattern) | Accepted | 04 |
| ADR-0016 | 2026-12-22 14:19 CST | Recommended AI answer: OpenRouter Best value; Local on ≥ 24 GB GPUs | Accepted | 05 |
| ADR-0017 | 2026-12-22 14:19 CST | Narration: configurable Piper default, optional OpenRouter/ElevenLabs premium voice (Lucent2 pattern) | Accepted | 08 |
| ADR-0018 | 2026-12-22 14:37 CST | Phase 01 governance choices: private vulnerability reporting, gitleaks allowlist, keep build_debug | Accepted | 01 |
| ADR-0019 | 2026-12-22 15:02 CST | Phase 02 test harness: legacy scripts run as pytest cases against a scratch Postgres | Accepted | 02 |
| ADR-0020 | 2026-12-22 15:23 CST | S-4: installer profiles run the backend natively; Ollama stays loopback-only | Accepted | 05 |
| ADR-0021 | 2026-12-22 15:23 CST | Installer spine conventions: state file, step contract, --yes defaults, added flags | Accepted | 05 |
| ADR-0022 | 2026-12-22 15:23 CST | Alembic adoption rule for pre-Alembic databases | Accepted | 03 |
| ADR-0023 | 2026-12-22 15:23 CST | Router config precedence: a set row value wins, empty inherits .env, for every field | Accepted | 03 |
| ADR-0024 | 2026-12-22 15:59 CST | deps.sh: one script for the dependency layer, pinned uv, vendor repos with pinned key fingerprints, distro Node on Fedora/Arch | Accepted | 06 |
| ADR-0025 | 2026-12-22 16:17 CST | OpenAI-compatible provider: one server per install, reasoning off by default, learned refusals, key forgotten on a server change | Accepted | 04 |
| ADR-0026 | 2026-12-22 16:17 CST | Local model tiers: one measured TSV catalogue for the installer and Admin | Accepted | 04 |
| ADR-0027 | 2026-12-22 16:17 CST | Inventory and picks as built: on-demand 24 h cache, provisional hosted picks until PATH's own eval runs | Accepted | 04 |
| ADR-0028 | 2026-12-22 17:22 CST | Installer AI step: helper in the backend, .env as seed plus database write, Ollama via the vendor's install path | Accepted | 07 |
| ADR-0029 | 2026-12-22 17:34 CST | Narration as built: a checked Piper catalogue with a commercial-use default, and a capped, zero-retention premium voice with per-segment Piper fallback | Accepted | 08 |
| ADR-0030 | 2026-12-22 17:45 CST | Services and exposure: one origin via the built frontend or Caddy, system units under `aivu` with EnvironmentFile, installer-made admin, safe password rotation | Accepted | 09 |
| ADR-0031 | 2026-12-22 19:26 CST | Verification suite: Python checks reusing app code behind `verify.sh`; read-only by construction; on-box port audit plus a bash-only `--remote` mode | Accepted | 10 |
| ADR-0032 | 2026-12-22 22:52 CST | Demo course and first run: hand-written seed with a Piper deck built at install time; admin setup banner from the verify lane check | Accepted | 11 |
| ADR-0033 | 2026-12-22 23:35 CST | Backup, restore, update, uninstall: one 0600 bundle, a bash lifecycle library, `backup_tool.py` for the database questions, typed DELETE for data loss | Accepted | 12 |
| ADR-0034 | 2026-12-22 23:54 CST | Exports and import: Anki notes from test questions via genanki; a strict, whitelisting JSON import that never links to the exporter's ids; shape validation with retry and fallback for model-built outlines | Accepted | 14 |
| ADR-0035 | 2026-12-22 23:38 CST | Themes and accessibility: tokens plus `data-theme`/`data-boost` on `<html>`, preferences in `users.ui_prefs`, zero a11y warnings enforced, axe in CI | Accepted | 13 |
| ADR-0036 | 2026-12-23 08:18 CST | Documentation for strangers: the guides' own commands run verbatim in fresh VMs (doc-run markers), a stdlib docs lint in `make check`, screenshots from a scratch instance, the install cast kept in the repository | Accepted | 15 |
| ADR-0037 | 2026-12-23 13:57 CST | CI install gate: GitHub runners run the real installer through one script (`scripts/ci-install.sh`), the network posture is probed from a veth-wired container, the Incus matrix's `--all` is the pre-release gate | Accepted | 16 |
| ADR-0038 | 2026-12-23 20:56 CST | `deploy.sh serve` syncs changed dependencies before starting | Accepted | hotfix |
| ADR-0039 | 2026-12-23 22:11 CST | Phases 16a/16b planning: admin email change and picker recommendations as two parallel phases; provisional benchmark picks where PATH cannot measure; the owner's ear decides voice picks | Accepted | 16a, 16b |
| ADR-0040 | 2026-12-23 22:21 CST | Admin email change: dedicated endpoint, sessions end by design, one normaliser | Accepted | 16a |
| ADR-0041 | 2026-12-24 06:34 CST | Picker recommendations: measured local embed picks, provisional hosted and voice picks, voice traits from patterns and vendor tables only | Accepted | 16b |
| ADR-0042 | 2026-12-24 08:11 CST | Presentation voices: everyone may use the premium voice from Settings (cap-limited); the list defaults to the Settings voice; engine-only premium tokens; one-time reset of saved voice picks | Accepted | 16d (planning) |
| ADR-0043 | 2026-12-24 09:58 CST | Deck graphics: Openverse made reliable plus Wikimedia Commons, a text-only relevance pick on the fast lane, two-tone backdrops and inset pictures on about a third of slides, bundled Lucide icons | Accepted | 16e, 16f |
| ADR-0044 | 2026-12-24 10:23 CST | Deck images in practice: Commons first while Openverse is anonymous (10 searches a day), remembered cooldowns, slides keep their type for backdrops too, a theme-aware duotone, the search cache hidden from /media | Accepted | 16e |
| ADR-0045 | 2026-12-24 17:13 CST | Deck layouts and density: six new layouts, deterministic design variants, supporting fields on thin slides, a deck-wide variety rule in the existing repair, 221 bundled Lucide icons, and a fit-to-slide zoom because the old caps never fitted 1280x720 | Accepted | 16f |
| ADR-0046 | 2026-12-26 23:37 CST | Server installs from a folder the service user cannot read: detect it right after question 1, offer to move PATH to `/opt/aivu` and continue there; `--yes` stops with the command; no ACLs on home folders; docs split desktop and server; a fresh-Ubuntu walk-through is the proof | Accepted | 16g (planning) |
| ADR-0047 | 2026-12-26 23:57 CST | Moving PATH for a server install: `--move-to=DIR` (not `--app-dir`), a git fetch of the same commit and origin, data copied and given back, `deps` and `services` re-run, the run re-executed in the new folder; readability judged from the mode bits (the service user's own test when it exists and sudo needs no password); no ASCII glyph fallback | Accepted | 16g |

---

## ADR-0001: Adopt the phased-project method with prefix AIVU
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** Nick wants PATH finished so that anybody can install it, run through his standard phased-project process. The repo had a long single-file plan (`DEPLOYMENT_PLAN.md`) with its own status conventions.
**Options considered.** Prefix AIVU (repo/code name), PTH, PATH (collides visually with `$PATH`).
**Decision.** Prefix **AIVU**. Plan `AIVU_IMPLEMENTATION_PLAN.md`, prompts `prompts/AIVU_phase-NN-*.md`, `/phase` command, vault note `02 Projects/AIVU Implementation Plan.md`.
**Consequences.** One status authority (the plan table on `main`) replaces the old plan's five tracking places.

## ADR-0002: Spec incorporates the old deployment plan by reference; its phase scheme is retired
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** `DEPLOYMENT_PLAN.md` is 233 KB of design, evidence and changelog. Copying it into the spec would bury the decisions; discarding it would lose hard-won findings (§4.1 development-host rule, §6 security inventory, §9 verification checks).
**Options considered.** Copy in full; summarise and discard; summarise with named sections incorporated by reference.
**Decision.** The spec restates the essentials and names the exact historical sections it incorporates. Remaining old-plan work maps to AIVU phases: old 0/1 leftovers → 03/17, old 3.5 → 05/06 (Incus), old 4 → 05, old 5 → 06, old 6 → 07, old 7 → 08, old 8 → 09, old 9 → 10, old 10 → 11, old 11 → 12, old 12 → 01/15, old 13 → 16.
**Consequences.** Phase prompts cite `docs/history/DEPLOYMENT_PLAN.md` sections directly; that file is never edited again.

## ADR-0003: v1 scope: install + everyday polish; Bulletin Board and ComfyUI deferred
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** "Finish the code base so anybody can download, install and use it."
**Options considered.** Install only; install + everyday polish; full roadmap (Bulletin Board, multi-modal Professor).
**Decision.** Install + everyday polish (Nick's choice): light theme and accessibility modes, scheduled backups, Anki and JSON export, known-bug sweep, in addition to the installer work.
**Consequences.** Bulletin Board, moderation queue and ComfyUI image generation are post-v1; they can be added with `/phase-add`.

## ADR-0004: Add an OpenAI-compatible provider with a first-class OpenRouter preset
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** Only Ollama and Bedrock exist. Bedrock needs an AWS account and IAM setup, a barrier for most people; local models need a capable GPU. OpenRouter was not supported (checked: no reference in the code).
**Options considered.** Generic OpenAI-compatible adapter; plus direct Anthropic API; no new providers. Nick chose OpenAI-compatible **and** OpenRouter.
**Decision.** One `openai_compat` provider (chat, streaming, JSON mode, embeddings where the server has them) configured by base URL + API key + model per lane; **OpenRouter** is a named preset (fixed base URL, model picker from its model list, recommended headers) rather than a separate code path.
**Consequences.** `LLMProvider` gains a third implementation; the router, Admin UI, health check and installer Q2 learn the new provider. Default OpenRouter models are owner question 2.

## ADR-0005: Supported platforms: Ubuntu servers + Linux desktops (local profile)
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** The old plan supported only Ubuntu 22.04/24.04. The first real install is on Arch/Omarchy.
**Options considered.** Ubuntu only; Ubuntu servers + Linux desktops; Linux + macOS.
**Decision.** Server profiles on Ubuntu 22.04/24.04; the `local` profile on Ubuntu/Debian, Fedora and Arch with Docker. macOS and WSL2: documented, best-effort, unsupported.
**Consequences.** `deps.sh` has apt, dnf and pacman paths; the Incus matrix covers all four families.

## ADR-0006: Licence PATH under AGPL-3.0-or-later
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** No LICENSE existed. piper-tts is GPL-3.0-or-later, fpdf2 LGPL-3.0-only, psycopg2 LGPL with exceptions; the rest are permissive (checked from installed package metadata 2026-12-22).
**Options considered.** AGPL-3.0, GPL-3.0, Apache-2.0, all rights reserved until release.
**Decision.** AGPL-3.0-or-later (Nick's choice): GPL-compatible, and modified copies offered as a network service must share their source.
**Consequences.** Phase 01 adds LICENSE, NOTICE and THIRD_PARTY_NOTICES; new dependencies must be AGPL-compatible (spec S10). XTTS-v2 weights (non-commercial licence) are never vendored.

## ADR-0007: Verify fresh installs in Incus on the reference machine
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** The old plan's "Phase 3.5 disposable target" was deferred because it needed a cloud provisioning decision. Incus is installed on the reference machine and already used for other projects' test VMs.
**Options considered.** Incus only; Incus plus one cloud run; cloud only.
**Decision.** Incus VMs/containers for every fresh-install verification, including a staging ACME CA for the domain profile.
**Consequences.** No cloud spend. Real public-DNS Let's Encrypt is exercised only by the first real user; the docs say so.

## ADR-0008: Archive owner-specific docs to docs/history/ unchanged
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** README, CLAUDE.md and several plans reference another machine (`/home/nick/dev/lucent`, Lucent voice box, `idea/PORTS.md`, the WSL alpha host).
**Decision.** Moved unchanged in Phase 00: `DEPLOYMENT_PLAN.md`, `DEPLOYMENT_PLAN_AUDIT.md`, `planning.md`, `path_planning.md`, `CURRICULUM_UNIFY_PLAN.md`, `LEARN_MODE_PLAN.md`, `LESSON_MEDIA_PLAN.md`, `FRONTEND_TODO.md` and the old `CLAUDE.md` (as `CLAUDE.legacy.md`). Phase 01 removes the remaining residue (`.lucentrc`, `fix-login.sh`, `verify_phase*.py`, …) after checking nothing imports it.
**Consequences.** Code comments that cite "DEPLOYMENT_PLAN.md §x" still resolve under `docs/history/`; Phase 01 updates the paths.

## ADR-0009: Embeddings for hosted-only installs
**Recorded.** 2026-12-22 13:50 CST (Phase 00) · **Status: Proposed**, decided in Phase 04.
**Context.** A tenant on OpenRouter or another hosted provider may have no Ollama; the embed lane must still work (the old audit's P0-1 was this failure for Bedrock).
**Options considered.** Provider embeddings endpoint (where offered); Bedrock Titan; in-process CPU embedder (fastembed/ONNX, no extra service); require Ollama.
**Decision.** To be made in Phase 04 from measurements (quality on a retrieval fixture, latency, install size, licence).
**Consequences.** Whatever is chosen becomes the installer default for hosted answers to Q2.
**Decided.** 2026-12-22 16:17 CST (Phase 04) · **Status: Accepted.** The embed lane gains a fourth provider, `fastembed`: an in-process ONNX embedder on the CPU (`backend/app/providers/cpu_embed.py`), default model `BAAI/bge-small-en-v1.5` (384 dimensions). It is the installer default whenever Q2's answer is hosted (OpenRouter, Bedrock, other OpenAI-compatible); provider embeddings (`openai_compat` `/embeddings`, Bedrock Titan) stay selectable per lane.
Measured on the reference machine with `backend/scripts/embed_eval.py` on `backend/tests/fixtures/retrieval_fixture.json` (24 passages, 24 paraphrased queries):

| Embedder | Dim | Recall@1 | Recall@3 | MRR | Embed 24 passages | Per query |
|---|---|---|---|---|---|---|
| Ollama `nomic-embed-text` (native) | 768 | 0.92 | 0.96 | 0.940 | 331 ms | 16 ms |
| Ollama `nomic-embed-text` via `/v1` | 768 | 0.92 | 0.96 | 0.940 | 174 ms | 11 ms |
| fastembed `BAAI/bge-small-en-v1.5` | 384 | 0.96 | 0.96 | 0.967 | 154 ms | 2 ms |
| fastembed `nomic-ai/nomic-embed-text-v1.5` | 768 | 0.92 | 0.96 | 0.940 | 926 ms | 20 ms |
| fastembed `all-MiniLM-L6-v2` | 384 | 0.96 | 1.00 | 0.972 | 88 ms | 1 ms |

Cost: `fastembed==0.10.0` (Apache-2.0) adds 32 MB to the backend environment (onnxruntime, numpy and pillow were already locked; 186 MB in an empty venv), plus a 65 MB model downloaded once on first use into `backend/models/fastembed` (`FASTEMBED_CACHE_DIR`; not `/tmp`, fastembed's default, so it survives reboots). Every transitive licence is MIT, BSD or Apache (THIRD_PARTY_NOTICES).
Why: equal or better retrieval than the Ollama default on this fixture (the 0.92/0.96 gap is one query, so quality is a tie, not a win), no extra service, no key, no per-call cost and no text leaving the machine, which matters because every source document passes through the embed lane. `bge-small` over `all-MiniLM-L6-v2`: MiniLM scored one query better here, but bge-small is the stronger model on public retrieval benchmarks and the fixture is small; both are offered in the picker. Not measured: Bedrock Titan and OpenRouter embeddings (no credentials on the reference machine, owner question 8); the picker lists them with prices when a key is set.
Consequences: a hosted-only install needs neither Ollama nor an embeddings-capable provider. Switching to or from `fastembed` changes the embedding space (keyed by provider, model and dimension); old chunks migrate lazily per source as for any model change. Phase 07 writes `BEDROCK_PROVIDER_EMBED=fastembed` for hosted Q2 answers and may pre-download the model.

## ADR-0010: Adopt Alembic for schema migrations
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** `migrations.py` swallows exceptions and aborts the transaction on the first existing column (seen live 2026-12-22); the old plan already recommended Alembic before any `update` promise.
**Decision.** Phase 03 adds Alembic: a baseline revision equal to the current schema, an automatic `stamp` for existing databases that already match, and `upgrade head` at startup or install. `migrations.py` is retired.
**Consequences.** Every future model change ships a revision; verification check 2 compares the live schema to the models.

## ADR-0011: Python 3.12 via uv everywhere; Docker image to 3.12
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** The reference machine's system Python is 3.14 and the docs say 3.11+; the Docker image uses 3.11. Pinned wheels (psycopg2-binary 2.9.10, onnxruntime) lag new Pythons. The 2026-12-22 local deploy used `uv venv --python 3.12` successfully.
**Decision.** The installer provisions Python 3.12 with uv on every platform; the Dockerfile moves to `python:3.12-slim`; CI tests 3.12.
**Consequences.** uv becomes an install dependency (single static binary).

## ADR-0012: Install location and unit type per profile
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** The old plan assumed `/opt/aivu` and system units for every profile; desktop users expect a home-directory app without a service user.
**Decision.** Server profiles: `/opt/aivu`, user `aivu`, system units, Caddy. `local`: the user's clone, systemd `--user` units running `deploy.sh serve`, loopback only.
**Consequences.** Phases 05, 06 and 09 implement both paths; uninstall knows which one it is undoing from `install.state.json`.

## ADR-0013: Local deployment on the reference machine: ports, models, OCC card
**Recorded.** 2026-12-22 13:50 CST (Phase 00)
**Context.** Before planning, PATH was deployed on Nick's laptop (Arch/Omarchy, RTX 2070 8 GB) and added to OCC. P11 and P12 Studio hold ports 8111/8112; the 24 GB model defaults do not fit.
**Decision.** Commit `45eabf4` made ports configurable and added `./deploy.sh serve`. Local `.env`: ports 8130/8131/5434, `qwen3:8b` / `qwen3:4b-instruct` / `nomic-embed-text`, `PATH_OLLAMA_UNIT=prometheus-ollama.service`. OCC card `id = "path"` runs `deploy.sh serve` as `occ-path.service`. Documented in OSMods "PATH in OCC".
**Consequences.** This instance is the first data point for R1's 8 GB tier and the template for the `local` profile and the optional launcher helper (R9). Phases must not break it; Phase 09 migrates it to installer-managed units without losing the `path_pgdata` volume.

## ADR-0014: The offline WSL alpha build is a real upgrade target
**Recorded.** 2026-12-22 14:19 CST (planning; owner question 1)
**Context.** Nick: the alpha build is on a WSL instance on a Windows machine that is not running.
**Decision.** Phase 03's Alembic adoption treats it as a real pre-Alembic database with users' data: never drop or rewrite data, stamp only after a schema comparison, stop with a clear diff otherwise. Because it cannot be reached, fixtures are built from older commits, and `docs/guides/UPGRADING.md` gets a section for upgrading it (back up, pull, run the update path).
**Consequences.** Any change to the adoption rule must keep the pre-Alembic fixtures passing.

## ADR-0015: Model inventory, measured Best value/Best quality picks and a priced dropdown (MM3 pattern)
**Recorded.** 2026-12-22 14:19 CST (planning; owner question 2)
**Context.** Nick wants the MeetingMaster3 approach: occasionally or when triggered, pull the inventory of available models, recommend on best price and best quality, and leave a dropdown with pricing and context for any choice. MM3 ADR-0042 (live OpenRouter prices, dated Bedrock price table, one capability filter, dated recommendations from measurements, Best value pre-selected) and ADR-0056 (load the list on first interaction, not on page load) are the reference.
**Decision.** Phase 04 builds the inventory (OpenRouter `/models`, OpenAI-compatible `/v1/models`, Ollama tags, Bedrock price table), refreshed on first open, on an admin Refresh and at most daily; a single capability filter per lane; a dated recommendations file with Best value and Best quality per provider and lane from PATH's own task measurements; a searchable dropdown with price, context and per-lane cost estimate. Phase 07 reuses it in the installer.
**Consequences.** Recommendations go stale between releases; the file carries its measurement date, and unlisted picks are dropped automatically.

## ADR-0016: Recommended AI answer: OpenRouter Best value; Local on ≥ 24 GB GPUs
**Recorded.** 2026-12-22 14:19 CST (planning; owner question 3, Nick asked for a best-guess judgement)
**Context.** "Good cost with very decent quality." Measured on this laptop: the 8 GB tier works but small models grade open-ended answers less reliably (the 2026-07-23 A/B test found even a hosted small model missed planted errors). A value model on OpenRouter costs cents per lesson build (to be measured in Phase 04).
**Options considered.** Always Local; always OpenRouter; OpenRouter unless a large GPU is present.
**Decision.** OpenRouter with the Best value preset is "(Recommended)"; Local models are recommended instead when the detected tier is ≥ 24 GB VRAM; on 8-16 GB GPUs Local is shown as the free, private option with a one-line quality note.
**Consequences.** Phase 04's measurements may move the threshold; a change gets a new ADR.

## ADR-0017: Narration: configurable Piper default, optional OpenRouter/ElevenLabs premium voice (Lucent2 pattern)
**Recorded.** 2026-12-22 14:19 CST (planning; owner question 4)
**Context.** Nick wants the same operating model as Lucent2 (its ADR-0227/0229): Piper by default, a premium voice as an option. The old plan offered XTTS (GPU, non-commercial weights) and Polly (AWS).
**Decision.** Default Piper with a selectable voice and speed, offline on any host. Optional premium voice, off until turned on: through OpenRouter (ElevenLabs and other vendors; zero-data-retention routes only, data collection denied) or ElevenLabs directly with the user's own key. Separate spending cap; any failure, timeout or the cap falls back to Piper for that segment; deck audio is generated once and stored. A privacy sentence beside the switch says what text leaves the machine. The installer's Q4 becomes "Narration voice" on every host. XTTS and Polly are no longer offered by the installer; their code stays as advanced Admin options until an ADR removes it.
**Consequences.** Phase 08 depends on Phase 04 (OpenRouter client, key storage). The old Q4 GPU/XTTS branch and the `gpu` modifier lose their installer role; Phase 06 installs `nvidia-container-toolkit` only if XTTS is chosen in Admin later (documented, not automatic).

## ADR-0018: Phase 01 governance choices
**Recorded.** 2026-12-22 14:37 CST (Phase 01)
**Context.** The repository is private but must be publishable. Security and conduct contacts were not decided; the history scan found two hits; `build_debug.py` is imported by three modules; the default Piper voice is licensed for non-commercial use only.
**Decision.** (1) `SECURITY.md` uses GitHub private vulnerability reporting; the Code of Conduct contact is a marked placeholder Nick fills before the repo goes public (Nick's choice, 2026-12-22 14:37 CST). (2) The two history hits (the well-known example TOTP secret in `API_REFERENCE.md`) are false positives, allowlisted by fingerprint in `.gitleaksignore`; no history rewrite was needed. (3) `build_debug.py` stays (it is imported by `routers/curriculum.py`, `routers/tests.py` and both providers); removing or defaulting it off is a behaviour change, carried to Phase 17. (4) The default voice's licence is recorded in `THIRD_PARTY_NOTICES.md` and carried to Phase 08.
**Consequences.** The placeholder must be replaced before Phase 18 makes anything public. The copyright line is "Nick Antonizick and PATH contributors".

## ADR-0019: Phase 02 test harness: legacy scripts run as pytest cases against a scratch Postgres
**Recorded.** 2026-12-22 15:02 CST (Phase 02)
**Context.** The 27 `backend/test_*.py` files are top-level programs (they assert at import time and need a database with schema), not pytest functions. Rewriting ~450 assertions into functions is a large, risky change with no new coverage.
**Options considered.** (a) Rewrite every script as pytest functions; (b) keep the scripts and run each in a subprocess from one parametrised pytest test.
**Decision.** (b). Scripts live in `backend/tests/checks/` and `backend/tests/test_checks.py` runs each with `DATABASE_URL` pointed at a throwaway database whose schema comes from `init_db()`. The server is `AIVU_TEST_DATABASE_URL` (CI service) or a disposable `postgres:16-alpine` container on a random loopback port; ports 5433/5434/8130/8131 are refused so the dev and live databases are never used. New tests are written as ordinary pytest functions beside `test_checks.py`. `ruff` (lint + format) and `shellcheck -S warning` are in `make check`; svelte-check runs with `--threshold error` (a11y warnings stay for Phase 13). A hash-pinned `backend/requirements.lock` (`uv pip compile --universal`) records the exact runtime set.
**Consequences.** One pass/fail per script, not per assertion; a failing script stops at its first assertion. Scripts that need a WSL alpha box, Chromium or a voice skip themselves and exit 0. Converting scripts to functions can happen incrementally without touching the harness.

## ADR-0020: S-4: installer profiles run the backend natively; Ollama stays loopback-only
**Recorded.** 2026-12-22 15:23 CST (Phase 05; spec §10.2 R8)
**Context.** Ollama is an unauthenticated model-management API (old plan §6.2 S-4: anyone who reaches `:11434` can run inference and pull or delete models). The fix is a systemd drop-in pinning `OLLAMA_HOST=127.0.0.1:11434`, but `docker-compose.yml`'s `app` profile reaches Ollama from a container at `host.docker.internal:11434` (the Docker bridge gateway), which a loopback-only Ollama refuses. Applied on the old development host on 2026-08-02, the drop-in broke another container the same way. The old plan listed three options and picked none.
**Options considered.**

| Option | Pros | Cons |
|---|---|---|
| (a) Bind Ollama to loopback **and** the Docker bridge gateway; firewall 11434 to Docker networks only | Keeps a containerised backend | A second non-loopback listener; the bridge address differs per host; Docker-published ports bypass `ufw`, so the firewall rule is weak; easy to get wrong on a tenant |
| (b) Backend container with `network_mode: host`, reaching `127.0.0.1:11434` | Ollama stays loopback-only; still a container | Host networking drops the container's network isolation; every bind (backend port, Postgres by `localhost`) must be pinned by flags; a second deployment shape to test |
| (c) The installer runs the backend (and frontend) **natively** on every profile; Postgres is the only container; the compose `app` profile stays a developer convenience | Ollama stays loopback-only with no extra listener or firewall rule; one shape on all profiles; matches ADR-0012 (system units on servers, user units on `local`) and the old plan's §6.3/§7 | The `app` profile does not work with a loopback-only local Ollama; that must be said where people read it |

**Decision.** (c). `install.sh` runs backend and frontend as native systemd units on every profile (system units under user `aivu` on server profiles, `--user` units on `local`); only Postgres runs in Docker, so the process that talks to Ollama shares its host and Ollama never needs a non-loopback bind. On **server profiles** with Local models, the `ai` step (Phase 07) writes the drop-in `OLLAMA_HOST=127.0.0.1:11434`, printed before it is written (S8), also when Ollama was already installed, and says so. On the **`local` profile** the installer never changes Ollama's bind: a desktop's Ollama may be shared with other programs (as on the reference machine), and loopback is already Ollama's default. The compose `app` profile is not used by the installer; with a local Ollama it works only if `OLLAMA_BASE_URL_CONTAINER` points at an Ollama the container can reach, and `docker-compose.yml` says so. Spec §5's "containers + Caddy" for server profiles is read as "native units + a Postgres container + Caddy" (spec §10.2 R11).
**Consequences.** S-4 is closed by design; it is closed in fact once Phase 07 writes the drop-in and the Incus run shows `:11434` refused off-box (verify check 16). Phase 09 builds native units only. Revisit option (b) if a containerised backend is ever wanted for servers.

## ADR-0021: Installer spine conventions: state file, step contract, --yes defaults, added flags
**Recorded.** 2026-12-22 15:23 CST (Phase 05)
**Context.** Every later installer phase (06-11) plugs into the spine, so its contracts have to be fixed once. Fresh machines may lack `jq` (and, on Arch, any Python before Phase 06 runs).
**Decision.**
- **State.** `install.state.json` (mode 0600, in the app directory) holds answers, step statuses (`done`, `skipped`, `failed`), skip reasons and versions. It is written one key per line and read back with plain bash, so no `jq` or Python is needed. **No secret is ever written to it**: the admin password is asked again on a resumed run if the admin account does not exist yet, and provider keys go to `.env` or the database (S3).
- **Step contract.** Each step is `step_NAME_check` / `_do` / `_verify` in `install/lib/steps.sh`. `_do` returns 0 (done), 1 (failed, with `FAIL=<taxonomy key>` and a one-line `FAIL_DETAIL`), or 4 (not built yet: recorded as skipped, never as success). Cause and fix come from the table in `install/FAILURES.md`, which the runner reads at run time. On failure the user chooses retry, skip or abort; `--yes` aborts (exit 3) instead of skipping. Skipped steps are listed in the summary and retried by the next run. A step marked `done` is not re-checked on resume (verify, Phase 10, catches drift).
- **Step owners.** `deps` 06, `ai` 07, `narration` 08, `services`, `exposure` and `admin` 09 (the admin account needs the database up), `verify` 10, `demo` 11. Preflight runs before the questions and is a hard gate, not a step.
- **`--yes` defaults.** Exposure `local`, AI `none` (decide later: a hosted provider needs a key nobody can type), narration Piper, demo yes, admin password generated and printed once. `--yes` needs `--admin-email` whenever the admin step will run, and refuses before changing anything otherwise.
- **Added flags** (beyond spec §5): `--narration=piper|openrouter|elevenlabs` (Q4 under `--yes`), `--dry-run` (ask, show the plan, change nothing) and `--steps=a,b` (tests and Incus). `--ai` accepts `ollama` for `local`, `openai-compatible` for `openai` and `later` for `none`.
- **Q1 default.** The recommended answer is "Only this computer" when a graphical session is detected, otherwise "A domain name I own" (the old plan's recommendation for servers).
- **No `gpu` modifier.** ADR-0017 removed the installer's XTTS branch, so profiles are `server-domain`, `server-ip` and `local` only.
- **Tests.** The flow is proven by golden transcripts with a mocked step library (`install/tests/`), plus a table-driven flag test, both in `make check`.
**Consequences.** Later phases replace stub functions only; the runner, state and texts stay put. `install/model-tiers.tsv` is a placeholder that Phase 04's catalogue replaces (only the measured 8 GB row is filled in).

## ADR-0022: Alembic adoption rule for pre-Alembic databases
**Recorded.** 2026-12-22 15:23 CST (Phase 03; refines ADR-0010, honours ADR-0014)
**Context.** Every existing PATH database (the live instance, the offline WSL alpha, any older install) was built by `create_all` plus the startup `ALTER`s in `migrations.py`. Fixtures built from three old commits (`8749f65`, `309f6a8`, `45eabf4`) showed what "older" means in practice: tables the models added later, columns added to the models with no migration at all (`assessments.parent_id`, `action_origin`, `generation_params` since `13c341b`), enum types missing labels, and `NOT NULL` columns the models now allow to be empty. A strict "stamp only if identical" rule would refuse every real install; a blind stamp would hide real drift.
**Options considered.** (a) Stamp the baseline only when the live schema equals the models exactly; (b) always stamp; (c) run additive-only repairs first, then compare against the app's needs and stamp only if nothing blocking remains.
**Decision.** (c), in `app/migrate.py` at every start (under a Postgres advisory lock): empty database → `upgrade head`; `alembic_version` present → `upgrade head`; otherwise adopt: `create_all` for missing tables, the legacy column adds once (each its own transaction, `ADD COLUMN IF NOT EXISTS`, defaults as shipped), missing enum labels (`ADD VALUE IF NOT EXISTS`), `DROP NOT NULL` where the model allows NULL, the old value-conditional backfills and the lesson-uid backfill, then `app/schema_check.py`. **Blocking:** missing table or column, incompatible type family, `NOT NULL` in the database where the model is optional, missing enum label. **Notes only:** extra tables or columns (kept, never dropped), `TIMESTAMP` with vs without time zone, a column stricter in the model than in the database. Blocking differences stop startup with the list and the promise that nothing was removed; nothing is stamped. The baseline revision is `create_all`'s output, reviewed by hand; its `downgrade()` refuses to run (it would drop all data).
**Consequences.** All three fixtures and the live instance adopt with unchanged row counts. `migrations.py` is deleted; the `InFailedSqlTransaction` warnings are gone. Every model change now needs a revision (CONTRIBUTING "Schema changes"); `test_fresh_database_is_created_at_head` fails if the models and revisions disagree. The legacy unique indexes on `lessons`/`review_cards` were never created on any database (`create_all` always ran first) and stay out of the baseline; adding them is a follow-up that must handle duplicates. Adoption repairs that ran before a blocking stop stay applied (they are additive, as the old startup was).

## ADR-0023: Router config precedence: a set row value wins, empty inherits .env, for every field
**Recorded.** 2026-12-22 15:23 CST (Phase 03; closes old Phase 0 item 2(b)'s code half)
**Context.** Only the three `provider_*` columns had been made nullable. Every other `ModelConfig` column carried a concrete code default, so the bare row created by merely opening Admin → Model Router (or by `set_legacy_embed()`) baked `model_professor = 'qwen3.6:27b'` and friends into the database, where they outranked `.env` for good. On the live instance (`.env` says `qwen3:8b`, no row yet) one visit to the Admin page would have switched the Professor to a model that is not installed.
**Decision.** Every env-backed `ModelConfig` column defaults to `""` (provider columns stay `NULL`): empty means "not chosen, use `.env`"; a set value wins. The Admin view shows resolved values, so saving the form makes them durable ("the database is the configuration; `.env` seeds it"). Revision `0002` resets existing rows that still hold a value that shipped as a code default to `""`, except `model_embed` and `embed_serving_*`, where a change would re-embed or re-point the vector store. No schema change. The installer writing the row directly (item 2(b)) stays with Phase 07.
**Consequences.** A row whose admin deliberately chose a value equal to an old code default, while `.env` says otherwise, now follows `.env` (judged unlikely; the same trade-off the provider backfill made). `tests/test_router_precedence.py` covers no row / bare row / set row for all 20 fields and the Admin view; it supersedes `tests/checks/test_provider_config_precedence.py`.

## ADR-0024: deps.sh: one script for the dependency layer, pinned uv, vendor repos with pinned key fingerprints, distro Node on Fedora/Arch
**Recorded.** 2026-12-22 15:59 CST (Phase 06; implements ADR-0005, ADR-0011)
**Context.** The installer's `deps` step must work from a fresh Ubuntu, Debian, Fedora or Arch machine, `./setup` already did half of it, and the old plan fetched Docker and Node through `curl | bash` style scripts.
**Options considered.** (a) Put the logic in `install/lib/steps.sh`; (b) a standalone `deps.sh` with `all|plan|check|system|app` that the step and `./setup` both call; (c) use vendor convenience scripts (`get.docker.com`, NodeSource `setup_22.x`).
**Decision.** (b). The step only maps `deps.sh`'s result file (`FAIL key|detail`, `VERSION name|value`) onto the step contract, so the script works standalone and `./setup` is `./deps.sh app` plus `.env`. Docker and (on apt) Node come from the vendors' package repositories added by hand: the key is downloaded and its fingerprint compared with a pinned value before apt may trust it, rather than running a vendor script. uv is a pinned release tarball with its SHA-256 in the script (not `curl | sh`). Fedora and Arch use their own Node (22+ is required; an older one fails with a clear message) instead of a second vendor repo; Arch uses `nodejs-lts-jod`. The Piper voice is verified against `install/voices.sha256`; a voice not listed there is only checked for presence until Phase 08 pins the ones it offers. `deps.sh plan` and `check` change nothing; every other command is printed before it runs (S8). `nvidia-container-toolkit` is not installed (ADR-0017); INSTALL.md documents the manual step. The hard "Python 3.11/3.12 present" gate in `preflight.sh` is gone because uv provides Python 3.12.
**Consequences.** Bumping uv, a vendor key or the voice is a one-line change in `deps.sh` / `install/voices.sha256`. Arch users must have a synced package database (the installer never runs `pacman -Syu` for them). The Fedora Docker path falls back to Fedora's `moby-engine` when Docker's repository has no build for the release. Chromium's system libraries are Playwright's own list on apt and a hand-kept package list on Fedora and Arch.

## ADR-0025: OpenAI-compatible provider: one server per install, reasoning off by default, learned refusals, key forgotten on a server change
**Recorded.** 2026-12-22 16:17 CST (Phase 04)
**Context.** ADR-0004 adds one `openai_compat` provider with an OpenRouter preset. Servers differ: OpenRouter, OpenAI, LM Studio, vLLM, llama.cpp and Ollama's `/v1` disagree on reasoning controls, JSON mode and error shapes. Measured on Ollama `/v1`: a thinking model (qwen3) spends the whole `max_tokens` on reasoning and returns empty content with `finish_reason: length` unless `reasoning_effort: "none"` is sent. OpenRouter (docs read 2026-12-22) turns reasoning off with `reasoning: {"enabled": false}`, returns reasoning in separate fields, and names its attribution headers `HTTP-Referer` and `X-OpenRouter-Title` (`X-Title` is legacy).
**Options considered.** (a) One server per install, shared by all lanes; (b) a server per lane; (c) separate OpenRouter and OpenAI providers. For reasoning: always on; off by default; per-model tables shipped with PATH.
**Decision.**
- (a) One server (preset + base URL + key) per install, chosen per lane like the others; a model per lane. Presets: `openrouter`, `openai`, `custom` (any URL). The key falls back to `OPENAI_COMPAT_API_KEY`, then `OPENROUTER_API_KEY` for the OpenRouter preset only.
- Plain `httpx`, no SDK (stdlib-first; the API is four endpoints). Ollama-style options are mapped (`num_predict` → `max_tokens`, temperature, `top_p`, stop, penalties, seed; `num_ctx` dropped).
- **Reasoning off unless a call asks for thinking**, in the server's dialect. If a server refuses the switch (HTTP 400/422 naming it), the provider remembers that per model for the process and retries without it, adding 4096 tokens of room; a model whose reasoning is mandatory on OpenRouter gets `effort: low, exclude: true`. `response_format: json_object` is used where accepted, else a JSON instruction, learned the same way. Reasoning text is always dropped (separate fields, inline `<think>` spans, split across stream chunks). An empty cut-off answer raises `EmptyOutputError` instead of returning "".
- 429/5xx and connection errors retry at most three attempts (Retry-After honoured, capped at 10 s); timeouts do not retry (a slow model would be hit twice). Errors are mapped to actionable text (401/403 key, 402 credits, 404 model, 429 rate) and redacted.
- **A stored key is forgotten when the preset or base URL changes and no new key is entered**, so a key typed for OpenRouter is never sent to another server. Keys are write-only in the API (S3).
- OpenRouter attribution headers name the project (`https://github.com/antonizick/aivu`, `PATH`), never the user; both are settings and may be blanked.
**Consequences.** A per-lane server (b) is not possible; revisit if someone needs, say, local embeddings through LM Studio and chat through OpenRouter at once (`fastembed` covers the common case). Learned refusals reset at restart (one extra request per model per process). Budgets (S5) apply unchanged because they are counted before any provider call.

## ADR-0026: Local model tiers: one measured TSV catalogue for the installer and Admin
**Recorded.** 2026-12-22 16:17 CST (Phase 04)
**Context.** The installer (Phase 05, `tier_lookup` in `install/lib/questions.sh`) already reads `install/model-tiers.tsv`; Admin should suggest the same models. The installer must run before Python exists. Spec R1 asks for names checked against the Ollama library.
**Decision.** `install/model-tiers.tsv` stays the single catalogue, extended with columns `professor fast embed professor_tok_s fast_tok_s note` after the four the installer reads (its `read` now discards the rest). `backend/app/providers/tiers.py` parses it for `GET /api/admin/model-router/tiers` and detects VRAM with `nvidia-smi`. Tiers: CPU (`qwen3:4b-instruct` / `qwen3:1.7b`), 8 GB (`qwen3:8b` / `qwen3:4b-instruct`), 12-16 GB (`qwen3:14b` / `qwen3:4b-instruct`), 24 GB+ (`qwen3.6:27b` / `qwen3:4b-instruct`), all with `nomic-embed-text`. Every name and download size was checked against `registry.ollama.ai` manifests (2026-12-22 16:10 CST); speeds are measured on the reference machine (GPU: 8b 43.2 tok/s, 4b-instruct 73.2; CPU, 12 threads: 4b-instruct 10.7, 1.7b 22.4, 8b 4.3), and the 12 GB and 24 GB rows are marked not measured. The fast lane stays on `qwen3:4b-instruct` above 8 GB to avoid model swaps on a shared GPU.
The registry check found the code default `MODEL_FAST=qwen3-30b-a3b` **does not exist** in the Ollama library (the name is `qwen3:30b-a3b`); `config.py`, `.env.example` and README are corrected.
ADR-0016's threshold is unchanged: on 8 GB the local models pass the Socratic, lesson and JSON tasks but grade planted-error essays unreliably (2/4), so OpenRouter Best value stays "(Recommended)" below 24 GB. `install/questions.txt` Q2 remains true; `local_recommended` is unchanged.
**Consequences.** One file to edit when models move; the installer and Admin cannot disagree. The 12 GB and 24 GB rows need measuring on such hardware before a release.

## ADR-0027: Inventory and picks as built: on-demand 24 h cache, provisional hosted picks until PATH's own eval runs
**Recorded.** 2026-12-22 16:17 CST (Phase 04)
**Context.** ADR-0015 specifies the MM3 pattern. Some details had to be settled when building it, and no OpenRouter or Bedrock key is available on the reference machine (owner question 8).
**Decision.**
- "At most daily" is a per-process 24 h cache keyed by provider (and, for `openai_compat`, preset, URL and text/embedding list), filled only when the picker first opens or Refresh is pressed. No background job, no polling, nothing fetched at page load (MM3 ADR-0056). Saving new credentials clears the cache.
- One capability rule (`inventory.assess`) per lane, from `model_recommendations.toml`: embedding vs text, text in and out, minimum context (Professor 32k, fast 16k), JSON mode, and a measured-unsuitable list. Hidden models keep a reason and appear under "Show all".
- Picks live in the same TOML with a measurement date. Local picks (Ollama `qwen3:8b` Professor, `qwen3:4b-instruct` fast, `nomic-embed-text`; fastembed `bge-small-en-v1.5`) are measured on PATH's own tasks (`scripts/model_eval.py`: Socratic turn, lesson write, MCQ JSON, planted-error essay; `scripts/embed_eval.py`). Hosted picks (Haiku 5.5 Best value, Sonnet 5.5 Best quality, on OpenRouter and Bedrock) are carried from MeetingMaster3's measured eval (2026-10-15) and flagged `provisional`, shown as such in the picker, until `model_eval.py` runs with a key. Picks the provider no longer lists are dropped; a lane with no model chosen uses the Best value pick.
- Prices: OpenRouter live (USD per token, shown per 1M; `-1` = variable, shown as unknown, never guessed); Bedrock from a dated table (2026-10-15), flagged stale after 180 days; local = free. Cost estimates per lane use the TOML's typical token counts (eval token counts are lower; the TOML keeps a margin).
- MM3's implementation was adapted (same owner, Apache-2.0, compatible with AGPL), made synchronous to match PATH's providers.
**Consequences.** Hosted picks may change once measured; the TOML is the one place to edit. A multi-worker deployment would fetch the inventory once per worker per day, which is acceptable.

## ADR-0028: Installer AI step: validation in the backend, .env as seed plus database write, Ollama via the vendor's install path
**Recorded.** 2026-12-22 17:22 CST (Phase 07)
**Context.** The `ai` step must turn Q2 into a working router. The database does not exist yet when it runs (the services step starts it), the backend's provider code already knows how to talk to every provider, and Ollama has no distro-neutral signed package.
**Decision.**
- **Validation lives in Python, not bash.** `backend/scripts/installer_ai.py` (run with the app's venv) wraps the real providers: a 5-token chat, a model listing, a real embedding, a real Bedrock Converse. Bash asks, installs and pulls. Secrets pass by environment name (`@env:AIVU_AI_KEY`), never argv, JSON or the state file.
- **Where it writes.** `.env` always (merge by key, mode 0600; the router's seed, ADR-0023) and the `model_config` row only when `.env` already holds a `DATABASE_URL`, because the code default points at the developer database (port 5433) and must never be written by an installer. `installer_ai.py apply-db` copies the `.env` choice into the row once the database is up: Phase 09's services step calls it, and must merge into `.env`, not overwrite it.
- **Hosted embeddings** are the built-in CPU embedder (ADR-0009), pre-downloaded and validated in the step; the provider's own embeddings stay an Admin choice.
- **Ollama install.** Arch: pacman (`ollama-cuda` with an NVIDIA driver). Elsewhere: the vendor's official script, downloaded to a temp file and run after saying so (there is no pinned checksum for a moving script; HTTPS is the control, and the step is listed as machine-changing). Reusing a running Ollama is always preferred.
- **Tier fitting.** The tier comes from video memory (Phase 04). It steps down when system memory is short: GPU tiers need 8 GB of RAM, the CPU tier 1.5x its download. The message says so.
- **A GPU without a driver** is a loud warning and a default-no question; declining raises `gpu-driver`.
**Consequences.** Phase 09 must merge, not recreate, `.env`, and call `apply-db`. The first-run banner for "Decide later" is Phase 11's (the step writes nothing for it, so a missing provider is simply an unconfigured router).
## ADR-0029: Narration as built: a checked Piper catalogue with a commercial-use default, and a capped, zero-retention premium voice with per-segment Piper fallback
**Recorded.** 2026-12-22 17:34 CST (Phase 08)
**Context.** ADR-0017 set the operating model (Lucent2 ADR-0227/0229). Building it settled the details below. Phase 01 had found that the default voice, `en_GB-alan-medium`, is "All rights reserved, not licensed for commercial use".
**Options considered (the default voice).**
| Option | Pros | Cons |
|---|---|---|
| Keep `alan` and warn | No change for existing installs | A stranger who runs PATH commercially breaks a licence by default |
| **`en_GB-cori-medium`, CC BY 4.0 (chosen)** | Commercial use allowed; same accent and size class; attribution is in THIRD_PARTY_NOTICES | A female voice where `alan` was male; an existing install that never chose a voice changes voice (it downloads and checks `cori` on first use) |
| A CC0 voice (e.g. `thorsten`, German) | No attribution | Not English |
Voices with "See URL" licences (`amy`, `jenny_dioco`), the Blizzard licence (`lessac`) and CC BY-NC (`ryan`, `hfc_*`) are not offered.
**Decision.**
- **Catalogue.** `backend/app/piper_voices.py` is the one table (name, language, licence, size, SHA-256 of the model and its config); `install/voices.sha256` is generated from it and a test fails if they differ. Only listed voices are downloaded, and a download that does not match is deleted (S8). A file the operator copies in is used as it is. The default is `en_GB-cori-medium`; `alan` stays listed, flagged "personal and non-commercial use only", and an existing row that chose it keeps it.
- **Premium engines are two more values of the Speech lane** (`provider_speech` = `openrouter` | `elevenlabs`), so "off until chosen" is the existing switch. Model, voice, ElevenLabs key, daily cap and Piper pace are `model_config` columns that inherit `.env` when empty (ADR-0023; revision `0004`).
- **OpenRouter** `POST /audio/speech`, PCM out. Every request is built by one function and carries `provider: {zdr: true, data_collection: "deny"}`. The picker lists only models that have a zero-retention route, a PCM format and voices, priced at the dearest such route (so the cap never undercounts). Any vendor's model may be chosen (ADR-0017), so the privacy sentence says "OpenRouter and the company that runs the model". The key is the AI provider's OpenRouter key and is used only when that preset is `openrouter`.
- **ElevenLabs direct** `POST /v1/text-to-speech/{voice}?output_format=pcm_24000` with the user's key; its retention terms apply and the UI says so. ElevenLabs publishes no per-character price by API, so the cap counts `ELEVENLABS_USD_PER_1K_CHARS` (default 0.10, set it to your plan).
- **The cap** is a separate ledger (`speech_spend`), US$ per UTC day, default 2.00 (a 12-minute deck is about 10,000 characters: 0.04 to 0.40 on most voices; Lucent2's 1.00 was sized for a voice assistant). It is checked before every request; the estimate is charged when the service accepts the request, even if the audio is cut short; an unreadable ledger refuses to spend. Audition counts too.
- **Fallback** is per segment inside `tts.synthesize`: no key, wrong preset, no zero-retention route, cap, timeout (45 s), HTTP error or non-PCM answer hand that segment to Piper and log it. A bad key, a missing route or the cap rest the premium voice for the rest of that build; three consecutive other failures do too, so a dead network costs three timeouts, not one per slide. `audio_meta.json` records `premium.fallbacks` and the last reason.
- **Audio is generated once**: it is stored with the deck, `skip_existing` means a rebuild of the same folder never calls the cloud again, and playback only serves the stored mp3.
- **The deck test** (`tests/test_deck_browser.py`, marker `browser`) builds its own deck with real Piper from a fixed spec, plays it in the venv's Chromium with name resolution switched off, and fails (does not skip) if Chromium is missing. It replaces `tests/checks/test_deck_export.py`, which skipped when no deck had been built or no browser was found.
- **Installer.** The `narration` step verifies the Piper voice, speaks one sentence with it, and, for a premium answer, proves a key with one real request when `OPENROUTER_API_KEY`/`ELEVENLABS_API_KEY` (or `AIVU_NARRATION_KEY`) is in the environment, else leaves the premium voice off and says so. It merges `PIPER_VOICE`, `SPEECH_PROVIDER`, `PIPER_AUTO_DOWNLOAD` (`false` on server profiles) and, when proved, the premium model, voice and key into `<app>/.env` (0600, by key, next to what the `ai` step wrote) through `python -m app.narration_setup write`; the services step keeps them.
**Consequences.** Spoken text leaves the machine when a premium voice is on; the privacy sentence beside the switch and in the installer says so. The OpenRouter lane is covered by a fake-server suite and one real call confirming the endpoint answers (a bad key gives HTTP 401); **no real premium deck was built: no OpenRouter or ElevenLabs key is available on the reference machine (owner question 8 also asks for one)**, so latency and real prices per voice are unmeasured. The ElevenLabs direct path is tested against a fake server only. The legacy `piper` import warns it was renamed `piper_tts`; moving to the new name is a follow-up.

## ADR-0030: Services and exposure: one origin via the built frontend or Caddy, system units under `aivu` with EnvironmentFile, installer-made admin, safe password rotation
**Recorded.** 2026-12-22 17:45 CST (Phase 09; implements ADR-0012, ADR-0020, spec §10.2 R6/R7)
**Context.** Phase 09 makes PATH survive reboots and be reached as Q1 says. Facts found while building it: (1) `node build` (adapter-node) does not proxy, and the browser calls `/api` and `/media` as relative URLs, so a built frontend on `local` needs something to forward them; (2) adapter-node assumes `https` when `ORIGIN` is unset, so SvelteKit's form-CSRF check refused **every** multipart upload on a plain-http install (measured with `frontend/tests/proxy-check.sh`); (3) systemd's `EnvironmentFile=` keeps inline `# comments` as part of a value, and `.env.example` had five such lines; (4) the backend created the first admin from `.env` with `changeme` on any install; (5) rotating a default Postgres password with `psql` inside "the" container would, on a machine that already runs another PATH, change that install's password (Postgres trusts local socket logins).
**Options considered.**

| Topic | Option | Pros | Cons |
|---|---|---|---|
| One origin on `local` | (a) keep Vite on `local` | nothing to build | dev server in production, `allowedHosts` and HMR on every install |
| | (b) Caddy on `local` too | same shape everywhere | another root-installed service and port on desktops, against ADR-0012 |
| | **(c) a small fetch proxy in `hooks.server.ts`, active only with `API_PROXY_TARGET`** | no new process or dependency; streams uploads, SSE and Range | ~60 lines to own; no websockets (PATH has none) |
| Service user and `.env` | (a) `.env` readable by group `aivu` (0640) | backend reads it itself | breaks S3's 0600 |
| | **(b) `EnvironmentFile=` read by systemd as root, `AIVU_ENV_FILE=/dev/null` in the unit** | `.env` stays 0600 and owned by the installing user (who runs `manage.sh`); prompt's design | `.env` must be systemd-parseable: inline comments stripped |
| SvelteKit form CSRF | (a) set `ORIGIN` per install | check stays on | breaks on `127.0.0.1` vs `localhost`; one more value to keep in step |
| | **(b) `csrf.trustedOrigins: ['*']`** | no false 403s; nothing to configure | must be revisited if form actions are added (no form actions or `+server` endpoints exist; the backend authenticates every `/api` call) |

**Decision.**
- (c), (b), (b) above. Caddy routes `/api` and `/media` to the backend directly on server profiles (no compression there, so SSE streams), the rest to the frontend; the frontend unit gets no `.env` at all, only its port, origin and proxy target.
- `origin_env` in `install/lib/services.sh` is the only place that maps Q1 to `FRONTEND_ORIGIN`, `MEDIA_COOKIE_SECURE`, `MEDIA_AUTH_REQUIRED`, `ENABLE_API_DOCS`, `LOCAL_MODE`, `PUBLIC_API_BASE` (blank) and `BIND_HOST` (always loopback). `./manage.sh exposure` re-asks Q1 and re-runs the `services` and `exposure` steps.
- IP profile: `tls internal` with `default_sni <ip>` (browsers send no SNI to an IP) and `skip_install_trust` (Caddy must not edit the system trust store, S8). Test ACME CAs via `AIVU_ACME_CA` / `AIVU_ACME_CA_ROOT` (Pebble in Incus).
- ufw keeps 22 and every port sshd is configured for (`sshd -T`, read as root, which also covers socket activation) or listens on open before `ufw --force enable`, so a non-22 SSH port is never locked out.
- The installer writes `ADMIN_PASSWORD=` (blank) and creates the admin with `manage_users.py create-admin`, password on stdin. The backend's bootstrap refuses a blank password, and `changeme` unless `LOCAL_MODE=true`.
- A default Postgres password is rotated only when no volume exists (fresh) or the existing volume still accepts `path` over TCP; otherwise the step fails with the reason and changes nothing. `DB_CONTAINER` / `DB_VOLUME` let a second copy run next to an install.
- `deploy.sh` never writes PID or log files: `up` / `stop` / `restart` / `logs` act on the installed unit (matched by its `WorkingDirectory`, so a second checkout never drives another's unit) or a transient `aivu-dev-<port>` user unit. Docker calls go through `aivu_docker` (works in a user manager that predates the docker-group change).
- The `local` unit is enabled at login only on a yes (`--start-at-login`; `--yes` alone means no), per the prompt.
**Consequences.** Server installs live in `/opt/aivu` (the service user must read the folder; a home directory fails with a clear message). Phase 12's uninstall must remove the units, the Caddyfile (a pre-existing one is kept as `Caddyfile.before-aivu`), the ufw rules it added and the `aivu` user. Phase 10's verify can rely on `deploy.sh health` and the unit names. If PATH ever gains websockets or SvelteKit form actions, the hook proxy and the CSRF setting need revisiting (Phase 17 checks). This supersedes `docs/history/DEPLOYMENT_PLAN.md`'s 2026-08-09 "wildcard dev binds on the WSL box" decision: the bind is now `BIND_HOST` (loopback by default), and the WSL alpha box keeps its Tailscale funnel with `BIND_HOST=0.0.0.0` + `ALLOWED_HOSTS=.ts.net` in its `.env` (UPGRADING.md); `tests/checks/test_local_bind_policy.py` guards the new contract.

## ADR-0031: Verification suite: Python checks reusing app code behind `verify.sh`; read-only by construction; on-box port audit plus a bash-only `--remote` mode
**Recorded.** 2026-12-22 19:26 CST (Phase 10; implements spec §8)
**Context.** Spec §8 lists 20 checks that define a working install. They must run on every profile (a developer checkout, a `local` desktop install, `server-ip`/`server-domain` under the service user `aivu`), at the end of `install.sh`, from `./manage.sh health` and in CI, and each must print a fix someone who has never seen PATH can follow. They run against a **live** install, often the owner's only one, so they must not change its data or its configuration, and they must not spend money beyond a token.
**Options considered.**

| Topic | Option | Pros | Cons |
|---|---|---|---|
| Where checks live | (a) bash, like `deploy.sh health` | no Python start-up | re-implements the router, embedder, TTS and SSRF guard; drifts |
| | **(b) Python in `backend/app/verify/`, `verify.sh` as a thin front** | each check calls the code a learner's request uses (router, `batch_embed`, Piper, deck renderer, vector store, `net_fetch`, `schema_check.compare`) | needs the venv (present on every install) |
| Check 13's "re-checked after a model_config write" | (a) write the live row, read, restore | simple | the running backend could pick up the probe value in between |
| | **(b) write inside a transaction that is rolled back, the router reading through the same connection** | nobody else ever sees the probe; nothing to restore | relies on the router opening `Session(app.database.engine)` (pinned by `tests/test_verify.py`) |
| Check 5 without the admin password (`./manage.sh health`) | (a) skip | honest | the most common run proves nothing about sign-in |
| | **(b) a token signed with this install's secret must open `/api/auth/me` through the served origin; a real sign-in when the password is at hand (the installer passes it by environment)** | catches a `.env`/backend secret mismatch and a broken auth chain; never risks a lockout count | not a password check on `manage.sh health` |
| Check 16 "from off-box" | (a) only from a second machine | the real test | an install cannot check itself |
| | **(b) on the box: `ss` listeners outside loopback beyond SSH/80/443, ports Docker publishes on all addresses (the ufw bypass), ufw active; plus `verify.sh --remote https://HOST` (bash + curl only) for the full off-box scan, which `scripts/incus-services.sh` runs from a second instance** | both views; the remote mode needs no PATH checkout | two code paths for one check |
| Check 19 (SSRF) | (a) fetch real hostile URLs | end-to-end | needs the network and a rebinding DNS server |
| | **(b) refused literals, plus rebinding and redirect staged in-process: a server on 127.0.0.1 whose name "resolves" to a public address except at connect time** | offline, deterministic, exercises the guard's pre-check, redirect re-check and peer-address check | stages DNS rather than using a real resolver |

**Decision.**
- (b) throughout. One line per check (✓/✗/–), each ✗ followed by `fix:` with a command or setting; a check whose prerequisite failed is skipped ("needs check N"), so one cause prints one fix; exit code = number of failures; `--json` for CI; `--only`/`--skip`; `--list` prints every check's default fix (the seed of `docs/guides/TROUBLESHOOTING.md`).
- **Read-only by construction:** check 12 ingests into a reserved source id (`-900001`) and deletes its rows before and after; on a server, where `backend/lancedb` belongs to `aivu` and the suite runs as the installing user, it proves the pipeline in a scratch store and checks the real store's owner. Check 15 never creates an account (a 201 to a forged registration would be deleted and fail the check). The only paid call is check 6's 5-token prompt on the fast and Professor lanes.
- **Check 8** verifies the configured Piper voice against its pinned checksum **without downloading** (a missing or altered voice is the failure to report; its fix is `python -m app.narration_setup voice`, which downloads), speaks a ~6 s sentence and requires ≥ 2 s at a mean volume above −45 dB; a selected premium voice must be ready (key, model, voice) and its spend is shown against the cap, with no billed request.
- **Check 11** runs in-process from `app/verify/deck.py` (shared with `tests/test_deck_browser.py`), because installs carry no pytest.
- **Check 14** applies only to an Ollama Professor whose model has a measured speed in `install/model-tiers.tsv`; the floor is half the measured tok/s (8 GB tier: 21.6; CPU inference of `qwen3:8b` measured 4.8), and `ollama ps` shows how much of the model is in GPU memory.
- **Check 17** runs on every profile, not only servers: the `local` profile's one origin depends on the frontend's proxy (ADR-0030) and breaks the same way. When `install.state.json` exists it compares `.env` with `origin_env` for the stored answers.
- A "Decide later" install (installer answer `ai=none`, lanes still on an unreachable Ollama) skips the AI checks with the reason instead of failing them.
- `install.sh`'s last step runs the suite (always, also on a re-run) and fails with `FAIL=verify` naming the failed checks; `./manage.sh health` and menu item 7 run it; `deploy.sh health` stays the quick port check `deploy.sh up` prints.
**Consequences.** A suite that changes nothing can be run at any time on a live install, including the owner's. Each check was seen to fail for its real cause (drill table in the Phase 10 Phase Log). Check 13 depends on how the router opens its session; `tests/test_verify.py` fails if that changes. Check 14 has no floor for the 12 and 24 GB tiers until they are measured (Phase 04 follow-up). Phase 16 can run `verify.sh --json` in CI and `verify.sh --remote` for its network-posture job.

## ADR-0032: Demo course and first run: hand-written seed with a Piper deck built at install time; admin setup banner from the verify lane check
**Recorded.** 2026-12-22 22:52 CST (Phase 11; spec §5 Q5, R17)
**Context.** Q5 / `--with-demo` must put a course on the Learn screen with a narrated deck a new owner can play within a minute of installing, on every install type, including "Decide later" installs with no AI provider and offline servers. The owner approved the topic and outline in-session (Owner question 9): *How Memory Works: Learning That Sticks*, three lessons (forgetting curve, retrieval practice, spacing), sources by Ebbinghaus (1885/1913) and William James (1890, 1899), all public domain. A new owner also needs to be told what is still missing (an AI lane unset or its model absent), and every empty screen should say what to do next.
**Options considered.**

| Topic | Option | Pros | Cons |
|---|---|---|---|
| Where the course comes from | (a) generate it with the configured models at install time | shows the real pipeline | needs AI (not there on "Decide later"), slow on 8 GB, quality varies, costs budget |
| | **(b) hand-written content in `install/demo/` (JSON + Markdown + source texts)** | identical everywhere, reviewable, no AI or budget | the lessons are not model-written (labelled as hand-written in `Lesson.model`) |
| The deck's audio | (a) ship pre-rendered MP3s in the repo | instant | ~1 MB of binary in git; the voice's output frozen in the repo |
| | **(b) build at install time with Piper `en_GB-cori-medium` from a fixed spec (no model call), through the normal renderer** | offline, ~10 s, an ordinary deck (listed, exported, deleted like any other) | needs ffmpeg and the voice, which `deps.sh` installs anyway |
| Embedding the sources | (a) require the embed lane; fail otherwise | Professor citations always work | breaks "Decide later" installs |
| | **(b) embed when the lane works; otherwise leave the sources `chunked` and say so; `./manage.sh demo install` again finishes it** | the demo never fails for missing AI | the AI tutor cannot cite the demo until AI is set up and the command re-run |
| Who runs the seeder on a server | (a) the installing user / root | can read `.env` | deck files and vectors owned by the wrong user; the backend cannot delete them |
| | **(b) the data owner (`aivu`), with the settings passed in its environment (read with `env_get`, never argv); `AIVU_ENV_FILE=/dev/null`** | files owned like every other deck | the settings are in a process environment (readable only by that user and root), as for `verify`'s admin password |
| First-run "what is missing" | (a) run `./verify.sh --json` from the backend | the whole suite | slow, needs Chromium, reports install details irrelevant to a learner |
| | **(b) `GET /api/admin/setup-status`: `checks.lane_presence()` (verify check 18) plus "no model chosen", cached 60 s, `?fresh=1` to recheck; user and invite counts** | one source of truth with check 18 and the installer's cross-check | asks the provider at most once a minute per backend |

**Decision.**
- (b) throughout. `backend/app/demo.py` installs, reports and removes the demo; `backend/scripts/demo.py` is its CLI (`./manage.sh demo install|remove|status [--email]`, the installer's `demo` step, which gives it to the admin that install created). Every part is idempotent (curriculum found by `structure.demo_id`, sources by title, lessons by `lesson_uid`, deck by asset status and files, test by title, cards by objective), so a re-run finishes whatever an earlier one could not and otherwise changes nothing. `remove` deletes the rows, the deck directory and the vectors and leaves accounts and other courses alone.
- The seed is: a curriculum (`active`), four excerpted public-domain sources (credibility 0.9, "primary source"), three compiled lessons whose `[N]` markers match their citation lists (every quoted passage appears verbatim in its source; `tests/test_demo.py` checks), the lesson 1 deck (6 slides + intro, ~1 min), a five-question MCQ test (not taken) and three **new** review cards (never reviewed, due now) whose questions come from the test. Taking the test reschedules them and adds the other objectives, as for any test.
- The deck voice is fixed to `en_GB-cori-medium` (CC BY 4.0, credited in `install/demo/NOTICE.md`), whatever Piper voice the admin chose.
- First run: admins see `SetupBanner` above the app while `ai_ready` is false (problems listed, link to Admin → Model Router with the tier suggested for this GPU, "Check again"; hidden for the browser session only), then, once AI is ready and nobody else has an account or invite, a one-time hint linking to Admin → Invites. Learn opens a lone curriculum and its first unfinished lesson; Tests lists tests not yet taken ("Ready to take"); Learn, Tests, Review and Sources have empty states that say what each screen is for and what to do first.
**Consequences.** A `--with-demo` install of any type ends with a playable course; proven in Incus (`scripts/incus-services.sh ip --demo`). The demo is content the project maintains: if the deck spec format or the lesson model changes, `install/demo/course.json` must follow (`tests/test_demo.py` builds it on every `make check`). The sources are excerpts kept small (~18 k words) so embedding stays quick on CPU. The setup banner shows only lane problems; other install problems remain `./manage.sh health`'s job.

## ADR-0033: Backup, restore, update, uninstall: one bundle file, one bash library, the database questions in one Python helper; typed DELETE as the only way to lose data
**Recorded.** 2026-12-22 23:35 CST (Phase 12; spec A2, R10, S9)
**Context.** The owner's data must survive: backups are automatic and restorable onto a fresh box, updates back up first and migrate safely, and uninstall never deletes curricula without an explicit, separate confirmation. PATH keeps data in four places (the database, `backend/media`, `uploads`, `lancedb`), runs under two models (a user unit on the owner's computer; system units under the service user `aivu` on servers), and its installer already owns the knowledge of both (ADR-0030).
**Options considered.**

| Topic | Option | Pros | Cons |
|---|---|---|---|
| Bundle shape | (a) a folder per backup | easy to inspect | many files to copy; permissions per file |
| | **(b) one `aivu-backup-<timestamp>.tar` (mode 0600) holding `db.dump`, three `.tar.gz` and `meta.json` with a SHA-256 per file** | one thing to copy and keep private; verified before a restore touches anything; the inner archives are already compressed | the outer tar is uncompressed (cheap) |
| Database half (revision, embed space, "populated?", the `backups` rows) | (a) `psql` one-liners in bash | no Python start-up | duplicates the router's idea of the active embed space; fragile parsing |
| | **(b) `backend/scripts/backup_tool.py` (reads, never opens the vector store, no bytecode)** | uses `configured_embed()` and Alembic's own script directory, so "this bundle is from a newer PATH" is exact | needs the venv (present on every install) |
| Where the lifecycle code lives | (a) inside `manage.sh` | one file | `install.sh` needs it too, and `manage.sh` is 400 lines already |
| | **(b) `install/lib/lifecycle.sh`, sourced by both; tested without root, Docker or systemd (`install/tests/lifecycle.sh`)** | one code path for `install.sh --uninstall`, `install.sh` on a finished install and `manage.sh` | another library |
| Who runs the scheduled backup on a server | (a) root | can read everything | files and rows written as root |
| | **(b) the owner of `.env` with the `docker` group** | already the person who runs `manage.sh`; bundles stay theirs | the installing user must be able to read the data folders (they are world-readable by default); a root-owned `.env` runs it as root |
| Retention | (a) by age | familiar | a long outage keeps nothing |
| | **(b) by count (`BACKUP_KEEP`, default 8), applied after each backup** | the newest bundles always survive | a daily schedule keeps 8 days unless raised |
| Restore into a database that has data | (a) merge | no loss | impossible to get right (ids, embeddings) |
| | **(b) replace, after the typed `DELETE`; a fresh install's lone admin is not "data"** | simple, honest, matches S9 | no pre-restore copy is kept (the prompt says so and names `./manage.sh backup`) |
| Update | (a) `git pull` in the running process | short | bash reads a running script incrementally; the new installer is not the one that runs |
| | **(b) phase 1 (old code): back up, stop, move the code; `exec ./manage.sh update --continue` (new code): re-run the `deps` and `services` steps, schema check, verify** | the new units and installer steps are used at once; a failed backup stops before anything changed | the installer steps run again (fast when nothing changed) |
| "Finished install" | (a) a marker file | simple | can lie | 
| | **(b) every step of the profile is `done` in `install.state.json`** | a skipped or failed step means "resume", never "update" | an install with a skipped step must be finished first |
| Uninstall | (a) remove everything | tidy | a typo loses the data |
| | **(b) remove what has no data; ask separately for the volume and the data folders; keep `.env`, the code and the backups; hand kept data folders back to the user before removing `aivu`** | S9; reinstalling in the same folder brings the data back | leaves files the owner deletes by hand |

**Decision.** The bold options. Nothing deletes data without the exact word `DELETE` typed, or `--confirm=DELETE` in a script; `--yes` never stands for it, and with no terminal and no hook a prompt refuses rather than read stray input.
**Consequences.** Admin → Backups lists the `backups` table rows that `manage.sh` registers and prunes (it never reads the files: they are not readable by the service user). Bundles are not encrypted. `lancedb` is copied while the app runs (LanceDB writes new versions rather than editing files, and the update path stops PATH first). A restore onto a PATH with a different embed model keeps working and says so. Cloud storage for bundles stays deferred.

## ADR-0034: Exports and import: Anki notes from test questions via genanki; a strict, whitelisting JSON import that never links to the exporter's ids; shape validation with retry and fallback for model-built outlines
**Recorded.** 2026-12-22 23:54 CST (Phase 14; spec §9 and amendment A2)
**Context.** Learners must be able to take their material with them (Anki, a file PATH can read back), and the small-model failures Phase 11 measured on the 8 GB tier (a flattened outline from finalize, invented profile fields, readiness that ignores stated goals, a Professor that cites nothing) had to be fixed or deferred with a reason.
**Options considered.**

| Topic | Option | Pros | Cons |
|---|---|---|---|
| `.apkg` writer | **(a) `genanki` 0.13.1 (MIT)** | proven note-type and package layout, stable GUIDs | adds `chevron`, `cached-property`, `frozendict` (LGPL-3.0, an unmodified library, compatible with AGPL-3.0) and `pyyaml` (already present) |
| | (b) write the SQLite collection and zip by hand | no dependency | a hand-rolled Anki schema breaks silently on Anki upgrades |
| What becomes a card | **(a) every distinct test question across the curriculum's tests, de-duplicated by text, with objective and source titles in fields** | one clear rule; retakes do not multiply cards; reads well months later | review cards without a stored question are not exported (they come from the same questions) |
| | (b) also translate PATH's FSRS state into Anki scheduling | continuity | a guessed mapping is worse than a fresh start; the JSON export carries FSRS state |
| JSON import trust | **(a) rebuild every record from whitelisted, length-bounded fields (pydantic, unknown keys refused), drop every id that points into the exporter's database, new draft owned by the importer** | a hostile file can neither escape its own curriculum nor reference another user's rows | a future format change needs a version bump (the file says `version: 1`; others are refused with a message) |
| | (b) copy the stored JSON through | simplest | any extra key, `source_id` or oversize blob lands in the database |
| Sources in the file | **(a) metadata only (title, kind, URL, credibility); they return as references under `resources`** | no copyrighted text or private uploads in a file that gets shared; small files | the importer must add sources again before regenerating or asking the Professor about them |
| | (b) include extracted text | complete | licensing, privacy and size |
| A malformed finalize | **(a) check the shape; retry once with the error; else the last well-formed draft of the conversation (owner-scoped); else show the model's outline with a warning** | the learner never lands on a silently broken outline | one extra fast-lane call in the failure case |
| | (b) switch finalize to the Professor lane on small tiers | likely better JSON | slower on 8 GB and changes the lane contract (essay grading and lesson writing already use Professor) |
| Readiness | **(a) a dimension is met if the model says so OR the learner's words (or the stated subject, for goals) cover it** | never re-asks what was said | may read "ready" slightly early; Build stays the learner's decision |
| Professor with no `[N]` | **(a) when chunks were retrieved and the answer has no marker, append the retrieved chunks, labelled as not matched to claims** | honest, never invents a citation | not a substitute for a model that cites |
| | (b) retry the turn | could produce real markers | doubles latency and cost of every uncited turn |

**Decision.** The bold options. `backend/app/curriculum_structure.py` (shape check, shared by finalize, synthesis from sources and JSON import), `curriculum_json.py` (format `aivu.curriculum`, version 1; export with optional progress; strict parse; import), `anki_export.py`, endpoints `GET /api/export/curriculum/{id}/anki`, `GET /api/export/curriculum/{id}/json?include_progress=`, `POST /api/import/curriculum`. Free-text grading by a local model below 24 B parameters carries a visible confidence note (the planted-error fixture caught both errors in 2 of 4 runs on `qwen3:8b`, measured again 2026-12-22 in this phase). A deterministic research proposal is offered once per design conversation when the interview is ready and nothing is attached.
**Consequences.** Imports are new drafts: lessons arrive compiled, decks and source text do not. A file can be shared safely, but a new source must be added again. Deferred with reasons: the Professor's self-contradicting sentence on `qwen3:8b` (model quality, not a prompt or parsing defect; the Best-quality hosted lane or a larger local model is the remedy); the unique indexes carried from Phase 03 (no duplicate data observed; a unique index adds a migration with a failure mode on old databases and nothing here needs it).

## ADR-0035: Themes and accessibility: tokens plus `data-theme` / `data-boost` on `<html>`, preferences in `users.ui_prefs`, zero a11y warnings enforced, axe in CI
**Recorded.** 2026-12-22 23:38 CST (Phase 13; spec §9 product phase 3, §10.1 A2)
**Context.** The UI was dark-only with colours scattered through the pages, 42 svelte-check a11y warnings (28 at Phase 00), and no automated accessibility test. Phase 13 adds light, dark and follow-system themes, a Visibility Boost mode, and a keyboard and screen-reader pass.
**Options considered.**

| Topic | Option | Pros | Cons |
|---|---|---|---|
| Where a theme is set | (a) a class or media query only | no JS | cannot be a per-user choice; "system" and a manual pick cannot be mixed |
| | **(b) `data-theme="dark\|light"` and `data-boost="on\|off"` on `<html>`, set by an inline script before first paint and by `lib/theme.ts`** | no flash; one rule per token set; boost layers on either theme | needs a small inline script in `app.html` |
| Where the choice is stored | (a) localStorage only | no backend change | not per user; lost on a new browser |
| | (b) inside `users.learning_profile` | no migration | onboarding replaces that object wholesale |
| | **(c) new `users.ui_prefs` JSONB (Alembic 0005, default `{}`) plus a localStorage mirror** | per user, survives devices, no flash on the login page | one additive column |
| Accessibility regression guard | (a) svelte-check at error level (as before) | none to maintain | 42 warnings had piled up |
| | **(b) `npm run check` fails on any warning; axe-core (serious/critical, WCAG 2.2 A/AA) over 12 pages in 4 looks in `tests/test_a11y.py`; token contrast in `tests/test_theme_contrast.py`** | catches real regressions in `make check` and CI | needs the built frontend and Chromium (already required) |

**Decision.**
- (b) / (c) / (b). Tokens live in `frontend/src/app.css`: `:root` is dark, `html[data-theme='light']` overrides it, and `html[data-boost='on']` raises the base size to 18 px, lifts contrast (text, borders, accent), underlines links and removes motion; `prefers-reduced-motion` does the last for everyone. Colours that were literals in pages are now tokens (`--overlay`, `--shadow`, `--tint`, `--chart-*`, `--on-accent`, …). Charts read the resolved tokens (`chartColors()`) and redraw when the theme changes.
- `PUT /api/users/me/prefs` stores `{theme: dark|light|system, boost: bool}`; `/api/auth/me` returns it as `ui_prefs`. The layout applies the account's choice after sign-in; a user who has not chosen keeps this browser's.
- Dialogs use one action (`lib/dom.ts` `dialog`): focus moves in, Tab stays inside, Escape closes, focus returns. Overlays close only on a click on the backdrop itself. The chat lists are `role="log"` live regions so streamed answers are announced; a skip link and `aria-current` complete the landmarks.
- Two dark tokens changed to meet WCAG 1.4.11 / 1.4.3: `--border-strong` `#34343c` → `#6b6b75` (input and button edges were 1.6:1) and `--danger` `#d9534f` → `#e5635f`. The dark look is a little more outlined as a result; that is the price of AA.
- Deck themes and narration are unchanged (task 6): decks keep their own themes, which are chosen per deck.
**Consequences.** `make check` runs the frontend build before pytest because the browser tests serve `frontend/build`. `axe-core` (MPL-2.0) is a dev dependency (`THIRD_PARTY_NOTICES.md`). **Not done by this phase:** the Orca screen-reader pass on the reference machine. The scripted keyboard pass and the ARIA structure are tested; a human pass with Orca is a follow-up for Nick or Phase 17's manual accessibility audit.

## ADR-0036: Documentation for strangers: the guides' own commands run verbatim in fresh VMs, a stdlib docs lint in `make check`, screenshots from a scratch instance, the install cast kept in the repository
**Recorded.** 2026-12-23 08:18 CST (Phase 15; spec §5, §6, §10.1 A4/A5, §10.3)
**Context.** v1's goal is that anybody can download, install and use PATH without reading source. The guides had grown phase by phase as drafts, written by people who knew the system. Phase 15 asks that README + INSTALL followed literally on fresh Ubuntu and Arch instances yield a working PATH, that every command in the guides is executed once, that links are checked, and that an install is recorded.
**Options considered.**

| Topic | Option | Pros | Cons |
|---|---|---|---|
| Proving "followed literally" | (a) re-use `incus-services.sh` (flags, steps run separately) | exists | runs what the scripts say, not what the guide says; never saw the interactive path |
| | **(b) `scripts/incus-docs.sh`: extract the fenced block after each `<!-- doc-run: NAME -->` marker and run it verbatim in a fresh VM as a normal sudo user, answering the installer's questions on stdin** | the text a stranger copies is the text tested; a changed guide is re-tested by re-running | the private repository needs a stand-in (git `url.insteadOf` to a bare copy; the command text is unchanged) |
| Keeping the docs true between runs | (a) nothing automatic | – | links and command names rot silently |
| | **(b) `scripts/doc_check.py` (stdlib) in `make check`: relative links and GitHub-style anchors, `./manage.sh`/`./deploy.sh` subcommands and `install.sh`/`verify.sh` flags parsed from the scripts themselves, every `install/FAILURES.md` key has a TROUBLESHOOTING section** | offline, fast, no new dependency | external links are checked only on demand (`doc_check.py external`) |
| | (c) a Markdown link-checker package | richer | a new dependency for little gain |
| Screenshots | (a) re-use Phase 13's axe screenshots | already made | mocked API data, no real course or answer |
| | **(b) a scratch worktree instance (own ports, database and volume) with the demo course, real Piper deck and a real Tutor answer from the 8 GB tier** | shows what a stranger will see | must be re-taken when the UI changes (not scripted in the repository: a one-off) |
| The recorded install | (a) upload to asciinema.org | a web player link | publishes from a private repository; an outside service |
| | **(b) the asciinema v2 cast in `docs/media/`, recorded by `incus-docs.sh ubuntu` during the same literal run** | the recording *is* the test run; no outside service | played with `asciinema play` or the self-hosted web player, not inline on GitHub |

**Decision.** (b) in every row. The literal runs answer *Decide later* for the AI (no hosted key exists here: owner question 8), Piper and the demo; the AI-provider paths stay covered by Phase 07's tests. On Arch, lingering stands in for a desktop login session. The Ubuntu run's user PATH deliberately lacks `/usr/sbin`, which is Debian's default for normal users.
**Consequences.** The first literal Ubuntu server run found a real defect the scripted runs could not: the exposure step installed ufw, then looked for it on the user's PATH and skipped the firewall as "not installed" (fixed: `have_ufw`, also in uninstall and verify). `./manage.sh --help` looped forever on the menu at end of input (fixed; `./manage.sh help`). A guide edit that changes a command should be followed by `scripts/incus-docs.sh ubuntu` (about 10 minutes) and `arch`. The README's AI costs are read from OpenRouter on the day of writing and must be refreshed with the provisional picks (owner question 8).

## ADR-0037: CI install gate: runners run the real installer through one script, the posture is probed from a veth-wired container, the Incus matrix's `--all` is the pre-release gate
**Recorded.** 2026-12-23 13:57 CST (Phase 16; spec §8, §10.1 A4/A6)
**Context.** Every earlier phase proved installs by hand in Incus. Nothing proved, on every push, that a stranger's install still works. Two traps: logic written into workflow YAML cannot be run or debugged anywhere else, and a "second container" on Docker's own bridge cannot see a leaked port (Docker's DNAT rule skips traffic from that bridge and ufw then drops it), so a posture job built the obvious way would pass with the database open to the world.
**Options considered.**

| Topic | Option | Pros | Cons |
|---|---|---|---|
| Where the job logic lives | (a) steps in `install.yml` | one file | cannot be run in an Incus VM or on a laptop; YAML is a poor shell |
| | **(b) `scripts/ci-install.sh` and `scripts/ci-posture.sh`, called by the workflow and by `incus-matrix.sh`** | the same code in CI and in the pre-release gate; shellcheck covers it | two more scripts |
| The probe for check 16 | (a) a container on Docker's default bridge | simplest | a published 0.0.0.0 port is invisible from it (see Context) |
| | (b) a second runner or job | truly external | runners cannot reach each other |
| | **(c) a container with no network of its own, joined to the runner by a veth pair (`10.99.0.0/30`); `verify.sh --remote` runs inside it** | packets arrive like a stranger's; one VM trial proved the drill fails check 16 and passes again after restore | needs `ip`/`nsenter` and sudo on the runner (it is disposable) |
| Hosted AI lanes | (a) always run | real coverage | forks fail; keys on every PR |
| | **(b) the job is always green, every step gated on the lane's secrets** | forks and keyless clones stay green | a missing secret silently skips (the job log says so) |
| Other distros and server scenarios | (a) GitHub runners for Debian, Fedora, Arch | in CI | only Ubuntu runners exist; containers are not VMs |
| | **(b) `incus-matrix.sh --all` (five distros, full install and verify suite) and `--services` (the Ubuntu server scenarios of `incus-services.sh`)** | real VMs with systemd and Docker | run on a machine with Incus, before a release |

**Decision.** (b), (b)/(c), (b), (b). The tiny Ollama model is `qwen3:0.6b` plus `all-minilm` (about 0.6 GB) through a one-row `AIVU_TIERS_FILE`; it has no measured speed so check 14 skips, and the job requires checks 6, 7, 12 and 18 to **pass** (an AI install whose AI checks skipped is a failure). With `--ai=none` the same checks must skip.
**Consequences.** The install workflow takes about 10 minutes per job in parallel. The matrix's `--all` is the gate named in CONTRIBUTING; the server scenarios stay Ubuntu-only (spec §6) and are not duplicated in the matrix, which calls them. `.gitleaksignore` was re-keyed because the commit hashes it names changed when history was rewritten (CI's gitleaks step had been red since).

## ADR-0038: `deploy.sh serve` syncs changed dependencies before starting
**Recorded.** 2026-12-23 20:56 CST (hotfix outside the phase plan, after Phase 16)
**Context.** The live instance on the reference laptop stopped starting from OCC: `aivu.service` ran `deploy.sh serve`, which only checked that `backend/.venv/bin/uvicorn` existed, and the backend died at import with `ModuleNotFoundError: genanki`. Phases build and test in their own worktree venvs, so `make check` stayed green while the main checkout's venv fell 17 packages behind `requirements.txt` (Phase 04's `fastembed` set was missing too, unnoticed because it is imported lazily). Any install updated by `git pull` without `./manage.sh update` would fail the same way.
**Options considered.**

| Option | Pros | Cons |
|---|---|---|
| (a) Document "run `./deps.sh app` after pulling" | no code | the failure is silent until the next start; easy to forget |
| (b) `serve` calls `./deps.sh app` | one code path | its Chromium step may run `sudo` package installs, which cannot work unattended under systemd; launches Chromium on every start to check |
| **(c) `serve` compares `deps.sh`'s lockfile stamps and syncs only the venv and `node_modules`** | cheap check (two hashes), no sudo, same stamps so `deps.sh check` agrees | about 20 lines that mirror `deps.sh`'s install commands |

**Decision.** (c): `sync_deps` in `deploy.sh`, run by `serve` (and `./deploy.sh sync`). Backend: `uv pip install --require-hashes -r backend/requirements.lock`; frontend: `npm ci`. A failed sync stops the start with "run ./deps.sh app" and leaves the stamp, so the next start retries. A wrong Python version, Chromium's system libraries and the voice stay with `deps.sh`.
**Consequences.** The first start after an update can take longer and needs the network (package download). A venv made before stamps existed is re-synced once from the lock. `install/tests/sync.sh` (in `make check`) proves it with fake `uv`/`npm`, including that the stamps stay those of `deps.sh`.

## ADR-0039: Phases 16a/16b planning: admin email change and picker recommendations as two parallel phases; provisional benchmark picks where PATH cannot measure; the owner's ear decides voice picks
**Recorded.** 2026-12-23 22:11 CST (planning, `/phase-add` after Phase 16)
**Context.** Nick asked for three things at once (2026-12-23 22:03 CST): admins can change the email of any login; the embeddings lane gets Best value and Best quality recommendations like Professor and fast; the premium-voice list (27 zero-retention OpenRouter models, 1,979 voices, no metadata) gets gender/accent filters and Best value / Best quality recommendations. He left the phase split to judgement. Hosted embedding models and every premium voice cannot be measured on the reference machine while owner question 8 (a capped OpenRouter key) is open, and voice quality is a matter of listening.
**Options considered.**

| Option | Pros | Cons |
|---|---|---|
| **Provisional picks from published benchmarks (MTEB, public TTS listening leaderboards), tagged with source and date** | ships recommendations now; same honesty rule as the hosted Professor/fast picks (ADR-0027) | not PATH's own measurement until a key exists |
| Measured picks only | most honest | hosted embeddings and all premium voices would get no recommendations, so item 3 ships half-done |
| Wait for a capped key | real measurements and auditions | blocks on owner question 8 |

For the voice decision: the agent picks from benchmarks and price alone (Gate: auto), or the agent proposes and Nick listens and confirms (Gate: review).
**Decision (Nick, answered by 2026-12-23 22:08 CST).** Provisional benchmark picks where PATH cannot measure; local embedders (fastembed, Ollama) are measured for real with `scripts/embed_eval.py` on a harder fixture. Voice picks and the recommended-voice shortlist are proposed by the phase and **confirmed by Nick at a review gate**. Planning split (agent's call, as Nick allowed): **Phase 16a** (admin email change: auth identity, Opus, Gate auto) and **Phase 16b** (embed picks, voice traits, filters and picks: data and UI, Sonnet, Gate review), both after Phase 16, independent, runnable in parallel; Phase 17 depends on both.
**Consequences.** Provisional badges stay visible until owner question 8 is answered and the picks are re-measured. The voice traits come from name patterns and vendor-published labels, never guessed from first names, so some voices stay "Not labelled". Phase 16a and 16b both touch `frontend/src/routes/admin/+page.svelte` lightly (Users tab vs the embed lane block); whichever merges second resolves the small conflict.

## ADR-0040: Admin email change: a dedicated endpoint, sessions end by design, one normaliser
**Recorded.** 2026-12-23 22:21 CST (Phase 16a)
**Context.** Nick asked that an admin can change the email of any login (ADR-0039). The email is the identity inside every sign-in token (`sub`), and `get_current_user` looks the account up by it, so changing it is an identity change. Admin-created accounts were stored with the email as typed while sign-in lower-cases it, so a mixed-case address could never sign in.
**Options considered.**

| Option | Pros | Cons |
|---|---|---|
| `email` field on `PUT /api/admin/users/{id}` | one endpoint | that endpoint returns `UserAdmin`; the change needs extra answers (`self_changed`, `contact_note`) and its own 409/422, which would leak into every quota or role edit |
| **`PUT /api/admin/users/{id}/email`** | own response shape, own errors, own activity action; matches `/reset-password` and `/remove-mfa` | one more route |
| Re-key tokens to the user id so sessions survive | no forced sign-out | touches every auth path (`security.py`, `media_auth.py`, MFA temp token); a stolen token would also survive an identity change |

**Decision.** The dedicated endpoint, keeping tokens keyed by the email: a change ends that person's sessions, which is the safe default, and the response says when the caller changed their own address so the UI signs them out and goes to `/login`. One stdlib helper, `security.normalise_email` (trim, lower case, one `@`, a dotted domain, no whitespace or control characters, at most 254 characters), is used by admin create, the email change, the CLI and registration; the `.env` bootstrap admin is lower-cased. Uniqueness is checked case-insensitively (catching any legacy mixed-case row), with the unique index as the final guard (`IntegrityError` → the same 409). The frontend now treats any 401 on a signed-in request (other than the sign-in calls) as "session ended": token cleared, back to `/login` unless the page is public.
**Consequences.** The lockout counter is keyed by the email string, so a change resets that account's count; only an admin can do it, so accepted. Media cookies carry the user id and keep working until they expire (at most their normal lifetime). `ADMIN_EMAIL` and `install.state.json` are not rewritten; verify check 5 falls back to the first active admin. Activity-log text keeps the old address as history. Re-keying sessions to the user id (and ending sessions on a password reset) is left to Phase 17 to consider.

## ADR-0041: Picker recommendations: measured local embed picks, provisional hosted and voice picks, voice traits from patterns and vendor tables only
**Recorded.** 2026-12-24 06:34 CST (Phase 16b; voice picks confirmed by Nick at the review gate)
**Context.** ADR-0039 asked for Best value / Best quality picks on the embed lane and for filterable premium voices with picks. The 24-query retrieval fixture was too easy (bge-small R@1 0.96) to separate embedders. OpenRouter lists 27 zero-retention speech models with 1,979 voices and no voice metadata.
**Options considered.**

| Option | Pros | Cons |
|---|---|---|
| **Harder fixture (56 passages in 14 near-miss clusters, 112 queries); measure local embedders; hosted and voice picks provisional with source and date** | local picks are PATH's own numbers; honest about what is not measured | hosted and voice picks stay provisional until owner question 8 |
| Reuse the easy fixture | no new data | every good embedder ties at 0.92-0.96 |
| Infer voice gender from first names | fills every filter | wrong labels presented as fact |

**Decision.** Embed picks live in `model_recommendations.toml` (plus `[overall.embed]`): fastembed `bge-small-en-v1.5` / `bge-base-en-v1.5`, Ollama `nomic-embed-text` / `mxbai-embed-large` (measured 2026-12-23), OpenRouter `qwen/qwen3-embedding-8b` / `mongodb/voyage-4-large`, OpenAI `text-embedding-3-small` / `-large`, Bedrock Titan v2 best value only (provisional, source URLs). An Ollama pick that is not pulled shows as a row with its `ollama pull` command and size. Switching states the lazy re-embedding and its cost. Voice traits come only from vendor voice-id patterns and vendor-published tables (`voice_traits.toml`, each with source and read date); everything else is "Not labelled" and stays reachable behind a toggle. Voice picks (Artificial Analysis voice leaderboard, read 2026-12-23): Best value `mistralai/voxtral-mini-tts-3-1` (about $0.13 per 10k-character deck), Best quality `elevenlabs/eleven-v4-turbo` (about $0.40); shortlists Voxtral `en_paul_neutral`, `en_paul_confident`, `gb_oliver_neutral`, `gb_jane_neutral`; ElevenLabs alice, george, matilda, daniel, bella, eric. **Nick confirmed both models and both shortlists with no swaps (2026-12-24 06:34 CST).**
**Consequences.** Provisional badges stay until a capped OpenRouter key exists (owner question 8) and the picks are re-measured. ElevenLabs default voices expire 2026-12-31, so the shortlist names may need replacing. Voxtral voices carry no published gender. Qwen-Audio-3.1-TTS-Plus ranks higher but has no zero-retention route, so it is not offered. Pulling `qwen3-embedding` (4.7 GB) was skipped (over the 3 GB rule); the 0.6b variant was measured and not picked.

## ADR-0042: Presentation voices: everyone may use the premium voice from Settings (cap-limited); the list defaults to the Settings voice; engine-only premium tokens; one-time reset of saved voice picks
**Recorded.** 2026-12-24 08:11 CST (planning of Phase 16d; both choices made by Nick)
**Context.** The Learn → Presentations Voice list offers only XTTS references and the `.env` Piper voice. A pick is sent as `piper:<name>`, which skips the Speech lane, and every pick is saved per account (`users.media_pref_voice`), so the premium voice an admin chose in Settings is never used. Deck builds are open to every signed-in user, while the premium voice is paid from the instance's key and daily cap (ADR-0029).
**Options considered.**

| Option | Pros | Cons |
|---|---|---|
| **Everyone sees the premium voice; cap and Piper fallback limit spend** | matches the request; no new setting | a learner can use up the day's cap |
| Admins only | no learner spend | learners never get the admin's chosen default voice |
| Admin switch "let learners use the premium voice" | flexible | one more setting and more code |
| **Default: "Settings default" option first, later picks remembered, old picks reset once** | everyone starts on the Settings voice; choice still sticks | one data migration |
| Always Settings, no saved pick | simplest | re-pick every visit |
| Keep old saved picks | no migration | the bug persists for anyone who already picked Piper |

**Decision.** Every deck builder sees the installed Piper voices, the XTTS references and each *ready* premium engine from Settings. The client sends only `premium:openrouter` or `premium:elevenlabs`; the model and voice always come from Settings. The build and compile routes validate `voice` against an allowed list, which also closes the unchecked `piper:<name>` file path. A first option, **Settings default (<voice>)**, sends `null` so the build follows the Speech lane. Later picks are still saved. An Alembic data migration resets `media_pref_voice` to `''` once.
**Consequences.** Premium spend now also comes from learners' builds, bounded by `speech_daily_cap_usd` and the per-segment Piper fallback. A future per-user limit would need its own ADR. The live instance's saved picks reset at its next Alembic upgrade.

## ADR-0043: Deck graphics: Openverse made reliable plus Wikimedia Commons, a text-only relevance pick on the fast lane, two-tone backdrops and inset pictures on about a third of slides, bundled Lucide icons
**Recorded.** 2026-12-24 09:58 CST (planning of Phases 16e and 16f; all four choices made by Nick)
**Context.** Nick wants graphics on about a third of slides, chosen with the slide's material in mind, either as a two-tone themed background or as a tasteful inset picture, plus more layout variety and a little more content per slide. An Openverse imagery stage already exists, but the live journal shows 23 of 24 decks built with 0 images: anonymous Openverse searches answer HTTP 429 when about 9 are fired in 3 seconds, and full-size Wikimedia originals exceed `net_fetch`'s 12 MB cap. Applying a photo also replaced `statement`/`steps` layouts with `image-full`, whose renderer drops their text. The only relevance check is an Ollama vision gate, skipped on hosted lanes (the live instance uses OpenRouter).
**Options considered.**

| Question | Option | Pros | Cons |
|---|---|---|---|
| Source | **Openverse fixed (pacing, Retry-After, cache, thumbnails) + Wikimedia Commons, optional Openverse credentials** | no key for strangers; licence metadata on both; Commons is strong on concrete subjects | two APIs to parse |
| | Also Pexels with an admin key | studio-quality stock | key setup; another licence |
| | Openverse only, fixed | smallest change | niche subjects stay thin |
| Context | **Text-only pick on the fast lane from title, tags and description; Ollama vision kept where it runs** | every provider; fractions of a cent | the model never sees the pixels |
| | Plus hosted vision | best judgement | image input in the provider Protocol; per-deck cost |
| | No model check | nothing new | relies on query quality only |
| Look | **Backdrop (two-tone, theme colours) on short slides; inset framed picture, natural colour lightly graded, on fuller slides that keep their own layout** | matches both of Nick's options; no lost text | two render paths |
| | Two-tone everywhere | uniform | photos lose detail |
| | Inset only | simplest fit | no backdrop look |
| Icons | **Bundle a Lucide subset (ISC, Feather part MIT), allowlisted names, inline SVG** | offline graphics on any slide | a vendored asset and a notice |
| | No icons | less to build | slides without a photo stay text-only |

**Decision.** The options in bold. About one third of teaching slides carry a photo (`lesson_image_share` 0.33, applied images capped near that share). Image search sends only short scene queries, never lesson text or user data. All traffic goes through `net_fetch`. Licences stay limited to CC0, PDM, CC BY and CC BY-SA, credited on the slide and in `images/credits.json`. A slide that receives an image keeps its own layout unless it is short enough for a backdrop, and no type change may drop a field the slide carries. Icons come only from the vendored file, and model output names an icon but never supplies markup. Work is split into Phase 16e (images) and Phase 16f (layouts, content, icons), sequential because both edit `deck_spec.py`, `deck_template.py` and the deck prompts.
**Consequences.** Decks contact Openverse and `commons.wikimedia.org` at build time (failure stays harmless); SECURITY and THIRD_PARTY_NOTICES say so. One more fast-lane call per planned image. Old decks keep their look until rebuilt. Keyed stock services, hosted vision and AI-generated images would each need a new ADR.

## ADR-0044: Deck images in practice: Commons first while Openverse is anonymous, remembered cooldowns, slides keep their type for backdrops too, a theme-aware duotone, the search cache hidden from /media
**Recorded.** 2026-12-24 10:23 CST (Phase 16e; refines ADR-0043, whose four choices stand)
**Context.** ADR-0043 assumed Openverse refused PATH for bursting. A real request on 2026-12-24 showed the cause is a quota: anonymous clients get **10 searches a day** (`x-ratelimit-limit-anon_search: 10/day`; once spent, `Retry-After: 77598`, about 21.5 hours), beside 100 a minute and 1,000 a day overall. Pacing alone cannot make anonymous Openverse carry a deck of 6-9 searches, let alone several decks a day. Commons answered every query in testing, occasionally with HTTP 200 and `cirrussearch-too-busy-error`, and serves standard renditions (1800 is delivered as 1920 px, about 0.8 MB). Building the backdrop path also showed that switching a statement to `image-full` is the very mechanism that lost text.
**Options considered.**

| Question | Option | Pros | Cons |
|---|---|---|---|
| Source order without Openverse credentials | **Commons first for every slide, Openverse as the fallback** | images arrive on unregistered installs; the Openverse quota is kept for when Commons has nothing | mood scenes come from an encyclopedic library |
| | Kind-based order as ADR-0043 (Openverse first for scenes) | best mood photos while quota lasts | the quota is gone after one deck; the rest of the day's scene slides fall back anyway |
| A long `Retry-After` | **Give up for the build and remember the time on disk** | no wasted call per build for 21 hours | a small state file in the cache folder |
| | Wait up to 30 s, then give up per build | no state | one refused call per build, forever |
| Backdrop slides | **Keep the slide's type; `image_mode: "backdrop"` drawn by its own renderer** | no slide can lose text by construction | four renderers learn the frame |
| | Switch to `image-full` (ADR-0043 allowed it) | one renderer | it draws only heading and items: the original bug |
| Duotone on light themes | **Darker of background/accent takes the shadows, lighter takes the highlights** | the photo keeps its tonality on paper themes | none found |
| | Dark to background, light to accent (literal reading) | as written | a negative image on light themes |

**Decision.** The options in bold, plus: (1) with credentials set, ADR-0043's order applies (Commons first for `concrete`, Openverse first for `scene`). (2) A host that gives no answer at all (blocked, offline, DNS) is left alone for the rest of the build after one try, so a build with no egress costs two failed calls in total. MediaWiki "busy" answers get the same back-off as HTTP 429. (3) The applied cap is exactly `round(share x teaching slides)`; the "+1 at most" allowance was not needed because the trim keeps an even spread (a 12-slide deck: 4, longest image-less run 3). (4) A real pick is tried alone; the next-ranked candidate is tried only when the Ollama vision gate can judge it, and a failed pick falls back to the old first-candidate behaviour. (5) The search cache lives in `media/.imagery-cache/` (as the prompt suggested) and `/media` now answers 404 for any dot-entry, because StaticFiles served it (verified 200). (6) On backdrops, small secondary text (kicker, note, subtitle, attribution) uses the body text colour; dim colours over a busy picture measured 3.3-4.4:1, with the change every measured ratio is 7.7:1 or more. (7) Found in the first acceptance builds (local `qwen3:8b` planner, `qwen3:4b-instruct` pick): the planner wrote sentence-long queries, and Commons ANDs every word, so queries are cut to their first four content words, and a Commons search with fewer than two usable results is retried on its first two words ("honeybee hive structure" 0 results, "honeybee hive" many). Commons often answers "search too busy" (8 of 14 spaced test searches on 2026-12-24, also with `list=search`); that is load on Wikimedia's search pool, not a limit on PATH, so it gets its own longer back-off (2, 5, 10, 15 s) and, if still busy, fails only that search and keeps Commons for the next slide. The pick rejected good scene photos for an abstract lesson ("stormy seascape" for Stoic calm) as not depicting the idea, so it now sees the query and its kind and judges a `scene` search as a mood or metaphor. (8) Two of the five pictures in the second round were US government raid photos from the Epstein case (DOJ release of December 2025, bulk-uploaded to Commons as public domain with neutral machine-written titles such as "Server rack with multiple hard drives…"), which ordinary scene queries return. Evidence photos have no place in a student's deck, so candidates whose title, categories or description mention raids, crime scenes, evidence, forensics, seizures, mugshots, autopsies or the Epstein files are dropped before the pick (`lesson_imagery.suitable`; on the cached real answers it removed all 12 such photos and none of the other 79), and the pick prompt rejects raid, investigation, court-evidence and crime-scene photos however ordinary they look. A word list is a floor, not a guarantee; the pick is the second layer.
**Consequences.** Unregistered installs get Commons pictures; Openverse needs `OPENVERSE_CLIENT_ID`/`OPENVERSE_CLIENT_SECRET` to be more than a fallback. `/media/.anything` is unreachable. Old specs with `image-full`/`image-half` render unchanged; `lint_spec` reports any slide whose layout would hide a field.

## ADR-0045: Deck layouts and density: six new layouts, deterministic design variants, supporting fields on thin slides, a deck-wide variety rule, bundled Lucide icons, fit-to-slide
**Recorded.** 2026-12-24 17:13 CST (Phase 16f; builds the icon part of ADR-0043 and Nick's requests 4 and 5 from 2026-12-24 09:54 CST)
**Context.** Live decks were samey and thin: of 275 teaching slides, 109 were `content-list` and 60 `statement`; `cards-grid`, `stat` and `timeline` were almost never used; statements carried a median of 40 visible words. Variety was asked for only per section (`_layouts_used` was advisory). While fitting the new layouts in a browser it turned out that **the existing caps never fitted a 1280x720 slide**: a six-bullet list at its caps was 963 px tall, four cards 1903 px, and even a realistic 110-word list 815 px, mostly because the h2 inherited `line-height: 1.6` and the slide had 128 px of vertical padding. Slides simply grew taller than the screen.
**Options considered.**

| Question | Option | Pros | Cons |
|---|---|---|---|
| New layouts | **All six from the prompt: `split`, `callout`, `cycle`, `layers`, `matrix`, `example`** | prose, a key idea, loops, stacks, 2x2s and worked examples each get a shape | a longer section prompt (kept to ~7.2k chars, was ~6.7k; see Consequences) |
| | Five (drop `matrix`) | shorter prompt | 2x2 material stays a list |
| Variants | **Every second slide of a layout in a deck wears its other look (position-based, renderer-chosen)** | a repeat never looks identical; deterministic; nothing stored | only two looks per layout |
| | Model picks a variant | more choice | non-deterministic; another field to validate |
| Overfull slides | **Tighter heading line-heights, padding moved to clear the nav, plus a fit step in the player: CSS `zoom` on an overfull slide's content, floor 0.72, wide screens only** | every slide fits the screen and the video frame; caps stay meaningful; no slide text lost | dense slides render at down to 72% size |
| | Cut every cap until slides fit at 100% | no scaling | lists of 2-3 short bullets: the opposite of "more content" |
| | Smaller base fonts everywhere | simple | breaks the template's font baseline (hard requirement 9) and hurts projector legibility |
| Icon subset | **221 icons from `lucide-static` 1.96.0, re-serialised through a shape/attribute allowlist** | covers science, tech, people, time, money, documents, nature, arrows, shapes, checks, warnings; 46 KB | a vendored asset to regenerate on upgrade |

**Decision.** The options in bold, with these details:
- **Layouts** (16 the generator may choose, inference order): `matrix` (quadrants), `cycle` (stages), `layers` (levels), `example` (problem), `compare`, `steps`, `timeline`, `stat`, `code`, `callout` (callout), `definition`, `quote`, `split` (paragraph), `statement`, `cards-grid`, `content-list`. A shape below its minimum keeps its text in another layout instead of being dropped: a cycle or stack of fewer than three becomes `steps`; a matrix without exactly four quadrants becomes a list; points, working lines or supporting points without their main field become a list. `split`, `callout` and `example` accept an inset picture; `cycle`, `layers` and `matrix` are diagrams and take none. The content-list variant that put the heading in a side column was renamed from `split` to `rail`.
- **Fuller slides:** `statement` and `definition` take `support` (2-3 points) and `example` (one sentence); `content-list`, `cards-grid`, `compare`, `steps`, `timeline` and `split` take a one-line `takeaway`. The prompt asks for 4-6 list items with full details and for supporting material whenever the section has it, and keeps "every value must already be in the section".
- **Caps** (lint, fitted in `tests/test_deck_layouts_browser.py` with samples at the caps in `tests/deck_samples.py`): paragraph 80 words; split/callout points 4 x 18 words; callout 30; stages 6 x 16 (title + detail); levels 5 x 22; quadrants exactly 4 x 22; working 4 x 18; problem 30; result 20; support 3 x 18; example 30; takeaway 20. Existing caps unchanged.
- **Variety rule** (`deck_spec._variety_problems`, fed to the existing one repair per section, so no extra model calls): never three of one layout in a row; in a deck expected to reach 8 or more teaching slides (slides so far plus the remaining sections at the deck's own rate), no layout above `max(2, round(0.35 x total))`; and if fewer than five layouts are used and the remaining sections cannot reach five, the repair is asked to use an unused layout if the content fits one. The repair's answer is kept only if it has fewer problems, so a list-shaped section may stay a list. `_layouts_used` tells every section call the remaining allowance and the unused layouts. Measured on the 11-section demo lesson, qwen3:8b answered almost every section with a statement-with-support (9 of 15 slides, five in a row) and the repair's "fewer problems" test kept them, because short narration outweighed variety. So a last deterministic pass (`_rebalance`, decks of 8+ teaching slides) shows a statement that would be the third in a row, or past the allowance, as a `callout` (statement to callout, support plus any short note to points): the same text in a different shape, with no model call. A statement that would not fit unchanged stays.
- **Steps:** five or six steps on a slide without a picture read down two columns (1-3 | 4-6); one 74ch column of full steps plus a takeaway was scaled to 77% on a real deck.
- **Icons:** `backend/scripts/build_deck_icons.py` checks the archive's SHA-256 (`55faf332...ee58`), keeps only `path/circle/rect/line/polyline/polygon/ellipse` with geometry attributes (and `fill`/`stroke` of `none`/`currentColor`), and writes `backend/app/deck_icons.json` plus `deck_icons.LICENSE` (ISC, and MIT for the Feather-derived icons). Slides name icons (`icon` on callout, cycle, cards, steps, stages, levels, stats); the renderer draws `<svg ... aria-hidden="true">` from the vendored markup only, and an unknown name draws nothing.
- **Player:** `prefers-reduced-motion` now turns off entrance animations and smooth scrolling.

**Consequences.** Decks built after this phase use more kinds of slides and alternate looks; old decks keep their look until rebuilt (the content-list rail variant is unchanged apart from its class name). A slide above about 110-130 visible words is shown slightly smaller rather than spilling. The section prompt first grew to 11.6k characters (every icon name and long layout notes); on the reference machine that truncated the model's answers, because PATH never sets `num_ctx` and Ollama runs every call at its default 4096-token context (the journal showed `truncated = 1` and a context shift, and a section came back empty). The prompt was compacted to about 7.2k characters, lists 72 common icon names (`deck_spec.PROMPT_ICONS`; all 221 render), and a test keeps it under 8,000 characters. The rest of the overflow was **hidden qwen3 thinking**: measured on a real section, 2,215 output tokens for a 2,403-character answer, because Ollama lets the model think inside JSON mode (and drops the JSON grammar if `think` is sent). Deck section and repair calls now send `think=False` without JSON mode; `_parse` already finds the JSON in plain text. Three replays used 441-680 output tokens and all parsed. A third cause of empty sections, also measured: qwen3:8b sometimes nested a slide's fields under a literal `"payload"` key (copying the template's placeholder); the template is reworded and `_clean_slides` lifts such fields out. Whether PATH should request a larger `num_ctx` for long-output calls is a follow-up: it costs GPU memory on the shared Ollama and reloads the model. Upgrading Lucide means changing `VERSION` and `SHA256` in the script and re-running it. The deck's untrusted-input surface grows only by icon names, which are lookup keys.

## ADR-0046: Server installs from a folder the service user cannot read: detect early, offer to move PATH to `/opt/aivu`, continue there
**Recorded.** 2026-12-26 23:37 CST (planning of Phase 16g; all three choices made by Nick)
**Context.** On a lab Ubuntu machine Nick followed the README quick start, which clones into the home folder, and answered "This machine's IP address". Server profiles run PATH as the system user `aivu` from `/opt/aivu` (ADR-0012, ADR-0030). Ubuntu 21.04+ creates home folders with mode 0750, so `aivu` cannot reach `/home/<user>/aivu`. The installer checks this only inside step 4 (`svc_service_user`), after the slow deps, AI and narration steps. By then it has already `chown`ed five data folders in the clone to `aivu`. It then reports the failure as `permission` ("run as a user who can use sudo") and offers a retry that can never succeed. ADR-0030 accepted "a home directory fails with a clear message"; in practice the message came late and was wrong. No test harness runs a server profile from a home folder.
**Options considered.**

| Question | Option | Pros | Cons |
|---|---|---|---|
| Behaviour | **Detect after question 1 (fresh run, resume, `manage.sh exposure`) and offer to move PATH to `/opt/aivu`, carrying answers, `.env` and data; continue there; keep the old folder** | nothing to retype; works for people already stuck mid-install; one consistent server layout | the most installer code (copy, re-exec, resume) |
| | Detect early and refuse, printing the move commands | little code | the user moves it by hand and answers again |
| | Let `aivu` traverse the home folder (ACL or `chmod o+x`) | no move | weakens private home folders; another machine change to undo on uninstall |
| Scope | **This failure family plus a word-for-word README/INSTALL walk-through on fresh Ubuntu 22.04 and 24.04, home-folder mistake included** | proves the docs as a stranger meets them | longer phase (VM runs) |
| | This failure family only | shorter | other surprises wait for Phase 17 |
| | Two phases | smaller sessions | two hand-offs for one goal |
| Placement | **After 16f, before 17 (16g)** | runs next; 17 and 18 include it | none |
| | Inside Phase 17 | no new phase | 17 is already large |

**Decision.** The options in bold. With `--yes` nothing is moved: the run stops before any step, with the command that moves it, so an unattended install never copies a tree it was not told to. `--dry-run` shows the offer and changes nothing. The late check stays as a safety net under a failure key of its own (`location`). Failures that no retry can fix offer skip/abort only. README shows separate desktop and server commands from the first block.
**Consequences.** Amends ADR-0030's consequence "a home directory fails with a clear message": a home directory now leads to the move offer before anything is installed. Server installs still always run from a folder the service user can read, by default `/opt/aivu`. `manage.sh exposure` from a home-folder local install moves PATH too. The relocated install rebuilds its venv and frontend (they hold absolute paths); the database volume is unaffected. Phase 16g records its implementation choices in its own ADR and amends spec R6/R15.

## ADR-0047: How PATH moves for a server install (Phase 16g)
**Recorded.** 2026-12-26 23:57 CST (Phase 16g)
**Context.** ADR-0046 decided *that* the installer offers to move a server install out of a folder its service user cannot read, and left the mechanics to this phase. The prompt's defaults suggested `--app-dir=DIR` to pick the target.
**Options considered and decisions.**
- **Entry point: a new flag `--move-to=DIR`.** `--app-dir` already means "PATH lives here" (the golden-transcript harness runs the installer from the repo with `--app-dir` pointing at an empty scratch folder), so giving it a second meaning ("copy PATH there when it is empty") would have made the same command do two different things. `--move-to` always moves; without it the interactive offer targets `/opt/aivu`. Under `--yes` the installer stops (exit 3) and prints the user's own command plus `--move-to=/opt/aivu`; with the flag, `--yes` moves, because the user named the target.
- **Readable or not:** from the permission bits, before the service user exists: `o+x` on the folder and every folder above it, `o+r` on the folder and on `backend/app/main.py` (which also catches a clone made under `umask 077`). Symlinks are resolved first. When `aivu` exists and `sudo -n` works, the service user's own `test` decides (it sees groups and ACLs); the check never prompts for a password. Rejected: deciding from the path (`/home/*`), which would refuse a deliberately opened `/home/srv/aivu`.
- **Copying the code: `git init` + `git fetch` from the source + checkout of the same commit and branch, then `origin` set to the source's `origin`.** Unlike `git clone`, this works in a folder that already holds a marker file, so an interrupted move is finished by running the same command again (the marker `.aivu-moving-from` names the source; any other non-empty folder is refused). Not a git checkout: `tar` without the venv, `node_modules`, `build`, `.env`, the state and the data folders. Uncommitted changes are listed, not copied.
- **Data:** `backend/{media,uploads,lancedb,voices,models}` and `backups/` are copied with `cp -a`; when a folder holds files the user does not own (a failed earlier run handed it to `aivu`), with `sudo cp -a`, then `chown -R` to the user in both folders, each printed (S8). The database is a named Docker volume and stays put. `.env` keeps mode 0600.
- **State:** the answers and finished steps are carried; `deps` and `services` are reset because the venv and frontend build hold absolute paths (`manage.sh exposure` also resets `exposure`). The admin password, when one was typed before the move, is handed to the new run in the environment of the `exec` (never a file, never the state).
- **Continuing:** `exec bash /opt/aivu/install.sh` with the original flags minus `--move-to`, `--app-dir`, `--exposure` and `--reconfigure` (the answers are in the carried state). `manage.sh exposure` uses the same path; its printed command is `./manage.sh exposure … --move-to=…`, since `bash install.sh` on a finished install would start an update.
- **Failures:** a new key `location` with `Retry = no`; a new `Retry` column in `install/FAILURES.md`, and `run_step` offers only skip or abort (default abort) for such keys. `svc_service_user` now tests readability before it `chown`s anything. `permission` now means sudo trouble only: `systemctl enable` and `ufw enable` failures became `unknown` with a command that shows why.
- **`ProtectHome=read-only` for an app folder under `/home`** stays in the units: an opened home folder such as `/home/srv/aivu` still passes the check and needs it (with `ProtectHome=yes` the service could not see its own code).
- **Glyphs:** no ASCII fallback. Under `LC_ALL=C` bash still writes the UTF-8 bytes of ✓ ✗ ▸ unchanged, with and without a terminal (checked on Ubuntu 22.04 and 24.04 VMs); the `\u2713` in the owner's transcript came from copying it, not from the installer. A fallback keyed on the locale would only turn correct output into ASCII on UTF-8 terminals.
- **Found by the walk-through and fixed here** (2026-12-27 01:09 CST):
  - **Ubuntu 22.04 server installs could never start**, wherever PATH was cloned. 22.04 has no Python 3.12, so uv downloads its own into `~/.local/share/uv`, and the venv's `python` is a symlink into the installing user's private home, which `aivu` cannot run. `deps.sh` now creates the venv with `UV_PYTHON_INSTALL_DIR=<app>/backend/.python`, so the interpreter lives in PATH's folder. A venv outside home folders whose interpreter resolves into one counts as missing and is made again. 24.04 links to `/usr/bin/python3.12` and was never affected.
  - **The installer's answers are read from fd 3, and every program it runs gets `/dev/null` as stdin** (`ui_keep_answers`, `ui_release_answers` in `ui.sh`). On Ubuntu, something run during the steps read the piped answers (the next answer vanished). `sg` and apt were ruled out and the exact tool was not pinned down. With a terminal, such a program would swallow keys typed ahead, or wait. Stdin is put back before the installer hands over to `manage.sh update` or to the moved installer. `deps.sh` and the frontend build also get `</dev/null` themselves, for `manage.sh update`.
  - **A "4 GB" machine was refused:** MemTotal on a 4 GiB VM is about 3.8 GiB, under preflight's 4 GiB floor. The floor is now 3.5 GiB; the docs keep saying 4 GB.
  - **The frontend build printed `[WARNING] Cannot find base config file "./.svelte-kit/tsconfig.json"`** on a fresh clone. `npm run build` now runs `svelte-kit sync` first.
  - **After a move,** the continued run says where PATH came from, the summary tells the user to `cd` to the new folder, and the old folder's `install.sh` and `manage.sh` hand over to the new one while its `MOVED-TO` note exists.
**Consequences.** One more flag; a test hook pair (`AIVU_TEST_MOVE_TARGET`, `AIVU_TEST_FOREIGN_DATA`) used only by `install/tests/location.sh`. `scripts/incus-stranger.sh` follows the README and INSTALL.md on fresh Ubuntu VMs in five scenarios. Pre-existing bug found and fixed: `./manage.sh exposure` on a `local` install exited silently under `set -e` before asking anything.

