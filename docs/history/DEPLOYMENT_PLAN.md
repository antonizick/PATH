# PATH — Deployment Plan

> **Objective:** anyone with a fresh Ubuntu box and a domain name runs four
> commands, answers five questions, and ends up with their own PATH — reachable
> over HTTPS on the public internet, with an admin account, working AI (Bedrock
> *or* Ollama), working narration, working presentations, and no further
> configuration.
>
> **Model:** `github.com/antonizick/NX-Task-Manager` — its `install.sh` installs
> the stack, creates the database, writes config, and reports what it did, with
> retry/skip/abort on any failing step and safe re-runs. PATH owes the same
> experience over a much larger dependency surface.
>
> **Status:** rewritten 2026-07-30. Supersedes the 2026-07-29 version. This
> revision adds the **service-surface lockdown** phase (Phase 2), the
> **dependency-carriage manifest** (§8), the **capability-parity phase** for
> presentations and narration (Phase 7), and four newly-found security defects
> (§6.2 S-1 … S-4) that the prior plan and its audit both missed.
> **S-1 (SSRF → cloud-credential theft) and S-2 (health-endpoint disclosure of
> the AWS account ID and role ARN) were fixed and verified on 2026-07-30**, ahead
> of the rest of the plan, because both were live defects on this instance rather
> than future-tenant ones. Progress is tracked in the §14 checklist table and the
> changelog at the end of this document. Prior evidence:
> `DEPLOYMENT_PLAN_AUDIT.md`.
>
> **Companion docs:** `LESSON_MEDIA_PLAN.md` (narrated decks) ·
> `LEARN_MODE_PLAN.md` (lesson corpus) · `planning.md` (product).

### How to track progress in this document

Five places, most-summary first. They are kept in sync as work lands — if they
ever disagree, **§15.1 and the changelog are right** and the rest needs
correcting. §15 states the rules that keep them in sync; §16 is the prompt to
paste after `/clear` to resume work.

| Look at | To see | Convention |
|---|---|---|
| **§15.1 Current position** | **What to do next.** One block: phase in progress, last thing completed, the next action and why, the model for it, what's blocked | Rewritten every time work lands. The single authority — start here |
| **§14 checklist table** (end of doc) | Every phase on one screen: what it's for, how, which model, hours | Status column: **☐** not started · **◐** in progress · **☑** complete · **⛔** blocked. Delivered items inside a row are prefixed ✅ |
| **Changelog** (very end) | What actually shipped, dated, with deviations from the plan called out | Append-only. One row per landed change |
| **§6.2 security defects** | The S-1…S-4 findings individually | A fixed defect gets ✅ **FIXED &lt;date&gt;**, what shipped, the accepted trade-off, and what's still open from it |
| **Phase sections (§9)** | The working detail for whatever is ◐ right now | Completed bullets are ~~struck through~~ and marked ✅ **Done &lt;date&gt;**, with *Remaining in this phase:* spelled out |

Two checks outside this document:

- `git log --oneline` — every fix lands as its own commit, subject prefixed
  `fix(security):` / `feat(deploy):` / `docs(deploy):`.
- `backend/test_*.py` — each fix leaves one runnable check that reproduces the
  defect. They run standalone (`cd backend && .venv/bin/python test_<name>.py`)
  and are the evidence behind a ✅. Phase 11 folds them into `verify.sh`, after
  which one command answers "is this install still correct."

---

## 1. The target experience

```bash
sudo mkdir -p /opt/aivu && sudo chown $USER:$USER /opt/aivu
git clone https://github.com/antonizick/aivu.git /opt/aivu
cd /opt/aivu
bash install.sh
```

That is the whole README quick-start. `install.sh` then:

1. Detects the OS and what is already present
2. Asks **five** questions (exposure, AI provider, admin account, narration
   upgrade, demo content)
3. Installs everything missing, creating every directory and service account
4. Brings the stack up behind TLS, locked down, and verifies it end to end
5. Prints the URL, the login, and what to do next

**Scope.** One PATH instance per Linux instance. Ubuntu 22.04 / 24.04 are the
supported targets; other distros get documented manual steps, not pretended
support. The primary deployment is **internet-reachable**, so security posture is
a first-class requirement of this plan rather than a later hardening pass.

**This is a blank tenant, not a migration.** Nothing from the development machine
travels: no database, no media, no credentials, no curricula. The deliverable is
software that installs itself from a public git clone onto a machine that has
never heard of Lucent, this LAN, or this developer.

**Non-goals.** Not a hosted SaaS installer. Not Kubernetes. Not multiple PATH
instances on one host. Not Windows-native (WSL2 is the Windows path, and only for
the `local` profile). Not air-gapped installation (§8 lists what an offline
mirror would need, but the install requires internet). No telemetry, ever.

---

## 2. Independence audit — what a new tenant actually needs

The plan's first duty is to prove PATH can leave this machine. Verified against
the working tree at `d772dbc`:

| Coupling risk | Finding |
|---|---|
| **Lucent voice box** (`localhost:8001`) | **Not coupled.** `tts.py` deliberately shells out to Piper as a subprocess rather than POSTing to the voice box, and says why in its own docstring. Nothing else references :8001 |
| **Lucent `narrate.py` / `diagram.py`** | **Not coupled.** `tts.py` is a *port* of `narrate.py`, not a call into it. No path outside this repo is imported at runtime |
| **XTTS `:8300`** | **Not coupled to the shared instance.** PATH ships its own container (`docker/xtts/`, compose `gpu` profile). The `.env` default points at `localhost:8300`, which the installer must set to PATH's own container |
| **Ollama `:11434`** | Shared on this box; on a tenant it is installed by PATH or not used at all. No hostname assumptions beyond localhost |
| **LanceDB** | Embedded. No service, no network |
| **Deck HTML assets** | **Fully offline.** `deck_template.py` uses system font stacks; no CDN, no webfont, no external script. `test_deck_export.py` already asserts zero failed requests with the network offline |
| **Frontend assets** | **Fully offline.** `app.html` references only local assets; no external URL anywhere in `frontend/src` |
| **Outbound internet at runtime** | Real but legitimate: Bedrock API, DuckDuckGo (`ddgs`) for the research feature, arbitrary URLs for source ingestion, Piper voice download on first use. All optional or user-initiated |
| **`idea/PORTS.md`, `idea/project-health.sh`** | Referenced in docs, **do not ship in this repo**. Documentation defect, not a runtime one |
| **Repo residue** | `.lucentrc`, `CLAUDE.md`, `fix-login.sh`, `verify_phase{2,3,4,5}.py`, `MIGRATION_TEST_ACTIONS.md`, `build_debug.py` are all **git-tracked** and would land on a stranger's box. There is **no `LICENSE`** |

**Conclusion: the decoupling work is genuinely done.** There is no runtime
dependency on Lucent, on this machine, or on this network. What remains is
cosmetic residue (Phase 12) — and the far larger problem that the software is not
yet safe to expose, which is what Phases 1 and 2 exist for.

---

## 3. What makes PATH harder to install than NXTM

NXTM is PHP + MySQL + Apache — three apt packages. PATH is not:

| Concern | NXTM | PATH |
|---|---|---|
| Runtimes | PHP | Python 3.11–3.12 **and** Node 22+ |
| Database | MySQL (apt) | PostgreSQL 16 via Docker |
| AI compute | none | AWS Bedrock (credentials) **or** Ollama (local, ~17 GB model) |
| Narration | none | Piper (bundled, CPU) · XTTS (optional, GPU) · Polly (optional, AWS) |
| Vector store | none | LanceDB (embedded, dimension-keyed) |
| Media tooling | none | ffmpeg/ffprobe; Playwright+Chromium for CI |
| Listening services | 1 | **up to 6** (Caddy, frontend, backend, Postgres, Ollama, XTTS) |
| Public exposure | a web app | a web app **plus** an authenticated media store, a metered AI backend, and three unauthenticated local services |
| Disk | ~50 MB | ~4 GB minimum, ~30 GB with a local 27B model |
| First-run cost | seconds | 5–10 min (Bedrock) to ~35 min (local model pull) |

Four consequences drive the design:

- **The installer must branch on decisions it cannot make for the user** — how
  the box is reached, and where the AI comes from. Both are asked in plain
  language with the real trade-off stated.
- **"Working" must be provable.** A stack that boots but cannot reach a model,
  cannot embed a document, or cannot build a deck is worse than a failed install
  — the user finds out twenty minutes later, mid-lesson. Phase 9 exists for this.
- **An internet-reachable PATH is a metered AI endpoint with an open door.**
  Today `/api/auth/register` accepts anyone and there is no rate limiting
  anywhere. On a public box that is someone else's Bedrock bill. Phase 1 exists
  for this, and nothing ships before it.
- **PATH is not one service, it is six** — and three of them (Postgres, Ollama,
  XTTS) have *no authentication of any kind* and are published on all interfaces
  today. Docker's port publishing bypasses `ufw`, so a firewall does not save
  them. Phase 2 exists for this.

---

## 4. Deployment profiles

`install.sh` derives the profile from question #1; nothing else needs asking.

| Profile | Chosen when the answer is | Stack | Exposure |
|---|---|---|---|
| **`server-domain`** *(primary)* | "A domain name I own" | Containers + Caddy, single origin, systemd | Public HTTPS, Let's Encrypt |
| **`server-ip`** | "This machine's IP address" | Containers + Caddy, single origin, systemd | Public HTTPS, self-signed cert |
| **`local`** | "Only this computer" | Native backend + frontend, Postgres in Docker | Loopback only, no TLS |
| **`alpha-tailnet`** *(this box — a **development host**, not a deployment target)* | Never offered by `install.sh`; no tenant can choose it | PATH runs natively in WSL2 **alongside ~two dozen unrelated services**; Postgres in Docker | Loopback inside WSL for PATH's own services; a **Windows-side Tailscale funnel** fronts the frontend. **Machine-global hardening is out of bounds here — §4.1.** See §6.3.1 |
| **`gpu`** *(modifier)* | GPU + driver detected and user opts in | + XTTS container (loopback-bound) | Adds voice-cloned narration |

Both `server-*` profiles are **identical except for how the certificate is
obtained** — same containers, same single origin, same hardening, same auth
posture, same service bindings. That is deliberate: the security work is built
and tested once, and switching between them later is a certificate operation, not
a redeployment.

**The admin can change the exposure choice after install** — `./manage.sh
exposure` walks the same question and reconfigures Caddy, the origin triple, and
the cookie flags together. See Phase 8.

**`alpha-tailnet` is a description, not a product profile.** It exists in this
table because the box this plan is being written on runs it. `install.sh` never
offers it and no tenant will ever choose it — it is the development host's own
posture, recorded so that hardening work is *developed* against a configuration
that actually exists.

**It is not a deployment target, and this plan's hardening must not be applied
to it.** An earlier version of this paragraph asserted that its "one substantive
difference from `server-domain` is *who terminates TLS*" and that therefore
"Phase 2 applies to it unchanged." Both claims are false, and together they
caused two live outages on 2026-08-02. The decisive difference is **tenancy**,
not TLS: a `server-*` box belongs to PATH alone, while this one is shared. §4.1
is the binding rule that replaces the deleted claim; §6.3.1 has the topology.

### 4.1 The development host is not a deployment target

**Binding on every phase.** On 2026-08-02 this plan's hardening was applied to
the development host and broke two unrelated services on it. Both changes were
correct *for the product* and wrong *for the machine they were run on*. This
section exists so that does not happen a third time.

| | Deployment target | Development host (this box) |
|---|---|---|
| What it is | A dedicated, single-tenant machine `install.sh` owns end to end | A shared workstation; PATH owns **3 of its ~25 listening sockets** |
| Who owns machine-global state | PATH. The firewall, systemd, ports 80/443, system users and `/etc` are the installer's to set | Nobody in particular. Other services depend on it and PATH cannot know which |
| What this plan does to it | Configures it | **Develops the code that will configure a target.** Nothing more |

**The blast-radius test.** Before applying any hardening change, ask: *if this
is wrong, what breaks?*

- **PATH-scoped** — only PATH's own processes, containers, volumes and config
  files can break. **Safe to apply and verify on the development host.**
  Examples: port bindings for PATH's own containers in `docker-compose.yml`;
  PATH's `.env`; PATH's database password; anything under `idea/PATH/`.
- **Machine-global** — something outside PATH can break. **Never applied to the
  development host.** Authored for `install.sh`, verified on a disposable
  target. Examples: `ufw` rules; systemd units or drop-ins for *shared* daemons
  (Ollama); binding 80/443; creating system users; writing anything outside the
  repo; `apt install`; anything in an uninstall path.

**The applicability test.** *(Added 2026-08-09, after the blast-radius test alone
let Phase 2b through twice.)* Blast radius asks whether a change is *safe* here.
It does not ask whether the change *means anything* here. Both must pass before
anything is applied to this box:

> **Gate 1 — blast radius.** If this is wrong, does anything outside PATH break?
> **Gate 2 — applicability.** Does this change exist on a tenant, and does it do
> the same job here that it does there?

A change can be perfectly PATH-scoped and still be wrong to apply, because the
thing it configures is an artifact of *this* machine's topology rather than of
the product. Gate 2 fails in two directions, and both matter:

- **Right for a tenant, meaningless here.** Build it into `install.sh` /
  `deploy.sh`'s `server-*` path and verify it on the disposable target (Phase
  3.5). Do not apply it locally to "keep the box representative" — this box is
  not representative and cannot be made so. Worked example: **Phase 2b**, below.
- **Needed here, no tenant analogue.** Local development configuration. Keep it,
  but it must never leak into the installer's defaults or be mistaken for
  product hardening. Examples: the Windows `netsh portproxy` rules, the
  Tailscale funnel, `allowedHosts: ['.ts.net']`, the wildcard binds that
  portproxy requires.

**The mission this serves, stated plainly because it is what both gates protect:**
this repository's deploy-prep work builds a **process for instantiating new,
independent tenants**. The local instance is modified only when the change is
genuinely applicable to it. Everything else is authored as installer/script
content and proven during the deploy and testing phases. A local edit is never
the deliverable; it is at most a convenience that happens to also be correct.

**Corollary — the part that is easy to miss:** if a change cannot be *applied*
here, its "done when" cannot be *verified* here either. A machine-global item's
acceptance criterion must never be a live probe of this box. It must be a
script-level test, a fixture-driven dry run, or a run against a disposable
target (throwaway container, VM, or a real fresh cloud instance). Every
machine-global item in §9 must say which of those it uses.

**The worked examples — the first two failed gate 1, the third failed gate 2:**

1. **`ufw` default-deny inbound, allowing `22`/`80`/`443`.** Applied live — the
   correct allow-list for a *dedicated* PATH box. This host runs ~two dozen
   other listening services, essentially none of them on those ports. It cut off
   Lucent's voice box (`:8001`) among others. Reverted with `ufw disable`.
   **Nothing of PATH's security depended on it:** Postgres was protected by its
   loopback *bind*, which §6.3 already calls the real control and `ufw` merely
   the second layer.
2. **Ollama `OLLAMA_HOST=127.0.0.1:11434` systemd drop-in.** Applied live.
   Correct for a dedicated box. Here it broke `open-webui`, a container reaching
   Ollama over the docker bridge gateway (`host.docker.internal` → `172.17.0.1`),
   which a loopback-only bind refuses. Reverted to `0.0.0.0`. **This one also
   exposed a real product bug** — PATH's own compose `app` profile reaches
   Ollama exactly the same way and would break identically on a dedicated box.
   See S-4.
3. **Phase 2b — binding the frontend to `127.0.0.1` (2026-08-09).** Passed gate
   1 cleanly and was applied on that basis: it is PATH's own Vite dev server,
   nothing else on the box can break. It 502'd the alpha funnel within minutes
   and was reverted. **Gate 1 was never the problem — gate 2 was.** On a tenant
   the frontend binds loopback because *Caddy* fronts it (Phase 8); that is the
   whole reason the bind is correct there. This box has no Caddy. It has a
   Windows-side `netsh portproxy` rule that connects to the WSL VM's real NIC
   address and therefore cannot reach a loopback-only listener at all. So the
   edit was not "the tenant configuration, applied early" — it was a different
   change wearing the same one-line diff, doing a job here that no tenant will
   ever ask of it. **Reassigned to Phase 8** (2026-08-09), where the bind and
   the reverse proxy that justifies it ship together and are verified on a
   disposable target. Two candidate local workarounds — repointing the portproxy
   rule, or standing up a wildcard-bound reverse proxy inside WSL — were
   considered and **both withdrawn**: each is engineering against this box's
   topology, produces nothing a tenant install can use, and the second buys no
   security at all (a wildcard-bound proxy is exposed to the tailnet exactly as
   much as the dev server it would replace).

All three were reverted the same session they were applied. The development host
is back to its prior state apart from the PATH-scoped changes, which were safe
and stand.

---

## 5. The five questions

Exact wording matters; this is the whole first impression.

### Q1 — How will people reach this PATH?

```
  1) A domain name I own          aivu.example.com, already pointed at this machine
                                  → automatic HTTPS, no browser warnings   [recommended]
  2) This machine's IP address    203.0.113.10
                                  → HTTPS with a self-signed certificate; every
                                    visitor sees a one-time browser warning
  3) Only this computer           http://localhost:8111, not reachable from anywhere else
```

Answer 1 checks the DNS A record **before** proceeding and says so plainly if it
does not resolve to this machine — a failed Let's Encrypt challenge five minutes
later is a much worse way to learn that.

### Q2 — How should PATH think?

```
  1) AWS Bedrock       your AWS account, pay per use, no GPU needed   [recommended]
  2) Local models      free and private, needs a ~24 GB GPU and a ~20 GB download
  3) Decide later      installs everything else; set it in Admin → Model Router
```

Bedrock is recommended because it works on any cheap VPS. **The Ollama lane
remains fully supported** — in the installer, in Admin → Model Router, and in the
verification suite — because running local models is a first-class PATH
capability, not a fallback. Answer 3 writes a working config with the lanes unset
and the UI says so plainly.

Answer 1 collects region + credentials (or detects an IAM instance role) and
tells the user, in one line, the exact IAM policy it needs — including
`polly:SynthesizeSpeech`, which today's documented policy omits.

### Q3 — Admin account

Email and password for the first administrator. **No default password ever
reaches a running install** — `changeme` stays in `.env.example` for dev and is
rejected here. Password strength is checked, and the account is created with the
`admin` role before the app first serves a request.

### Q4 — Better narration? *(only if a GPU **and driver** are detected)*

Offers XTTS voice cloning, stating plainly that **Piper already works** and this
is an upgrade, that it downloads ~1.9 GB on first boot, and that the XTTS-v2
model is **non-commercial licensed**. Declining costs nothing.

### Q5 — Start with a demo course?

```
  1) Yes    one short curriculum with a narrated slide deck you can play now  [recommended]
  2) No     start with an empty PATH
```

The difference between "the install finished" and "PATH works" is whether the
owner can click something and hear it teach within sixty seconds. Same fixture
the verification suite builds against.

### Flags

`--exposure=domain:HOST|ip|local` · `--ai=bedrock|ollama|none` · `--yes`
(non-interactive, for CI) · `--admin-email=` / `--admin-password-file=` ·
`--skip-models` · `--with-demo` / `--no-demo` · `--port-base=N` · `--app-dir=DIR`
· `--reconfigure` · `--uninstall`

---

## 6. Security posture for a public PATH

This section is the reason the plan was rewritten. Everything here is
**required** for the `server-*` profiles; the `local` profile inherits what costs
nothing.

### 6.1 Doors that are open today — application layer

| Finding | Today | Required |
|---|---|---|
| **Registration** (`auth.py:37`) | Anyone who reaches the URL creates an account | **Closed.** Installer creates the owner's admin account; further users come from admin-generated single-use invite links. `ALLOW_OPEN_REGISTRATION=false` default |
| **Rate limiting** | None anywhere | Per-IP and per-account login throttling with lockout; per-user request budget on the AI endpoints |
| **Account recovery** | Reset token printed to stdout; no email exists in the codebase | Admin CLI recovery (§6.4). Self-service email deferred by decision |
| ~~**MFA backup codes**~~ ✅ **Resolved 2026-08-02** (`7cb78e5`) | `backup_codes = []` — the API returned an empty list as if it were real | **Field removed**, not implemented. Recovery stays administrative (§12 decision 5, §6.5); the failed-MFA response now names the admin contact and both enrollment screens say there are no backup codes |
| **API docs** | `/docs` and `/openapi.json` public; `GET /` advertises `/docs` | Disabled on `server-*`, or admin-gated |
| **Security headers** | Only `/media` has any | HSTS, CSP, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` on every response |
| **Lesson images** (`media_auth.py`) | `/media/<hash>.png` are capability URLs, deliberately ungated because dev is cross-origin | Gated once single-origin — which both `server-*` profiles are. The module already anticipates this |
| **JWT lifetime** | 7 days (`ACCESS_TOKEN_EXPIRE_MINUTES=10080`), no revocation | Shorter default; logout invalidation and refresh tokens noted as deferred (§13) |

### 6.2 Newly found in this revision — not in the prior plan or audit

These four were located during the 2026-07-30 read. Two of them are worse than
anything on the list above.

**S-1 · SSRF in the source-ingest path let any user read the tenant's cloud
credentials.** ✅ **FIXED 2026-07-30.**

*The defect.* `research.py:128` had a correct `_is_safe_url()` guard — rejecting
non-http schemes and private/loopback/link-local/reserved addresses, re-checking
after redirects, with `169.254.169.254` named explicitly in its own assertions.
**`extract.py:66` had no such guard.** It called `trafilatura.fetch_url(url)` on
whatever `POST /api/sources/url` was handed (`sources.py:265` →
`_ingest_url_background` → `extract_text`), with no scheme check, address check,
redirect validation, size cap, content-type check or timeout. On the primary
recommended deployment — an EC2 or Lightsail box using an IAM **instance role**
rather than static keys, which §5 Q2 explicitly supports — a logged-in user could
ingest `http://169.254.169.254/latest/meta-data/iam/security-credentials/<role>`
and PATH would store the tenant's temporary AWS credentials as a readable source
document, chunked and searchable. The same path reached any internal service the
box could see: Postgres, Ollama's model-management API, anything on the LAN.

*What shipped.* A new `backend/app/net_fetch.py` is now the single guarded
outbound path for user-supplied URLs. `is_safe_url()` and `fetch_and_extract()`
were **moved** there from `research.py` — relocated, not rewritten, so the
research path's behaviour is unchanged — and `extract.py:_extract_url` now
delegates to it, raising `ValueError` with the block reason so a refused URL
surfaces on the source as a readable error rather than a silent empty extraction.
Four layers, each verified to block independently:

| Layer | Catches |
|---|---|
| Scheme allow-list | `file://`, `gopher://` |
| Pre-resolution address check | direct private/loopback/link-local IPs, **and** attacker-controlled public hostnames that resolve to them (`127.0.0.1.nip.io`) |
| Redirect re-validation | a public URL that 302s to `127.0.0.1` |
| **Peer-address check** | **DNS rebinding** — the two checks above resolve DNS separately from the connection, so a 0-TTL alternating record passes them; this reads the address actually connected to off the socket and refuses before any body reaches the caller |

The peer-address layer went further than the plan originally committed to (it
proposed pinning the resolved IP, and deferred rebinding as a follow-up).
`httpx` 0.28.1 exposes `network_stream.get_extra_info("server_addr")` reliably,
which closes the same gap in six lines and without a custom transport.

*Accepted trade-off.* Ingesting a URL on the operator's own LAN or localhost is
now refused. Correct for an internet-facing tenant; a small loss for the `local`
profile. No allow-list until someone asks for one.

*Residual.* The guard covers user-supplied URLs only. `tts.py` (XTTS) and
`providers/ollama.py` reach **admin-configured internal service** URLs that are
*supposed* to be loopback — guarding those would break them. Their protection is
Phase 2's binding work, not this boundary.

**S-2 · `/api/health` is unauthenticated and returns provider internals.**
✅ **FIXED 2026-07-30** (health disclosure). `main.py:162` returned
`ollama_health()` and `bedrock_health()` to anyone. `bedrock_health()`
(`router.py:283`) catches every exception into `{"reachable": false,
"error": str(exc)}` — and botocore error strings routinely carry the AWS account
ID, the role or key ID, the region, and the exact ARN that was denied. That was a
free credential-and-topology disclosure to an unauthenticated scanner.

*What shipped, and why it differs from the fix originally written here.* The plan
said "`/api/health` requires an admin token." That would have broken
`deploy.sh status`, which parses `ollama.models` from this endpoint without a
token to report which configured models are installed — and it reads it from the
backend precisely so the check never drifts from the live DB+env config. So the
endpoint stays publicly reachable and the **payload** is what's gated:

| Caller | Gets |
|---|---|
| Anonymous | `status`, `version`, `ollama.reachable`, `ollama.models`, `bedrock.reachable` |
| Authenticated admin | everything, unchanged — including `error`, `region`, `installed`, `local_mode` |

Every free-text `error` string is dropped for anonymous callers, along with
`region`, `installed` and `local_mode`. `security.optional_admin` resolves the
caller without ever raising: no header, a non-bearer header, a malformed JWT, a
**forged signature**, or a valid non-admin token all degrade to anonymous rather
than 401, so the endpoint stays usable as a liveness probe. It reads the header
itself instead of depending on `oauth2_scheme`, and opens a DB session only when
a token is actually present — an anonymous probe answers without touching
Postgres.

*Accepted trade-off.* An anonymous caller still learns the local model names via
`ollama.models`. They are not secret, they are inferable from the project's
defaults, and `deploy.sh` needs them. Everything that identifies the *tenant* —
account ID, ARN, region, internal Ollama URL — is gone.

*Runnable check:* `backend/test_health_disclosure.py` asserts the redaction with
a realistic botocore ARN string, asserts the admin path still gets it, asserts
`deploy.sh`'s parse still succeeds, and sweeps forged/absent credentials.
Verified end-to-end against real JWTs and the live DB, and against the running
server.

*Still open from this item:* `GET /` advertises `/docs`, and `/docs` itself is
public. That half needs the install-profile concept (a `server-*` profile knows
it is internet-facing; `local_mode` does not mean the same thing) and stays in
Phase 1 — see check 20.

