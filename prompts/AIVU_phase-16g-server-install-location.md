# AIVU Phase 16g: Server installs that cannot fail on their location

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 16f · **Branch:** `phase-16g-server-install-location` · **Worktree:** `../aivu-phase-16g` · **Gate:** review

Nick tested PATH on a lab Ubuntu machine. He followed the README quick start (`git clone … && cd aivu && bash install.sh`, which clones into the home folder) and answered **2) This machine's IP address**. Steps 1-3 ran. Step 4, *Start PATH and make it start at boot*, then failed every time with "the service user aivu cannot read /home/nick/aivu (a folder inside a home directory?)". The **Why**/**Fix** lines blamed sudo, and retry repeated the same failure forever. The design is deliberate: server installs run under a separate `aivu` user from `/opt/aivu` (ADR-0012, ADR-0030). But nothing told him about it until after the slow steps. Only INSTALL.md says it, not the README command he followed. Ubuntu 21.04+ creates home folders with mode 0750, so the check fails on every stock Ubuntu box. The step had already `chown`ed five data folders inside his clone to `aivu` before failing. And no test ever ran a server profile from a home folder: every server harness clones into `/opt/aivu`. This phase makes the location something the installer handles: it detects the problem before anything is installed, offers to move PATH to `/opt/aivu`, and continues from there. It also fixes the messages and the docs, and proves the docs work for a stranger on fresh Ubuntu 22.04 and 24.04.

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, **ADR-0046** (this phase's decisions, Nick 2026-12-26), ADR-0012 (install location per profile), ADR-0021 (installer spine, state, failure taxonomy), ADR-0030 (services and exposure; "a home directory fails with a clear message"), ADR-0036 (doc-run markers, docs run verbatim in VMs), spec §10.2 R6/R12/R15 and §10.3 S8/S9, `install.sh` (`main`), `install/lib/runner.sh` (`run_step`, `failure_field`, `print_plan`), `install/lib/questions.sh` (`ask_q1`, `derive_profile`), `install/lib/services.sh` (`svc_service_user`, `as_svc_user`, `svc_root`, `system_unit_texts`), `install/lib/state.sh`, `install/lib/flags.sh` (`--app-dir`), `install/FAILURES.md`, `manage.sh` (`cmd_exposure`), `README.md` § Install, `docs/guides/INSTALL.md`, `docs/guides/TROUBLESHOOTING.md`, `scripts/incus-docs.sh`, `scripts/incus-matrix.sh`, `scripts/incus-lifecycle.sh`, and the memories on Incus and worktree pitfalls if your session has them.

## Nick's request (verbatim intent, 2026-12-26 23:31 CST)
> I'm testing the installation of PATH on a lab Ubuntu build and got the following error(s) when following the instructions. I want you to evaluate and understand the root cause and then create a phased workload that will modify the instructions and create a world-class user experience so that if they follow the instructions step by step they will not get errors like this during the installation and deployment of PATH.

His transcript (abridged; the full text is in the 16g planning entry of the Phase Log):
```
Your answers
  Reach PATH:    This machine's IP address: 10.78.0.47
  AI:            OpenRouter … Narration: Piper … Demo course: yes
  Install type:  server-ip, in /home/nick/aivu
…
✓ Install system packages and PATH's dependencies (done earlier)
✓ Set up the AI provider (done earlier)
✓ Set up the narration voice (done earlier)
▸ Start PATH and make it start at boot
✓ .env: ports 8110/8111 (database 5433), origin https://10.78.0.47
✓ frontend build is current
  + chown -R aivu:aivu /home/nick/aivu/backend/media      (… uploads, lancedb, voices, models)
✗ Start PATH and make it start at boot failed: the service user aivu cannot read /home/nick/aivu (a folder inside a home directory?); install PATH in /opt/aivu
  Why:  The installer was not allowed to change something it needs to.
  Fix:  Run the installer from a terminal as a user who can use `sudo` (check with `sudo -v`), then retry.
[r]etry, [s]kip this step, or [a]bort? [r]: r
… (identical failure)
```

1. **Root cause:** find it and explain it. **(done at planning; "What exists" below)**
2. **Instructions** that a stranger can follow step by step without hitting this. **(Tasks 5, 6)**
3. **Installer behaviour** that prevents this class of error, a world-class experience. **(Tasks 1-4, 7)**
4. **Proof** that following the instructions step by step gives no such errors. **(Task 8)**

## Decisions already made
- **ADR-0046** (Nick, 2026-12-26 23:37 CST):
  - **Offer to move, do not refuse and do not weaken home privacy.** When a server answer (`ip` or `domain`) meets an app folder the service user cannot read, the installer explains why in plain words **right after question 1, before any step runs**. It offers to move PATH to `/opt/aivu`, prints every sudo command first (S8), carries the answers, `.env` and data, and continues there. The old folder is kept and never deleted. `./manage.sh exposure` does the same when switching from `local` to a server answer. Under `--yes` it stops before installing anything, with the exact command to run (no silent moves). Rejected: refuse with commands only (more typing, questions asked again); an ACL that lets `aivu` traverse the home folder (weakens Ubuntu's private homes, adds a machine change to undo).
  - **Scope:** this failure family plus a word-for-word walk-through of README and INSTALL.md on fresh Ubuntu 22.04 and 24.04 VMs, including the home-folder mistake. Small issues found are fixed here; large ones become follow-ups for Phase 17.
  - **Placement:** after 16f, before 17.

Defaults the phase agent follows (or justifies changing in its own ADR):
- **Where the check runs:** a function such as `location_check` (in a new `install/lib/location.sh` or in `services.sh`), called in `install.sh` `main` after `derive_profile` and **before** `print_plan`, on fresh runs, resumes and `--reconfigure` alike. Resumes matter: `ask_q1` returns early when an answer is saved, which is exactly Nick's case. Also call it in `manage.sh cmd_exposure` after `derive_profile`. It is a no-op for `local`.
- **How "readable" is decided before the user exists:** the `aivu` user does not exist yet on a first run, so do not depend on `sudo -u aivu`. Test whether a non-owner, non-group user could reach the folder: every ancestor of `$APP_DIR` needs `o+x`, and the tree needs `o+r` on what the service reads. Use `namei -m` or a small stat walk. If `aivu` already exists, use the existing `as_svc_user` test as the authority. A folder under `/home/*`, `/root` or a `0700`/`0750` ancestor is the common case, but decide from permissions, not from the path name. A deliberately opened `/home/srv/aivu` must still work.
- **The move ("relocate"):** shown as its own block before the plan, with these consequences: the target (default `/opt/aivu`; `--app-dir=DIR` picks another, which must itself pass the check), that the old folder is kept, and what it costs (the venv is rebuilt there, about a minute with uv's cache). Steps:
  1. `sudo install -d -o "$USER" -g "$(id -gn)" -m 0755 /opt/aivu` (or reuse an empty or matching one; refuse a non-empty foreign folder with a clear message).
  2. Copy the code as a **git clone of the current checkout** (`git clone --no-hardlinks "$APP_DIR" /opt/aivu`, then set `origin` to the source's `origin` URL and check out the same commit). If the source is not a git checkout, fall back to `cp -a` without `.venv` and `node_modules`. Local uncommitted changes: warn and list them; do not copy them silently.
  3. Carry `.env` (0600) and `install.state.json` (0600). Carry the data folders `backend/{media,uploads,lancedb,voices,models}` with `sudo cp -a`, then hand them to the right owner. Resetting the `deps` step's `done` status in the new state is not enough: the venv (absolute paths, Chromium under `PLAYWRIGHT_BROWSERS_PATH=0`) and `frontend/build`/`node_modules` are rebuilt by re-running `deps` and the build, never copied. The database lives in a Docker volume named in `.env` and needs no move. Check that `ai`/`narration` outputs stored under the app folder (Piper voices, `.env` keys) carry over, so those steps stay `done`.
  4. `exec /opt/aivu/install.sh` with the original flags (minus any `--app-dir`), so the run continues there with the answers kept ("Picking up where it stopped").
  5. The old folder gets a short `MOVED-TO-opt-aivu.txt` note. Its data folders that a failed earlier run handed to `aivu` (Nick's state) are given back to `$USER` with a printed `sudo chown -R`, so the user can delete or keep the folder freely.
- **`--yes`:** never moves. It stops with exit 3 **before any step**, printing the one command that does the move (for example `bash install.sh --app-dir=/opt/aivu` from the current folder, if that flag is the move entry point, or the four manual commands). `--dry-run` shows the block and changes nothing.
- **Failure messages:** the late check in `svc_service_user` stays as a safety net but gets a failure key of its own, `location`, in `install/FAILURES.md`. Its Why says the service user cannot read the folder (Ubuntu keeps home folders private), and its Fix gives the command that moves PATH. Add a **"retry cannot help" marker** to the taxonomy (a column or a list of keys) so `run_step` offers only skip/abort, plus the fix, for deterministic failures such as `location`. Check every other `FAIL=permission` site: `permission` must mean sudo or permission trouble, never "wrong folder".
- **Plan screen:** "Install type: server-ip, in /home/nick/aivu" is never printed for a location that will fail. After a move it shows `/opt/aivu`. The "Everything else stays inside …" line names the real folder.
- **Docs, desktop vs server from the first command:** the README Install section shows **two** short command blocks under two headings: "On your own computer" (clone anywhere, answer 3) and "On a server" (the `/opt/aivu` block, answer 1 or 2). A one-line note says that if you cloned into your home folder and choose a server answer, the installer offers to move PATH for you. Question 1's own text (`install/questions.txt`, block `@@ q1`, rendered by `questions.sh:render`) says the same in one line. INSTALL.md's server section explains why (`aivu` user, private homes) and how to recover. TROUBLESHOOTING.md gains an entry for the exact error text Nick saw, with the move command and the "give the data folders back" command. Keep the `doc-run` markers working (ADR-0036).
- **Terminal glyphs:** Nick's paste shows `\u2713`/`\u2717`/`\u25b8` where the installer prints ✓ ✗ ▸. The source prints literal UTF-8 (`install/lib/ui.sh` `ok`/`bad`/`step_line`), so the escapes most likely came from copying out of his terminal, not from the installer. Check it once on the Ubuntu VMs under `LANG=C` / `LC_ALL=POSIX` over SSH. If the glyphs come out garbled there, fall back to ASCII (`OK`, `X`, `>`) when the locale's charmap is not UTF-8 (`locale charmap`), so that tests, logs and transcripts stay readable.

## Goal
Someone who follows README or INSTALL.md step by step on a fresh Ubuntu 22.04 or 24.04 server, cloning wherever the command they copied puts the clone, ends with a working HTTPS PATH and never sees a failure caused by where the clone lives. If they cloned into their home folder, the installer explains this before installing anything, offers the move, and carries on. Every failure that is still possible has an honest Why/Fix and never offers a retry that cannot work.

## What exists (verified 2026-12-26 23:35 CST; re-check before relying on it)
- `install/lib/services.sh:svc_service_user` creates `aivu` (`useradd --system --home-dir /var/lib/aivu`). It `chown -R`s each of `SVC_DATA_DIRS` (`backend/media uploads lancedb voices models`) to `aivu` **first**, and only then tests `as_svc_user test -r …/main.py -a -x …/.venv/bin/python -a -r …/frontend/build/index.js`. On failure it sets `FAIL=permission` and the detail Nick saw. That ordering left `aivu`-owned folders inside his clone.
- `svc_system_units` runs only inside the `services` step, after `deps`, `ai`, `narration`. In `step_services_do`, `svc_env` and the frontend build run before it.
- `system_unit_texts` already sets `ProtectHome=read-only` when `APP_DIR` is under `/home/*` or `/root/*`, so the units half-anticipate home installs; with ADR-0046 that branch should be unreachable (keep it as defence or remove it, and say which in the ADR).
- `install/FAILURES.md` row `permission`: Why "The installer was not allowed to change something it needs to." / Fix "Run the installer … as a user who can use sudo". `runner.sh:run_step` always offers `[r]etry, [s]kip, [a]bort`, default `r`, whatever the failure.
- `install.sh:main`: `APP_DIR="${OPT_APP_DIR:-$ROOT}"`, `machine_preflight`, `state_load`/resume, `ask_questions`, `derive_profile`, `print_plan`, confirm, `run_all_steps`. `ROOT` (where the scripts live) and `APP_DIR` can differ with `--app-dir`. Check what `--app-dir` does today before building on it: it appears only to point at an existing folder, not to copy anything.
- `install/lib/questions.sh:ask_q1` returns at once when `ANSWERS[exposure]` is saved and no flag overrides it. It recommends answer 3 on desktops (`is_desktop`) and answer 1 otherwise. `runner.sh:print_plan` prints `Install type: ${ANSWERS[profile]}, in $APP_DIR`.
- `manage.sh:cmd_exposure` sets `APP_DIR="$SCRIPT_DIR"`, asks Q1 again, runs `services,exposure`, and hits the same wall for a `local` install in `~/aivu` switched to `ip`/`domain`. INSTALL.md promises "You can move between the three kinds of install at any time".
- `README.md` § Install: one block (`git clone …; cd aivu; bash install.sh`) "On your own computer". Question 1 is listed with all three answers. "On a server … PATH lives in /opt/aivu" comes only after the install text, as a pointer to INSTALL.md.
- `docs/guides/INSTALL.md` § "On a server reached by its IP address": "PATH lives in /opt/aivu on servers … do not put it inside a home directory", with the `server-install` doc-run block (`sudo mkdir -p /opt/aivu && sudo chown "$USER": /opt/aivu; git clone … /opt/aivu`).
- Ubuntu 21.04+ `/etc/login.defs` `HOME_MODE 0750` (and `adduser` `DIR_MODE=0750`), so `/home/<user>` gives others no `x`.
- Harnesses: `scripts/incus-docs.sh` runs `server-install` into `/opt/aivu` and `local-install` into `/home/$U/aivu` (Arch). `scripts/incus-lifecycle.sh` uses `APP=/opt/aivu`. `scripts/incus-matrix.sh` uses `GUEST_DIR=/home/aivu/aivu` but runs only `--exposure=local --steps=deps` (and `--steps=ai`). **No harness runs a server profile from a home folder**, which is why this was never seen.
- `ui.sh`: glyphs are literal UTF-8; colour is off when stdout is not a TTY or `NO_COLOR` is set.

## Tasks
1. **Early location check.** Implement the check (defaults above), with unit tests over fixture trees and permission modes (`install/tests/`, using the existing mocked-step harness). Wire it into `install.sh` after `derive_profile` (fresh, resume, reconfigure) and into `manage.sh cmd_exposure`. It must run before any step and before the plan prints a doomed location.
2. **Relocate to `/opt/aivu`.** Build the offered move (defaults above): consequence block, S8-printed sudo commands, git-clone copy, `.env`/state/data carried with modes kept, deps/build marked to re-run, `exec` into the new folder with the original flags. It must be idempotent if interrupted (a half-made `/opt/aivu` is detected and finished or cleanly reported) and never delete the source. Under `--yes`, stop with the command; under `--dry-run`, show it and change nothing. `manage.sh exposure` reuses the same function and then runs `services,exposure` from the new folder. The old folder's user unit (local profile) is disabled as `svc_disable_user_unit` already does.
3. **Recover the state Nick is in now.** A resumed run whose state says `deps/ai/narration done` and whose data folders are owned by `aivu` inside a home clone takes the same move path: the data is copied, ownership in the old folder is given back to `$USER`, and the run continues at `services` in `/opt/aivu` after re-running `deps` there. Add an install test that seeds exactly this state.
4. **Honest failures and retries.** Add `location` to `install/FAILURES.md` and add the retry-cannot-help marker. `run_step` offers skip/abort only for those keys (default `a`), and under `--yes` behaves as today. Reorder `svc_service_user` so the readability test runs **before** any `chown`. Audit every `FAIL=permission` assignment and give each the key that matches its cause. Update `install/tests` expectations.
5. **README and question 1.** Split the README Install section into "On your own computer" and "On a server" with their own blocks and questions-1 answer, keep the five-questions summary, and add the one-line move note. Give question 1's text one line explaining that server answers run PATH from `/opt/aivu` under its own user and that the installer will offer to move it. Keep both under the docs lint (`make check`) and the doc-run markers.
6. **INSTALL.md and TROUBLESHOOTING.md.** INSTALL.md: why servers use `/opt/aivu` (separate user, private home folders), what the installer does if you cloned elsewhere, the manual move for people who prefer it, and `manage.sh exposure` from a home-folder local install. TROUBLESHOOTING.md: an entry titled with the exact old error text and the new `location` message, cause, fix commands, and how to give data folders back.
7. **Glyphs under a non-UTF-8 locale.** Check under `LC_ALL=C` in a VM over a non-TTY and a TTY. If needed, add the ASCII fallback in `ui.sh`, keyed on `locale charmap`, with a test.
8. **Stranger walk-through on fresh Ubuntu (the proof).** Extend the Incus tooling (a mode of `scripts/incus-docs.sh` or a new `scripts/incus-stranger.sh`) to run, in fresh Ubuntu 22.04 and 24.04 VMs (`</dev/null` on `incus launch`, VMs not containers, sized for the box), as a normal sudo user whose home is the distro default `0750`:
   - (a) **README word for word, answering 2 (IP)** from `~/aivu`, accepting the move. It must end healthy at `https://<vm ip>` with `verify.sh` green.
   - (b) the same under `--yes --exposure=ip`. It must stop before any step with the move command, and following that command must then end healthy.
   - (c) the **resume from Nick's state**: run an old build (`main` before this phase) to the failure, abort, update the tree to this branch, run again. It must move and end healthy.
   - (d) **INSTALL.md's server block** into `/opt/aivu`, unchanged behaviour.
   - (e) a **local install in `~/aivu`, then `./manage.sh exposure` → ip**. It must offer the move and end healthy.
   Record every unexpected prompt, warning or error a stranger would see, not just the failures. Fix the small ones in this phase. List the rest as Phase 17 follow-ups with the transcript lines. Keep the VM logs and asciinema casts of (a) under `docs/media/phase-16g/` (short, no secrets, no real keys: use `--ai=none` or a fake key with a mocked validation where the AI step needs one).

## Out of scope
- Running server profiles from a home folder (ACLs, `chmod o+x` on homes, running services as the installing user): rejected in ADR-0046.
- New platforms beyond spec A4. Debian/Fedora/Arch server profiles stay unsupported, though the check must not misfire for `local` there.
- Reworking the installer questions beyond question 1's one-line note.
- Any change to this laptop's live instance (`aivu.service`, `path_pgdata`) or to the shared Ollama. All proof runs in Incus.

## Tests
- `install/tests/`: location check over fixture trees (home 0750, 0700, opened 0755, `/opt`, `/srv`, symlinked app dir, an existing `aivu` user); relocate under `--dry-run`, `--yes` (stops, exit 3, prints the command, nothing changed), interactive yes and no; resume from the seeded failed state; `manage.sh exposure` local→ip; `run_step` offers no retry for `location`; `svc_service_user` tests before it `chown`s.
- The docs lint still passes with the split README blocks; `doc_check.py block` extracts the new blocks.
- `PLAYWRIGHT_BROWSERS_PATH=0 make check` green.
- The Incus walk-through (Task 8) passes all five scenarios on Ubuntu 22.04 and 24.04; its summary table goes in the Phase Log.

## Acceptance criteria
- Nick's exact path (README clone into `~/aivu` on Ubuntu, answer 2) no longer reaches step 1 without the move offer. Accepting it ends with PATH healthy over HTTPS from `/opt/aivu`, and `verify.sh` is green.
- Nick's current lab state (steps 1-3 done in `~/aivu`, `services` failing) recovers by running `bash install.sh` again from `~/aivu` on the new version, with no manual commands except accepting the move.
- `--yes` from a home folder with a server answer changes nothing and prints a command that works when run.
- No failure message says "sudo" when sudo is not the cause; no deterministic failure offers retry.
- README and INSTALL.md, followed word for word in a fresh VM, produce no error and no warning that the docs do not mention.
- Gate **review**: Nick re-runs on his lab Ubuntu box (from his existing `~/aivu`) and confirms it.

## Phase-specific docs
README § Install, `docs/guides/INSTALL.md`, `docs/guides/TROUBLESHOOTING.md`, `install/FAILURES.md`, `docs/AIVU_ARCHITECTURE.md` (installer flow: the location check and relocate), spec §10.2 an amendment R-entry for the relocate behaviour (amends R6/R15), ADR (the phase's own, for implementation choices), CHANGELOG `[Unreleased]`, Phase 17's prompt if the walk-through leaves follow-ups for it.

Then the standard close-out checklist.
