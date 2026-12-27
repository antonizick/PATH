# DEPLOYMENT_PLAN.md — Audit (fresh-tenant scope)

> **Audited:** 2026-07-29 against the working tree at `d772dbc`.
> **Scope:** provisioning a **blank, independent PATH tenant** on a brand-new
> Ubuntu box. Not migrating this instance. No data carry-over.
> **Question asked:** does this plan produce a new tenant that can do everything
> PATH can do today — Bedrock *and* Ollama, presentations, voice narration —
> with no dependency on this machine, this network, or Lucent?
> **Answer:** no, and the reason is a code defect rather than a plan defect. A
> tenant installed with the Bedrock answer **cannot ingest a single source**.
> The plan's steps are sound; three of them configure a lane the code ignores.

---

## Verdict

| Capability on a new blank tenant | Status |
|---|---|
| Stack installs and boots on clean Ubuntu | **Solid** — D0–D2 are well-scoped |
| Professor / curriculum chat via **Bedrock** | Works |
| Professor / curriculum chat via **Ollama** | Works *if* a GPU driver is present (P0-3) |
| **Source ingestion + RAG on a Bedrock-only box** | **Broken.** Hard-wired to Ollama (P0-1) |
| Configuration surviving first admin save | **Broken.** `.env` silently discarded (P0-2) |
| Presentations (narrated decks) | Buildable, but **never proven** by the plan |
| Voice narration | Proven for Piper only; XTTS and Polly unhandled |
| Topology | **One PATH instance per Linux instance** (confirmed 2026-07-29) — undocumented, and unguarded against accidental double-install (P2-19) |
| No dependency on this machine / Lucent | **Close** — no runtime coupling; cosmetic residue only |

The fresh-tenant framing makes the plan look *better* in one dimension and
*worse* in another. Better: the data-portability problems I raised in the
migration read are moot. Worse: with no existing database to inherit a working
configuration from, a blank tenant is fully exposed to the code's
`.env`-versus-database confusion — and that is where it breaks.

---

## Withdrawn from the previous audit

Stated plainly so nothing carries over by inertia:

- **Data migration bundle (old P0-1) — withdrawn.** No carry-over is intended.
  A backup story is still worth having (P2-11), but it is not a deployment
  blocker and should not gate the plan.
- **Embedding-space portability (old P0-3) — withdrawn as written.** A blank
  tenant has an empty LanceDB and picks its space at install. The *related*
  defect that survives is much worse and is now P0-1.
- **Credential carry-over / encrypted bundle (part of old P0-2) — withdrawn.**
  New tenant, new credentials, entered at install. The **write-through** half of
  that finding survives intact and is now P0-2.

---

## What the plan gets right

Unchanged from the first read, and still the strongest parts:

- Step-level **idempotency with retry/skip/abort**, and re-reporting skipped
  steps in the final summary.
- **"Working must be provable"** as a stated principle, and check 8's insistence
  on **non-silent** audio rather than "a file appeared."
- The **AI question asked in plain language with the real trade-off** (§4 step 3).
- **Rejecting a default admin password** at install while keeping `changeme` in
  `.env.example` for dev.
- **D7 CI as the thing that keeps the installer honest.** Right instinct —
  though as scoped it would miss every P0 below (P1-9).
- For a fresh tenant, **§7's uninstall** and **§10's `/opt/aivu` recommendation**
  are exactly right and need no change.

---

## P0 — Blocking. A tenant provisioned by this plan is not fully functional.

### P0-1 · A Bedrock-only tenant cannot embed anything — the embed lane has no environment path

`providers/router.py:53`, in the `.env` fallback dictionary:

```python
"provider_professor": settings.bedrock_provider_professor or "ollama",
"provider_fast":      settings.bedrock_provider_fast or "ollama",
"provider_embed":     "ollama",   # ← hardcoded. No setting. No env var.
```

There is no `BEDROCK_PROVIDER_EMBED` in `.env.example`, no
`bedrock_provider_embed` in `config.py`, and no way to reach this lane from the
environment. `configured_embed()` therefore returns `("ollama",
"nomic-embed-text")` on any tenant with no `model_config` row — which is *every
freshly installed tenant*.

**The failure on a Bedrock box with no GPU (the most likely tenant profile):**

1. `install.sh --ai=bedrock` prompts for region + keys, runs the live `converse`
   validation from §4 step 3 — **passes**.
2. Professor and curriculum chat work. The tenant looks healthy.
3. The user uploads their first source document. Ingestion calls
   `embed()` → Ollama at `localhost:11434` → **nothing is listening**, because
   the Bedrock answer never installs Ollama.