**S-3 · The XTTS container publishes `8300:8300` on all interfaces.**
`docker-compose.yml` publishes it unbound, and Docker's publishing **bypasses
`ufw`**. The service has no authentication, performs GPU-bound synthesis on
request, and mounts `path_xtts_refs:/app/uploads` where reference voice clips are
**uploaded**. On a public box that is an open GPU-denial-of-service endpoint with
a file-upload primitive attached. **Fix: `127.0.0.1:8300:8300`.** ✅ **`docker-compose.yml`'s `xtts` service fixed 2026-08-02**, commit `ec21ea5` —
but **not closed as a live defect**: the instance actually answering `:8300`
today is a separate native process under `idea/XTTS`, started outside this
repo, not this compose service. This bullet's fix is real for whenever the
`gpu` profile is actually used; the live exposure needs a change in
`idea/XTTS` itself, out of PATH's scope. See `SECURITY.md` "Known gap".

**S-4 · Ollama is a full unauthenticated model-management API.** Anyone who can
reach `:11434` can run inference on the tenant's GPU, and can pull, create, copy
and **delete** models. Ollama binds loopback by default, but every "make Ollama
work from a container" recipe on the internet says to set `OLLAMA_HOST=0.0.0.0`,
and the PATH compose file's `host.docker.internal` wiring is exactly the shape
that invites it. **Fix: the installer writes a systemd drop-in pinning
`OLLAMA_HOST=127.0.0.1:11434`, and reaches it from containers via the
`host-gateway` route, not a wildcard bind.** ☐ **STILL OPEN — and it must not
be closed on the development host.** Machine-global by §4.1's test: Ollama is a
*shared* daemon here, so a systemd drop-in for it reaches far beyond PATH.

**Applied and reverted, 2026-08-02.** The drop-in was written live, and broke
`open-webui` — a container on this box reaching Ollama via
`host.docker.internal` → the docker bridge gateway `172.17.0.1`, which a
loopback-only bind refuses (`Connect call failed ('172.17.0.1', 11434)`).
Reverted to `OLLAMA_HOST=0.0.0.0`; `open-webui` recovered. **The fix itself is
not wrong — the machine it was applied to was.** It stays as written for
`install.sh` on a dedicated target, where nothing but PATH is on the box.

**Two corrections this incident forces, both previously gotten wrong here:**

1. **The `host-gateway` clause is a real product bug, not a dead path.** An
   earlier revision of this bullet dismissed it: §6.3/§7 specify the installer
   writes *native systemd units* for backend and frontend, so the process
   talking to Ollama in production is on Ollama's own host, and the containerized
   `app` profile "is a secondary dev convenience, not what `install.sh` builds."
   The first half is true; the conclusion is not. `docker-compose.yml`'s
   `backend` service reaches Ollama at `host.docker.internal:11434` — **the exact
   configuration that just failed on this box.** Any tenant who runs
   `--profile app` on a properly-hardened dedicated target hits the identical
   error. The `app` profile being secondary makes this lower-priority; it does
   not make it hypothetical. **Open design question, do not pick unilaterally:**
   either (a) bind Ollama to loopback *and* the compose bridge gateway, with the
   firewall denying `11434` from anything but docker networks; (b) give the
   backend container an explicit host route and keep the bind loopback-only;
   or (c) declare the `app` profile unsupported alongside a local Ollama and
   say so in the installer. Belongs with Phase 4, where `install.sh` and the
   profile story are actually built.
2. **"Verified" meant nothing here.** The prior revision recorded this as fixed
   and cited a passing `backend/test_phase2a_ollama.py` plus PATH's own
   `/api/health` showing `ollama.reachable: true`. Both were true and both
   missed the breakage, because they only ever asked whether *PATH* could still
   reach Ollama. Nothing asked what else on the box was using it. Per §4.1, a
   machine-global change cannot be validated by an PATH-scoped probe — that
   check has been deleted rather than left to give false assurance again.

**S-5 · Every PATH service is reachable from every peer on the tailnet — measured,
not inferred (2026-08-02).** This is S-3 and S-4 promoted from "would bite once
the box is public" to **confirmed live**, plus a third service neither of them
named. The WSL2 instance is *itself* a Tailscale node (`bld2-1`,
`100.113.228.64`), so a wildcard bind inside WSL is offered directly to the whole
tailnet — no Windows port-forward required, and no LAN adjacency required either.
Verified **from a different node** (the Windows host `bld2`, `100.80.130.93`,
reaching across the tailnet, not through WSL's own loopback):

```
tailnet 100.113.228.64:11434 => 200      # Ollama — inference + model delete, no auth
tailnet 100.113.228.64:8300  => 200      # XTTS  — synthesis + clip upload, no auth
tailnet 100.113.228.64:8111  => 200      # frontend
tailnet 100.113.228.64:5433 tcp => True  # PostgreSQL — default aivu/aivu credentials
```

The Postgres hit is the sharpest of the four and was not previously carried as
its own finding: §6.3 specifies a generated password as part of the same Phase 2
work, but until that lands, the database is offered to every tailnet peer on
credentials published in this repository. **Fix: Phase 2's loopback bindings,
unchanged — they close all four.** No tailnet ACL is proposed as the control;
the tailnet is a convenience network shared with other machines and other
projects, and treating it as a trust boundary is precisely the assumption S-5
disproves.

**What S-5 is actually evidence of — re-scoped 2026-08-02 after §4.1.** These
four probes were run against the **development host**, and three of the four
services involved are not PATH's to close there (Ollama and XTTS are shared;
the frontend is on the alpha funnel path). Read correctly, S-5 is evidence
about **what this codebase's defaults produce on any box** — which is what makes
it a product finding worth acting on — not a defect list to be worked through
live on a shared workstation. The one probe that was both a genuine defect *and*
PATH-scoped was Postgres, and that one is closed.

**Final disposition of the other three — settled 2026-08-09, no longer open on
this host.** Ollama and XTTS were never PATH's to close here (§4.1 gate 1); the
frontend is not PATH's to close here either, under gate 2 — a loopback bind on
this box is not the tenant configuration applied early, it is a different change
that only breaks the funnel (worked example 3). **So S-5 has no remaining local
action, and none is being deferred:** `:8110`/`:8111` on the tailnet is the
accepted, permanent cost of developing on a tailnet-joined workstation. As a
*product* finding S-5 stays fully open and is closed on real targets by Phase 8's
loopback binds + Caddy + `ufw`, proven by its off-box port scan. Do not re-open
this as a local to-do; that reading is what produced two funnel outages:

- ✅ **PostgreSQL — closed 2026-08-02**, commit `ec21ea5`, and it stands.
  PATH-scoped by §4.1's test (PATH's own container, PATH's own reserved port,
  nothing else on the box uses it), so applying it here was legitimate.
  Loopback bind verified by direct probe (tailnet address refused,
  `127.0.0.1:5433` accepted — `backend/test_phase2a_loopback.py` fact 4) and the
  `aivu`/`aivu` default rotated via `ALTER ROLE` (an env-var change alone does
  not rotate an already-initialized cluster — see `SECURITY.md`).
- ☐ **Ollama — reverted, still open.** Applied live, broke `open-webui`,
  reverted the same session. Machine-global; stays fixed in `install.sh` only.
  See S-4.
- ☐ **XTTS — open, and outside PATH's control.** The live `:8300` process
  belongs to `idea/XTTS`, not this repo. See S-3.
- ☐ **Frontend (`8111`) — open**, and correctly so for now: it is the alpha
  funnel's path. Closing it is Phase 2b, and it is PATH-scoped, so it *may* be
  done here — see §9 Phase 2.

`ufw` was also enabled that session (default-deny, `22`/`80`/`443`) and
**reverted** — it is machine-global, it cut off unrelated services, and
per §4.1 it belongs in `install.sh` only. No tailnet ACL is proposed as a
control either; the tailnet is a convenience network shared with other machines
and projects, and treating it as a trust boundary is precisely the assumption
S-5 disproves.

**S-6 · The alpha funnel publishes a *development* server to the public
internet.** `https://bld2.taild1bb43.ts.net:8443/` is a Tailscale **funnel** —
public internet, not tailnet-only — and it proxies to the SvelteKit **dev**
server (`npm run dev`; the served HTML imports `/@vite/client`). That surface
carries HMR endpoints, module/source exposure and a dependency-optimizer, none of
which is built to face hostile traffic; `vite.config.ts`'s
`allowedHosts: ['.ts.net']` is a Host-header guard, not an authentication or
authorization control. This is a **deliberate, accepted alpha trade-off**, not an
oversight to fix silently — it is what makes remote alpha testing possible at
all. Recorded so that it is a decision with a review trigger rather than a
forgotten default. **Review trigger: the first alpha tester outside people the
owner knows personally, or Phase 8, whichever comes first** — at which point the
funnel should target a built artefact (`vite build` + `preview`, or the compose
`app` profile) instead of the dev server. Phase 2 does **not** close this and
must not be read as having done so.

### 6.3 The exposed-service inventory

