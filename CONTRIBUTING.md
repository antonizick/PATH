# Contributing to PATH

Thanks for helping. PATH (Personalized Adaptive Training Hub; repository `aivu`) is a self-hosted, local-first AI tutor. It is **pre-1.0**: the installer is still being built, so setup is manual for now (see the README).

By contributing you agree that your contribution is licensed under **AGPL-3.0-or-later**, the project's licence (`LICENSE`, `NOTICE`). A `Signed-off-by:` line (DCO style, `git commit -s`) is welcome but not required.

## Development setup
```bash
git clone https://github.com/antonizick/aivu.git && cd aivu
./setup                 # checks system deps, creates .env, backend/.venv and frontend/node_modules
./deploy.sh             # Postgres, backend, frontend (ports come from .env)
```
Requirements: Docker with Compose v2, Python 3.12 (uv's is fine), Node 22+, ffmpeg. Use your own `.env` ports if another PATH instance is running on the machine.

Checks to run before a pull request:
```bash
make setup     # once: backend/.venv (Python 3.12 via uv, with test tools) and frontend deps
make check     # ruff lint + format check, shellcheck, docs lint, pytest, svelte-check (zero warnings), frontend build, axe accessibility tests, gitleaks
```
`make test` runs the backend tests only (build the frontend first with `make frontend`: the accessibility tests serve `frontend/build`), `make fmt` formats the backend, `make lint` is ruff + shellcheck. You need Docker: the tests start a throwaway `postgres:16-alpine` on a random loopback port and never touch your dev database (or set `AIVU_TEST_DATABASE_URL` to a Postgres you run; a unique database is created and dropped). Install `shellcheck` and `gitleaks` locally (CI installs them). To refresh the pinned lock after editing `backend/requirements.txt`: `cd backend && uv pip compile requirements.txt --universal --python-version 3.12 --generate-hashes -o requirements.lock`.

**Documentation** is part of a change. The user docs are `README.md`, `SECURITY.md` and `docs/guides/`; write them for someone who has never seen PATH. `make docs` (part of `make check`, `scripts/doc_check.py`) checks every relative link and `#anchor`, that each `./manage.sh`, `./deploy.sh`, `./verify.sh` and `bash install.sh` mention names a real command or flag, and that every installer failure key in `install/FAILURES.md` has its section in TROUBLESHOOTING. `scripts/incus-docs.sh ubuntu|arch` follows the README and INSTALL guide literally in a fresh VM (the blocks after `<!-- doc-run: NAME -->` markers run verbatim); the `ubuntu` run also re-records `docs/media/install-ubuntu-2404.cast`. README screenshots in `docs/images/` are taken from a scratch instance with the demo course.

Add new tests as ordinary pytest functions in `backend/tests/`. The older `tests/checks/test_*.py` scripts are run by `tests/test_checks.py` (see ADR-0019). Optional: `pre-commit install` for whitespace and secret-scan hooks.

## Schema changes (Alembic)
Every change to `backend/app/models.py` that changes the database ships an Alembic revision in the same pull request (ADR-0022). The backend migrates itself at startup (`app/migrate.py`); you only run Alembic to author a revision:
```bash
cd backend
DATABASE_URL=postgresql://…/scratch .venv/bin/alembic upgrade head        # an empty scratch DB, not your dev data
DATABASE_URL=postgresql://…/scratch .venv/bin/alembic revision --autogenerate --rev-id 0003 -m "what changed"
```
Read the generated file and fix it by hand: autogenerate misses renames, enum label changes (`ALTER TYPE … ADD VALUE`) and data backfills. Revisions are **additive and safe for existing data**: add columns nullable or with a server default, backfill in the revision, never drop a column or table holding user data without an ADR. Keep `downgrade()` honest (or raise, as the baseline does). A revision that adds columns lists them as `ADDED_COLUMNS = (("table", "column"), …)` (see `0003`): adoption checks a pre-Alembic database against the baseline and lets the upgrade add those. `make test` proves it: `tests/test_migrations.py` fails if a fresh `upgrade head` differs from the models, and adopts the pre-Alembic fixtures. `python -m app.schema_check` compares any database (from `DATABASE_URL` or `.env`) with the models.

## How work is organised
Work follows a phased plan: `AIVU_IMPLEMENTATION_PLAN.md` holds the phase table, status and log; each phase has a prompt in `prompts/`; decisions are recorded in `docs/AIVU_DECISIONS.md`; the spec is `docs/AIVU_SPECIFICATION.md` (its Amendments override earlier sections). Maintainers drive phases with the `/phase` command in Claude Code (`.claude/commands/phase.md`). For an outside contribution, open an issue first for anything larger than a small fix.

## Conventions
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/) (`feat(installer): …`, `fix(security): …`, `docs(plan): …`), subject ≤ 72 characters.
- **Code:** minimum code that works; no unrequested abstractions. Configuration lives in `backend/app/config.py` with an `.env.example` entry; no hardcoded ports, paths or hostnames.
- **Model calls** go through the router (`ModelRole`), outbound URL fetches through `net_fetch.py` (SSRF guard).
- **Security baseline:** loopback binds by default, no default credentials in new code, no telemetry. Read `SECURITY.md`.
- **Never commit** secrets, personal data, recordings, model weights or `.env` files. The pre-commit secret scan is a backstop, not a licence to try.
- **Documentation is part of the change:** update the README, `CHANGELOG.md` (`[Unreleased]`) and any affected doc in the same pull request.