4. Source ingestion, RAG retrieval, curriculum-from-sources, and lesson
   synthesis — the core of the product — are all dead. Chat is all that works.

The only fix is a manual visit to Admin → Model Router to flip the embed lane,
which writes the row. **The installer cannot produce a working Bedrock tenant**,
and the plan never mentions the post-install step that would rescue it.

**Amendments:**
- *Code, before D3:* add `bedrock_provider_embed` to `config.py` +
  `.env.example`, and wire it into the router's fallback dict. Small change,
  hard blocker.
- *Plan:* §4 step 3's Bedrock branch must set **all three** lanes, and its
  validation must include a real **embedding** call, not only `converse`.
- D4 check 7 already exists for exactly this and is correctly specified — it
  simply must run under the Bedrock profile (see P1-9).

### P0-2 · The `model_config` row defaults silently discard `.env` — and ship a known-invalid Bedrock model ID

`models.py:303` gives the `ModelConfig` table hardcoded column defaults:

```python
provider_professor: str = "ollama"
provider_fast:      str = "ollama"
provider_embed:     str = "ollama"
bedrock_model_fast: str = "us.anthropic.claude-haiku-4-5"
```

`router.py` merges with `cfg["provider_professor"] = row.provider_professor or
cfg["provider_professor"]` — and `"ollama"` is a non-empty string, so **the row
always wins**. Meanwhile `set_legacy_embed()` (`router.py:227`) creates the row
from scratch when absent: `row = ModelConfig()`.

So on a Bedrock tenant configured perfectly by `install.sh`:

- Everything runs off `.env` and works — until *anything* first writes the row.
- That write comes from a backfill reclaim, or simply an admin opening Model
  Router and saving.
- The row lands carrying `provider_*="ollama"`, and **all three lanes silently
  revert to Ollama** on a box that may have no Ollama installed.

Second defect in the same block: the `bedrock_model_fast` column default is the
**short alias** `us.anthropic.claude-haiku-4-5`. `config.py:56` documents why
that is wrong — *"full inference-profile id (short alias is invalid on
Converse)"* — and uses the full ID. The table default carries the broken form,
so a row-created tenant gets a fast lane that 400s on every call.

**Amendments:**
- *Code:* either make the columns `Optional[str] = None` so the `or` fallback
  behaves as the docstring claims, or have `install.sh` **write the row
  directly** and treat `.env` as bootstrap-only. Second is cleaner and is what
  §4 step 3 should do.
- Fix the `bedrock_model_fast` column default to the full inference-profile ID.
- *Plan:* state the precedence contract in §4 — **the database is the
  configuration; `.env` seeds it once.** Right now the plan assumes the opposite.

### P0-3 · The GPU stack is missing from the dependency list

*(Carried forward unchanged — the only P0 that is purely a plan gap.)*

§4 step 2 installs Docker, but a clean Ubuntu box has **no NVIDIA driver**:

- The `local`/Ollama answer installs Ollama, which runs **CPU-only** and answers
  a 5-token prompt in ~40 s. D4 check 6 passes green. The tenant discovers the
  truth mid-lesson — precisely the failure §2 says the plan exists to prevent.
- The `gpu` profile's XTTS container declares
  `deploy.resources.reservations.devices: nvidia`, requiring
  **`nvidia-container-toolkit`**, which step 2 never installs. The container
  fails with a Docker-level error the user cannot decode.

**Amendments:** preflight must distinguish *GPU present* / *driver present* /
*container runtime present*; deps installs `nvidia-container-toolkit` for the
`gpu` profile; and check 6 asserts a **throughput floor** (e.g. ≥ 8 tok/s) so
CPU-only fallback fails loudly instead of passing quietly.

---

## P1 — Will bite on the first run of a new tenant

### P1-5 · The fast-model name is inconsistent across four files

| Source | Fast model |
|---|---|
| `.env.example` | `qwen3-30b-a3b` |
| `config.py:41` default | `qwen3.5:latest` |
| `models.py:310` column default | `qwen3.5:latest` |
| `DEPLOYMENT_PLAN.md` §4 step 3 | `qwen3.5` |
| `README.md` / `CLAUDE.md` | `qwen3-30b-a3b` |

The installer pulls one name; the router requests another; the first lesson
fails with model-not-found. Sharper on a blank tenant than on a migrated one,
because there is no pre-pulled model library to mask it. **Reconcile to one
source of truth before D3**, and add a verify assertion that every model the
router *resolves* is actually present.