Every listening socket on a tenant, its authentication, and what protects it.
**This table is the acceptance criterion for Phase 2 — on a deployment target.**
It describes a dedicated, single-tenant box where PATH owns every one of these
sockets. It is **not** a description of the development host and must not be
used as a checklist against it: three of the rows below (Ollama, XTTS, and
Caddy's 80/443) are services PATH does not own there. §4.1.

| Service | Port | Auth today | Required posture | Why / compensating control |
|---|---|---|---|---|
| **Caddy** | 80, 443 | n/a | **Public.** The only public port | TLS, HSTS + full header set, per-IP connection limits |
| **Frontend** (node) | 8111 | none | **`127.0.0.1` only**, reverse-proxied | No auth of its own; Caddy is the only path in |
| **Backend** (uvicorn) | 8110 | JWT + optional MFA; `/media` by capability/cookie | **`127.0.0.1` only**, reverse-proxied | Phase 1 closes registration, rate-limits, gates `/media` and `/api/health` |
| **PostgreSQL** | 5433 | password (default `aivu`) | **`127.0.0.1:5433:5432`**, generated password | Docker publishing bypasses `ufw` — **loopback binding is the actual control, not the firewall** |
| **Ollama** | 11434 | **none — inference + model delete** | **`127.0.0.1:11434`** via systemd drop-in | Never proxied, never exposed. Verified from off-box (check 16) |
| **XTTS** | 8300 | **none — synthesis + clip upload** | **`127.0.0.1:8300:8300`** in compose | GPU DoS + upload primitive otherwise (S-3) |
| **ComfyUI** *(reserved, Phase 1 product)* | 8112 | **none by design** | **Born loopback-only.** Rule recorded now | Any future PATH service inherits the rule below |
| **Docker daemon** | unix socket | root-equivalent | **Never a TCP socket** | Exposing it is root on the host |
| **SSH** | 22 | host-managed | Out of PATH's scope | `INSTALL.md` recommends key-only auth and no root login |

**The standing rule, recorded so it survives this plan:** *any new PATH service
binds to `127.0.0.1` unless a written decision in this document says otherwise,
and is reached only through Caddy with authentication in front of it.* Phase 3's
preflight enumerates listening sockets and Phase 9's check 16 asserts the closed
ones are closed **from off-box**, so a regression fails an install rather than
becoming an incident.

**The rule's escape clause is deliberately unused.** The alpha instance (§6.3.1)
would have been the obvious candidate to invoke *"unless a written decision says
otherwise"* for its frontend — and it turned out not to need it, because the
Windows funnel reaches a loopback-bound listener perfectly well. The clause stays
in the rule for a case that genuinely earns it; **"a remote person needs to reach
it" is not that case, and §6.3.1 is the worked example of why.** On this box the
substitution is `server-*`'s Caddy → the funnel; the bindings underneath do not
move. Any future invocation must name the service, the reason, the compensating
control, and a review trigger — the shape S-6 uses.

### 6.3.1 The alpha topology, and why lockdown costs nothing here

Recorded because a reasonable reading of the table above — "bind everything to
loopback" — looks like it would sever the alpha instance's remote access, and it
does not. Getting this wrong in either direction is expensive: harden on a false
premise and alpha testing breaks; skip hardening on a false premise and S-5 stays
open. So it was measured on 2026-08-02 rather than reasoned about.

**The path a remote alpha tester's request actually takes:**

```
public internet
  → https://bld2.taild1bb43.ts.net:8443/        Tailscale funnel, TLS terminated
  → Windows host `bld2` (100.80.130.93)          `tailscale serve` proxy target:
  →   http://localhost:8111                        Windows-side loopback
  → netsh portproxy (v4tov4, static rule)         ⚠ NOT the generic WSL2 relay —
  →   connects to 172.30.249.188:8111               targets the VM's real NIC IP,
  |                                                  requires a wildcard bind inside
  |                                                  WSL (corrected 2026-08-09, fact 2)
  → WSL2 `bld2-1` frontend :8111                  SvelteKit dev server
  →   /api, /media proxied to 127.0.0.1:8110      vite.config.ts — backend never exposed
```

**Three facts, each verified, that together decide Phase 2's shape:**

1. **The funnel's target is `http://localhost:8111` on Windows** — read directly
   from `tailscale serve status` on the Windows host, not assumed. It is *not*
   the WSL VM's IP, so it does not depend on WSL's DHCP address.
2. **The WSL2 localhost relay forwards to `127.0.0.1`-bound listeners**, not only
   wildcard ones. Tested with two throwaway servers in WSL — one bound
   `0.0.0.0:9098`, one bound `127.0.0.1:9099` — both answered `200` from Windows
   `localhost`, and the loopback-only one returned its unique marker file, proving
   the response came from the WSL process rather than anything Windows-side.
   *(Assumed the opposite earlier in the same session — that the relay required
   a wildcard bind — and it is wrong. Recorded because the wrong version is the
   intuitive one and will be re-derived by someone otherwise.)*
   ⚠️ **Corrected 2026-08-09 — this fact is true but does not describe the
   mechanism actually carrying `:8110`/`:8111` traffic, and was wrongly treated
   as "the load-bearing fact" for Phase 2b.** `netsh interface portproxy show
   v4tov4` on the Windows host shows **static portproxy rules**, not the generic
   relay, forwarding `100.80.130.93`/`0.0.0.0`/`127.0.0.1` on 8001, 8002, 8080,
   8090, 8103, 8110 **and 8111** straight to the WSL VM's real NIC address
   (`172.30.249.188`). Portproxy connects to that address, not to WSL2's
   loopback-forwarding NAT, so it cannot see a listener bound only to
   `127.0.0.1` inside the VM — unlike fact 2's throwaway 9098/9099 servers,
   which had no portproxy entry and so *did* go through the generic relay this
   fact describes. Confirmed live: binding the frontend to `127.0.0.1` (Phase 2b,
   below) made the funnel 502 immediately; a bare `python -m http.server` bound
   `127.0.0.1:8111` reproduced the same Windows-side timeout with no vite
   involved; reverting to wildcard restored `200` end to end. **Consequence:
   fact 2 does NOT make loopback binding free for any port with a portproxy
   entry** — which is every port this alpha instance actually exposes.
   ⚠️ **Second annotation, 2026-08-09 — resolved, and the resolution is "don't".**
   The two candidate workarounds this note originally left open — repoint or
   remove the portproxy rule, or front the loopback listener with a
   `0.0.0.0`-bound reverse proxy inside WSL — are **withdrawn, not pending.**
   Each is engineering against this box's Windows-side topology and yields
   nothing a tenant install can use, and the proxy option buys no security
   besides: a wildcard-bound proxy is offered to the tailnet exactly as much as
   the dev server it would replace. **Phase 2b is reassigned to Phase 8**, where
   the bind ships with the Caddy that justifies it and is verified on the Phase
   3.5 target. The frontend stays wildcard-bound here permanently, as local
   development configuration. **Do not re-attempt a loopback bind on this box in
   any form** — §4.1 gate 2 and worked example 3.
3. **A wildcard bind in WSL is offered to the entire tailnet**, because the WSL
   instance is its own Tailscale node. This is S-5, and it is the actual cost
   being paid for the current bindings.

~~**Therefore the alpha profile takes Phase 2's *PATH-scoped* work in full, with
no weakening.** The frontend binds `127.0.0.1` like everything else; the Windows
funnel stands in for Caddy as the single TLS-terminating public entry point.
There is no trade to make between "hardened" and "remotely testable" — that
trade appeared to exist only under fact 2's inverse.~~

⚠️ **Struck 2026-08-09 — wrong twice over, and it is the sentence that drove
both Phase 2b attempts.** Its premise (fact 2) does not describe the mechanism
carrying `:8111`, and its conclusion is the wrong *kind* of conclusion: "the
alpha profile takes the tenant's work in full" treats this box as a preview of a
tenant, which §4.1 gate 2 now rejects outright. **What is true instead:** the
alpha profile takes Phase 2's PATH-scoped *container* work in full (2a, done and
standing), and takes none of its process-bind work, because that work is
inseparable from a Caddy this box does not have. The Windows funnel does **not**
stand in for Caddy — it terminates TLS and nothing else (see "what the alpha
profile does *not* get", below). The frontend stays wildcard-bound here, and
S-5's tailnet exposure of `:8110`/`:8111` is the accepted, permanent cost of
developing on a tailnet-joined workstation — closed by Phase 8 on real targets,
where it is a real defect rather than a property of the development environment.

⚠️ **Corrected 2026-08-02 — this paragraph originally said "Phase 2 in full",
full stop, and that over-reach caused two outages.** Fact 2 establishes that
loopback binding costs nothing in *funnel reachability*. It says nothing about
whether a given change is PATH's to make on this machine at all. Phase 2's
machine-global half (Ollama's systemd drop-in, `ufw`) is out of bounds here
regardless of fact 2, because this box is a shared development host and those
changes reach services PATH does not own. **§4.1 governs; fact 2 only tells you
that loopback is safe for PATH's own listeners.**

**What the alpha profile does *not* get,** stated so it is not assumed: no Caddy,
so none of Phase 8's per-IP connection limits, security-header enforcement at the
edge, or `manage.sh exposure` reconfiguration; no HTTPS on the WSL side (the
funnel terminates TLS and forwards plain HTTP, which is why Phase 1's HSTS
shipped unconditional — see the 2026-08-02 changelog row); and no closure of S-6.
The funnel is a TLS terminator, not a security layer.

**Two boundaries this plan does not cross.** The funnel is configured on the
**Windows** host and the Windows host runs non-PATH services behind it
(`https://bld2.taild1bb43.ts.net/` → `localhost:8002`; WSL `:8443` is an
unrelated project). PATH's installer and hardening scripts therefore stop at the
WSL boundary: they must never reconfigure `tailscale serve`, and `ufw` inside WSL
governs only WSL. Turning the funnel off is the owner's lever, not PATH's.

**On "referrer must be the local system."** Worth being precise, because this is
the one place the requested control and the effective control differ:
`Referer`/`Origin` headers are set by browsers and trivially forged by anything
that is not a browser — `curl -H 'Referer: http://localhost'` defeats them
completely. They are therefore **not** an access control for Ollama, XTTS, or
Postgres, and this plan does not use them as one; those services are protected by
**not being reachable** (loopback binding), which is a control an attacker cannot
forge. Origin checking *does* have a real job, and Phase 1 uses it there: as CSRF
defence on the cookie-authenticated `/media` routes, where the browser's own
guarantee is exactly what is being relied on.

### 6.4 What is already right

Worth stating so it is not rebuilt:

- **MFA is real and correctly wired** — TOTP via `pyotp`; login returns a
  temporary token and requires `/api/auth/mfa-verify` before issuing an access
  token (`auth.py:81`).
- **`media_auth.py`'s design is genuinely good** — one-time token → scoped
  `HttpOnly`/`Lax` cookie → redirect solves a hard problem correctly (a browser
  cannot put a Bearer token on an `<audio>` subresource), and `SameSite=Lax`
  suffices *because* step 2 is a top-level navigation.
- **`research.py`'s SSRF guard is textbook** — it is the model S-1 should copy,
  not something to invent.
- **The Bedrock secret is redacted on admin GET.**
- **Deck output is fully offline** — no CDN, no webfont, and a test that proves
  it.

### 6.5 Account recovery without email

By decision, v1 ships **no SMTP**. Recovery is administrative:

```bash
./manage.sh user reset-password <email>    # prints a one-time link, expires in 1h
./manage.sh user clear-mfa <email>         # for a lost authenticator
./manage.sh user list | disable | delete
```

These run as root on the box, so they are as trustworthy as the host itself. The
owner can therefore never be permanently locked out of their own PATH — which is
the failure the stubbed backup codes would otherwise cause. Self-service email
reset is a planned upgrade (§13), and the plan is explicit that this is an
interim answer rather than the destination.

### 6.6 Cost control

A public PATH on the owner's Bedrock keys is a spend surface. The installer
prints indicative cost per lesson and per narrated deck, `INSTALL.md` recommends
an AWS budget alarm alongside the scoped IAM policy, and Phase 1 adds a per-user
request budget so one account cannot run up the bill. The documented IAM policy
must grant `polly:SynthesizeSpeech` as well as the `bedrock:*` actions — Polly is
a selectable narration engine sharing the Bedrock credentials, and today's policy
omits it.

---

## 7. What the installer creates on the target machine

Stated explicitly because "create any file structures we need on the target
machine" is a deliverable, not an implementation detail. Everything below is
created by `install.sh`; nothing is assumed to pre-exist.

```
system user  aivu           non-login, no shell, owns the app tree and runs the services
             (member of the docker group only when the profile needs it)

/opt/aivu/                  git checkout — the app  (--app-dir overrides)
  .env                      generated; 0600 root:aivu; secrets never in git
  install.state.json        profile, version, chosen answers — makes re-runs idempotent
  backend/.venv/            Python 3.11–3.12 virtualenv
  backend/voices/           Piper voices (~60 MB each)
  backend/media/            ★ generated decks, lesson images       — user data
  backend/uploads/          ★ uploaded source documents            — user data
  backend/lancedb/          ★ vector store (dimension-keyed)       — user data
  frontend/node_modules/
  frontend/build/           adapter-node output (server-* profiles)

/etc/systemd/system/        path-backend.service, path-frontend.service,
                            aivu-caddy.service, aivu-backup.timer
/etc/systemd/system/ollama.service.d/aivu.conf     OLLAMA_HOST=127.0.0.1:11434
/etc/caddy/Caddyfile        generated from docker/caddy/Caddyfile.template
/var/log/aivu/              service logs, logrotate'd
                            (replaces today's world-readable /tmp/aivu_*.log)
/var/backups/aivu/          backup bundles, retention-managed
/var/lib/aivu/              runtime state; PID files
                            (replaces today's /tmp/aivu_*.pid)

docker volumes              path_pgdata, path_xtts_models, path_xtts_refs
docker containers           path-db, path-xtts (gpu profile)
```

★ marks the three paths that are the user's irreplaceable data. Every one is
backed up by Phase 11, and the uninstaller asks about them **separately** and by
name.

**Two current behaviours this replaces.** PIDs and logs live in `/tmp` today,
which on a multi-user box means world-readable application logs and a stack that
does not survive a reboot. And `deploy.sh` runs everything as the invoking user;
an internet-facing service gets its own unprivileged account.

---

## 8. Dependency carriage — what the install fetches, and from where

"Bring in with it any dependencies and libraries" means, concretely, this
manifest. Every item is fetched by `install.sh`; every item is pinned or
version-gated; the totals are what the installer quotes before it starts.

| Layer | Source | Artifacts | Size |
|---|---|---|---|
| **System** | Ubuntu apt | `python3.11`/`3.12`, `python3-venv`, `ffmpeg`, `curl`, `git`, `lsof`, `ufw`, `ca-certificates`, `gnupg` | ~300 MB |
| | NodeSource apt repo | `nodejs` 22.x + `npm` | ~120 MB |
| | Docker apt repo | `docker-ce`, `docker-ce-cli`, `containerd`, `docker-compose-plugin` | ~450 MB |
| | NVIDIA apt repo *(gpu only)* | `nvidia-container-toolkit` | ~50 MB |
| **Python** | PyPI | `backend/requirements.txt` — all pinned (`fastapi==0.115.6` … `boto3==1.35.99`, `lancedb==0.33.0`, `piper-tts>=1.4.2`) | ~700 MB |
| | PyPI *(CI only)* | `backend/requirements-dev.txt` — `playwright` + Chromium | ~500 MB |
| **Node** | npm registry | `frontend/package-lock.json` via `npm ci` — locked, not resolved | ~350 MB |
| **Containers** | Docker Hub | `postgres:16-alpine`, `caddy:2-alpine`; built locally: backend (`python:3.11-slim`), frontend (`node:22-alpine`) | ~800 MB |
| **Narration** | HuggingFace (via `piper.download_voices`) | `en_GB-alan-medium` default voice | ~60 MB |
| | Coqui/HF *(gpu only, first XTTS boot)* | XTTS-v2 model — **non-commercial licence** | ~1.9 GB |
| **AI models** | ollama.com *(ollama answer only)* | `qwen3.6:27b` (professor), `qwen3-30b-a3b` (fast), `nomic-embed-text` (embed) | ~20 GB |
| **TLS** | Let's Encrypt ACME *(server-domain only)* | certificate + renewal | — |
| **Deck imagery** *(runtime, not install)* | `api.openverse.org` + the image CDNs it points at (`upload.wikimedia.org`, `images.rawpixel.com`, `live.staticflickr.com`) | 3–5 JPEGs per lesson deck, ~250–500 KB each | ~1–2 MB per deck |

**Floors the installer enforces:** ~4 GB free disk and 4 GB RAM for the Bedrock
path; ~30 GB and 24 GB VRAM for the full local-model path. Preflight refuses
below them rather than failing at 80%.

**Three rules this manifest imposes on the build:**

1. **Everything is pinned.** `npm ci` not `npm install`; pinned PyPI versions;
   digest-or-tag-pinned images. An install that resolves differently next Tuesday
   is not a product.
2. **Nothing is fetched lazily at runtime that could be fetched at install
   time.** `piper_auto_download=True` (`config.py:103`) means a tenant whose
   voice download failed discovers it mid-deck-build. The installer fetches the
   voice, verifies it, and fails the *install* if it cannot.

   **One carve-out, granted deliberately 2026-07-30: deck imagery.** It is the
   only build-time fetch in the product, and it cannot be pre-fetched — the
   search query is derived from the lesson, which does not exist at install
   time. The rule is therefore *replaced* here by a stricter one: **every
   imagery failure is non-fatal.** No network, blocked egress, a proxy, an
   Openverse outage, a niche subject with no matches — each leaves the deck
   exactly as it would have been before the feature existed: correct slides,
   correct narration, fewer or no photographs. A tenant who never reaches the
   internet after install still gets working decks, so this buys illustrated
   decks without buying a new way for a build to fail. `install.sh` does not
   need to fetch anything for it, and `verify.sh` must not treat a
   photograph-free deck as a failure.
3. **The install requires internet, and says so up front.** A genuinely
   air-gapped install is out of scope; this table is precisely the mirror
   manifest someone would need, and `--offline-bundle` is recorded as deferred
   (§13).

---

## 9. Phases

Each phase states **what we are accomplishing**, **how**, **which model and
why**, and **when it is done**. Build in order; the dependencies are real.

Model policy: **Opus 5** where judgment compounds and a wrong call is expensive
to unwind — threat models, question wording, failure taxonomies, the definition
of "working." **Sonnet 5** for well-specified implementation, which is most of
it. **Haiku 4.5** for high-volume pattern-filling from known inputs.

---

### Phase 0 — Code fixes that block any deployment
**Accomplishes:** makes a freshly installed PATH capable of what it claims. Four
defects mean a Bedrock tenant provisioned by *any* installer would be broken.

**How:**
1. <s>**Wire the embed lane to the environment.** `router.py:53` hardcodes
   `"provider_embed": "ollama"` with no setting behind it. A Bedrock-only box
   therefore sends every embedding to a `localhost:11434` that was never
   installed — source ingestion, RAG, and curriculum-from-sources are all dead
   while chat works fine. Add `bedrock_provider_embed` to `config.py` and
   `.env.example`; read it in the router's fallback dict.</s> ✅ **Done
   2026-08-02**, commit `3389b69` — `bedrock_provider_embed` added to
   `config.py` (mirrors `bedrock_provider_professor`/`bedrock_provider_fast`)
   and `.env.example`; `router.py`'s fallback dict reads
   `settings.bedrock_provider_embed or "ollama"` instead of the hardcoded
   string. **Note for item 2 below:** the DB-persisted
   `ModelConfig.provider_embed` column still wins over this env fallback
   whenever a row exists and the column is non-empty — that's the precedence
   bug item 2 exists to fix, not reopened here.
   `backend/test_embed_provider_config.py` proves the resolved provider
   follows the setting in both directions, with any existing row's
   `provider_embed` temporarily blanked so the env fallback is what's
   actually under test.
   *Remaining in this item:* none.
2. <s>**Fix configuration precedence.** `ModelConfig`'s columns default to
   non-empty `"ollama"` strings (`models.py:317`), and the router merges with
   `row.X or cfg[X]`, so the row always wins — and `set_legacy_embed()`
   creates it from a bare `ModelConfig()`. The first admin save silently
   reverts all three lanes to Ollama. Make the columns nullable **and** have
   the installer write the row directly. Establish the contract in code
   comments and docs: **the database is the configuration; `.env` seeds it
   once.**</s> ◐ **Part (a) done 2026-08-02**, commit `21832ba` —
   `provider_professor`/`provider_fast`/`provider_embed` are now
   `Optional[str] = None`; `NULL` defers to `.env`, a set value still wins
   (unchanged direction). New migration `migrate_nullable_provider_columns()`
   backfills an existing row to `NULL` only when still sitting at the
   untouched `"ollama"` default — an admin-customized row (this instance's is
   all `"bedrock"`, confirmed unaffected) is left alone, same
   value-conditional-backfill pattern as `migrate_nullable_budget_overrides`.
   `admin.py`'s `_router_config()` now resolves the *effective* provider via
   `resolve_provider_model()` rather than reading the raw column, so the
   Admin UI's `<select>` never renders a bare `null`. **Part (b) — "have the
   installer write the row directly" — deliberately deferred, not done:**
   `install.sh` doesn't exist until Phase 4, so there is nothing for it to be
   wired into yet. Until Phase 4 lands, a brand-new install's `ModelConfig`
   row starts with these three fields `NULL` (deferring correctly to `.env`)
   but nothing makes that durable in the DB on its own — one Admin-UI save
   (or a real `.env` value that a save later persists) is what makes a lane's
   provider choice durable, exactly the manual step Phase 4 is meant to
   remove. This gap is intentional and tracked here, not silently dropped.
   `backend/test_provider_config_precedence.py` attacks four things
   independently against the real DB row: a bare `ModelConfig()` defaults to
   `None`; a `NULL` row defers to `.env` on all three lanes; a set row still
   wins over `.env`; the migration backfill nulls an untouched default and
   leaves a customized value alone.
   *Remaining in this item:* part (b), blocked on Phase 4.
3. <s>**Fix the invalid Bedrock model default.** The `bedrock_model_fast`
   column defaults to the short alias `us.anthropic.claude-haiku-4-5`, which
   `config.py:56` documents as invalid on Converse. Use the full
   inference-profile ID.</s> ✅ **Done 2026-08-02**, commit `d0af0dd` — all
   four places that named the Bedrock fast-model default now agree on the
   full inference-profile ID `us.anthropic.claude-haiku-4-5-20251001-v1:0`:
   `models.py`'s `ModelConfig.bedrock_model_fast` (previously the short,
   invalid alias — `config.py`'s own Python default had already been fixed
   separately and the two had drifted apart), `.env.example`'s
   `BEDROCK_MODEL_FAST` (previously shipped the same broken alias, so copying
   the example file verbatim reintroduced the bug `config.py` had already
   fixed), and the raw-SQL column `DEFAULT` string inside
   `migrate_add_bedrock_columns()` (cosmetic/consistency only — `create_all`
   builds a fresh table straight from the `models.py` Python default, and the
   `ADD COLUMN` branch is existence-checked so it never re-runs against an
   already-migrated DB; fixed anyway so the four sources don't keep
   disagreeing). `backend/test_bedrock_fast_model_id.py` asserts each of the
   four sources holds a valid (non-short-alias, `-v1:0`-suffixed) Converse ID
   and that they all match; verified to fail when `models.py` is reverted to
   the short alias, then restored.
   *Remaining in this item:* none.
4. <s>**Reconcile the fast-model name**, which differs across `.env.example`
   (`qwen3-30b-a3b`), `config.py:41` and `models.py:310` (`qwen3.5:latest`),
   `README.md` and `CLAUDE.md`. One source of truth, and a verify assertion
   that every model the router *resolves* is one the installer *pulled*.</s>
   ◐ **Reconciliation done 2026-08-02**, commit `9837a92` —
   `config.py`/`models.py` both changed `model_fast` from the stale
   `qwen3.5:latest` to `qwen3-30b-a3b`, matching `.env.example`, `README.md`
   and `CLAUDE.md` (three independent sources, one — CLAUDE.md — carrying an
   explicit architectural reason: 3B-active MoE, fits 24 GB VRAM where a dense
   70B wouldn't), rather than changing the docs to match the stale code.
   `backend/test_fast_model_name.py` asserts all five sources agree; verified
   to fail when reverted, then restored. **The verify-suite half is not
   done, deliberately deferred:** "a verify assertion that every model the
   router resolves is one the installer pulled" belongs in `verify.sh`, which
   doesn't exist until Phase 9 — nothing to add it to yet.
   *Remaining in this item:* the verify.sh assertion, blocked on Phase 9.

**Model: Sonnet 5.** Four precisely located defects with the fix stated. No
design latitude — the precedence contract is decided here in the plan, not in the
code.

**Done when:** a box with **no Ollama installed at all** ingests a document,
embeds it, retrieves it, and answers a Professor question — end to end on
Bedrock. Plus the same on Ollama with Bedrock unreachable.

**Estimate: 3–4 h**

---

### Phase 1 — Application security
**Accomplishes:** makes the PATH application safe to put on the internet. Nothing
ships before this; every later phase assumes it.

**How:**
- ~~**Close the SSRF hole (S-1).**~~ ✅ **Done 2026-07-30** — shipped ahead of the
  phase because it was a live defect, not a future-tenant one. `net_fetch.py` is
  now the single guarded outbound path; scheme, address, redirect and
  peer-address checks all verified to block independently. See §6.2 S-1.
  *Remaining in this phase:* fold the guard's assertions into `verify.sh` as
  check 19 so a regression fails an install.
- ~~**Lock down health disclosure (S-2).**~~ ✅ **Done 2026-07-30** — botocore
  error strings, AWS region, the internal Ollama URL and `local_mode` no longer
  reach an unauthenticated response. `/api/health` stays publicly reachable (it
  is a liveness probe and `deploy.sh status` reads it) but returns a redacted
  payload to anyone who is not an authenticated admin, via
  `security.optional_admin`. See §6.2 S-2.
  *Remaining in this phase:* `GET /` stops advertising `/docs`; `/docs` and
  `/openapi.json` disabled on `server-*` — both need the install profile, which
  does not exist until Phase 0.
- ~~**Close registration.**~~ ✅ **Done 2026-08-01**, commit `afdcf86` —
  `ALLOW_OPEN_REGISTRATION=false` by default; `/api/auth/register` refuses
  without a valid single-use invite token (missing, garbage, expired and
  reused tokens all refused independently, verified in
  `backend/test_invite_registration.py`). New `Invite` table
  (`migrate_create_invites_table`); admin mints via Admin → Invites tab,
  `POST /api/admin/invites`, or `./manage.sh invite create [--hours N]`
  (`backend/scripts/manage_invites.py`, attributed to the first active admin
  account). **Design call made here** (the plan left it open): an invite's
  validity is time- and use-bound only, never re-checked against the issuing
  admin's live role at redemption — see the `Invite` model docstring and the
  changelog entry for the reasoning.
  *Remaining in this phase:* none from this bullet.
- ~~**Rate limiting and lockout.**~~ ✅ **Done 2026-08-01**, commit `537ed33` —
  per-account (10 failures/15min — the plan's own "ten bad logins lock the
  account") and per-IP (30/15min, catches spraying many accounts from one
  source) lockout on `/api/auth/login` and `/api/auth/mfa-verify`. **Deviation
  from the plan as written**: no in-process limiter store was added — the
  existing `ActivityLog(action="login_failed")` audit trail is reused as a
  windowed counter instead, which needs no new state, survives restarts, and
  a fixed window unlocks automatically as old failures age out (no explicit
  unlock timer). Also **not** a literal escalating backoff curve, despite the
  plan's wording — a fixed threshold+window satisfies the stated done-when
  criterion with far less surface; marked with a `# lucent:` upgrade-path
  comment in `auth.py` if a real curve proves necessary later.
  `mfa-verify` previously logged nothing on a failed code and was completely
  unthrottled (a real TOTP-brute-force gap once a password has leaked); it
  now logs and rate-limits too. Per-user AI request budget: new
  `security.require_budget` dependency (mirrors `require_admin`'s composition
  over `get_current_user`) swapped in on all 14 endpoints that trigger a
  Bedrock/Ollama call — Professor chat, curriculum design/synthesis, all 7
  test-generation endpoints, deck build, lesson-media build, video export.
  Enforced as a dependency specifically so a budget-exhausted request is
  refused *before* `jobs.run_async`/`BackgroundTasks` queues work or a
  `StreamingResponse` opens, never after. Admins are exempt — in this
  single-tenant deployment the admin is the one paying the AWS bill.
  Admin-tunable per user (0 = unlimited, mirrors `storage_quota_mb`) via the
  Users tab. `backend/test_login_lockout.py` and `backend/test_ai_budget.py`
  attack both mechanisms directly and prove the real endpoint wiring blocks
  before any expensive work happens.
  *Remaining in this phase:* none from this bullet.
- <s>**Admin recovery CLI** (§6.5) — reset password, clear MFA, list/disable/delete.</s>
  ✅ **Done 2026-08-02**, commit `97247a1` — `./manage.sh user
  reset-password|clear-mfa|list|disable|delete`, mirroring the `invite`
  passthrough into `backend/scripts/manage_users.py` (touches the DB
  directly, so it works even when the web UI is unreachable). `reset-password`
  reuses the existing `password_reset_token`/`password-reset-confirm`
  machinery with a 1h expiry; a new `/reset-password` frontend page was added
  to redeem the link, since the plan's "prints a one-time link" is a dead end
  without a page to land on. **Design call made here** (the plan flagged
  `disable` vs `delete` as open): this app has no hard user-delete anywhere
  (FK-heavy — curricula, decks, activity logs), so `delete` is defined as the
  stronger of two soft states — deactivate + revoke MFA + clear any pending
  reset token — gated on typing the account's email back, not row removal.
  `backend/test_admin_recovery.py` attacks each command against the real
  login endpoint: wrong/expired/reused reset tokens all refused
  independently, `clear-mfa` restores password-only login, `disable` blocks
  login, and a mismatched `delete` confirmation is a no-op.
  *Remaining in this phase:* none from this bullet.
- <s>**Resolve the MFA backup-code stub** — implement single-use hashed codes, or
  remove the field from the response.</s> ✅ **Done 2026-08-02**, commit `7cb78e5`
  — **the field was removed.** `MFAConfirm` no longer declares `backup_codes` and
  `POST /api/users/me/mfa/verify` returns `{"success": true}`. **Design call made
  here** (the plan left the choice open): §12 decision 5 already settled that v1
  recovery is *administrative* — no SMTP, no self-service password reset. Backup
  codes are self-service recovery, so shipping them would have made them the only
  self-service path in a product that deliberately has none, and would have put a
  second long-lived TOTP-bypass secret on an internet-facing login surface. Doing
  it properly would also have meant a display-once UI in two places (settings and
  the forced `/mfa-setup` page), without which generated codes are as useless as
  the stub. Nothing consumed the field — no frontend code read it.
  **The removed claim is replaced by the capability that was actually missing:**
  `/api/auth/mfa-verify`'s invalid-code response now names the configured admin
  contact (`effective_admin_contact`) — the only moment a user who lost their
  authenticator learns the real recovery route — and both enrollment screens
  state up front that there are no backup codes. `# lucent:` upgrade path is
  recorded above `MFAConfirm`. `backend/test_mfa_backup_codes.py` asserts the
  field is gone from the model, the published OpenAPI response schema and the
  live response body, and that the replacement route works end to end.
  *Remaining in this phase:* none from this bullet.
- <s>**Security headers middleware** — HSTS, CSP, frame options, nosniff, referrer
  policy on every response.</s> ✅ **Done 2026-08-02**, commit `efd06e0` — new
  `SecurityHeadersMiddleware` in `backend/app/main.py`, added as the outermost
  middleware so it lands on every response including
  `UnhandledErrorMiddleware`'s hand-built 500s. **Deviation from the plan**:
  HSTS ships unconditional rather than gated on a local/server-profile
  signal — this instance is reached both over plain `http://localhost:8111`
  and through a Tailscale funnel (`https://bld2.taild1bb43.ts.net:8443/`)
  that terminates TLS upstream, so the backend never sees an HTTPS connection
  either way and has no per-request scheme signal to gate on. A UA ignores
  HSTS delivered over plain HTTP (RFC 6797), so sending it unconditionally is
  safe on the loopback path and correctly effective on the Tailscale path.
  CSP allows `'unsafe-inline'` on `script-src`/`style-src` for the generated
  decks' baked-in inline `<style>`/`<script>` (static HTML, no CDN, no
  external images — a nonce isn't practical for a file rendered once and
  served forever after). `backend/test_security_headers.py` verifies all
  five headers on every route type including a 404 and the error path,
  `/media`'s stricter `Referrer-Policy` surviving, and — live, in a real
  browser — that the CSP doesn't break a real rendered deck.
  *Remaining in this phase:* none from this bullet.
- **Gate lesson images** under the single-origin profiles, extending
  `MediaAuthMiddleware` from `/media/decks/**` to the whole mount, and add
  `Origin` checking as CSRF defence on the cookie-authenticated media routes.
- <s>**Shorten the JWT default** from 7 days and document the revocation gap.</s>
  ✅ **Done 2026-08-02**, commit `1575b97` — `access_token_expire_minutes`
  default is now `60*48` (48h), down from `60*24*7` (7 days), with a
  `# lucent:` comment on the setting explaining why. **Design call made here**
  (the plan left the value open): there is no refresh-token mechanism and no
  server-side revocation anywhere in the app, so this expiry is the *only*
  session-length control; 48h was chosen over the plan's 24–72h range to
  cover a normal working day with slack, without the multi-day exposure 7d
  gave a leaked token. The revocation gap itself stays open — an admin still
  cannot invalidate a live token — only documented, next to the setting and
  in the 2026-08-02 changelog row. `backend/test_jwt_expiry.py` asserts the
  new default and that a freshly issued token's `exp` claim honors it.
  *Remaining in this phase:* none from this bullet.

**Model: Opus 5 for the design, Sonnet 5 for the build.** Opus decides the threat
model, the invite lifecycle, the lockout curve, the recovery-command surface, and
the backup-code call — security decisions where a plausible-looking wrong answer
survives review and shows up later as an incident. The implementation behind
those decisions is ordinary FastAPI work.

**Done when:** an unauthenticated scan of a `server-domain` box reaches exactly
the login page, the invite endpoint, and `/api/ping` — nothing else. A logged-in
user cannot make PATH fetch a private address *(already true as of the S-1 fix)*.
Ten bad logins lock the account. An owner who deletes their authenticator
recovers via shell in under a minute.

**Estimate: 10–14 h** *(was 12–16 h; the S-1 work is done)*

---

### Phase 2 — Service-surface lockdown
**Accomplishes:** every one of PATH's six listening services is either
authenticated and behind TLS, or unreachable from off-box. This is §6.3's table,
made true and kept true.

**How:**
- ~~**Postgres → `127.0.0.1:5433:5432`** in `docker-compose.yml` and in
  `deploy.sh`'s `docker run` fallback, with a generated password replacing the
  `aivu`/`aivu` default. Comment in both places recording *why* this and not the
  firewall: Docker's publishing inserts DNAT rules ahead of `ufw`.~~ ✅ **Done
  2026-08-02**, commit `ec21ea5`. Password rotated via `ALTER ROLE`, not just the
  env var (see `SECURITY.md`). Verified: `backend/test_phase2a_loopback.py`.
- **XTTS → `127.0.0.1:8300:8300`** (S-3). Also fix the reference-clip upload
  volume's permissions, and confirm the backend reaches it over loopback.
  ◐ **`docker-compose.yml`'s service fixed 2026-08-02** (commit `ec21ea5`), but
  this does **not** close the live defect — the answering process on `:8300`
  today is a separate native service under `idea/XTTS`, not this compose
  service. Upload-volume permissions not addressed (moot until XTTS actually
  runs via this compose service). See S-3, `SECURITY.md` "Known gap".
- **Ollama → systemd drop-in** pinning `OLLAMA_HOST=127.0.0.1:11434` (S-4).
  🚫 **MACHINE-GLOBAL — never applied to the development host (§4.1).** Applied
  live on 2026-08-02, broke `open-webui`, reverted the same session. This
  belongs in `install.sh` (Phase 4) and is verified there, on a disposable
  target — not here, and not by an PATH-scoped probe. **Blocked on the open
  design question in S-4:** the compose `app` profile's backend reaches Ollama
  at `host.docker.internal:11434`, which this drop-in refuses; that combination
  is broken on a dedicated target too, and needs deciding before the installer
  writes the drop-in.
- **Backend and frontend → loopback**, reverse-proxied. 🚫 **REASSIGNED TO
  PHASE 8 on 2026-08-09 — no longer Phase 2 work, and never applied here.**
  The bullet originally read that this "applies to the development host too —
  and legitimately so: both are PATH's own processes, so it passes §4.1's
  blast-radius test." That reasoning is correct and still insufficient: it was
  gate 1 only, and the change fails **gate 2, applicability** (§4.1). The bind
  is right on a tenant *because Caddy fronts it*; this box has no Caddy and a
  Windows `netsh portproxy` rule that cannot reach a loopback listener at all,
  so applying it here broke the funnel rather than previewing the tenant
  configuration. It belongs with the proxy that justifies it. See Phase 8.
- **`ufw`** default-deny inbound, allowing 22/80/443 only — with a comment
  recording that it does *not* cover Docker-published ports and that loopback
  binding is what does. 🚫 **MACHINE-GLOBAL — never applied to the development
  host (§4.1).** Applied live on 2026-08-02 and cut off unrelated services
  (Lucent's voice box among them); reverted with `ufw disable` the same
  session. The allow-list `22`/`80`/`443` is correct for a *dedicated* PATH box
  and wrong for a shared workstation — this host runs ~two dozen listeners,
  essentially none on those ports. Belongs in `install.sh` (Phase 4/8),
  verified on a disposable target. **Note for whoever builds it:** PATH's
  security does not rest on this. Postgres is protected by its loopback *bind*;
  `ufw` is the second layer for non-Docker-published surface only.
- ~~**Fix the volume-name divergence:** `deploy.sh`'s `docker run` fallback pins
  the literal volume `path_pgdata` while Compose prefixes it with the project
  name, so the two start paths can disagree about which database is live on the
  same box.~~ ✅ **Done 2026-08-02**, commit `ec21ea5` — pinned via `name:` in
  `docker-compose.yml`'s `volumes:` block rather than changing `deploy.sh`'s
  side; verified by recreating the live container and confirming the existing
  9-user dataset survived, not just that the container started.
- ~~**Record the standing rule** (§6.3) in `SECURITY.md` and in a comment at the
  top of `docker-compose.yml`, so the reserved ComfyUI `:8112` service is born
  loopback-only rather than retrofitted.~~ ✅ **Done 2026-08-02**, commit
  `ec21ea5`.

**Model: Opus 5 for the inventory and the rule, Sonnet 5 for the edits.** The
inventory *is* the deliverable — deciding what may listen where, and writing the
rule so a future service inherits it, is the judgment. The edits themselves are
one-line binding changes. ✅ **The inventory and rule step is done (2026-08-02)**
— §6.3.1, S-5, S-6, and the escape-clause note under §6.3 are its output. What
remains below is the Sonnet-shaped edit work.

**Order the edits by blast radius (§4.1), not by risk-to-alpha.** The original
2a/2b split was drawn along "does this touch the alpha access path" — a real
axis, but the wrong *primary* one. It grouped PATH-scoped edits together with
machine-global ones and called the whole batch safe because none of it touched
the funnel. Two of them took down unrelated services instead. Re-cut:

- **2a · PATH-scoped surface.** ✅ **DONE 2026-08-02**, commit `ec21ea5`.
  Postgres → `127.0.0.1:5433` with a generated password; the `path_pgdata`
  volume-name fix; `docker-compose.yml`'s `xtts` service → `127.0.0.1:8300`;
  `SECURITY.md` + the standing-rule comment. Every one of these breaks nothing
  but PATH if wrong, which is what made applying them here legitimate.
  Verified by `backend/test_phase2a_loopback.py` and by confirming the live
  9-user dataset survived the container recreate.
- **2b · The frontend → loopback.** 🚫 **REASSIGNED TO PHASE 8, 2026-08-09.
  Not deferred work on this box — not work on this box at all.** Attempted
  2026-08-09 on the strength of being PATH-scoped, 502'd the funnel, reverted
  the same session. The re-decision the plan then called for concluded that
  neither candidate workaround should be built: both engineer against this
  box's Windows-side topology and produce nothing a tenant install can use, and
  the reverse-proxy option buys no security besides (a wildcard-bound proxy is
  as exposed to the tailnet as the dev server it replaces). §4.1's new
  applicability gate is the general form of that conclusion. The frontend stays
  wildcard-bound here permanently, as **local development configuration**; the
  loopback bind ships in Phase 8 behind Caddy and is verified on the Phase 3.5
  target. **This is the accepted end state for the development host, not an
  open item** — S-5's tailnet exposure of `:8110`/`:8111` is a property of
  developing on a tailnet-joined workstation, and it is closed by Phase 8 on
  targets, where it actually matters.
- **2c · Machine-global — `install.sh` only, never applied here (§4.1).**
  Ollama's systemd drop-in (S-4) and `ufw` default-deny. Both were applied live
  on 2026-08-02 and both were reverted after breaking unrelated services. They
  are **not** deferred work on this box; they are work that belongs to Phase 4/8
  and is verified on a disposable target. Ollama additionally blocks on S-4's
  open `app`-profile design question.
- **Out of scope entirely: XTTS's live `:8300` exposure.** The answering process
  is `idea/XTTS`'s, not this repo's. See S-3.

**Done when — `server-*` (the product criterion, unchanged):** an `nmap` from
another host shows 22, 80, 443 and nothing else, with the `gpu` profile and
Ollama both running, which is the configuration with the most open sockets.
**This is Phase 8/9's criterion to run, on a real target** — it was never
runnable here and §4.1 now says why it must not be simulated here either.

**Done when — the development host: ☑ MET 2026-08-09.** PATH's own *containers*
are loopback-bound and the stack works end-to-end — `backend/test_phase2a_loopback.py`
passes and the alpha funnel serves. **Narrowed twice, both times deliberately.**
The original criterion demanded `11434`, `8300`, `5433` and `8111` all stop
answering on the tailnet address; three of those four are not PATH's to close
here, and chasing that is what caused the 2026-08-02 outages (§4.1 gate 1). The
2026-08-02 replacement still carried `8111` via 2b; that came out on 2026-08-09
under gate 2, because a loopback frontend on this box is not the tenant
configuration arriving early — it is a different change that only breaks the
funnel. **What this host can prove about Phase 2 is now fully proven; the rest
of Phase 2 is target-only and proven in Phases 8/9.**

**Estimate: 4–5 h** *(closed at ~3–4 h actual: 2a done; 2b reassigned to Phase 8
2026-08-09; 2c reassigned to Phases 4/8 2026-08-02)*

---

### Phase 3 — `preflight.sh` ✅ Done 2026-08-09
**Accomplishes:** knows the machine before touching it, and refuses early rather
than failing halfway.

**How:** ~~detect distro/version/arch, WSL, RAM, free disk, CPU count. Detect
NVIDIA **hardware**, **driver**, and **container runtime** as three separate
facts — a GPU with no driver is the trap that makes Ollama silently run on CPU.
Enumerate every listening socket, not just PATH's block (8110/8111/8112/8300/
5433/11434), so a conflicting service is named before install rather than after.
Detect an existing install and switch to update mode. **Single-instance guard:**
an existing `path-db` container with no PATH install at this `--app-dir` means
someone is installing a second instance onto an occupied box — refuse, naming the
existing install, rather than silently attaching the new install to the old
database. Hard-gate Python 3.11–3.12 (the dev venv here is 3.10.12, the Dockerfile
says 3.11, and Ubuntu 24.04 ships 3.12 — currently untested). Refuse under the
§8 disk and RAM floors.~~ **Done 2026-08-09**, commit `13a252a` — `preflight.sh`
implements every fact and every gate above exactly as specified. Fixture-driven:
`--fixture=DIR` swaps every real-system read (`/etc/os-release`, `/proc/version`,
`/proc/meminfo`, `lspci`, `nvidia-smi`, `docker ps`, `ss -tln`, available
Pythons, disk-avail, nproc) for files under a fixture directory, since no
container or VM here can actually stand in for five different real machines.
`--json` emits a machine-readable report for `install.sh` to consume once Phase
4 exists; the default path is human-readable.

**Model: Sonnet 5.** Pure detection logic, no side effects, unit-testable against
recorded fixtures. No escalation needed — every floor was a lookup, not a judgment
call.

**Done when:** it produces a correct machine report on Ubuntu 22.04, 24.04, WSL2,
a GPU box, and a GPU box with no driver — and the fixtures for all five are in the
test suite. **Met.** `backend/fixtures/preflight/` carries all five, plus four
more (`low-disk`, `low-ram`, `no-python`, `stray-db`) that each trip exactly one
hard gate and no other, and `backend/test_preflight.py` drives all nine plus a
real run against this box (9/9 fixtures correct, JSON valid, human-output path
verified, repo tree unchanged before/after).

**A real finding, not a bug:** on this box, `gpu-no-driver`'s premise runs in
reverse of what was expected — WSL2's GPU passthrough makes `nvidia-smi` succeed
(driver fact = yes) while `lspci` never sees the virtualized device at all
(hardware fact = no), the opposite pairing from the fixture. This is exactly why
the plan calls for three independent facts rather than inferring one from
another — a hardware-from-driver shortcut would have been wrong here in a way
that mattered.

**Honesty note, per §15.3 — running `./preflight.sh` directly against this box
(no fixture) correctly exits 1, refusing on two real, non-bug findings, not on
a defect in the script:** (1) no `python3.11`/`3.12` binary is installed in this
dev environment — the dev venv here is 3.10.12, a gap already on record in this
section before this session; (2) the single-instance guard fires because a
`path-db` container is running (this box's own dev Postgres, via
`docker-compose`) while no `install.state.json` exists at the default
`--app-dir=/opt/aivu` — correct, since this box's PATH checkout lives in this
repo directory and runs via `deploy.sh`, not the installer's `/opt/aivu` layout,
so by definition no installer-managed install is recorded there. Both are the
gate working as designed on a box that was never a preflight target in the first
place; `backend/test_preflight.py`'s real-box check asserts the run is clean
(valid JSON, zero side effects), not that it passes.

**Remaining in this phase:** none.

**Estimate: 3–4 h** *(actual: ~3 h)*

---

### Phase 3.5 — A disposable verification target
**Accomplishes:** a place where the machine-global phases can actually be run.
Until this exists, Phases 4, 5, 8 and 11 can be *written* but not *verified* —
§4.1 forbids running them against the development host, and nothing else is
available. This is the gate in front of the entire second half of the plan.

**Numbered 3.5 deliberately** — inserted rather than appended, because it must
precede Phase 4, and renumbering 4–13 would invalidate every cross-reference in
this document and in the changelog.

**How:** a fresh Ubuntu VM, not a container. The install writes systemd units,
runs `ufw`, installs packages and manages Docker itself; systemd-in-Docker and
nested Docker make a container a poor stand-in for exactly the things that most
need testing. A cloud instance (EC2 or equivalent) also *is* the real target
environment for the `server-*` profiles, so it tests the true article rather
than an approximation.

The property that matters most is not the box — it is **repeatable freshness.**
Phase 4's entire premise is idempotent steps, `install.state.json` resume, and
retry/skip/abort, none of which can be tested except by running against a clean
machine many times in a row. So this phase delivers:

- A provision script that brings up a named, tagged instance from a stock Ubuntu
  image (22.04 **and** 24.04 — Phase 3 hard-gates Python 3.11–3.12 and they
  differ), with the SSH plumbing to drive it non-interactively.
- **A reset path that is cheaper than thinking about it** — snapshot/restore, or
  destroy-and-recreate if that is faster. If resetting is a chore, it will be
  skipped, and a "fresh install" test will silently run against a dirty box.
- A teardown that actually terminates, plus a way to see what is currently
  running. An idle forgotten instance is a recurring bill and, once it has
  PATH's secrets on it, a live exposure.
- A short `TESTING.md`: how to bring one up, run an install against it, reset,
  and tear down.

**Model: Sonnet 5.** Mechanical provisioning work against a well-understood
API. The one judgment call — VM over container, and why — is made above.

**Done when:** `install.sh`'s eventual `--yes` path can be run end to end
against a freshly provisioned box, the box can be reset to pristine and the
same run repeated, and teardown leaves nothing billable. Until Phase 4 exists,
the standing check is narrower: provision → confirm a stock Ubuntu at the
expected version with nothing of PATH on it → reset → teardown, twice in a row.

**Estimate: 2–3 h**

**Cost note:** this phase spends real money, unlike everything else in this
plan. Keep instances small (an install test is not a load test), and treat
teardown as part of the deliverable rather than an afterthought.

---

### Phase 4 — `install.sh` spine
**Accomplishes:** the UX everything else plugs into. This is the product.

**How:** the five questions from §5; a step runner where every step is
idempotent, reports what it is doing, and offers **retry / skip / abort** on
failure; skipped steps re-reported in the final summary so they cannot be
silently forgotten; `install.state.json` so a re-run resumes rather than restarts;
flag parsing including `--yes`; a summary printing the URL, the admin email,
enabled and skipped features, disk used, indicative AI cost, and the three
commands worth knowing. Creates the `aivu` service user and the §7 directory tree.
Docker group membership handled explicitly with `newgrp`/`sg`, because "install
worked but `docker` says permission denied until you log out" is the most common
first-run failure of this kind of script.

**Inherited from Phase 2c (reassigned 2026-08-02, §4.1):** the `lockdown.sh`
step — **Ollama's systemd drop-in** pinning `OLLAMA_HOST=127.0.0.1:11434`
(S-4), written even when Ollama was already installed, and saying so. **This
step blocks on S-4's open design question:** `docker-compose.yml`'s `backend`
service reaches Ollama at `host.docker.internal:11434`, which the drop-in
refuses, so the `app` profile and the drop-in are mutually incompatible on a
dedicated target too. Decide it here — S-4 records three candidates and picks
none. `ufw` is the sibling half and lands in Phase 8, where the allow-list
couples to Caddy's ports.

**Model: Opus 5 for the flow, question wording, and failure taxonomy; Sonnet 5 to
implement.** The wording of a question a stranger answers once, and what the
script says when something breaks, are the entire difference between a
world-class install and a frustrating one. Get the taxonomy right and every later
phase inherits it. S-4's `app`-profile question is an Opus call too — it decides
what a tenant with a local Ollama is and is not allowed to run.

**Done when:** a dry run with a mocked step library produces the complete
transcript of a successful install, a retried install, a resumed install, and an
aborted install — all four readable by someone who has never seen PATH. **Then,
for real, on Phase 3.5's disposable target** (§4.1 — machine-global, so a dry
run is necessary but not sufficient): a `--yes` install completes on a fresh
box, a second run is a no-op, and an interrupted run resumes.