## Continuous integration

Two workflows run on every push and pull request.

| Workflow | What it proves | Run it yourself |
|---|---|---|
| `ci.yml` | the code gate: `make check` (lint, tests, shellcheck, docs lint, frontend, secret scan) | `make check` |
| `install.yml` → **install** (Ubuntu 22.04 and 24.04, each with `--ai=none` and with one tiny Ollama model) | a clean `bash install.sh --yes` finishes, the demo course is installed, and `./verify.sh --json` reports no failed check; with Ollama, checks 6, 7, 12 and 18 really pass | `scripts/ci-install.sh none` or `ollama` |
| `install.yml` → **posture** | the server profile (`--exposure=ip`: Caddy, ufw, system units) answers only on 22, 80 and 443 from a second container, then a drill publishes the database on `0.0.0.0` and the same probe must fail check 16 | `scripts/ci-posture.sh` |
| `install.yml` → **hosted AI** (OpenRouter, Bedrock) | the same install with a hosted lane; skipped, and green, when the repository has no secrets (a fork) | `OPENROUTER_API_KEY=… scripts/ci-install.sh openrouter` |

The two scripts **change the machine they run on** (packages, Docker, units, a firewall). Run them on a throwaway VM, not on your own computer: `scripts/incus-matrix.sh --distro=ubuntu-2404 --full` does exactly that in an Incus VM and deletes it. Each job uploads its logs and `verify.json` as an artefact (14 days). To run one job from your machine, push a branch and use **Actions → Install → Run workflow**.

For hosted lanes, set the repository secrets `OPENROUTER_API_KEY`, or `AIVU_AWS_ACCESS_KEY` and `AIVU_AWS_SECRET_KEY` (and the variable `AWS_REGION`); use keys with a small spend cap.

**Before a release**, run the wider gate on a machine with Incus: `scripts/incus-matrix.sh --all --services`. It repeats the full install and the verification suite on Ubuntu 22.04 and 24.04, Debian 12, Fedora and Arch, then the Ubuntu server scenarios (`ip` with its failure drills, `domain` against a test ACME CA, `local`). Logs go to `build/incus/` and `build/incus-services/`.

## Reporting problems
Bugs and feature requests: GitHub issues (templates provided). Security problems: **not** a public issue; see `SECURITY.md`.

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