### P1-6 · Polly is a shipped speech provider with no install story

`speech_provider` accepts `piper | xtts | polly`, and `router.polly_settings()`
reuses the Bedrock credentials. But the "minimum scoped IAM policy" in
`.env.example` grants only `bedrock:*` — no `polly:SynthesizeSpeech`. A tenant
that picks Polly gets a 403 partway through a 12-minute deck build.

**Amendment:** add Polly to the documented IAM policy, and make D4 check 8
exercise **the configured** speech provider rather than Piper unconditionally.

### P1-7 · The "production" frontend is a Vite dev server

`deploy.sh` runs `npm run dev` on every native profile. There is no
`npm run build` + `node build` path outside Docker, despite
`@sveltejs/adapter-node` being installed and the Dockerfile doing exactly that.
A dev server means unminified bundles, an HMR websocket, and Vite's host-header
allowlist rejecting requests once the tenant is reachable by name.

**Amendment:** `local` may keep dev mode (hot reload is its point); `docker` and
`server` must build. State it in §3's profile table.

### P1-8 · The origin triple must move together, and the plan never says so

`PUBLIC_API_BASE` (runtime-read via `$env/dynamic/public` — correctly done),
`FRONTEND_ORIGIN` (CORS), and `MEDIA_COOKIE_SECURE` are three settings with one
correct joint value. The media hand-off cookie is `HttpOnly`/`Lax` and
path-scoped: **split the frontend and API across origins and every deck 401s**
once `MEDIA_AUTH_REQUIRED=true`.

**Amendment:** for the `server` profile a single-origin reverse proxy is
**mandatory, not optional** — Caddy fronts both, `PUBLIC_API_BASE` becomes a
same-origin path, `MEDIA_COOKIE_SECURE=true`. Add a verify check that all three
agree with the scheme actually being served.

### P1-9 · D7's CI never exercises a real provider, so it cannot catch P0-1 or P0-2

The plan runs CI as `--yes --ai=none`. That validates the installer's plumbing
and nothing about the two answers every real tenant gives. Both P0s above would
sail through a green CI run.

**Amendment:** add an `--ai=ollama` job pulling one tiny model (a 0.5–1 B is
enough — the assertion is routing, not quality) and a `--ai=bedrock` job gated
on repository credentials, each running the **full** verify suite including
checks 7 and 11. Without this, D7 does not do the job the plan assigns it.

### P1-10 · Python version is unpinned, and the local reality contradicts the docs

`backend/.venv` is **Python 3.10.12**; the Dockerfile is `python:3.11-slim`;
`./setup` warns "3.11+" and continues anyway. Ubuntu 24.04 ships **3.12**, on
which this dependency set has never been run — and 24.04 is the likeliest base
for a new tenant.

**Amendment:** pin a supported range (3.11–3.12), make preflight and `./setup`
**fail** outside it rather than warn, and let D7's 22.04/24.04 matrix prove both
ends. Free coverage the matrix already provides; it just needs to assert.

### P1-11 · The only proof that decks actually play is a test that silently skips

`test_deck_export.py:117` falls back to the *system* `python3` when Playwright is
missing from the venv, then prints `(browser check skipped: …)` and **passes**.
On a clean tenant Playwright exists nowhere, so the one check proving a deck
renders, plays audio offline, and issues no failed requests becomes a no-op.

**Amendment:** `backend/requirements-dev.txt` pinning `playwright`, plus
`playwright install --with-deps chromium` in D7. §2's table mentions Playwright
for Phase 5 video; §5's repo layout never adds it.

### P1-12 · Verify check #2, "migrations at head," is not implementable

No Alembic, no version table. `app/migrations.py` is a sequence of idempotent
`ALTER`s run at startup that **swallow exceptions and print warnings**.

For a *fresh* tenant this is near-harmless — SQLModel creates everything. It
matters for §7's **update** path, where a tenant upgrading across versions
depends on those ALTERs being complete, unverifiably, with failures visible only
as stdout warnings.

**Amendment:** demote to the upgrade path, and either adopt Alembic or redefine
the check as a schema assertion (every table/column in `SQLModel.metadata`
exists). Do not ship §7's `update` command claiming a guarantee it cannot make.

---

## P2 — Between "it installs" and "world-class"