**Estimate: 7–8 h** *(+1 h for Phase 2c's Ollama drop-in, reassigned here)*

---

### Phase 5 — `deps.sh`
**Accomplishes:** every dependency in §8's manifest present on the machine,
installed by the platform's own package manager, pinned, and verified.

**How:** the apt/NodeSource/Docker/NVIDIA layers from §8, then the app layer:
venv + `pip install -r backend/requirements.txt`, `npm ci` in `frontend/`
(**not** `npm install` — the lockfile is the point), download and verify the
default Piper voice into `backend/voices/`. Add **`nvidia-container-toolkit`**
whenever the `gpu` modifier is active — the XTTS container declares a GPU device
reservation and cannot start without it, which today's dependency list omits
entirely. Ubuntu-first with apt; dnf/pacman/brew paths best-effort and documented
as such.

**Note on config loading, to be normalised here:** `Settings(env_file=".env")`
resolves relative to the *process* working directory, which is `backend/` — so
`backend/.env` is what pydantic would read, and it does not exist. Every value
actually reaches the app as an environment variable exported by `deploy.sh`
(`set -a; source .env`). The systemd units must follow the same contract via
`EnvironmentFile=`; a bare `uvicorn` launched by hand gets defaults only, silently.

**Model: Sonnet 5.** Mechanical but fiddly, and correctness is decided by testing
on real images rather than by judgment.

**Done when:** a clean `ubuntu:22.04` and `ubuntu:24.04` container reaches a
working venv, `node_modules`, a verified Piper voice, and a working `ffprobe`
from nothing but `deps.sh`.

**Estimate: 4–5 h**

---

### Phase 6 — AI provider setup
**Accomplishes:** the tenant's chosen AI lane — Bedrock **or** Ollama — is
configured, validated with real calls, and persisted where the app will actually
read it.

**How:**
- **Bedrock:** prompt for region and credentials, or detect an IAM instance role.
  Validate with **both** a real `converse` call **and** a real embedding call —
  Phase 0 exists because a `converse`-only check passes on a box that cannot
  embed. Write through to the `model_config` row, not only `.env`. Print the
  exact IAM policy needed, including `polly:SynthesizeSpeech`.
- **Ollama:** install Ollama, apply the Phase 2 loopback drop-in, pull the models
  with a live progress bar, choose VRAM-appropriate models and say so when
  downgrading. Warn loudly when a GPU exists but no driver does.
- **Both:** verify every model the router *resolves* is actually present — the
  name-drift defect in Phase 0 exists because the pull list and the resolve list
  diverged.

**Model: Sonnet 5.** The hard decisions (precedence, validation depth) are
settled in Phase 0 and here in the plan; what remains is careful implementation.

**Done when:** each of the three answers to Q2 produces a box that passes
verification checks 6, 7, 13 and 18 — or that says exactly what is missing.

**Estimate: 4–5 h**

---

### Phase 7 — Narration and presentation capability parity
**Accomplishes:** a fresh tenant can build a narrated slide deck and speak it —
the two capabilities most likely to be quietly lost in a port, because both
depend on things a clean box does not have.

**How:**
- **Piper (default, CPU, any host):** voice fetched and verified at install
  (§8 rule 2), `PIPER_AUTO_DOWNLOAD` off on `server-*` so a runtime fetch failure
  cannot surface mid-build, `ffmpeg`/`ffprobe` asserted present — durations come
  from `ffprobe` and drift desyncs narration from slides.
- **XTTS (optional, GPU):** compose `gpu` profile, loopback-bound (Phase 2),
  `nvidia-container-toolkit` installed (Phase 5), ~1.9 GB first-boot model
  download surfaced with progress and the 180 s `start_period` explained rather
  than looking like a hang. Non-commercial licence stated at the prompt.
- **Polly (optional, AWS):** IAM policy includes `polly:SynthesizeSpeech`;
  selecting it without that permission fails at *configuration* time with a clear
  message, not 40 minutes into a deck build.
- **The deck pipeline itself:** confirm the offline guarantee still holds on a
  tenant (system font stacks, no CDN — `deck_template.py` is already correct and
  `test_deck_export.py` already asserts zero failed requests); ship
  `backend/requirements-dev.txt` with `playwright` so that assertion actually
  runs. Today `test_deck_export.py:117` falls back to the system interpreter and
  prints "skipped" as a **pass** — on a clean box the only proof that decks play
  is a no-op.
- **Deck imagery (added 2026-07-30, phase 7b):** on by default and **must not
  be treated as a failure when it produces nothing**. `verify.sh` check 11
  asserts a deck builds, plays, and is offline-clean — it must *not* assert a
  photo count, because a tenant whose egress is restricted, or who set
  `lesson_images_enabled=false`, has a correct deck with zero images. The only
  imagery assertion worth making at install time is the negative one: a deck
  built with no network still renders and still plays.

- **Verification fixture:** the demo deck from Phase 10 is what check 11 builds.

**Model: Sonnet 5 for the wiring; Opus 5 for the engine-selection UX.** Which
narration engine a stranger should pick, and what the installer says when the
good one is unavailable, is a judgment call that shapes the product's voice —
literally. The rest is dependency plumbing.

**Done when:** a `--ai=bedrock` tenant with no GPU builds a complete narrated
deck — correct slide count, non-silent audio, plays offline, zero failed requests
— and a `gpu` tenant does the same through XTTS.

**Estimate: 4–6 h**

---

### Phase 8 — Exposure, TLS, and service lifecycle
**Accomplishes:** the box is reachable over HTTPS at the address the user chose,
survives reboots, and can change its mind later.

**How:**
- **Caddy in front of everything, single origin.** Frontend and API on one origin
  — not a preference: the media cookie is `SameSite=Lax` and path-scoped, so a
  split origin 401s every deck once media auth is on.
- **`server-domain`:** Caddy obtains and renews a Let's Encrypt certificate
  automatically. DNS pre-checked in Q1.
- **`server-ip`:** Caddy serves an internally-generated self-signed certificate,
  and the summary explains the browser warning in one sentence without apology.
- **The origin triple moves together** — `PUBLIC_API_BASE`, `FRONTEND_ORIGIN`,
  and `MEDIA_COOKIE_SECURE` have exactly one correct joint value per profile. Set
  them from one function; never by hand.
- **Frontend is built, not dev-served.** `deploy.sh` runs `npm run dev` on every
  native profile today; `adapter-node` is installed and the Dockerfile already
  does the right thing. `server-*` runs `npm run build` + `node build`. `local`
  may keep hot reload.
- **Backend and frontend bind `127.0.0.1` on `server-*`, inherited from Phase 2b**
  (reassigned 2026-08-09, §4.1 gate 2). It lands *here* for the same reason
  `ufw` did: the bind is only correct once Caddy is the thing in front of it.
  Concretely — `BIND_HOST` stops being the exposure switch (Caddy is), which
  also settles a live inconsistency found 2026-08-09: `deploy.sh`'s
  `cmd_frontend` starts loopback when `BIND_HOST` is unset (its default) while
  `cmd_up` — the path this box actually runs — always passes `--host`, so the
  same variable means different things down two code paths;
  `deploy.sh`'s `npm run dev -- --host` path disappears on `server-*`;
  `vite.config.ts`'s `server.host: true` stays as **`local`/development
  configuration only** and never reaches a `server-*` profile. Keep
  `allowedHosts: ['.ts.net']` on the dev path: it stops being an exposure
  decision and becomes what it should always have been, a Host-header allowance
  for a proxied origin. **Do not attempt this on the development host** — it was
  tried twice, 502'd the funnel both times, and there is no version of it that
  is meaningful there (§4.1 worked example 3). Its verification is the port scan
  below, on the Phase 3.5 target.
- **systemd units** for the whole stack, enabled at boot — including for `local`,
  where PID files in `/tmp` mean a reboot currently leaves PATH down with no way
  back but a terminal. `EnvironmentFile=/opt/aivu/.env`, running as the `aivu`
  user, logs to `/var/log/aivu/`.
- **`./manage.sh exposure`** re-runs Q1 and reconfigures Caddy, the origin triple,
  and the cookie flags together — the "admin can change this later" requirement,
  and the reason both `server-*` profiles are one code path.
- **`ufw` default-deny inbound, inherited from Phase 2c** (reassigned
  2026-08-02, §4.1). It lands *here* rather than in Phase 4 because the
  allow-list is coupled to Caddy: `22`/`80`/`443` is only the right answer once
  Caddy is the single public listener, and writing it before that is what made
  it wrong on the development host. Carries the comment recording that it does
  **not** cover Docker-published ports and that loopback binding is what does.
  **`ufw` is defence in depth here, never the control a service relies on** —
  the 2026-08-02 incident confirmed the design holds: Postgres stayed closed
  throughout `ufw` being disabled, because its protection is the bind.

**Model: Opus 5 for the reconfiguration model and origin/cookie coherence;
Sonnet 5 to implement.** Which settings must change together, and what happens to
live sessions and existing deck links when exposure changes, is exactly the kind
of coupling that is cheap to reason about now and expensive to discover from a
support thread.

**Done when:** a real VPS with a real domain serves PATH over HTTPS with an A
rating on the headers, survives `reboot`, and `./manage.sh exposure` switches
domain → IP → domain without manual file edits or a broken deck. **Plus, for
the inherited `ufw` half:** an off-box port scan of that VPS shows 22, 80, 443
and nothing else, with the `gpu` profile and Ollama both running — this is
§9 Phase 2's `server-*` criterion, finally runnable because a real target
exists (Phase 3.5). It was never runnable on the development host. **That scan
is also the acceptance test for the inherited 2b bind** — a frontend still
wildcard-bound behind Caddy shows up as an extra open port and fails it.

**Estimate: 8–10 h** *(+1 h for Phase 2c's `ufw`, reassigned 2026-08-02;
+1 h for Phase 2b's loopback binds, reassigned 2026-08-09)*

---

### Phase 9 — `verify.sh`, the definition of "working"
**Accomplishes:** the install proves itself, and the same suite runs in CI and
behind `./manage.sh health`.

**How:** each check prints an actionable fix on failure.

| # | Check | A failure means |
|---|---|---|
| 1 | Postgres accepts a connection | container down / port taken |
| 2 | Schema matches `SQLModel.metadata` (every table and column) | schema drift — *see note* |
| 3 | Backend `/api/ping` 200 | backend not up |
| 4 | Frontend serves HTML | node build failed |
| 5 | Admin login succeeds | bootstrap failed |
| 6 | Model router answers a real 5-token prompt | Ollama missing / Bedrock denied |
| 7 | Embeddings return a vector of the expected dimension | embed lane misconfigured |
| 8 | Narration synthesizes 2 s of **non-silent** audio via the *configured* engine | Piper voice missing / XTTS down / Polly denied |
| 9 | ffmpeg + ffprobe present | media pipeline will fail later |
| 10 | Disk headroom ≥ 2 GB | builds will fail mid-way |
| 11 | **A deck builds end to end** — spec → narration → mp3 → HTML, correct slide count, non-silent audio, offline playback, zero failed requests | the presentation pipeline is broken |
| 12 | **A document ingests and retrieves** — embed, store, query, get the chunk back | the Phase 0 embed-lane defect, or a dead vector store |
| 13 | **Resolved config matches what the user chose**, re-checked after forcing a `model_config` row write | the Phase 0 precedence defect |
| 14 | **Professor-lane throughput floor** (tok/s), not merely a 200 | Ollama silently running on CPU |
| 15 | **Registration is closed** and an unauthenticated request to a protected route 401s | Phase 1 regression |
| 16 | **From off-box: only 22/80/443 answer.** 5433, 8110, 8111, 8300, 11434 all refuse | the `ufw`-bypass trap; §6.3 regression |
| 17 | **Origin coherence** — API reachable from the served origin, cookie `Secure` matches scheme, one media hand-off round-trips | split-origin deck 401s |
| 18 | Every router-resolved model is present | model name drift |
| 19 | **SSRF fails closed** — ingesting `169.254.169.254`, `127.0.0.1`, a hostname resolving to either, and a public URL redirecting to either are all refused | S-1 regression; credential theft on IAM-role hosts. The assertions exist in `net_fetch.py`'s `__main__`; this lifts them into the suite |
| 20 | **`/api/health` leaks nothing anonymously** — no AWS account ID, ARN, region, internal URL or `local_mode` in the unauthenticated payload, while `ollama.models` survives and an admin token still returns everything; `/docs` absent on `server-*` | S-2 regression; provider-internals disclosure. The assertions exist in `backend/test_health_disclosure.py`; this lifts them into the suite |

*Note on check 2:* there is no Alembic and no version table — `migrations.py` is a
sequence of idempotent `ALTER`s run at startup that **swallow exceptions and
print warnings**. "Migrations at head" is therefore not a defined concept and
cannot be checked. A schema assertion is what is actually implementable. Adopting
Alembic is recommended before the `update` path in Phase 11 makes a guarantee it
cannot keep — tracked in §13.

Checks 6, 7, 8, 11 and 12 are the difference between "the web page loads" and
"PATH can teach." Checks 15–17, 19 and 20 are the difference between running and
running safely in public.

**Model: Opus 5 for the check set and the failure messages; Sonnet 5 to
implement.** This table *is* the definition of a working PATH, and the failure
messages are what a stranger reads at their worst moment. Both are judgment.

**Done when:** each check has been seen to fail for its real cause and print a
fix that resolves it.

**Estimate: 5–6 h**

---

### Phase 10 — Seed content and first-run experience
**Accomplishes:** the first thing a new owner sees is PATH working, not an empty
database.

**How:** Q5 / `--with-demo` installs one small curriculum with a handful of
sources, two or three lessons, and **one pre-built narrated deck** — so within a
minute of install the owner can click something and hear PATH teach. Doubles as
the fixture for verification check 11. Onboarding is already built (new users are
routed through conversational profile-building), so this seeds the shelf, not the
flow.

**Model: Opus 5 for what the demo curriculum should teach; Sonnet 5 to build the
seeding.** The demo is a product decision — it is the argument for PATH, made in
sixty seconds, to someone who just spent ten minutes installing it.

**Done when:** a `--with-demo` install lands on a populated Learn screen with a
playable narrated deck, and the same seed is what CI builds check 11 against.

**Estimate: 4–6 h**

---

### Phase 11 — Backup, update, uninstall
**Accomplishes:** the tenant's data survives, and the lifecycle commands are safe.

**How:**
- **Backup:** `./manage.sh backup` → `pg_dump -Fc` + tars of `backend/media/`,
  `backend/uploads/`, `backend/lancedb/`, with a `meta.json` recording checksums,
  PATH version, and the active embed space `(provider, model, dim)` — LanceDB is
  keyed on that triple, so a restore that loses it silently returns empty
  retrievals. Weekly systemd timer into `/var/backups/aivu/`, configurable
  retention. The `Backup` model already exists (`models.py:237`) with no routes;
  this gives it meaning.
- **Restore:** `./manage.sh restore <bundle>`, refusing to run against a
  populated database without an explicit confirmation.
- **Update:** `bash install.sh` on an existing install — detect, `git pull`,
  reinstall changed deps, run migrations, restart, re-verify. Never touches
  `.env`, the database, or the three ★ data paths. **Takes a backup first.**
- **Uninstall:** `--uninstall` stops services and removes containers, units and
  the venv, and **asks separately** before deleting the database volume and the ★
  paths — those are the user's curricula and generated presentations. Prints what
  it will delete and requires typing `DELETE`.

**Model: Sonnet 5.** Well-specified once the bundle format is stated, which it is.

**Done when:** a backup taken on one box restores onto a fresh box and passes the
full verification suite including checks 11 and 12.

**Estimate: 3–4 h**

---

### Phase 12 — Documentation and repo hygiene
**Accomplishes:** a stranger succeeds without reading source, knows what to do
when something breaks, and never sees the developer's laptop.

**How:** rewrite `README.md` around the four-command quick-start (it currently
opens with `cd /home/nick/dev/lucent/idea/PATH` and a stale claim that Compose v2
is unavailable — this box runs v29.1.3). Add `INSTALL.md` (per-platform,
long-form), `TROUBLESHOOTING.md`, `UPGRADING.md`, and **`SECURITY.md`** covering
§6 in full: the exposed-service inventory, the standing loopback rule, the IAM
policy including `polly:SynthesizeSpeech`, budget alarms, and the deferred items
in §13. Add a `LICENSE` — there is none. Remove the git-tracked Lucent residue a
stranger should never see: `.lucentrc`, `CLAUDE.md`, `fix-login.sh`,
`verify_phase{2,3,4,5}.py`, `MIGRATION_TEST_ACTIONS.md`, `build_debug.py`, and the
dangling references to `idea/PORTS.md` and `idea/project-health.sh`, which do not
ship in this repo. Fix the stale README claim that the first UI registration
becomes admin — `bootstrap_admin()` (`main.py:30`) always wins that race, so the
behaviour does not exist. Record a real install with asciinema.

**Model: Opus 5 for the README narrative and `SECURITY.md`; Haiku 4.5 for the
troubleshooting table.** The first five minutes of the README decide whether
anyone reaches minute six, and a security document that is vague is worse than
none. The troubleshooting table is high-volume pattern-filling from errors Phase
4's taxonomy already enumerates — exactly Haiku's shape.

**Estimate: 5–6 h**

---

### Phase 13 — CI
**Accomplishes:** keeps every phase above honest, forever.

**How:** `.github/workflows/install.yml` — clean-container installs on
`ubuntu-22.04` and `ubuntu-24.04`, running the **full** verification suite:

- `--yes --ai=none --exposure=local` — plumbing
- `--yes --ai=ollama` with one tiny model — proves routing, not quality
- `--yes --ai=bedrock`, gated on repository credentials — proves the real path
- Playwright installed (`requirements-dev.txt` + `playwright install --with-deps
  chromium`) so check 11 actually **runs**
- A **network-posture job**: bring the stack up, then assert check 16 from a
  second container on the same network — the only way §6.3 stays true
- macOS best-effort, non-blocking

The previous plan ran CI as `--ai=none` only, which would have passed green
across every Phase 0 defect. That is the gap this phase closes.

**Model: Sonnet 5.** Well-specified once the suite exists.

**Estimate: 5–6 h**

---

## 10. Risks

| Risk | Mitigation |
|---|---|
| ~~**SSRF → cloud credential theft on IAM-role hosts**~~ | ✅ **Closed 2026-07-30.** `net_fetch.py` guards every user-supplied fetch — scheme, address, redirect and peer-address layers; check 19 keeps it closed |
| **A public PATH is a metered AI endpoint** | Phase 1 in full: closed registration, invites, rate limits, per-user budgets. Nothing ships before it |
| **Three unauthenticated services published on all interfaces** | Phase 2's inventory + loopback bindings; check 16 asserts it from off-box |
| **Docker publishing bypasses `ufw`** | Loopback binding is the control, `ufw` is defence in depth; both, plus a comment in each file saying which is which |
| **DNS not pointed before install** | Q1 checks the A record before Caddy attempts a challenge, and says so plainly |
| **Self-signed cert looks broken to users** | Stated in one plain sentence at the prompt and in the summary; `./manage.sh exposure` upgrades to a real domain any time |
| **Owner locked out** (no email, no backup codes) | Root-shell recovery commands (§6.5, shipped `97247a1`); the backup-code stub was **removed** rather than implemented (`7cb78e5`) and the failed-MFA response now names the admin contact, so a locked-out user is told the real route instead of trusting a fake one |
| **Bedrock bill surprise** | Indicative costs at install, budget-alarm guidance in `INSTALL.md`, per-user request budgets |
| **Ollama silently on CPU** | Driver detected separately from hardware; check 14 asserts a throughput floor |
| **Runtime artifact fetch fails mid-use** (Piper voice, XTTS model) | Fetched and verified at install; auto-download off on `server-*`; §8 rule 2 |
| **Unpinned dependency resolution drifts** | `npm ci`, pinned PyPI, tag-pinned images; §8 rule 1 |
| **Deck imagery reaches third-party hosts at build time** | Every call goes through `net_fetch` — the one guarded outbound path. `fetch_binary` re-uses the full SSRF check set (scheme, resolved address, post-redirect re-validation, peer address) and adds a content-type **allowlist** and a 12 MB cap, because the bytes are handed to an image decoder. Egress is to `api.openverse.org` plus the CDNs it names; a tenant that blocks it loses photographs, not decks |
| **Openverse outage or rate limit mid-build** | Non-fatal by construction (§8 rule 2 carve-out). The build logs, drops the image, and renders the text layout. No retry storm: one search and at most `lesson_image_candidates` (8) fetches per slide, then it moves on |
| **A licensed photo ships without its credit** | `license_type=commercial,modification` server-side, and the credit line is generated per image by `lesson_imagery.short_credit` and rendered by the template — never hand-typed, so a deck cannot ship an uncredited CC-BY image. CC0/PDM are correctly treated as dedications rather than attributions |
| **One photo repeated across a deck** | Distinctness enforced twice: the planner rejects duplicate queries, and `resolve_deck_images` skips a URL — or a title+creator signature, which catches the same photo at another size — already used in that deck. Asserted in `test_deck_render.py` |
| **Vision vetting assumed to exist** | The shared provider Protocol is text-only, so vetting runs **only** when the professor lane is Ollama and is skipped with a log line otherwise. Deterministic filters (width, aspect, licence) and Openverse's own ranking are what carry a Bedrock tenant |
| **Imagery inflates storage past quota** | `EST_MB_PER_DECK` raised 6 → 8 MB; `storage_quota_mb` default raised 1024 → 8192 (§12). The pre-build check still refuses before any GPU work |
| **Distro sprawl** | Ubuntu 22.04/24.04 tested in CI; everything else documented as "manual deps, then `./setup`" rather than pretended-supported |
| **Ollama model pull is ~20 GB** | Size and live progress shown before starting; smaller models offered on low VRAM; `--skip-models` |
| **Docker permission denied until re-login** | Detected explicitly, handled with `newgrp`/`sg`, clear message when a logout is genuinely needed |
| **Partial install leaves a broken state** | Every step idempotent; `install.state.json` resumes; update takes a backup first |
| **XTTS-v2 licence is non-commercial** | Stated at the prompt and in `INSTALL.md`; Piper (default) has no such restriction |
| **A "successful" install that cannot teach** | Checks 6, 7, 8, 11, 12 fail the install rather than reporting success |

---

## 11. Repository layout to add

```
install.sh                      # the one entry point
scripts/install/
  preflight.sh                  # OS/GPU/driver/disk/RAM/socket detection, guards
  deps.sh                       # per-distro packages, NodeSource, nvidia toolkit
  ai_bedrock.sh                 # credentials + live converse AND embed validation
  ai_ollama.sh                  # install + loopback drop-in + VRAM-aware pull
  narration.sh                  # piper voice fetch/verify, xtts profile, polly IAM
  env.sh                        # secret generation, .env authoring, model_config write-through
  lockdown.sh                   # service bindings, ufw, systemd drop-ins  (Phase 2)
  exposure.sh                   # Caddy config, cert strategy, origin triple
  systemd.sh                    # units for backend, frontend, caddy, backup timer
  verify.sh                     # the 20 checks — also used by CI and manage.sh
  seed.sh                       # --with-demo curriculum
  backup.sh / restore.sh
  uninstall.sh
backend/app/net_fetch.py        # DONE — shared SSRF guard, moved out of research.py
docker/
  xtts/                         # DONE (Phase 7 of LESSON_MEDIA_PLAN)
  caddy/Caddyfile.template
backend/requirements-dev.txt    # playwright, for CI check 11
.github/workflows/install.yml   # matrix + real provider jobs + network-posture job
docs/
  INSTALL.md · TROUBLESHOOTING.md · UPGRADING.md · SECURITY.md
LICENSE
```

---

## 12. Decisions taken

Settled 2026-07-29/30; recorded so they are not relitigated:

1. **Topology** — one PATH instance per Linux instance. `--app-dir` chooses a
   location, not a second tenant; Phase 3 guards against accidental
   double-install.
2. **Exposure** — domain + Let's Encrypt, or IP + self-signed, chosen at install
   and changeable later by the admin. Cloudflare Tunnel not pursued.
3. **Registration** — closed, with admin-generated invites.
4. **AI** — BYO AWS Bedrock credentials as the recommended path; the Ollama lane
   remains fully supported everywhere, including CI.
5. **Account recovery** — administrative CLI only in v1; no SMTP. Explicitly an
   interim answer.
6. **Install directory** — `/opt/aivu`. PATH is an application, not a web root.
7. **Postgres** — stays in Docker. Native Postgres only if users ask.
8. **Service exposure** — exactly one public listener (Caddy). Every other
   service binds loopback; new services inherit the rule by default (§6.3).
9. **Origin/Referer headers are not access control** — they are CSRF defence on
   cookie routes only. Network reachability is the control (§6.3).
10. **The install requires internet.** Air-gapped is out of scope; §8 is the
    mirror manifest for anyone who wants to build it.
11. **Deck imagery is ON by default** (`lesson_images_enabled=True`), and one
    setting turns it off for a locked-down tenant. Chosen over opt-in because a
    deck of text slides is the failure this feature exists to fix, and opt-in
    defaults mean most tenants never see the benefit. Safe to default on *only*
    because every failure path degrades to the previous behaviour rather than
    failing the build — see the §8 rule 2 carve-out. **This is the product's
    only build-time network dependency**; nothing else fetches after install.
12. **Vision vetting is Ollama-only.** Routing it through the model router
    would mean changing the shared `LLMProvider` Protocol (today
    `messages: list[dict[str, str]]` — text only) *and* adding Bedrock Converse
    image blocks: new surface in the critical path of a product about to be
    installed on strangers' machines, for a quality nicety. Hosted lanes use the
    deterministic filters instead, and say so in the log.
13. **`storage_quota_mb` default raised 1024 → 8192**, resolving the open
    question left in LESSON_MEDIA_PLAN §13.2. One 40-lesson curriculum is
    ~400 MB of narration plus ~120 MB of imagery and approaches 1 GB with video;
    the old default was filled by a single curriculum. Existing users keep their
    current value — this changes the default for new rows only.
14. **Pillow is now a direct, pinned dependency** (`Pillow==12.2.0`). It was
    previously present only as a transitive extra of `qrcode[pil]`; the deck
    builder imports it directly, and an undeclared edge like that is precisely
    what breaks an install when an unrelated package changes its extras.

## 13. Deferred, and honestly labelled

Not in scope for this plan; each is a real gap with a known shape.

- **Self-service password reset** — needs SMTP. The upgrade path to §6.5.
- **JWT revocation and refresh tokens** — today a leaked token is valid for its
  full lifetime and logout is client-side only.
- **Alembic migrations** — required before the `update` path can honestly promise
  a safe schema upgrade across versions (Phase 9, note on check 2).
- **Prebuilt images on GHCR** — would let the server profile skip building.
  Sensible once Phase 13 CI exists to build them.
- **`--offline-bundle`** — a tarball of everything in §8 for air-gapped installs.
- **Bundled small default model** so the Ollama path works in five minutes rather
  than thirty, with the 27B as an upgrade.
- **Per-tenant object storage** for media, if a tenant's decks outgrow one disk.
- **ComfyUI image generation (`:8112`)** — a product Phase 1 feature. When it
  lands it binds loopback and sits behind PATH's auth, per §6.3.

---

## 14. Phase table — purpose, method, model, progress

The working checklist. **Build top to bottom**; the dependencies are real.

> 🚫 **Phases 2c, 4, 5, 8 and 11 are machine-global (§4.1).** They create system
> users, write outside the repo, install packages, bind 80/443, configure the
> firewall and systemd, and — in Phase 11's case — delete things. **None of them
> may be executed against the development host, at any point, even "just to
> see if it works."** They are authored here and run against a disposable
> target: a throwaway container, a VM, or a real fresh cloud instance. This is
> not a caution, it is a constraint: on 2026-08-02 two much smaller
> machine-global changes took down unrelated services on this box within
> minutes of each other.

| ☐ | Phase | Purpose — what it accomplishes | How — approach and key deliverables | Best-suited model, and why | Est. |
|---|---|---|---|---|---|
| ◐ | **0 · Code fixes** | A freshly installed tenant can do what PATH claims. Four defects mean a Bedrock tenant can chat but cannot ingest, embed, or retrieve anything | ✅ wired `bedrock_provider_embed` through config/env/router (**done 2026-08-02**, commit `3389b69`) · ◐ fixed `ModelConfig` provider-column precedence, nullable + value-conditional backfill (**part a done 2026-08-02**, commit `21832ba`; part b — installer writes the row — blocked on Phase 4) · ✅ fixed the invalid short-alias Bedrock fast-model default across all four sources (**done 2026-08-02**, commit `d0af0dd`) · ◐ reconciled the Ollama fast-model name across five sources (**done 2026-08-02**, commit `9837a92`; the verify.sh assertion half is blocked on Phase 9) | **Sonnet 5** — four precisely located defects with the fix already stated; the precedence contract is decided in this plan, not in the code | 3–4 h |
| ◐ | **1 · Application security** | The PATH application is safe to expose. Closes an SSRF credential-theft path, an unauthenticated disclosure endpoint, open registration, and the total absence of rate limiting | ✅ `net_fetch.py` guards every user-supplied fetch — scheme, address, redirect and peer-address layers (**S-1, done 2026-07-30**) · ✅ `/api/health` redacts provider internals from anonymous callers via `optional_admin` (**S-2, done 2026-07-30**) · ✅ invite-only registration — `ALLOW_OPEN_REGISTRATION=false` default, single-use expiring tokens, Admin UI + `./manage.sh invite create` (**done 2026-08-01**, commit `afdcf86`) · ✅ per-IP/per-account login lockout + per-user AI budgets on all 14 Bedrock/Ollama endpoints (**done 2026-08-01**, commit `537ed33`) · ✅ admin recovery CLI — `./manage.sh user reset-password\|clear-mfa\|list\|disable\|delete` (**done 2026-08-02**, commit `97247a1`) · ✅ MFA backup-code stub resolved by **removing** the field — recovery stays administrative, failed-MFA response names the admin contact (**done 2026-08-02**, commit `7cb78e5`) · ✅ security-headers middleware — HSTS/CSP/X-Frame-Options/X-Content-Type-Options/Referrer-Policy on every response, sent unconditionally rather than profile-gated (**done 2026-08-02**, commit `efd06e0`) · ✅ shortened the JWT default from 7 days to 48h, with the no-refresh-token/no-revocation gap documented next to the setting (**done 2026-08-02**, commit `1575b97`) · kill public `/docs` on `server-*` (S-2 remainder, needs the profile) · gate `/media` fully (needs the profile) | **Opus 5** design, **Sonnet 5** build — threat model, invite lifecycle, lockout curve and the backup-code call are decisions where a plausible wrong answer survives review and resurfaces as an incident. The FastAPI work behind them is routine | 10–14 h |
| ☑ | **2 · Service-surface lockdown** *(closed for this host 2026-08-09 — everything still open in it is target-only work living in Phases 4/8)* | All six listening services are either authenticated behind TLS or unreachable off-box. Makes §6.3's inventory true and keeps it true — **on a deployment target, not on the development host (§4.1)** | ✅ **inventory + rule done 2026-08-02**: §6.3.1 alpha topology with measured evidence, **S-5** (re-scoped 2026-08-02 as evidence about the codebase's defaults, not a live to-do list for this box), **S-6** (dev server on the public funnel, accepted with a review trigger), escape-clause note · ✅ **2a (PATH-scoped) done 2026-08-02**, commit `ec21ea5`: Postgres → `127.0.0.1:5433` + password rotated via `ALTER ROLE` · `path_pgdata` volume-name divergence fixed (pinned `name:`) · `SECURITY.md` · `docker-compose.yml`'s `xtts` service → `127.0.0.1:8300` (**S-3**, does **not** close the live defect — that process is `idea/XTTS`'s, out of scope) · 🚫 **2b reassigned to Phase 8 (2026-08-09):** frontend/backend → loopback passed §4.1's blast-radius gate and was applied on that basis; it 502'd the funnel and fails the **new applicability gate** — the bind is only correct behind a Caddy this box does not have, and both candidate local workarounds were withdrawn as work no tenant install can use. Frontend stays wildcard-bound here as development config; the bind ships in Phase 8, verified by its off-box port scan · 🚫 **2c reassigned to Phases 4/8:** Ollama drop-in (**S-4**) and `ufw` default-deny are **machine-global** — both were applied live 2026-08-02, both broke unrelated services, both reverted; they ship in `install.sh` and are verified on a disposable target, never here | **Opus 5** inventory + rule *(done)*, **Sonnet 5** edits — deciding what may listen where, and writing the rule so future services (ComfyUI `:8112`) inherit it, was the judgment; the bindings themselves are one-liners | 4–5 h *(closed ~3–4 h; 2b→8, 2c→4/8)* |
| ☑ | **3 · `preflight.sh`** *(done 2026-08-09)* | Knows the machine before touching it; refuses early instead of failing at 80% | ✅ Distro/arch/WSL/RAM/disk/CPU detection · GPU **hardware vs driver vs container runtime** as three separate facts · full listening-socket enumeration · existing-install detection → update mode · single-instance guard on a stray `path-db` · hard Python 3.11–3.12 gate · disk/RAM floors (**done 2026-08-09**, commit `13a252a`) | **Sonnet 5** — pure detection, no side effects, unit-testable against recorded fixtures | 3–4 h *(actual: ~3 h)* |
| ☐ | **3.5 · Disposable verification target** | A place where the machine-global phases can actually be run. **This is the gate in front of the whole second half of the plan** — until it exists, Phases 4, 5, 8 and 11 can be written but not verified, because §4.1 forbids running them against the development host | Provision script for a fresh Ubuntu **VM** (22.04 *and* 24.04 — Phase 3 gates Python 3.11–3.12 and they differ), not a container: the install writes systemd units, runs `ufw` and manages Docker, so systemd-in-Docker is a poor stand-in for exactly what needs testing · **a reset path cheaper than thinking about it** (snapshot/restore or destroy-recreate) because Phase 4's idempotence/resume story can only be tested against a repeatedly-clean box · teardown that actually terminates + a way to list what's running · `TESTING.md` | **Sonnet 5** — mechanical provisioning against a well-understood API; the one judgment call (VM over container) is already made in §9 | 2–3 h |
| ☐ | **4 · `install.sh` spine** | The customer experience everything else plugs into. This is the product | Five questions from §5 · idempotent step runner with **retry/skip/abort** and skipped steps re-reported · `install.state.json` for resumable re-runs · `aivu` service user + §7 directory tree · `newgrp`/`sg` docker-group handling · closing summary with URL, login, features, disk, indicative cost | **Opus 5** flow/wording/failure taxonomy, **Sonnet 5** build — the wording a stranger reads once, and what the script says when something breaks, *is* the difference between world-class and frustrating; every later phase inherits the taxonomy; S-4's `app`-profile question is an Opus call too | 7–8 h *(+1 h, Phase 2c's Ollama drop-in)* |
| ☐ | **5 · `deps.sh`** | Every dependency in §8's manifest present, pinned, and verified — installed by the platform's own package manager | apt + NodeSource + Docker + NVIDIA layers · venv & pinned `pip install` · `npm ci` (never `npm install`) · Piper voice fetched and verified at install · `nvidia-container-toolkit` on the `gpu` profile · normalise the `.env` loading contract for systemd | **Sonnet 5** — mechanical but fiddly; correctness is decided by testing on real images, not by judgment | 4–5 h |
| ☐ | **6 · AI provider setup** | The chosen lane — Bedrock **or** Ollama — is configured, validated with real calls, and persisted where the app actually reads it | Bedrock: region/creds or IAM role, validated with a real `converse` **and** a real embedding call, written through to `model_config`, IAM policy printed · Ollama: install, loopback drop-in, VRAM-aware pull with progress · both: assert every router-*resolved* model was actually pulled | **Sonnet 5** — the hard calls (precedence, validation depth) are settled in Phase 0 and in this plan; what remains is careful implementation | 4–5 h |
| ☐ | **7 · Narration + presentations** | The two capabilities most likely to be quietly lost in a port both work on a clean box: build a narrated deck, and speak it | Piper voice pre-fetched, auto-download off on `server-*`, `ffmpeg`/`ffprobe` asserted · XTTS `gpu` profile loopback-bound with its 1.9 GB first boot explained · Polly IAM validated at config time, not mid-build · confirm the deck's offline guarantee · ship `requirements-dev.txt` so the Playwright proof stops silently skipping | **Sonnet 5** wiring, **Opus 5** engine-selection UX — which engine a stranger should pick, and what the installer says when the good one is unavailable, literally shapes the product's voice; the rest is plumbing | 4–6 h |
| ☑ | **7b · Deck imagery** | Generated lesson decks carry distinct CC-licensed photographs instead of reading as walls of text — the same visual standard as a hand-authored deck | `lesson_imagery.py` (Openverse, licence-filtered) · `net_fetch.fetch_binary` extends the ONE trust boundary with a content-type allowlist + 12 MB cap · deterministic width/aspect gate, Ollama-only vision gate · duotone + freeze + `credits.json` · over-planned density (share × 1.5) so normal resolution failures still land ~40% · `Pillow` pinned direct · **§8 rule-2 carve-out: the product's only build-time fetch, and every failure is non-fatal** | **Opus 5** — the dependency/fragility call against a clean-install product, the rule-2 carve-out, and the density model are exactly the decisions that are expensive to unwind; wiring was mechanical after | 4–5 h *(done 2026-07-30)* |
| ☐ | **8 · Exposure, TLS, lifecycle** | Reachable over HTTPS at the chosen address, survives reboots, and can change its mind later | Caddy single origin (mandatory — a split origin 401s every deck) · Let's Encrypt or self-signed per profile · origin triple set from one function · `npm run build` + `node build` on `server-*` · systemd units as the `aivu` user with logs in `/var/log/aivu` · `./manage.sh exposure` reconfigures cert + origins + cookies together · **inherits Phase 2b (2026-08-09): backend/frontend bind `127.0.0.1` on `server-*`, `BIND_HOST` stops being the exposure switch, `server.host: true` confined to the `local` profile** — the bind lands here because it is only correct once Caddy is in front of it, and the off-box port scan is what proves it | **Opus 5** reconfiguration model, **Sonnet 5** build — which settings must move together, and what happens to live sessions and existing deck links when exposure changes, is coupling that is cheap now and expensive to find in a support thread | 8–10 h *(+1 h Phase 2c's `ufw`, +1 h Phase 2b's binds)* |
| ☐ | **9 · `verify.sh`** | The install proves itself. 20 checks, each with an actionable fix; the same suite runs in CI and `./manage.sh health` | Checks 1–10 plumbing and models · 11 deck end-to-end · 12 ingest+retrieve · 13 config precedence · 14 throughput floor · 15 registration closed · 16 **off-box port scan** · 17 origin coherence · 18 model presence · 19 SSRF fails closed · 20 health/docs gated. Check 2 redefined as a schema assertion (no Alembic exists) | **Opus 5** check set + failure messages, **Sonnet 5** build — this table *is* the definition of a working PATH, and the messages are what a stranger reads at their worst moment. Both are judgment | 5–6 h |
| ☐ | **10 · Seed content** | The first thing a new owner sees is PATH teaching, not an empty database | `--with-demo`: one short curriculum, a few sources, two or three lessons, one **pre-built narrated deck** playable within a minute — and the fixture check 11 builds against | **Opus 5** what the demo should teach, **Sonnet 5** seeding — the demo is the argument for PATH, made in sixty seconds, to someone who just spent ten minutes installing it | 4–6 h |
| ☐ | **11 · Backup / update / uninstall** | The tenant's data survives, and the lifecycle commands are safe to run | `pg_dump -Fc` + tars of the three ★ data paths, with `meta.json` recording the embed space `(provider, model, dim)` · weekly systemd timer · restore refuses a populated DB without confirmation · update backs up first and never touches data · uninstall asks separately before deleting data and requires typing `DELETE` | **Sonnet 5** — well-specified once the bundle format is stated, which it is | 3–4 h |
| ☐ | **12 · Docs + repo hygiene** | A stranger succeeds without reading source, knows what to do when it breaks, and never sees the developer's laptop | README rewritten around the four-command quick-start · `INSTALL.md`, `TROUBLESHOOTING.md`, `UPGRADING.md`, **`SECURITY.md`** (§6 in full incl. the service inventory and IAM policy) · add `LICENSE` · delete the tracked Lucent residue · fix the stale "first registration becomes admin" claim · asciinema recording | **Opus 5** README narrative + `SECURITY.md`, **Haiku 4.5** troubleshooting table — the first five minutes of the README decide whether anyone reaches minute six, and a vague security doc is worse than none; the troubleshooting table is high-volume pattern-filling from Phase 4's taxonomy | 5–6 h |
| ☐ | **13 · CI** | Keeps every phase above honest, forever | Clean-container installs on 22.04 + 24.04 · `--ai=none`, `--ai=ollama` (tiny model), and credential-gated `--ai=bedrock` jobs · Playwright installed so check 11 actually runs · a **network-posture job** asserting check 16 from a second container · macOS best-effort, non-blocking | **Sonnet 5** — well-specified once the verification suite exists | 5–6 h |

Legend: ☐ not started · ◐ in progress · ☑ complete · ⛔ blocked (reason stated in
the phase section). Inside a row, a delivered item is prefixed ✅.

**Total ≈ 70–91 h. Delivered ≈ 19–26 h. Remaining ≈ 51–65 h — roughly 28%
complete.** *(Recomputed 2026-08-09: Phase 3 closed at its estimated 3–4 h,
no deviation, so the total is unchanged and the hours move delivered-ward
straight across both bounds.)*

*(Prior note, 2026-08-02: "≈ 43–62 h remaining" was both stale and — once
Phase 2c was reassigned without its hours following it — internally
inconsistent. Three corrections: Phase 3.5 added (2–3 h, new work that did not
exist before §4.1); Phase 4 +1 h and Phase 8 +1 h absorbing Phase 2c's Ollama
drop-in and `ufw` respectively. The remaining total went **up**, not down,
which is the honest direction when a session's main output is discovering that
some work was mis-scoped.)*

*(Re-checked 2026-08-09 when Phase 2 closed and 2b moved to Phase 8. **The
totals are unchanged — deliberately, and the arithmetic was done rather than
assumed:** Phase 2 4–5 h → 3–4 h actual, Phase 8 7–9 h → 8–10 h, so 2b's hour
followed the work instead of evaporating. That is the specific bookkeeping error
the 2026-08-02 row above had to correct for Phase 2c; it was not repeated. **No
hours were delivered this session** — the output was a plan correction, and
counting a reclassification as progress is exactly the rounding-up §15.3
forbids. What did change is the shape of the remainder: two of fifteen phases
are now closed (7b, 2), and everything still open in Phase 2 is target-only work
that Phases 4 and 8 already carry.)*

**Read the 23% with three caveats, because hours are a poor proxy here.**
First, **nothing has been validated on a real target** — every phase's product
acceptance criterion is unrun, so by "confidence a stranger's install works" the
figure is nearer zero than 23%. Second, **~21–26 h of what remains is currently
unverifiable rather than merely undone**: Phases 4, 5, 8 and 11 are
machine-global and cannot be run until Phase 3.5 exists. Third, **the delivered
20% is the judgment-heavy end** — threat modelling, the precedence contract, the
exposure model. What remains is mostly scripted build work, which is more
mechanical per hour but is historically where install projects lose time,
because it meets real distros and real hardware for the first time.

Phases 0 and 1 are both now delivered as far as
they can go before Phase 4 (`install.sh`) and Phase 9 (`verify.sh`) exist.
Phase 1: eight of ten items fully done (S-1, S-2's health half, invite-only
registration, login lockout + AI budgets, admin recovery CLI, the backup-code
call, security headers, the JWT default) — the remaining two (`/docs` off on
`server-*`, full `/media` gating) both need the Phase 0/4 install profile.
Phase 0: all four items landed their code-level fix, with two small,
explicitly-tracked remainders that need phases that don't exist yet — item 2's
"installer writes the row" half (Phase 4) and item 4's verify.sh assertion
(Phase 9). Phase 0's phase-level **Done when** (a no-Ollama-at-all box working
end to end on Bedrock) has not been independently re-verified end to end this
session — the four code fixes were each proven independently, not chained
together as one integration run. Every other phase is untouched.

**Recommended release cut: all of it except Phase 10.** This is a public,
internet-reachable deployment holding other people's coursework on their own AWS
spend — Phases 1, 2, 8, 9, 11 and 13 are not polish. Phase 10 is the one
genuinely deferrable item, and it should follow immediately because it is what
makes the first sixty seconds land.

**Sequencing notes.** Phase 1's SSRF fix (S-1) and health-disclosure fix (S-2)
shipped first and independently on 2026-07-30 — both were live defects on this
instance, not only future-tenant ones. Nothing else in §6.2 is in that category:
S-3 and S-4 are exposure defects that only bite once the box is public, so they
belong in Phase 2 where the binding and firewall work lives. Phase 1's next item
is **closing registration**, since an internet-reachable instance with open
signup hands an attacker an authenticated session to attack from — which is the
precondition every remaining app-layer finding assumes. Phase 13 can start once
Phase 4 exists.
Phase 12 can draft against Phase 4's taxonomy. Everything else is sequential.

**2026-08-02 addendum — the fork this creates.** As of this date, Phases 0 and
1 have each landed everything not itself gated on a phase that doesn't exist
yet (Phase 0 item 2's installer half needs Phase 4; Phase 1's `/docs`/`/media`
items need the Phase 0/4 install profile; Phase 0 item 4's verify.sh half
needs Phase 9) — neither phase can reach ☑ without Phase 4 (and, for one
sliver, Phase 9) existing first. Strict ascending order (§15.4) says Phase 2 is
next; but Phase 2's own model split opens with an Opus-led inventory/rule step,
not a mechanical Sonnet fix, so it isn't a same-shape continuation of the
Sonnet-only work that just closed out Phase 0. Two paths were on the table:
(a) proceed into Phase 2 as ascending order dictates, or (b) pull Phase 4
forward given two phases are now stacked up waiting on it.