- **P2-13 · A blank tenant's actual first five minutes are unaddressed.** The
  plan's success criterion is "the stack is up." What the user then faces is an
  empty PATH: no curricula, no sources, nothing to look at. This is the biggest
  *experience* gap the tenant framing opens, and it is where the effort freed by
  dropping the migration phase should go — a `--with-demo` seed curriculum with
  one pre-built narrated deck, so the first thing a new tenant sees is PATH
  working rather than an empty state. It also makes verification honest: check
  11 can build against the seed.
- **P2-14 · No backup from day one.** A tenant accumulating a year of coursework
  and FSRS review history with no backup story loses it to one disk failure. The
  `Backup` model already exists (`models.py:237`) with zero routes and zero
  rows. `pg_dump` + a `media/` tar behind `./manage.sh backup` and a weekly
  systemd timer. Not blocking; belongs in the first release anyway.
- **P2-15 · No lifecycle for the native `local` profile.** PIDs in `/tmp`; a
  reboot leaves the tenant down with no route back but a terminal. A user
  systemd unit belongs in D1, not only in D5's server path.
- **P2-16 · No cost guardrail for a Bedrock tenant.** Sonnet on the professor
  lane doing deck builds and curriculum synthesis is the expensive path, and a
  tenant that is not Nick has no intuition for it. The install summary should
  state indicative cost per lesson and per deck, and `INSTALL.md` should
  recommend a budget alarm alongside the scoped IAM policy.
- **P2-17 · README's admin claim is stale.** It promises *"the first account you
  register through the UI also becomes an admin."* `auth.py:45` computes
  `is_first` from an empty user table, but `bootstrap_admin()` (`main.py:30`)
  runs during startup and always creates the admin first — so `is_first` is
  never true. **Not a security hole** (there is no open-admin window), but the
  documented behaviour does not exist and a new tenant's owner may wait for it.
- **P2-19 · One instance per host is the supported topology — say so, and guard
  it.** *(Downgraded from P0-4 once the topology was confirmed: one PATH per
  Linux instance.)* The shared identifiers — `path-db` container, `path_pgdata`
  volume, `path_xtts_*` volumes, `/tmp/path_*.pid` and `/tmp/path_*.log` — are
  all **correct** under this topology and need no namespacing. Two things remain:
  1. **§3 must state it.** The plan offers `--app-dir=DIR`, which reads as an
     invitation to run several installs on one box. Keep the flag — choosing an
     install location other than `/opt/aivu` is legitimate — but document that
     concurrent installs on one host are unsupported, and say why.
  2. **Preflight needs one guard,** because §7 already depends on this
     distinction. The rule: an existing `path-db` **plus** an existing PATH
     install at this `--app-dir` is *update mode* — adopt it, correct. An
     existing `path-db` with **no** install at this `--app-dir` means someone is
     installing a second instance onto a box that already has one; refuse with a
     message naming the existing install, rather than silently attaching the new
     install to the old database. One `docker ps` check.

  Also worth fixing while in there: the `docker run` fallback in `deploy.sh`
  pins the literal volume `path_pgdata` while the Compose path prefixes it with
  the project name, so the two start paths can disagree about which database is
  in play on the *same* box.

- **P2-18 · Repo hygiene — a stranger provisioning a tenant sees Nick's laptop.**
  `.lucentrc` (tracked) hardcodes `/home/nick/dev/lucent/idea/PATH`; `CLAUDE.md`
  (tracked) is Lucent operating instructions including the `localhost:8001`
  voice box; `README.md` opens with `cd /home/nick/dev/lucent/idea/PATH` and
  claims Compose v2 "isn't installed" when this box now runs **v5.1.4**;
  `fix-login.sh`, `verify_phase{2,3,4,5}.py`, `MIGRATION_TEST_ACTIONS.md` and
  `build_debug.py` are dev scaffolding on the public path; there is **no
  `LICENSE`**; and §4 step 1's rationale cites `idea/PORTS.md` and
  `idea/project-health.sh`, **neither of which ships in this repo**.

  *Worth stating clearly:* there is **no runtime coupling to Lucent anywhere.**
  `tts.py` deliberately shells out to Piper rather than the voice box, XTTS is
  PATH's own container (`docker/xtts`), LanceDB is embedded, and the deck HTML
  loads no external fonts or CDNs (`deck_template.py` uses system font stacks;
  the export test asserts zero failed requests offline). The decoupling work is
  genuinely done — only cosmetic residue remains.

---

## Amended verification suite

Keep checks 1–10; redefine 2 per P1-12. Add:

| # | Check | Catches |
|---|---|---|
| 11 | **Build a deck end to end** on the seed lesson: spec → narration → mp3 → HTML; assert slide count, non-silent audio, offline playback, zero failed requests | The actual "can this tenant make presentations" claim. Checks 6 and 8 prove model and voice *separately* and never prove the pipeline |
| 12 | **Ingest a fixture document and retrieve it** — embed, store, query, get the chunk back | **P0-1.** The single check that would have caught a Bedrock tenant with a dead embed lane |
| 13 | **Config precedence**: after install, the resolved router config matches what the user chose — re-checked *after* forcing a `model_config` row write | **P0-2's** silent revert to Ollama |
| 14 | **Throughput floor** on the professor lane (tok/s), not merely a 200 | **P0-3's** CPU-only Ollama |
| 15 | **Single-instance guard**: an existing `path-db` without a matching install at this `--app-dir` halts the install | **P2-19's** second install adopting the first's database |
| 16 | **Origin coherence**: `PUBLIC_API_BASE` reachable from the served origin, cookie `Secure` matches scheme, one media hand-off round-trips | **P1-8's** universal deck 401 |
| 17 | **Every router-resolved model is present** (pull list == resolve list) | **P1-5's** name drift |

Checks 12 and 13 are the two that matter most here — they are the difference
between a tenant that chats and a tenant that teaches.

---

## Amended phases

| Phase | Change |
|---|---|
| **D-1 — Code fixes** *(new, blocks everything)* | `bedrock_provider_embed` wired through config/env/router (P0-1); `ModelConfig` column defaults made nullable or install writes the row directly (P0-2); fix the `bedrock_model_fast` short-alias default; reconcile the fast-model name across five files (P1-5). Not deployment work — deployment work that cannot succeed without it. **Sonnet.** **3–4 h** |
| **D0** | + driver-vs-GPU-vs-container-runtime distinction; + Python 3.11–3.12 hard gate; + single-instance guard (existing `path-db` with no install at this `--app-dir` → refuse, not adopt) |
| **D1** | + user systemd unit for `local` |
| **D2** | + `nvidia-container-toolkit` on the `gpu` profile; + Playwright/Chromium for CI |
| **D3** | Bedrock branch sets **all three** lanes and validates with a real **embedding** call, not only `converse`; writes through to `model_config`, not just `.env`; + Polly IAM |
| **D4** | + checks 11–17; check 2 redefined per P1-12 |
| **D5** | Single-origin proxy stated as **required**; frontend `npm run build`; `MEDIA_AUTH_REQUIRED` + `MEDIA_COOKIE_SECURE` flipped together |
| **D6** | + repo de-Lucenting, + `LICENSE`, + correct the stale admin claim, + Bedrock cost guidance |
| **D7** | Add `--ai=ollama` (tiny model) and credential-gated `--ai=bedrock` jobs (P1-9); Playwright installed so the deck check **runs**; matrix asserts the Python range |
| **D8 — Seed & first-run** *(new, replaces the migration phase)* | `--with-demo`: one seed curriculum, a handful of sources, one pre-built narrated deck. Doubles as check 11's fixture. **Opus** for what the demo should teach; **Sonnet** to build. **4–6 h** |

**Revised total ≈ 36–46 h** (plan says 29–37; the migration phase I proposed
earlier is withdrawn, and D-1 + D8 replace it).

**Revised recommended cut for a first tenant:** **D-1 → D0 → D1 → D2 → D3 → D4
→ D8**, then D6. D-1 first because no amount of installer polish fixes a lane
the code cannot reach; D8 before D6 because the seed curriculum is what the
documentation will be written around.

---

## Topology — settled

**One PATH instance per Linux instance** (confirmed 2026-07-29). Every shared
identifier in the codebase is therefore correct as-is; no namespacing work is
needed. What remains is documenting the constraint in §3 and adding the
single-instance preflight guard — both folded into P2-19 and D0 above.

## One question still open

**Is a tenant reachable by anyone other than its owner?** If yes — an EC2 box, a
LAN-visible machine, anything past `127.0.0.1` — then **D5 and
`MEDIA_AUTH_REQUIRED=true` are mandatory, not deferrable**, and the recommended
cut has to include D5. Decks are currently served from unauthenticated
capability URLs, and `BIND_HOST` defaults to loopback precisely because of that.

If every tenant is a single-user local box, the cut stands as written and D5 can
wait until someone asks to host one.

---

## The one-line summary

The plan describes a good installer for software that, on a blank Bedrock
tenant, cannot embed a document — because the embed lane is hardcoded to Ollama
with no environment path, and the database's column defaults quietly overwrite
whatever `.env` says. Fix those two in code first; the plan's own check 7 was
already looking for it.