**Decided: (a), Phase 2 — and not merely because ascending order says so.**
`ss -tlnp` against this actual running instance (not a hypothetical future
tenant) on 2026-08-02 showed Postgres (`5433`), XTTS (`8300`), Ollama
(`11434`) and the frontend (`8111`) all bound to `0.0.0.0`/`*` — only the
backend (`8110`) is loopback-only. Ollama and XTTS are exactly S-3 and S-4,
the two defects Phase 2 exists to close, and this instance is independently
known to be reachable over the internet via a Tailscale funnel
(`https://bld2.taild1bb43.ts.net:8443/`, per the 2026-08-02 security-headers
changelog row). That makes S-3/S-4 **live defects on this instance today**,
not only future-tenant concerns — the identical justification §15.4 already
accepted for pulling S-1/S-2 ahead of their phase. Phase 4 (`install.sh`)
fixes nothing about this box; it only benefits a future tenant's install.
Given a live, currently-exploitable exposure and a plan precedent that already
sanctions pulling such defects forward, Phase 2 is the stronger pick, not just
the order-preserving one. Phase 4 is not abandoned — Phase 0 item 2(b) and
Phase 1's remaining two items still need it — just not started next.

**2026-08-02, second addendum — the alpha-access constraint, and what measuring
it changed.** The owner stated that this instance is in **alpha testing** and
must stay reachable at `https://bld2.taild1bb43.ts.net:8443/`, and asked that the
plan preserve that flexibility. The apparent conflict was real on its face:
Phase 2 binds the frontend to loopback, Caddy does not arrive until Phase 8, and
the instance is a WSL2 VM behind a Windows host. The briefing given before the
measurement claimed the funnel required a wildcard bind and offered three ways to
weaken Phase 2 for alpha. **All three were unnecessary and the premise was
wrong.** `tailscale serve status` on the Windows host shows the funnel targets
`http://localhost:8111`, and a two-listener experiment showed WSL2's localhost
relay reaching a `127.0.0.1`-bound server from Windows (marker file confirmed the
response came from WSL). Loopback binding is therefore **transparent** to alpha
access. §6.3.1 carries the topology and the evidence.

Two consequences. First, **no weakening of Phase 2 was adopted** — no
`alpha` exemption, no deferred frontend binding, no Caddy pulled forward. The
plan is stronger than before rather than looser, which is the opposite of what
the request appeared to require and is worth stating plainly so nobody
"restores" a concession that was never made. Second, the same session's probes
from the Windows node upgraded S-3/S-4 from *future-tenant exposure* to
**measured, live, off-box reachability across the whole tailnet — including
PostgreSQL on the default `aivu`/`aivu` credentials**, recorded as **S-5**. The
argument for Phase 2 over Phase 4 is now evidential rather than inferential.
Phase 2's own criterion was rewritten to something runnable on this box today
(the four tailnet probes must stop answering, *and* the funnel must still serve
PATH), because `nmap`-from-another-host against a `server-domain` box tests a
configuration that will not exist until Phase 8. **S-6** — the funnel publishes
a Vite *dev* server to the public internet — was recorded as an accepted alpha
trade-off with a review trigger, explicitly **not** closed by Phase 2.

**Changelog.**

| Date | Change |
|---|---|
| 2026-07-30 | S-1 fixed: `backend/app/net_fetch.py` added; `is_safe_url`/`fetch_and_extract` moved out of `research.py`; `extract.py` routed through it; peer-address (DNS-rebinding) layer added beyond the original scope. All four layers verified blocking independently |
| 2026-07-30 | S-2 (health half) fixed: `security.optional_admin` added; `/api/health` returns a redacted payload to anonymous callers and the full one to admins. Departs from the fix as originally written here — the endpoint stays public rather than becoming admin-only, so `deploy.sh status` keeps working; rationale in §6.2 S-2. `backend/test_health_disclosure.py` added. `/docs` half deferred to Phase 1 (needs the install profile) |
| 2026-07-30 | Phase 7b (deck imagery) landed: `lesson_imagery.py`, `net_fetch.fetch_binary`, duotone/credits pipeline, `Pillow` pinned. Adds the product's only build-time network fetch — a deliberate §8 rule-2 carve-out, every failure non-fatal |
| 2026-07-30 | §15 status discipline + §16 resume prompt added. **Current position** block is now the single authority on what happens next |
| 2026-08-01 | Phase 1 "close registration" landed, commit `afdcf86`: `ALLOW_OPEN_REGISTRATION=false` by default; `/api/auth/register` requires a valid single-use invite token; admin mints via Admin → Invites, `POST /api/admin/invites`, or `./manage.sh invite create`. New `Invite` table (`migrate_create_invites_table`). Deviation: invite validity is deliberately **not** re-checked against the issuing admin's live role at redemption (documented on the `Invite` model) — the plan left this open ("what happens to an invite whose issuer is later demoted") and it is decided here: time + single-use are the only lifecycle controls, since re-deriving validity from the issuer's current state would silently revoke outstanding invites on an unrelated admin-roster change. `backend/test_invite_registration.py` attacks missing/garbage/expired/reused tokens independently, then proves a fresh admin-minted invite works exactly once |
| 2026-08-01 | Phase 1 "rate limiting and lockout" landed, commit `537ed33`: login lockout (per-account 10/15min matching the plan's own done-when criterion, per-IP 30/15min) on `/api/auth/login` and `/api/auth/mfa-verify`, reusing the existing `ActivityLog(action="login_failed")` trail as a windowed counter instead of a new rate-limit store; `mfa-verify` previously logged nothing on failure and was unthrottled, now does both. Per-user AI request budget: new `security.require_budget` dependency swapped in for `get_current_user` on all 14 Bedrock/Ollama-triggering endpoints (Professor chat, curriculum design/synthesis, 7 test-generation endpoints, deck/video builds); admins exempt; admin-tunable per user via the Users tab (0 = unlimited, new `ai_daily_budget`/`ai_requests_today`/`ai_budget_day` columns). `backend/test_login_lockout.py` and `backend/test_ai_budget.py` each attack their mechanism directly and prove the real endpoint wiring blocks before any expensive work is queued |
| 2026-08-02 | AI budget reworked from one flat daily "any request" counter into five independent per-user **weekly** pools — `security.require_budget` is now a dependency factory, `require_budget(category)`, keyed by `curriculum` \| `slideshow` \| `video` \| `test` \| `professor`, replacing the single `require_budget` used on all 14 endpoints. Defaults: 2 curriculum builds/week, 2 whole-curriculum slideshow builds/week, 2 video exports/week, 10 test generations/week, 100 professor-lane turns/week (0 = unlimited, admin-tunable per category via the Users tab). Reset moved from a UTC calendar day to a UTC ISO week (`ai_budget_week`, e.g. `"2026-W32"`); all five pools share that one marker and reset together on the first metered call of a new week. **Mapping decisions** (none were literal request counts before, so all had to be assigned): "1 curriculum build" = `POST /curriculum` finalizing a curriculum, not the `design/turn` chat or `design/from-sources` synthesis that lead up to it — those interactive/exploratory calls bill against the `professor` pool instead, so working through the wizard never burns the scarce build cap. "1 slideshow build" = the whole-curriculum bulk `POST .../media/build` only; rebuilding a single lesson's deck (`POST .../lesson/{i}/{j}/media`) is intentionally **unmetered** (dropped to plain `get_current_user`) since the old flat daily counter it used to share is gone and there was no explicit budget for it — flagged as a known gap if abuse shows up later. New migration `migrate_add_category_budget_columns`; old `ai_daily_budget`/`ai_requests_today`/`ai_budget_day` columns are left in the DB unused (migrations here are additive-only) but no longer read anywhere. `backend/test_ai_budget.py` rewritten against `require_budget("test")` |
| 2026-08-02 | Admin-Users UX + system-wide budget defaults, same session as the above. **Problem**: the Users tab showed all 5 AI-budget categories inline per row, so every account took ~5 vertical lines — unusable once the roster grew past a handful. **Fix**: `storage_quota_mb` and the five `ai_*_limit` columns on `User` became nullable *overrides* (`None` = inherit) instead of NOT-NULL-with-a-hardcoded-default; new singleton table `BudgetDefaults` (mirrors the existing `ModelConfig` pattern, `app/budgets.py` resolves `effective_storage_quota_mb`/`effective_budget_limit` = override ?? system default) holds the admin-editable system-wide fallback, exposed via `GET`/`PUT /api/admin/budget-defaults` and a new **Admin → Budget Defaults** tab. Every enforcement site that used to read `user.storage_quota_mb`/`user.ai_*_limit` directly (`security.require_budget`, `deck_build.quota_status`/`_check_quota`, `sources._check_quota`, `curriculum.get_storage_stats`) now goes through the resolver instead. Users tab is one line per account again: the inline 5-field budget grid became a single **[AI Budget]** button opening a popup (blank field = inherit, badge shows override count); Quota (MB) stays inline as a single field, now blank-for-inherit too. `UserUpdate`/`update_user` switched from "`is not None`" to `model_dump(exclude_unset=True)` on the 6 override fields so a PUT can distinguish *field omitted* (leave alone) from *field sent as `null`* (explicitly reset to inherit) — plain `is not None` can't tell those apart once `None` is a valid target state, not just "don't touch". Migration `migrate_nullable_budget_overrides`: `DROP NOT NULL` on the 6 columns, plus a value-conditional backfill (`UPDATE ... WHERE col = <old hardcoded default>`) so existing rows still sitting at the stock value start inheriting immediately, while a row an admin already customized away from it is left alone. `backend/test_ai_budget.py` gained a case proving `None` resolves through the live `BudgetDefaults` row (mutates it, restores it in a `finally`) |
| 2026-08-02 | Phase 1 "admin recovery CLI" landed, commit `97247a1`: `./manage.sh user reset-password\|clear-mfa\|list\|disable\|delete`, dispatching to `backend/scripts/manage_users.py` (touches the DB directly via SQLModel, same pattern as `manage_invites.py`) so it works even when the web UI is unreachable — the whole point of a recovery CLI with no SMTP in v1. `reset-password` reuses the existing `password_reset_token`/`password_reset_expires_at` columns and the `/api/auth/password-reset-confirm` endpoint with a 1h expiry rather than inventing new machinery. **Deviation**: the plan's "prints a one-time link" implied a working link, but no frontend page consumed `password-reset-confirm`'s token anywhere in the app (the self-service request/confirm API functions in `api.ts` were wired but never called from any route) — added a minimal `frontend/src/routes/reset-password/+page.svelte` so the printed link actually redeems, rather than shipping a link to a 404. **Design call made here** (the plan explicitly left `disable` vs `delete` open, flagged for Opus): this codebase has no hard user-delete anywhere — the existing `DELETE /api/admin/users/{id}` endpoint is already a soft-deactivate (`user.is_active = False`), and adding real row deletion would orphan curricula/decks/activity-log FKs, well beyond a recovery CLI's scope. So `delete` is defined as the *stronger* of two soft states: deactivate **and** revoke MFA **and** clear any pending reset token, gated on typing the account's email back for confirmation (mirroring Phase 11's "type DELETE" pattern); `disable` alone just flips `is_active`. `backend/test_admin_recovery.py` attacks each command against the real `/api/auth/login` and `/api/auth/password-reset-confirm` endpoints: a garbage reset token, a reused (cleared) token, and an expired token are each refused independently, a valid token works exactly once; `clear-mfa` is proven to restore plain password login; `disable` is proven to block login (403); a mismatched `delete` confirmation is proven to leave the account untouched, and a correct one is proven to deactivate + strip MFA + block login |
| 2026-08-02 | Phase 1 "resolve the MFA backup-code stub" landed, commit `7cb78e5`: **the field was removed, not implemented.** `MFAConfirm` no longer declares `backup_codes`; `POST /api/users/me/mfa/verify` returns `{"success": true}`. **Design call made here** (the plan explicitly left the choice to Opus): §12 decision 5 already settled that v1 recovery is administrative — no SMTP, no self-service password reset — so backup codes would have been the *only* self-service recovery path in a product that deliberately has none, and a second long-lived TOTP-bypass secret on an internet-facing login surface. Implementing them properly also required a display-once UI in two places (settings and the forced `/mfa-setup` page); without it, generated codes are exactly as useless as the stub. Nothing consumed the field — no frontend code read it, so removal broke no client. **Scope added beyond "remove the field", deliberately:** deleting the claim without supplying the real one would leave a locked-out user with nothing, so `/api/auth/mfa-verify`'s invalid-code response now names the configured admin contact via the existing `effective_admin_contact` (safe — reaching that endpoint requires a temp token, i.e. the correct password), and both enrollment screens state up front that there are no backup codes. **Plan inaccuracy corrected:** §15.1 named the endpoint `POST /api/users/me/mfa/confirm`; the actual route is `POST /api/users/me/mfa/verify` (`MFAConfirm` is the response model, not the path). `backend/test_mfa_backup_codes.py` asserts the field is absent from `MFAConfirm.model_fields`, from the endpoint's published OpenAPI response schema, and from the live response body — three layers, each proven to fail the check on its own (re-adding the field to the schema fires layers 1–3; dropping the response model *and* the return annotation and hand-returning a dict fires layer 3 alone; reverting the failed-MFA message to the old generic string fires the recovery-message assertion). The fourth layer — "`clear-mfa` itself stops working" — could **not** be cleanly demonstrated: three sabotage runs (`cmd_clear_mfa` stubbed to a no-op) hung at an earlier, unrelated step (`POST /api/auth/mfa-verify`, >150 s) instead of failing their assertion, while the unmodified check passes in seconds every time. Cause not identified; not reproducible with the real code. That layer is independently guarded by `backend/test_admin_recovery.py`, which exercises `clear-mfa` against the real login endpoint |
| 2026-08-02 | Phase 1 "security headers middleware" landed, commit `efd06e0`: new `SecurityHeadersMiddleware` in `backend/app/main.py` sets HSTS, CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: strict-origin-when-cross-origin` on every response (`response.headers.setdefault`, so `MediaHeadersMiddleware`'s stricter `no-referrer` for `/media` still wins); added as the outermost middleware (last `app.add_middleware` call) so it also lands on `UnhandledErrorMiddleware`'s hand-built 500 responses, not just the happy path. CSP: `default-src 'self'` plus `'unsafe-inline'` on `script-src`/`style-src` — decks (`deck_template.py`) are static HTML rendered once with an inline `<style>`/`<script>` baked in, no CDN, no external fonts/images (deck images are same-origin `/media` paths per `deck_spec.py`'s `rel_path`), so a nonce is impractical and `'unsafe-inline'` costs nothing further since there is no other script source to leave open. **Deviation from the plan as written**: the plan called for gating HSTS off on a "local" profile via an interim signal (`MEDIA_COOKIE_SECURE`/scheme); shipped instead as **unconditional** — this instance is reachable both over plain `http://localhost:8111` and through a Tailscale funnel (`https://bld2.taild1bb43.ts.net:8443/`) that terminates TLS upstream and forwards plain HTTP, so the backend never sees an HTTPS connection either way and has no reliable per-request scheme signal to gate on regardless of profile. Per RFC 6797 a UA ignores `Strict-Transport-Security` unless the response actually arrived over TLS, so sending it unconditionally is safe on the plain-HTTP path and correctly effective on the Tailscale-fronted HTTPS path — strictly better than a profile flag here, not merely equivalent. `backend/test_security_headers.py`: asserts all five headers on API routes, root, a 404, and the unhandled-exception path; asserts `/media`'s stricter `Referrer-Policy` survives; renders a real deck (same shape as `test_deck_render.py`'s golden spec) behind a live, separate uvicorn instance carrying the exact CSP, opened in headless Chromium via Playwright — zero `securitypolicyviolation` events, zero failed requests, inline script executes (slide elements render). **Pre-existing unrelated failure, not caused by this change** (reproduced identically on unmodified `main` before this commit): `backend/test_media_auth.py` fails at `"admin must retain access"` — an admin loses access to a deck it should retain; not investigated further here, out of scope for this bullet |
| 2026-08-02 | Phase 1 "shorten the JWT default" landed, commit `1575b97`: `access_token_expire_minutes` (`backend/app/config.py`) changed from `60*24*7` (7 days) to `60*48` (48 hours), with a `# lucent:` comment on the setting recording why. **Judgment call made here** (the plan explicitly left the number open, reserved for Opus): there is no refresh-token mechanism anywhere in this app and no server-side revocation/blacklist, confirmed by grep — this expiry is the *sole* session-length control and the only bound on a leaked token's exposure window; an admin still cannot invalidate a token in flight after this change, only shrink how long a leaked one matters. 48h was picked to cover a normal working day plus slack without leaving the multi-day window 7d gave an attacker; the revocation gap itself is not closed, only documented, and remains open v1-wide (upgrade path noted in the same comment: add a refresh-token flow + revocation list, then this can grow again). Built directly on Sonnet 5, not escalated to Opus for the design step, per explicit instruction. `backend/test_jwt_expiry.py` asserts the new 48h default, asserts the old 7-day value is gone, and issues a real token through `create_access_token` to prove its `exp` claim matches the configured minutes rather than only checking the config value in isolation |
| 2026-08-02 | Phase 0 item 1 "wire the embed lane to the environment" landed, commit `3389b69`: new `bedrock_provider_embed` setting in `config.py` (defaults `"ollama"`, mirrors the existing `bedrock_provider_professor`/`bedrock_provider_fast`) and `.env.example`; `router.py`'s `_model_config()` fallback dict now reads `settings.bedrock_provider_embed or "ollama"` in place of a hardcoded `"ollama"` string. No design latitude taken — implemented exactly as the plan's item 1 stated. **Left deliberately untouched, flagged for item 2:** the DB-persisted `ModelConfig.provider_embed` column still overrides this env fallback whenever a row exists and the column holds a non-empty string (currently the column's own default), which is precisely the precedence bug Phase 0 item 2 exists to fix — fixing it here would have been scope creep into a separately-numbered defect. `backend/test_embed_provider_config.py` proves the embed lane resolves to `bedrock` and back to `ollama` following the setting, with any existing `ModelConfig` row's `provider_embed` temporarily blanked (and restored in a `finally`) so the env-fallback path is actually what's exercised rather than being masked by a pre-existing row |
| 2026-08-02 | Phase 0 item 2 "fix configuration precedence" landed **(part a only)**, commit `21832ba`: `ModelConfig.provider_professor`/`provider_fast`/`provider_embed` changed from `str = "ollama"` to `Optional[str] = None` (`models.py`) — a bare `ModelConfig()` (created implicitly by `_get_or_create_config()` on the *first* `GET /api/admin/model-router`, or by `set_legacy_embed()` on the embed-migration path, no admin action required) no longer bakes in a concrete `"ollama"` that permanently outranks `.env` in the router's existing `row.X or cfg[X]` merge — that merge logic itself needed no change, only the column defaults did. New migration `migrate_nullable_provider_columns()`: drops `NOT NULL` on the three columns and backfills to `NULL` **only** where a row is still sitting at the untouched `"ollama"` default (`UPDATE ... WHERE col = 'ollama'`) — same value-conditional pattern as `migrate_nullable_budget_overrides` (2026-08-02, above). Verified safe against this instance's real row, which already holds `"bedrock"` on all three columns from a prior deliberate admin choice: confirmed unaffected by the backfill, before and after, by direct query. `admin.py`'s `_router_config()` was changed to resolve the three fields through `resolve_provider_model()` (the same function the router itself uses) instead of reading the raw possibly-`NULL` column directly — otherwise the Admin UI's `<select id="prof-provider">` etc. would render with nothing selected the moment a row deferred to `.env`, a regression this fix would otherwise have introduced into `frontend/src/routes/admin/+page.svelte`. **Part (b) — "have the installer write the row directly" — not done, deliberately deferred:** `install.sh` doesn't exist until Phase 4, so there's nothing yet for this half to be wired into; until then a brand-new install's row correctly defers to `.env` on all three lanes out of the box, but nothing makes that choice durable without a manual Admin-UI save — recorded here and in §9 Phase 0 item 2 as an open gap, not silently dropped. `backend/test_provider_config_precedence.py` attacks four things independently against the real DB row (restored in a `finally`): a bare `ModelConfig()` defaults to `None`; a `NULL` row defers to `.env` on all three lanes; a row holding a real value still wins over `.env` (precedence direction preserved, not inverted); the migration backfill nulls an untouched-default field and leaves a customized one alone. **Pre-existing unrelated finding, not caused by this change:** running `run_migrations()` prints four `Migration warning for ...: InFailedSqlTransaction` lines from `migrate_add_mfa_columns()` — that function's per-column try/except (`if "already exists" not in str(e)`) doesn't roll back after the first genuinely-already-exists failure, so every later `ALTER` in the same loop fails with a *transaction-aborted* error that isn't actually a new problem, and gets misclassified and printed as a warning; confirmed present identically on unmodified `main` (the function is byte-for-byte unchanged from `HEAD` before this session). Cosmetic only — each migration function owns its own connection, so this does not affect the correctness of any other migration, including the new one; not fixed here as out of scope for Phase 0 item 2 |
| 2026-08-02 | Phase 0 item 3 "fix the invalid Bedrock model default" landed, commit `d0af0dd`: `models.py`'s `ModelConfig.bedrock_model_fast` changed from the short, Converse-invalid alias `us.anthropic.claude-haiku-4-5` to the full inference-profile ID `us.anthropic.claude-haiku-4-5-20251001-v1:0` — matching `config.py`'s own default, which had already been fixed separately at some earlier point and had silently drifted apart from `models.py`'s. Two more sources carrying the same broken alias, found while confirming the fix was complete rather than assumed from the plan's single citation: `.env.example`'s `BEDROCK_MODEL_FAST` (meaning anyone who copied the example file verbatim reintroduced the bug `config.py` had already fixed) and the raw-SQL `DEFAULT` string inside `migrate_add_bedrock_columns()`'s `columns_to_add` list (not functionally load-bearing on any current install — `create_all` builds a brand-new table straight from the `models.py` Python default, and the `ADD COLUMN` branch is existence-checked so it never re-runs against an already-migrated DB — fixed anyway for consistency, since the plan explicitly named this string as one of the "Done when" sources to agree). All four now carry the identical full ID. `backend/test_bedrock_fast_model_id.py` asserts each of the four sources holds a valid (`-v1:0`-suffixed, non-short-alias) Converse ID and that they all match each other; the check was confirmed to actually catch the regression — reverted `models.py` back to the short alias mid-session, watched the check fail with the expected assertion, then restored the fix |
| 2026-08-02 | Phase 0 item 4 "reconcile the fast-model name" landed **(reconciliation only)**, commit `9837a92`: `config.py` and `models.py` both changed the Ollama-lane `model_fast` default from `qwen3.5:latest` to `qwen3-30b-a3b`, matching `.env.example`, `README.md` and `CLAUDE.md`. **Judgment call made here** (the plan said "one source of truth" but didn't say which): three independent, mutually-agreeing sources outvote the two stale code defaults — and one of the three, `CLAUDE.md`, carries an explicit architectural reason (`qwen3-30b-a3b` is a 3B-active MoE that fits 24 GB VRAM; the plan elsewhere warns not to assume a dense 70B) — so the code was brought into line with the docs, not the reverse; this was evidence-based rather than arbitrary, so it didn't need Opus escalation. `backend/test_fast_model_name.py` asserts `config.py`, `models.py`, `.env.example`, `README.md` and `CLAUDE.md` all agree on one value; verified to fail when `config.py` is reverted to the stale name, then restored. **Not done, deliberately deferred:** the plan's item 4 also asked for "a verify assertion that every model the router *resolves* is one the installer *pulled*" — that assertion belongs in `verify.sh`, which does not exist until Phase 9, so there is nothing yet for it to be added to; recorded as open rather than silently dropped, same handling as item 2's installer half. **With this, Phase 0's four items have each landed everything possible before Phase 4/9 exist** — the two remaining slivers (item 2's installer-writes-the-row half, item 4's verify.sh assertion) are both correctly blocked, not overlooked. Phase 0's own phase-level **Done when** (a box with no Ollama installed at all working end to end on Bedrock) was not re-run as one integration pass this session — each of the four fixes was verified independently against its own specific defect, not chained together live against a real no-Ollama box |
| 2026-08-02 | **Phase 2 inventory + rule step landed** (the Opus-led half of Phase 2; no application code changed, this row is a plan revision). **Trigger:** the owner stated the instance is in alpha testing and must remain reachable at `https://bld2.taild1bb43.ts.net:8443/`, and asked that the plan preserve that access. **What was measured, because the briefing that preceded it guessed and guessed wrong:** (1) `tailscale serve status` read on the Windows host shows the funnel is configured *there*, not in WSL, and proxies `:8443` → `http://localhost:8111` (Windows loopback) — the funnel does **not** target the WSL VM's DHCP address; (2) two throwaway HTTP servers in WSL, one bound `0.0.0.0:9098` and one bound `127.0.0.1:9099`, **both** answered `200` from Windows `localhost`, and the loopback-only one returned its unique marker file — proving WSL2's localhost relay reaches `127.0.0.1`-bound listeners and that the response came from the WSL process, not a Windows-side one; (3) from the Windows node *across the tailnet*, `100.113.228.64` answered on `11434` (Ollama), `8300` (XTTS), `8111` (frontend) and TCP `5433` (PostgreSQL, default `aivu`/`aivu` credentials). **Consequence — the opposite of what the request appeared to require:** because of (1)+(2), loopback binding is transparent to alpha access, so **Phase 2 was not weakened in any way** — no alpha exemption, no deferred frontend binding, no Caddy pulled forward. The pre-measurement briefing had offered three such concessions and all three were unnecessary; that error is recorded in §6.3.1 fact 2 and the second Sequencing addendum because the wrong version is the intuitive one and will otherwise be re-derived. **Added to the plan:** §4 gains an `alpha-tailnet` row (a description of this box, never offered by `install.sh`); new **§6.3.1** carries the request path, the three verified facts, what the alpha profile does *not* get (no Caddy, no per-IP limits, no edge headers, no WSL-side TLS), and two boundaries PATH's scripts must not cross (never reconfigure `tailscale serve`; `ufw` inside WSL governs only WSL, and the Windows host serves non-PATH services behind the same funnel — `https://bld2.taild1bb43.ts.net/` → `localhost:8002`); new **S-5** records (3) as measured live off-box reachability, promoting S-3/S-4 from future-tenant to confirmed and adding PostgreSQL-on-default-credentials, which no prior finding carried on its own; new **S-6** records that the funnel publishes a Vite **dev** server (HMR, `/@vite/client`) to the public internet, an **accepted** alpha trade-off with an explicit review trigger (first tester outside the owner's personal circle, or Phase 8) and an explicit note that Phase 2 does not close it; §6.3's standing-rule escape clause gains a note that alpha was the obvious candidate to invoke it and **did not need to**, so "a remote person needs to reach it" is now the worked example of what does *not* justify a wildcard bind. **Phase 2 restructured** into **2a** (Postgres/XTTS/Ollama/volume-name/password/`ufw`/`SECURITY.md` — entirely off the alpha path, zero tester impact) and **2b** (frontend → loopback — one flag in two places, expected transparent, separated so that if the expectation is wrong the blast radius is one small commit). **Deviation from §9 Phase 2 as written:** its "done when" was an `nmap` from another host against a `server-domain` box — a configuration that does not exist until Phase 8 and is therefore unrunnable now; replaced with a dual criterion that keeps the `server-*` version for the product and adds an alpha version runnable today (the four S-5 probes must stop answering **and** the funnel must still serve PATH through a login plus an authenticated API call — both halves required, since the first alone is satisfiable by breaking the instance). `backend/test_alpha_topology.py` asserts the two facts the revision rests on, so a topology change that invalidates the plan's premise fails a check instead of silently making §6.3.1 false |
| 2026-08-02 | **Phase 2a landed partially**, commit `ec21ea5`: Postgres loopback-bound (`docker-compose.yml` `127.0.0.1:5433:5432`, `deploy.sh`'s `docker run` fallback matched) and the `aivu`/`aivu` default password rotated on the **live** cluster via `ALTER ROLE` — `POSTGRES_PASSWORD` alone only seeds a fresh volume, confirmed and recorded in `SECURITY.md` so it isn't re-assumed later. The `path_pgdata` volume-name divergence fixed by pinning `name: path_pgdata` in `docker-compose.yml`'s `volumes:` block, converging Compose and the fallback onto the one volume that actually held the live 9-user dataset — verified by recreating the container and confirming the row count survived, not just that Postgres started. `docker-compose.yml`'s `xtts` service also loopback-bound (`127.0.0.1:8300:8300`). `SECURITY.md` added. New `backend/test_phase2a_loopback.py`: static checks against `docker-compose.yml`/`deploy.sh` (regression guard) plus a live probe — connects to the running Postgres container from both `127.0.0.1` and the host's tailnet address, proving the S-5 probe that answered before this change now refuses. **Two things this unit could not finish, both surfaced rather than silently skipped:** (1) **XTTS's live exposure is not closed** — the process actually answering `:8300` today is a separate native service under `idea/XTTS` (`idea/XTTS/.venv/bin/uvicorn app:app --host 0.0.0.0 --port 8300`), started outside this repo; the owner explicitly scoped this session to PATH's own `docker-compose.yml` only and declined to extend it into `idea/XTTS`, so this is deliberately deferred, not missed — see S-3 and `SECURITY.md` "Known gap". (2) **Ollama and `ufw` were not applied** — both need root and this session had no passwordless `sudo`; exact commands were prepared and handed to the operator rather than attempted interactively. **New finding while preparing the Ollama step, not previously caught:** the plan's own S-4/Phase-2 text says "loopback bind, containers reach it via `host-gateway`" as if both hold at once — on plain Linux they don't: `host-gateway` resolves to a real bridge-gateway address, and a `127.0.0.1`-only bind refuses traffic arriving on that non-loopback interface even from the same host. Not exploitable today (the live backend is native, not containerized) but would silently break the compose `app` profile's Ollama access the first time it's actually used (Phase 4+). Left as an explicit open decision rather than picked unilaterally — two resolutions sketched in S-4, both requiring the root access this session didn't have anyway. Verified zero effect on alpha testers throughout: frontend (`:8111`) and the funnel-facing paths were never touched, `curl` confirmed frontend serving before and after, and the native backend (restarted only to pick up the rotated `DATABASE_URL`) confirmed reconnecting and serving `/api/health` successfully post-restart |
| 2026-08-02 | **Phase 2a's Ollama + `ufw` closed, S-4's open conflict resolved, same session as above.** The host-gateway-vs-loopback conflict was resolved by checking what the shipped installer actually builds: §6.3's target table and §7's install layout both specify **systemd units** for backend/frontend (native host processes), not the `docker-compose.yml` `app` profile — so the process talking to Ollama in production is always on Ollama's own host, and the `host-gateway` clause the conflict hinged on describes a path the installer never takes. **Decision: bind loopback, no exception**, matching §6.3 as originally specified; no plan text changed, only the doubt about it. Applied by the operator (root required, this session had none): a first attempt via `sed` in a pasted multi-line block failed silently — the paste mangled `0.0.0.0` and merged multiple commands onto one line, so `sed` tried to open `sudo`/`systemctl`/`daemon-reload` as files and errored, while the accompanying `ufw` commands in the same paste *did* run. Redone via a one-time `runthis.sh` helper (root-owned file rewrite + `daemon-reload` + `restart`, one command per line, deleted after use) specifically to avoid clipboard-mangling multi-line `sudo` blocks going forward — worth reusing this pattern for future root-gated steps in this plan. Verified: `ss -tlnp` shows `127.0.0.1:11434`; new `backend/test_phase2a_ollama.py` (same live-probe technique as the Postgres check) confirms the tailnet address refuses while loopback accepts; native backend's `/api/health` confirms `ollama.reachable: true` with all three model roles present, proving the same-host-native reasoning holds in practice, not just on paper. `ufw` is active: default-deny incoming, `22`/`80`/`443` allowed. **Deviation, not in the plan as written:** also allowed `8111` (frontend) — applying "only 22/80/443" before 2b (frontend loopback) and Phase 8 (Caddy) exist would deny the still-bare frontend port to everyone, risking the alpha funnel. This risk was caught only after the `ufw` commands had already been run in the prior session, at which point the funnel was confirmed still loading (from the browser, over the real Windows→WSL2 path — not a same-host test) both before and after the interim `8111` allow was added, suggesting but not proving that WSL2's localhost-forwarding path may not be subject to `ufw`'s filtering the way a genuine external tailnet peer would be; the allow was kept anyway as the safer choice given that mechanism is unverified. Tracked to be removed once 2b + Caddy land (§15.1). **With this, of S-5's original four services, only XTTS remains open — and it is open for a reason outside PATH's control (S-3), not something further work in this repo can close.** Phase 2a is complete; only Phase 2b (frontend loopback) remains in Phase 2 |
| 2026-08-02 | **The row above is substantially WRONG and both changes it records were REVERTED within the hour.** Kept verbatim per §15.4 (append-only; a reverted change gets a new row, never an edited one). What actually happened: **(1) `ufw` default-deny took down unrelated services.** The `22`/`80`/`443` allow-list is correct for a dedicated PATH box; this host runs ~two dozen listeners, essentially none on those ports. Lucent's voice box (`:8001`) stopped answering. Reverted with `ufw disable`. **(2) The Ollama loopback drop-in broke `open-webui`** — a container reaching Ollama via `host.docker.internal` → the docker bridge gateway, refused by a loopback-only bind (`Connect call failed ('172.17.0.1', 11434)`). Reverted to `OLLAMA_HOST=0.0.0.0`; `open-webui` recovered. **Root cause, and the reason this warranted a plan revision rather than a fix:** §4's own text asserted that this box's "one substantive difference from `server-domain` is *who terminates TLS*" and that therefore "Phase 2 applies to it unchanged." Both false. The decisive difference is **tenancy** — a `server-*` box is PATH's alone; this one is a shared development host where PATH owns 3 of ~25 listening sockets. Every step of the reasoning that led here was locally sound and globally wrong, twice, because the plan licensed treating a workstation as a deployment target. **New binding §4.1 "The development host is not a deployment target"**: the two machine classes, the **blast-radius test** (PATH-scoped → safe to apply and verify here; machine-global → authored for `install.sh`, never applied here), the corollary that a machine-global item's "done when" therefore cannot be a live probe of this box, and both incidents written up as worked examples. Propagated: **S-4 reopened** (☐, was ✅) · **S-5 re-scoped** — it is evidence about what this codebase's *defaults* produce on any box, not a to-do list to work through live on a shared workstation; of its four probes only Postgres was both a genuine defect and PATH-scoped, and that one stands closed · **§9 Phase 2 re-cut by blast radius** into 2a (PATH-scoped, done) / 2b (frontend, PATH-scoped, remaining) / **2c (machine-global, reassigned to Phases 4/8, never to be run here)** · its `alpha-tailnet` "done when" replaced, since the old one demanded that `11434`/`8300`/`8111` stop answering on this box — three services PATH has no business closing here, and chasing that criterion is precisely what caused these outages · **§14 gains a standing 🚫 banner** naming Phases 2c/4/5/8/11 as machine-global and barred from this host · **new §15.6** makes the blast-radius test a status-discipline rule. **Second, independent product bug surfaced by incident (2), previously dismissed:** the prior row's reasoning that the `host-gateway` path is moot because the installer writes native systemd units is half-right — but `docker-compose.yml`'s `backend` service reaches Ollama at `host.docker.internal:11434`, the exact configuration that just failed, so **any tenant running `--profile app` against a properly-hardened dedicated target hits the identical error.** Recorded in S-4 as an open design question with three candidate resolutions, deliberately not picked here, blocking the installer's Ollama drop-in until Phase 4 decides it. **Also deleted: `backend/test_phase2a_ollama.py`** — it passed throughout both outages because it only ever asked whether *PATH* could still reach Ollama; a check that cannot fail when the change it guards is actively breaking the machine is worse than no check. **PATH-scoped work from commit `ec21ea5` was re-examined against §4.1 and all of it stands** — Postgres's loopback bind and rotated password, the volume-name pin, the compose `xtts` bind and `SECURITY.md` each break nothing outside PATH; verified still live and healthy at session end (`test_phase2a_loopback.py` 4/4, backend `/api/health` ok, voice box and `open-webui` both `200`) |
| 2026-08-02 | **Estimate bookkeeping corrected and Phase 3.5 added** — follow-on to the row above, no code changed. Three fixes, all arising from the reframe: **(1) Phase 2c was reassigned to Phases 4/8 without its hours following it**, leaving those phases understated — corrected, Phase 4 **6–7 → 7–8 h** (Ollama's systemd drop-in, which additionally blocks on S-4's open `app`-profile question, now recorded as an Opus-level call belonging to that phase) and Phase 8 **6–8 → 7–9 h** (`ufw`, placed there rather than Phase 4 because the `22`/`80`/`443` allow-list is only correct once Caddy is the single public listener — writing it before that is precisely what made it wrong on the development host). Phase 8's done-when now also carries §9 Phase 2's `server-*` off-box port scan, which finally becomes runnable once a real target exists. **(2) New Phase 3.5 — Disposable verification target, 2–3 h.** §4.1 requires machine-global work be verified somewhere that is not the development host, and no such place exists, so Phases 4/5/8/11 (~21–26 h) are currently unverifiable rather than merely undone. Numbered 3.5 rather than inserted as a new 4 so that renumbering does not invalidate every cross-reference in this document and changelog. Specified as a **VM, not a container** (the install writes systemd units, runs `ufw` and manages Docker; systemd-in-Docker is a poor stand-in for exactly what needs testing), on both 22.04 and 24.04 (Phase 3 hard-gates Python 3.11–3.12 and they differ), with **repeatable freshness as the load-bearing property** — Phase 4's idempotence/resume/abort story can only be tested by running against a clean box repeatedly, so a reset path cheaper than thinking about it matters more than the box does. Teardown counted as part of the deliverable, since this is the one phase that spends real money and an idle forgotten instance is both a bill and, once it holds PATH's secrets, a live exposure. **(3) The `Total ≈ 43–62 h remaining` line was stale and internally inconsistent** — recomputed to **≈ 70–91 h total, ≈ 16–22 h delivered, ≈ 54–69 h remaining, ~23% complete**, with the arithmetic checked against the table row by row rather than carried forward. The remaining total went **up**, which is the honest direction when a session's main output is discovering that work was mis-scoped. Three caveats recorded alongside the percentage so it is not read as more than it is: nothing has been validated on a real target (by "confidence a stranger's install works" the figure is nearer zero); ~21–26 h of the remainder is blocked on Phase 3.5 rather than merely pending; and the delivered portion is the judgment-heavy end, while what remains is scripted build work that historically loses time on contact with real distros and hardware |
| 2026-08-09 | **Phase 2b attempted, broke the funnel, REVERTED — §6.3.1 fact 2 corrected, not the same bug as the prior WSL-restart note.** Picking up after a WSL restart (done to clear the stale-port-mapping issue the previous 2026-08-09 Watch-out entry described): confirmed PATH's frontend still owns `:8111` (`PORTS.md`, live `ss -tlnp`), then re-verified the funnel and found it still down. Diagnosed live from the **Windows side** (PowerShell `Invoke-WebRequest`, not same-host `curl` — see the standing Watch-out rule on that): backend `:8110` (wildcard bind) reachable; frontend `:8111` (loopback-only, per the uncommitted Phase 2b edit) timed out. Reproduced with a bare `python -m http.server` bound `127.0.0.1:8111`, ruling out vite. Root cause, found via `netsh interface portproxy show v4tov4` on Windows: **static portproxy rules**, not the generic WSL2 localhost relay that fact 2 was measured against, forward `100.80.130.93`/`0.0.0.0`/`127.0.0.1` on 8001/8002/8080/8090/8103/8110/**8111** to the WSL VM's real NIC address (`172.30.249.188`) — portproxy connects to that address, not to WSL2's loopback-forwarding NAT, so it cannot reach a `127.0.0.1`-only listener. Fact 2 is still true as a description of the generic relay (re-confirmed live with fresh throwaway servers on `9098`/`9099`, no portproxy entry, both reachable including loopback-bound) but does not describe the mechanism actually carrying `:8111`'s traffic, so it was the wrong premise for Phase 2b specifically. **§6.3.1 corrected** (diagram + fact 2, dated annotation) rather than silently re-edited. **Action taken: reverted `deploy.sh` and `frontend/vite.config.ts` to their committed `HEAD` state** (`git checkout --`) — wildcard bind restored — since the operator's explicit call was "get the funnel back now" over "keep loopback and build a workaround." Verified end to end: local loopback curl 200, Windows PowerShell curl of both `:8110`/`:8111` 200, and the real funnel `https://bld2.taild1bb43.ts.net:8443/` 200 (was 502 mid-diagnosis while frontend was loopback-bound). **Phase 2b is back to ☐ not started, not ◐** — the loopback-bind approach as specified does not work on this box's actual network path and needs a different design, not a retry of the same edit. Two candidate fixes recorded in §6.3.1, neither picked here: (a) point/refresh the portproxy rule at whatever the WSL VM's current IP is (fragile — VM IP is not guaranteed stable across boots, though it happened to match this time), or (b) front the loopback-bound frontend with a small reverse proxy bound `0.0.0.0` inside WSL, which is functionally pulling a sliver of Phase 8 (Caddy) forward for one port — the plan's own §6.3.1 explicitly did not want to do that for alpha. **Escalate to Opus 5 for which of (a)/(b) (or neither) is right** — the "Model for it" row on the prior Current Position block already anticipated exactly this: "Escalate to Opus 5 if the funnel verification fails — that would mean §6.3.1 fact 2 is wrong and the exposure model needs re-deciding, not re-editing." That triggered. No new `backend/test_*.py` added this row — the fix applied was a revert to a already-covered-by-`test_alpha_topology.py` state, not new code; the portproxy finding itself isn't something a WSL-side test can assert (it's Windows-host state), so it's recorded here and in §6.3.1 instead. |
| 2026-08-09 | **Mission reframe from the owner → §4.1 gains a second gate, Phase 2b reassigned to Phase 8, Phase 2 closed ☑ for this host. Plan-only change; no code touched, no commit to any source file.** The session opened by briefing the (a)/(b)/drop-it decision the row above escalated. The owner answered by restating the mission instead of picking an option: **the deliverable is a process for instantiating new, independent tenants; the local instance may be modified only when the change is genuinely applicable to it, and non-applicable work — networking configuration especially — is authored as installer/script content and proven during the deploy and testing phases.** That resolves Phase 2b rather than deciding it. **The gap it exposes in §4.1:** the blast-radius test asks whether a change is *safe* here, never whether it *means anything* here. Phase 2b passed blast radius cleanly and correctly — it is PATH's own Vite dev server — and that is exactly why it was applied, twice, and 502'd the funnel. **New §4.1 gate 2, the applicability test:** *does this change exist on a tenant, and does it do the same job here that it does there?* It fails in two directions, both recorded: right-for-a-tenant-but-meaningless-here → installer content, verified on Phase 3.5, and passing gate 1 buys no exception; needed-here-with-no-tenant-analogue → local development configuration, kept but never shipped and never mistaken for product hardening (the portproxy rules, the funnel, `allowedHosts: ['.ts.net']`, the wildcard binds portproxy requires). **Both candidate workarounds from the row above are WITHDRAWN, not deferred** — (a) repointing/removing the portproxy rule and (b) a `0.0.0.0`-bound reverse proxy inside WSL are each engineering against this box's Windows-side topology, yield nothing a tenant install can use, and (b) additionally buys no security whatsoever: a wildcard-bound proxy is offered to the tailnet exactly as much as the dev server it would replace. **Propagated:** §4.1 gains gate 2, the mission statement, and **worked example 3** (2b, the first example to fail gate 2 rather than gate 1) · §15.6 restructured around both gates and gains **trap 4** ("it's PATH's own process, so it's safe to apply here" — gate 1 answering a gate 2 question) · §6.3.1's "the alpha profile takes Phase 2's PATH-scoped work in full" paragraph **struck** as the sentence that drove both attempts, with what is true instead written out; fact 2's dangling "do not re-attempt without (a) or (b)" replaced by a second dated annotation resolving it to "don't" · §9 Phase 2's loopback bullet and its 2b sub-phase marked 🚫 reassigned, with the frontend's permanent wildcard bind recorded as the **accepted end state, not an open item** · §9 Phase 8 gains the binds as an explicit deliverable, with its off-box port scan named as their acceptance test · **§6.2 S-5 given a final local disposition** — no remaining local action and none deferred; still fully open as a *product* finding, closed on targets by Phase 8 · §14: Phase 2 ☑, Phase 8 7–9 → 8–10 h. **Estimate bookkeeping, done rather than assumed:** Phase 2 4–5 → 3–4 h actual and Phase 8 +1 h, so 2b's hour *followed the work* — the precise error the 2026-08-02 row had to correct for Phase 2c, not repeated. Totals unchanged at ≈ 70–91 h / ≈ 54–69 h remaining, and **no hours are counted as delivered this session**: the output was a plan correction, and counting a reclassification as progress is the rounding-up §15.3 forbids. **§16 rewritten** — see the next row. **No `backend/test_*.py` added, deliberately**: nothing executable changed, and a check that greps this document for its own text would pass forever regardless of whether the repo obeys it. The enforcement mechanism for a rule of this kind is §16's resume prompt, which is why it was rewritten in the same session. |
| 2026-08-09 | **§16 session resume prompt rewritten around the mission, same session as the row above, at the owner's explicit request** ("ensure the prompt after /clear is optimal and ideal to give your future sessions best-possible context"). The old prompt opened with the product description and buried the machine-boundary warning in a wall of prose; its `!! READ THIS BEFORE ANYTHING ELSE !!` block taught only gate 1, in the same phrasing that let Phase 2b through twice. Rewritten: **the mission — a process that instantiates independent tenants — is now the first sentence**, and the default posture is stated as *authoring installer content that runs elsewhere*, so applying anything locally is the exception that must argue for itself rather than the assumed mode. **Both gates are in the prompt**, in the order they are applied, with the two directions of gate-2 failure and their dispositions. Added: the standing traps a cold session cannot infer and has re-derived before — a same-host `curl` is not a reachability test; needing `sudo` is a symptom of scope, not a logistics problem; a passing PATH-scoped check is not evidence about a machine-global change; **run `git status` first because a second agent session writes this repo**; and the three known pre-existing test/lint failures named up front (`test_media_auth.py`, `vite.config.ts` `process` typing, 28 a11y warnings) so a cold session neither reports them as regressions nor absorbs them into "tests pass". The six-line briefing hard-stop is kept and strengthened — the briefing must now state which gate the unit passes and, for anything local, why it is applicable — since that stop is the only mechanism that has actually caught a wrong call before it was executed. The shorter form was updated to match rather than left to drift. |
| 2026-08-09 | **Correcting the two rows above, which were written before the work finished — commit `8a5df51`.** Append-only per §15.4, so this is a new row rather than an edit. **(1) The mission-reframe row states "No `backend/test_*.py` added, deliberately." That is wrong** — `backend/test_local_bind_policy.py` was added in the same commit. The reasoning it records is still right as far as it goes (a check that greps this document for its own text passes forever regardless of what the repo does), but it stopped one step too early: the decision is not only a documentary one, it has an **observable consequence in the repo** — PATH's dev-server binds stay wildcard on this box, permanently — and that is checkable. Three layers, each proven to fail on its own: `frontend/vite.config.ts` reverting to a loopback `server.host` (proven against a sabotaged copy via `--root`); `deploy.sh` losing its `--host` start path (same); and a live `:8110`/`:8111` listener being loopback-only (proven via `--probe-port` against a deliberately loopback-bound throwaway server on `9099`, with a wildcard-bound control on the same port confirming the layer is not simply always-failing). **Layer 3 was NOT sabotage-tested against the real ports** — doing so means re-creating the outage this whole decision exists to prevent — so its detection logic is proven on a proxy port and its assertion is verified positively against the live binds. Recorded rather than glossed. **Layer 2 is deliberately loose** (it asserts a `--host` path exists in `deploy.sh`, not that it is the one that runs) because of **(2) a live inconsistency found while writing it, now recorded in Phase 8:** `deploy.sh`'s `cmd_frontend` starts the frontend loopback when `BIND_HOST` is unset — its default — while `cmd_up`, the path this box actually uses, always passes `--host`. The same variable means different things down two code paths. Not fixed here: `BIND_HOST` ceasing to be the exposure switch is precisely Phase 8's deliverable, and changing its semantics now would be Phase 2b's mistake in a new costume. **(3) No source file changed** — the check is additive and the plan is documentation; the live binds were re-verified unchanged (`0.0.0.0:8110`, `*:8111`) after the work. |
| 2026-08-09 | **Phase 3 — `preflight.sh` — shipped in full, commit `13a252a`.** Implements every deliverable §9 Phase 3 named: distro/version/arch/WSL/RAM/disk/CPU detection; NVIDIA hardware/driver/container-runtime as three independent facts; full listening-socket enumeration flagged against PATH's reserved block (8110/8111/8112/8300/5433/11434); existing-install detection → update mode; the single-instance guard on a stray `path-db`; the Python 3.11–3.12 hard gate; the §8 disk/RAM floors. No deviation from the plan text. **Passes both §4.1 gates, stated per §15.2:** blast radius trivially (pure detection — reads `/etc/os-release`, `/proc/meminfo`, `lspci`, `nvidia-smi`, `docker ps`, `ss -tln`, available Pythons, disk-avail; writes nothing, starts nothing); applicability by doing the literal same job here it would on a tenant (read the machine, report the facts) — confirmed empirically, not just argued: `backend/test_preflight.py`'s real-box check snapshots the repo tree before/after and asserts it is byte-identical. **Testing strategy — fixture-driven, since no VM/container here is Ubuntu 22.04/24.04/WSL2/a GPU box:** `--fixture=DIR` (new flag) redirects every real-system read to files under a fixture directory. `backend/fixtures/preflight/` carries nine: `ubuntu-22.04`, `ubuntu-24.04`, `wsl2`, `gpu-box`, `gpu-no-driver` (the five the plan's done-when names, each must pass clean) plus `low-disk`, `low-ram`, `no-python`, `stray-db` (one deliberately-failing case per hard gate, per §15.3's check requirement). `backend/test_preflight.py` drives all nine via `--json`, asserts each against its expected outcome, additionally runs the human-readable (non-JSON) path once, and runs a tenth, unfixtured pass against this actual box. **Run and output seen this session:** `python3 backend/test_preflight.py` → `PASS — all fixtures behave as the plan specifies`, all 9 fixtures + human-output path + real-box check individually printed and confirmed. **A genuine finding surfaced by the real-box run, not anticipated when the fixtures were written:** under WSL2, `nvidia-smi` succeeds (driver fact = yes) while `lspci` never sees the paravirtualized GPU (hardware fact = no) — the inverse of the `gpu-no-driver` fixture's pairing. Recorded in §9 Phase 3 as validation, in practice, of why the plan specified three independent facts rather than deriving one from another. **Honesty note, not folded into "tests pass":** `./preflight.sh` run directly against this box (no fixture) correctly exits 1 — not a bug. It refuses on two real facts: no `python3.11`/`3.12` binary exists in this dev environment (venv here is 3.10.12, a gap already on record before this session), and the single-instance guard fires because a `path-db` docker container is running (this box's own dev Postgres) while no `install.state.json` exists at the default `--app-dir=/opt/aivu` — correct, since this box's checkout runs via `deploy.sh` from this repo directory, not the installer's `/opt/aivu` layout. **One bug found and fixed before commit, worth recording:** the `--json` path's `is_wsl` field first emitted the bare word `yes`/`no` instead of a JSON boolean, breaking every JSON consumer including the test's own `json.loads`; caught by running `--json` output through `python3 -m json.tool` before writing the test suite around it, fixed to `true`/`false`. **Pre-existing, unrelated to this change, not touched:** `backend/test_media_auth.py`'s `"admin must retain access"` failure and `frontend`'s `vite.config.ts` `process` typing error — neither exercised by this unit, named here per §15.6/§16 so they are never mistaken for regressions of this work. |
| 2026-08-09 | **Sequencing decision, no code: Phase 4 authoring starts before Phase 3.5's live target exists, deliberately, and the model for it is being switched to Opus.** After Phase 3 closed, briefed the owner on Phase 3.5 per usual practice and flagged that it is the first phase to spend real money and needs a provisioning decision first. **The owner's call: don't decide the cloud question now — write the deployment code first and batch all live verification, including Phase 3.5's own VM, into one later testing session.** This is sound on inspection, not just deferral for its own sake: §9 Phase 3.5 exists to *verify* Phases 4/5/8/11, not to let them be *written* — its own "done when" for Phase 4 already splits into a mocked dry-run half (needs no target) and a real `--yes`-against-Phase-3.5 half ("necessary but not sufficient"), so the plan itself anticipated code landing before the target does. The **"Do not start" language on the last two Current Position blocks was therefore imprecise** — it meant *do not mark ☑/verified*, not *do not author*; corrected going forward. **Recorded, not silently adopted, per §15.4/§15.5:** the risk this accepts is real — up to ~21–26 h across Phases 4/5/8/11 will stack up authored-but-never-run, and if the eventual Phase 3.5 test surfaces a structural problem (the idempotent-resume design not actually resuming, say), the rework could touch all of it at once rather than being caught one phase at a time, which is more expensive than incremental verification would have been. Accepted anyway as the owner's explicit, informed choice. **Model switch, also the owner's call:** Phase 4 splits Opus 5 (question wording, failure taxonomy, and specifically **S-4's inherited Ollama-networking decision** — `docker-compose.yml`'s backend reaches Ollama at `host.docker.internal:11434`, which the planned loopback drop-in refuses even on a dedicated target, three candidates recorded, none chosen) from Sonnet 5 (mechanical step-runner build); this session ran Sonnet 5 throughout Phase 3, and rather than draft Phase 4 provisionally on the wrong model, **the owner is starting a fresh session on Opus 5** to take it from here — this row and the rewritten Current Position block below are written for that session to resume from cold, per §16. **No code changed this row; nothing marked ☑ or ◐.** |

---

## 15. Status discipline — the rules that keep this document true

A plan that drifts out of sync with the code is worse than no plan: it produces
confident work on the wrong thing. These rules are binding on any session — human
or AI — that touches this repository as part of deploy-prep.

### 15.1 Current position

**This block is the single authority on what happens next.** Every other status
marker in this document is a detail view of it. If they disagree, this block and
the changelog win, and the §14 table is the thing that needs correcting.

> ### ▶ CURRENT POSITION — updated 2026-08-09 (fourth update this date; supersedes the third)
>
> | | |
> |---|---|
> | **The mission, because everything below is a detail of it** | Build the **process that instantiates new, independent PATH tenants** — `preflight.sh` → `install.sh` → `verify.sh`, run by a stranger on a fresh Ubuntu box. The default posture of every session is **authoring installer content that will run somewhere else.** Modifying this instance is the exception, allowed only when the change is genuinely applicable to it (§4.1 gate 2), never the deliverable. |
> | **Phase in progress** | **None — Phase 3 closed ☑ 2026-08-09**, joining 7b and 2. Phase 0 (◐) and Phase 1 (◐) remain open but every remaining item in both is blocked on Phase 4/9's install profile. **Phase 4 is next; Phase 3.5 is deliberately deferred (see NEXT ACTION) — do not read that as skipped.** Three of fifteen phases are closed: 7b, 2, 3. |
> | **Last completed unit** | **Phase 3 — `preflight.sh`, commit `13a252a`.** Every §9 Phase 3 deliverable landed as specified, no deviation. Full account, including the WSL2 GPU-detection finding and the honesty note on why a direct real-box run legitimately exits 1: the changelog row two above this block, and §9 Phase 3 itself. **Since then, one more row, no code:** the owner chose to defer Phase 3.5's live target and all downstream verification to a later batch-test session rather than decide the cloud-provisioning question now, and to switch this work to an Opus 5 session starting fresh from this block — see the changelog row directly above this one for the full reasoning, including why "Do not start" on the last two versions of this block was imprecise (it meant *do not verify*, not *do not author*). |
> | **NEXT ACTION** | **Phase 4 — `install.sh` spine, authoring scope only.** §9 Phase 4 in full: the five questions from §5 (exact wording matters — read §5 before drafting them); a step runner where every step is idempotent, reports what it's doing, offers **retry/skip/abort**, and re-reports skipped steps in the final summary; `install.state.json` for resumable re-runs; flag parsing (`--yes`, `--exposure=`, `--ai=`, `--admin-email=`, `--admin-password-file=`, `--skip-models`, `--with-demo`/`--no-demo`, `--port-base=N`, `--app-dir=DIR`, `--reconfigure`, `--uninstall`); creates the `aivu` service user and the §7 tree; `newgrp`/`sg` docker-group handling; a closing summary (URL, admin email, features, disk, indicative cost). **Also decide S-4 here** (inherited from Phase 2c): `docker-compose.yml`'s backend reaches Ollama at `host.docker.internal:11434`, which the planned loopback drop-in refuses even on a dedicated target — three candidates are recorded in S-4, none chosen; this phase must pick one. **Done when, this session's scope:** a dry run against a *mocked* step library produces complete, readable transcripts for a successful install, a retried install, a resumed install, and an aborted install — provable with no target and no money spent. **The plan's other half of done-when — a real `--yes` install on Phase 3.5's disposable target, a no-op second run, a resumed interrupted run — stays explicitly open**, tracked here and in the phase section, not silently dropped; §9 Phase 4 itself already calls the dry run "necessary but not sufficient," so this was anticipated, not invented as a workaround. |
> | **Model for it — deliberately switching, this is why the next session opens fresh** | **Opus 5** for the five questions' exact wording, the failure taxonomy every later phase inherits, and the S-4 decision — §14 calls this out explicitly as an Opus-level call ("what a tenant with a local Ollama is and is not allowed to run"), and a plausible-but-wrong answer here survives review and resurfaces as a support incident, not a quick fix. **Sonnet 5** is fine for the mechanical step-runner scaffolding once the shape is decided. This session ran Sonnet 5 for all of Phase 3 (correctly — pure detection needed no judgment call); Phase 4 is the opposite kind of phase, which is exactly why the owner is opening a new session on Opus rather than having Sonnet draft it provisionally. |
> | **Blocked on** | Nothing code-level — S-4 is Phase 4's own work to decide, not a precondition. The **deferred** items (Phase 3.5's cloud provisioning, and therefore Phase 4's live-install half) wait on a future batch-test session, not on anything blocking authoring now. |
> | **Do not start** | Phases 5, 8, 11 (machine-global, **and** their verification is gated on Phase 3.5, same status as Phase 4's live half — may be *authored* once their own turn in ascending order arrives, may not be *verified* here) · Phases 6, 7, 9–13 · Phase 0 item 2(b) and item 4's verify.sh assertion, Phase 1's `/docs`/`/media` items — blocked on the Phase 0/4 install profile · **Phase 3.5's actual provisioning** — deferred to the batch-test session by the owner's 2026-08-09 decision, not cancelled; do not spin up cloud resources on the strength of this block alone, that decision is still the owner's to reopen. **Do not touch the local instance's networking in any form** — not the frontend bind, not the portproxy rules, not the funnel, not `ufw`, not the Ollama drop-in, not "just to test", not "the operator can run it". §4.1 both gates, §15.6, and three worked examples say so. **Do not "fix" S-6** (dev server on the public funnel — accepted alpha trade-off with a recorded review trigger). **Do not touch `idea/XTTS`** without a fresh ask. |
> | **Open across phases** | **S-4's `app`-profile Ollama bug** — **now Phase 4's own job to resolve, not merely open**; see NEXT ACTION · **Phase 3.5 — no disposable target exists, deliberately deferred** (the gate in front of ~21–26 h of Phases 4/5/8/11's *live* verification; Phase 4's dry-run half can and does proceed without it) · Phase 0 item 2(b) · Phase 0 item 4's verify.sh assertion · S-2's `/docs` half and full `/media` gating · **S-6** (accepted, review at first outside tester or Phase 8) · verify.sh checks 15, 19, 20 exist as standalone `backend/test_*.py` but no suite runs them until Phase 9 · **XTTS's live `:8300` exposure** (`idea/XTTS`, outside this repo) · **S-5 as a product finding** (closed on targets by Phase 8; **no local action — do not re-open it as one**) · **accumulating deferred-verification risk**, named plainly rather than glossed: Phase 4 (and whatever of 5/8/11 follow before the batch-test session) will land unverified against a real box; if that session finds a structural problem, rework may span all of it at once rather than one phase at a time — an accepted tradeoff, not an oversight. |
> | **Watch out** | **A second agent session writes this repo.** Run `git status` and `git log --oneline -10` before editing; do not assume a clean tree is yours or stage files you did not touch. **Three pre-existing failures, none of them regressions:** `backend/test_media_auth.py` fails at `"admin must retain access"` on unmodified `main` (undiagnosed — whoever next touches `media_auth.py` should start there); `frontend/npm run check` reports 1 error (`vite.config.ts`: `Cannot find name 'process'`, missing `@types/node`) plus 28 a11y warnings. Name them; never fold them into "tests pass". **This dev box itself fails `preflight.sh` when run without a fixture** (no python3.11/3.12 installed; single-instance guard trips against the default `--app-dir=/opt/aivu` since this box's install lives in this repo dir, not there) — both correct refusals, not bugs; see §9 Phase 3's honesty note before "fixing" either. **A same-host `curl` is not a reachability test** — Linux short-circuits delivery to its own addresses, so a claim about what is or isn't reachable must come from another device, from `ss -tlnp`'s bind address, or from a Windows-side probe when the "other device" is the funnel's host. This is why the 2026-08-02 `ufw` outage went unnoticed until a browser was opened. **`netsh interface portproxy show v4tov4` on the Windows host is the map of how this box is actually reached** (8001/8002/8080/8090/8103/8110/8111 → the WSL VM's NIC IP), and §6.3.1 fact 2's generic-relay behaviour does **not** apply to any port in it — check there before trusting any reasoning about local reachability. **The funnel is Windows-side and fronts non-PATH services too**; PATH's scripts must never reconfigure `tailscale serve`, and `ufw` inside WSL governs only WSL. **`./deploy.sh restart` has been observed not completing cleanly** (2026-08-02: killed the old backend, never started a new one, no uvicorn afterward; possibly tool-sandbox-related, not diagnosed) — check for a live process rather than assuming. **`docker compose up -d <svc>` refuses to recreate a container Compose did not create** ("name already in use" against a live `path-db`); needs `docker stop`+`rm` first, safe only because the volume holds the data — confirm the container is genuinely disposable before doing that reflexively. **`backend/test_mfa_backup_codes.py` is flaky under sabotage** (passes in seconds normally; three deliberately-broken runs hung >150 s at `POST /api/auth/mfa-verify`; undiagnosed, not reproducible with real code). **MFA note:** `mfa_enforce_all` can lock every account out, and the only recovery is the owner's shell (`./manage.sh user clear-mfa`) — deliberate, recorded 2026-08-02. |

### 15.2 When to update status

Update **at the moment work lands**, not at the end of a session. A session that
crashes after finishing the work but before recording it has produced a plan that
lies, and the next session will redo or skip the work.

Specifically, the instant a unit of work is verified:

1. **Append one row to the Changelog** (§14, bottom). Date, what shipped, and —
   non-negotiable — **any deviation from what this plan said to do, with the
   reason.** The changelog is append-only. Never edit or delete a past row; if
   something was later reverted, add a new row saying so.
2. **Update the §14 table row** — the status glyph, and prefix the delivered
   item inside the "How" cell with ✅ and the date.
3. **Update the phase section in §9** — strike the completed bullet through,
   mark it ✅ **Done \<date\>**, and write *Remaining in this phase:* explicitly.
   A phase is never silently partially done.
4. **Update §6.2** if the work closed a numbered security defect: ✅ **FIXED
   \<date\>**, what shipped, the accepted trade-off, and what is still open
   from that item.
5. **Rewrite the Current position block (§15.1)** — all rows, including the
   date. This is the step most likely to be skipped and the most costly to skip.
   The **NEXT ACTION**, **Why this next** and **Model for it** rows must between
   them answer *what the next unit accomplishes*, *how you will know it is done*,
   *which model it needs and why*, and *any decision the plan leaves open for
   whoever builds it* — because §16's step-3 briefing is written from this block
   alone, by a session with no memory of yours. A NEXT ACTION that only names a
   file has failed this step.
6. **Recompute the estimate total** under §14 when a phase closes.

### 15.3 What "complete" requires

Do not mark anything ☑ or ✅ on the strength of having written the code.
A unit is complete only when **all** of these hold:

- It does what the plan said, **or** the deviation is recorded in the changelog
  with its reason.
- It has one runnable check — `backend/test_<name>.py`, standalone, that fails
  if the defect returns. For a security fix, the check must attempt the actual
  attack, and each defensive layer must be shown to block **on its own**.
- The check was run and passed, in this session, and the output was seen.
- Pre-existing unrelated failures are named rather than absorbed into "tests
  pass."
- It is committed, with the commit hash recorded in the changelog row or the
  Current position block.

Partial work is marked ◐ with the remainder written out. **Never round up.**

### 15.4 Chronological accuracy

- Phases run **in ascending order**. The only sanctioned departures are those
  written in the Sequencing notes above §14, and pulling a *live* defect forward
  — one that is exploitable on the current instance, not merely on a future
  public tenant. S-1 and S-2 qualified; S-3 and S-4 do not.
- Pulling work forward requires saying so in the changelog **and** in the
  Current position block, with the reason it could not wait.
- Dates are absolute (`2026-07-30`), never "today" or "last session."
- The changelog is chronological, oldest first, append-only.
- If you discover a defect that is not in §6.2 or the phase list, add it before
  fixing it, so the record shows what was known when.

### 15.5 When the plan is wrong

It will be, in places. If following it as written would produce a worse result:
say so plainly, state what you are doing instead and why, do that, and record
the deviation in the changelog. Do not silently comply with a stale instruction,
and do not silently improve on it either. §6.2 S-2 is the worked example — the
plan said "make `/api/health` admin-only," which would have broken
`deploy.sh status`, so the payload was gated instead and the departure was
written down.

### 15.6 Never harden the development host

**Apply both §4.1 gates before every change that touches anything outside
`idea/PATH/` — and gate 2 before every hardening change at all, including ones
squarely inside it.**

**Gate 1 — blast radius.** *If this is wrong, what breaks?*

- Only PATH's own processes, containers, volumes, config → **PATH-scoped.**
  Eligible to be applied here. Continue to gate 2.
- Anything else on the machine → **machine-global.** Author it for
  `install.sh`. Do **not** apply it here. Do **not** verify it here.

**Gate 2 — applicability.** *Does this change exist on a tenant, and does it do
the same job here that it does there?*

- Yes to both → apply it here, verify it here.
- Right for a tenant, meaningless here → it is **installer content**, however
  small the diff. Verify on the Phase 3.5 target. Passing gate 1 does not buy an
  exception; Phase 2b passed gate 1 and still took the funnel down twice.
- Needed here, no tenant analogue → **local development configuration.** Keep
  it, never ship it, never mistake it for product hardening.

Four specific traps, each of which has already cost something:

1. **"It only needs root, so hand the commands to the operator."** Needing root
   is a *symptom* of machine-global scope, not a logistics problem to route
   around. Handing over `sudo` commands does not make an out-of-bounds change
   in-bounds — it just moves who runs it. Both 2026-08-02 outages arrived this
   way.
2. **"The check passes, so it worked."** An PATH-scoped check cannot validate a
   machine-global change. `test_phase2a_ollama.py` passed throughout the
   `open-webui` outage because it only asked whether PATH could still reach
   Ollama. Before trusting a check, ask what it would have to look at to notice
   the *worst* thing this change could do — and if it does not look there,
   it is not evidence.
3. **"Nothing else on the box uses it."** Verify that claim against the running
   machine (`ss -tlnp`, `docker inspect`, service configs), not against the
   repo — and note that a service's *runtime* configuration often lives
   somewhere its environment variables do not show. `open-webui`'s
   `OLLAMA_BASE_URL` env var read `/ollama` and told us nothing; its actual
   upstream was set in its own admin settings and only visible in its logs.
4. **"It's PATH's own process, so it's safe to apply here."** True and
   insufficient — that is gate 1 answering a gate 2 question. The follow-up is
   *what job does this do on this box?* If the answer describes local topology
   (a funnel, a portproxy rule, a WSL relay, a hostname that only resolves here)
   rather than the product, the change is not the tenant configuration arriving
   early; it is a different change that happens to share a one-line diff. Phase
   2b is the worked example, and it cost two funnel outages before the gate
   existed to catch it.

**The consequence for "done when":** every machine-global item in §9 must state
which disposable target proves it — a throwaway container, a VM, or a real
fresh cloud instance. "Verified on the development host" is not an acceptable
answer for such an item; it is a sign the item was applied where it should not
have been.

---

## 16. Session resume prompt

Paste this after `/clear` to start a new working session on deploy-prep. It is
deliberately self-contained: it assumes the assistant has no memory of prior
sessions, and it is written to survive being the *only* thing a cold session
knows before it opens the plan.

**Rewritten 2026-08-09.** The previous version opened with the product
description and taught only §4.1's blast-radius gate — in the same phrasing that
let Phase 2b through twice. This one opens with the **mission**, states the
default posture (*you are authoring installer content that runs somewhere else*),
and carries **both** gates plus the standing traps a cold session has repeatedly
re-derived the hard way.

**It stops for a briefing before any work starts.** Step 4 is a hard stop: the
session tells you what the next unit accomplishes, what "done" looks like, which
gate it passes, and which model the plan names for it — then waits. That exists
so you can switch models *before* the work happens rather than discovering
afterwards that a judgment call was made on the wrong one, and so you can
redirect if §15.1 has gone stale. It is the only mechanism that has actually
caught a wrong call before it was executed. Say "go" (or name a different unit)
to release it.

```text
MISSION — read this first, it decides everything else.
You are building the PROCESS that instantiates new, independent PATH tenants:
preflight.sh -> install.sh -> verify.sh, run by a stranger on a fresh Ubuntu box
that will be exposed to the internet. A blank single-tenant instance, no data
carried over from anywhere, one PATH per Linux system. It must support both AWS
Bedrock and local Ollama, plus presentation generation and voice narration, and
the install must be push-button from four commands.

YOUR DEFAULT POSTURE: you are authoring code that will run on SOME OTHER MACHINE,
later. Modifying the instance you are running on is the exception, not the mode.

!! THE MACHINE YOU ARE ON IS NOT A TENANT !!
It is a shared DEVELOPMENT HOST: Windows + WSL2, reached through a Windows-side
Tailscale funnel and static `netsh portproxy` rules. PATH owns 3 of its ~25
listening sockets; the rest are unrelated services other work depends on (a voice
box on :8001, open-webui, ~20 more). It has no Caddy, no systemd install, no
dedicated firewall posture, and it never will. Nothing about its networking
resembles a tenant.

Applying this plan's hardening here has broken things three times: `ufw`
default-deny killed the voice box, an Ollama loopback drop-in killed open-webui,
and binding the frontend to 127.0.0.1 killed the alpha funnel — twice, because
the first gate below said it was safe.

BEFORE APPLYING ANY CHANGE TO THIS BOX, BOTH GATES MUST PASS (§4.1):

  Gate 1 - BLAST RADIUS: if this is wrong, does anything outside PATH break?
    Only PATH's own processes/containers/volumes/config -> continue to gate 2.
    Anything else -> it is machine-global. Author it for install.sh. Do NOT
    apply it here. Do NOT verify it here.

  Gate 2 - APPLICABILITY: does this change exist on a tenant, and does it do the
  same job here that it does there?
    Yes to both -> apply here, verify here.
    Right for a tenant, meaningless here -> INSTALLER CONTENT, however small the
      diff. Verify it on the Phase 3.5 disposable target. Passing gate 1 buys no
      exception - Phase 2b passed gate 1 and still took the funnel down twice.
    Needed here, no tenant analogue -> LOCAL DEV CONFIG. Keep it, never ship it,
      never mistake it for product hardening. (The portproxy rules, the funnel,
      allowedHosts: ['.ts.net'], the wildcard binds portproxy requires.)

  "It's PATH's own process, so it's safe to apply here" is gate 1 answering a
  gate 2 question. Ask what job the change does ON THIS BOX. If the answer
  describes local topology rather than the product, it is not the tenant config
  arriving early - it is a different change wearing the same one-line diff.

STANDING TRAPS - each of these has already cost something:
  - A same-host `curl` is NOT a reachability test. Linux short-circuits delivery
    to its own addresses. Any claim about what is or is not reachable must come
    from another device, from `ss -tlnp`'s bind address, or from a Windows-side
    probe when the "other device" is the funnel's own host.
  - Needing `sudo` is a SYMPTOM of machine-global scope, not a logistics problem.
    "I'll hand you the commands to run" does not bring an out-of-bounds change
    in bounds; it just moves who runs it. Both 2026-08-02 outages arrived that way.
  - A PATH-scoped check cannot validate a machine-global change. Before trusting
    a check, ask what it would have to look at to notice the WORST thing the
    change could do. If it does not look there, it is not evidence.
  - "Nothing else uses it" must be verified against the RUNNING machine
    (ss -tlnp, docker inspect, logs), not the repo. A service's real upstream is
    often not in its environment variables.

Read /home/nick/dev/lucent/idea/PATH/DEPLOYMENT_PLAN.md in full before doing
anything else. It is the authoritative plan. In particular:

  - §4.1 development host vs. deployment target, and the TWO GATES - BINDING,
                              read it first. Worked examples 1-3 are the three
                              outages above.
  - §15.1 CURRENT POSITION  - the single authority on what to do next. Start here.
  - §14 phase table          - every phase, its status glyph, and the model to use.
                              Note the banner: phases 2c/4/5/8/11 are
                              machine-global and must never run against this box.
  - Changelog (end of §14)   - what has actually shipped, and every deviation.
                              Append-only: a later row may reverse an earlier one,
                              so read the last few together.
  - §15.2-15.6              - the binding rules for updating status, what counts
                              as complete, chronological order, what to do when
                              the plan itself is wrong, and §15.6's two-gate
                              discipline.

Then:

1. Run `git status` and `git log --oneline -10` FIRST. A second agent session
   writes this repo. Do not assume uncommitted changes are yours, and do not
   commit files you did not touch.

2. Reconcile the plan against the repo before trusting it. If a commit landed
   that §15.1 and the changelog do not account for, or §15.1 describes something
   already done, say so in the briefing below rather than working from a stale
   position.

3. Know these PRE-EXISTING failures so you neither report them as regressions
   nor absorb them into "tests pass":
     - backend/test_media_auth.py fails at "admin must retain access" on
       unmodified main. Undiagnosed.
     - frontend `npm run check`: 1 error (vite.config.ts, "Cannot find name
       'process'" - missing @types/node) plus 28 a11y warnings.

4. STOP AND BRIEF ME. Do not edit a single file yet. Give me exactly this,
   short - six lines, not an essay:

     - NEXT UNIT      - the one unit of work you are about to do, named plainly.
     - ACCOMPLISHES   - what is true about PATH afterwards that is not true now.
                        Write it as the outcome, not the file list. If it closes
                        a numbered security defect or a §9 done-when criterion,
                        name it.
     - DONE WHEN      - the observable condition you will hold yourself to, and
                        the runnable check that will prove it. If the unit is
                        installer content, say what proves it in the ABSENCE of a
                        target, and what will prove it once Phase 3.5 exists.
     - GATES          - which of the two §4.1 gates this unit passes, and its
                        disposition: apply here / installer content / local dev
                        config. If anything is applied to this box, say in one
                        line why it is applicable here, not just why it is safe.
     - MODEL          - the model the plan names for this unit (§14 / §15.1), the
                        model I am actually running, and whether they match. If
                        not, say which to switch to and why it matters for THIS
                        unit - judgment-heavy vs. well-specified build. If the
                        plan's model is overkill or too weak for what the unit has
                        actually become, say that too.
     - DECISIONS+RISK - anything the plan leaves open that you will have to decide
                        while building, so I can weigh in now instead of reviewing
                        it after ("none" is valid) - and, in one line, what could
                        make this unit expand or fail.

   Then wait. Do not start until I answer. If I say "go", proceed. If I name a
   different unit, do that one instead and note the departure per §15.4.

5. Do the unit. Follow the code philosophy in CLAUDE.md - YAGNI ladder, shortest
   working diff, no unrequested abstractions. If the work turns out materially
   bigger or different than the briefing said, stop and tell me rather than
   silently expanding it.

6. Leave one runnable standalone check under backend/ that fails if the defect
   returns. For security work, attempt the real attack and prove each defensive
   layer blocks on its own. Run it and show me the output. If the unit is
   genuinely unverifiable here (installer content, no target yet), say so
   explicitly and record what WILL verify it - do not invent a check that cannot
   fail.

7. Commit with a conventional-format message, then update the plan per §15.2 -
   all six steps, including rewriting the CURRENT POSITION block. Work is not
   done until the plan says so accurately. Write the next session's NEXT ACTION
   with enough detail that step 4's briefing can be written from it alone.

Report honestly: if something failed, is partially done, or you skipped part of
the scope, say that explicitly rather than rounding up.
```

**Shorter form**, once you trust the loop:

```text
Read /home/nick/dev/lucent/idea/PATH/DEPLOYMENT_PLAN.md, start from §15.1 CURRENT
POSITION, run `git status` first (a second agent session writes this repo).

Mission: build the process that instantiates new independent PATH tenants. You are
authoring installer content that runs on some OTHER machine. This box is a shared
Windows/WSL2 dev host with a Tailscale funnel and netsh portproxy rules - not a
tenant, and never will be. Before applying anything to it, both §4.1 gates must
pass: (1) blast radius - does anything outside PATH break? (2) applicability -
does this change exist on a tenant and do the same job here? Gate 1 alone passed
Phase 2b twice and killed the funnel both times.

Before touching anything, brief me in six lines: the next unit, what it
accomplishes, done-when + the check that proves it, which gate it passes and its
disposition, the model the plan names vs. the one I'm running and whether to
switch, and any open decision plus the risk. Then stop and wait for my go-ahead.

After I say go: do the unit, leave a runnable standalone check under backend/ and
show its output (or say plainly why it is not verifiable here yet), commit, then
update the plan per §15.2 including the CURRENT POSITION block. Report failures
and partial work plainly; pre-existing unrelated failures are test_media_auth.py's
"admin must retain access" and vite.config.ts's `process` typing error - name them,
never fold them into "tests pass".
```
