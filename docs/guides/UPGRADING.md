# Upgrading PATH

**Contents:** [Update an install](#update-an-install-made-by-installsh) · [If an update fails](#if-an-update-fails) · [Versions and what you get](#versions-and-what-you-get) · [How the database is upgraded](#how-upgrades-work) · [Manual upgrade](#upgrade-steps-any-install) · [Installs from before 1.0](#upgrading-an-install-from-before-10)

## Update an install made by install.sh

From the PATH folder (`/opt/aivu` on a server):

```bash
./manage.sh update
```

It does everything below by itself, and stops with nothing changed if any of the first three checks fail:

1. **Checks** that the install is finished (an install with a skipped step must be finished first: `bash install.sh`), and that no tracked file has local changes (it would conflict; commit, stash or discard them).
2. **Looks for a newer version** on the git remote and lists what changed. "PATH is up to date" means there is nothing to do.
3. **Asks** "Back up, then update?" (`--yes` answers yes) and **makes a backup** labelled `before update to <version>`. If the backup fails, the update does not start.
4. **Stops PATH, moves the code** to the new version, **re-runs the installer's dependency and service steps** (new packages, the rebuilt frontend, updated services), lets the backend **migrate the database**, checks the schema, and **starts PATH**.
5. **Runs the health check.** "Updated to …, and every check passes" means done. The backup from before the update stays in the backup folder.

Useful options:

| Command | Does |
|---|---|
| `./manage.sh update --dry-run` | Shows what would change, changes nothing |
| `./manage.sh update --yes` | No question (for a script or a timer) |
| `./manage.sh update --ref=v1.2.0` | Moves to that tag (or branch) instead of the newest release |
| `bash install.sh` | On a finished install, the same as `./manage.sh update` |

**Back up before you try a different AI model** as well, not only before updates. Switching the embed model re-indexes sources as they are searched, and a backup lets you go back cleanly.

## If an update fails

- **Before the code moved** (local changes, no network, the backup failed), nothing changed: fix the cause and run it again.
- **After the code moved,** the message ends with the two commands that go back:
  ```bash
  git -C /opt/aivu checkout <the version you had>
  ./manage.sh restore <the backup made before the update> --confirm=DELETE
  ```
  The restore puts the database and data folders back exactly as they were, then restart PATH (`./manage.sh`). Please also open an issue with the output.
- **Updated, but some checks fail:** each failed line prints its fix ([TROUBLESHOOTING.md](TROUBLESHOOTING.md)). The update itself is complete.

## Versions and what you get

PATH uses semantic versions (`1.4.2`): the first number changes only for changes that need you to do something, the second for new features, the third for fixes. `./manage.sh update` moves to the **newest release of the same major version** (from `1.x` to the newest `1.y`), never to a pre-release, and never across a major version by itself: that takes `--ref=v2.0.0` and a read of the release notes in [CHANGELOG.md](../../CHANGELOG.md). An install that follows a branch (for example `main`) fast-forwards that branch instead.

PATH never checks for updates by itself (no telemetry, no update pings). Run the command when you want to, or schedule it yourself.

## How upgrades work
PATH keeps its database schema under [Alembic](https://alembic.sqlalchemy.org/). Every time the backend starts it brings the database to the version the code expects, by itself:

- **New, empty database:** the full schema is created.
- **Database already under Alembic:** pending revisions are applied (`upgrade head`).
- **Database from an older PATH** (before Alembic): it is *adopted*. Missing tables and columns are added, older enum types get their new values, and the old one-off data fixes run once. Then the schema is compared with what this version needs. If it matches, it is marked as the Alembic baseline and upgraded normally. If not, the backend stops and lists the differences.

Adoption only **adds** things or **loosens** constraints. It never drops a table, a column or a row; columns older versions used but this one does not are left in place.

## Upgrade steps (any install)
For a copy of PATH that was **not** set up by `install.sh` (a developer checkout, or one set up by hand before the installer existed). Run these from the PATH folder (the one with `deploy.sh`).

1. **Back up the database.** The container is `path-db` and the user and database are `path`, unless your `.env` says otherwise (`POSTGRES_USER`, `POSTGRES_DB`):
   ```bash
   mkdir -p ~/path-backups
   docker exec path-db pg_dump -U path -d path -Fc > ~/path-backups/path-$(date +%Y%m%d-%H%M).dump
   ls -la ~/path-backups   # the file should not be empty
   ```
2. **Stop PATH:** `./deploy.sh stop` (or stop the service that runs it).
3. **Get the new code:** `git pull`.
4. **Update dependencies:** `./setup` (or `backend/.venv/bin/pip install -r backend/requirements.txt` and `cd frontend && npm ci`).
5. **Start PATH:** `./deploy.sh` (or start the service). Watch the backend log. You should see one of:
   - `Database schema current` or `Database schema upgraded`: done.
   - `Adopting a pre-Alembic database …`, then `Pre-Alembic database adopted and stamped at baseline 0001`: done. Lines starting `schema note:` are harmless (for example, old unused columns that were kept).
6. **Check:** `./deploy.sh health` should print `schema matches the models, at the Alembic head`. You can also run `cd backend && .venv/bin/python -m app.schema_check` at any time.

### If startup stops with "differs from what this version expects"
Nothing was removed. The message lists the differences (for example `missing column curricula.granularity`), which means the database was changed outside PATH or comes from a version this release does not know. Either:
- go back to the old code (`git checkout <previous commit>`) and keep running it, or restore the backup (below) and report the list in an issue (the "Install problem" template); or
- fix the listed items by hand if you know why they differ, then start again.

### Restoring the backup
```bash
./deploy.sh stop
docker exec -i path-db pg_restore -U path -d path --clean --if-exists < ~/path-backups/path-YYYYMMDD-HHMM.dump
```
Then check out the code version the backup was made with, and start PATH again.

## Upgrading an install from before 1.0

Builds of PATH from before the installer (alpha builds from mid-2026) predate Alembic. They upgrade with the [manual steps](#upgrade-steps-any-install) above, and the backend adopts the old database by itself. Take extra care with the backup, because such an install's data usually exists nowhere else:

1. Start the database (`./deploy.sh up`, or `docker start path-db`), but not the backend yet.
2. Make the backup (step 1 above) and **copy it to another machine or disk**.
3. Note the row counts so you can compare them afterwards:
   ```bash
   docker exec path-db psql -U path -d path -c "select (select count(*) from users) users, (select count(*) from curricula) curricula, (select count(*) from sessions) sessions"
   ```
4. Follow steps 2-6 above. Expect the adoption log lines. The tests prove adoption on databases created by the first commit (June 2026), an August 2026 build and the last pre-Alembic schema (`backend/tests/fixtures/pre_alembic/`).
5. Run the row-count query again; the numbers must be the same.
6. **Model router:** since 1.0, an empty field in **Admin → Model Router** uses the `.env` value, and fields still holding an old built-in default (for example Professor `qwen3.6:27b`, Bedrock region `us-east-1`) were reset to empty so that `.env` applies. A provider choice such as `bedrock`, and any value that is not an old default, are kept; the embedding model is never reset. Open **Admin → Model Router**, check the values shown are what you want, and press **Save**.
7. **Reached from other machines without Caddy** (a tunnel, a reverse proxy you run yourself, or Windows port forwarding into WSL)? Since 1.0 PATH listens on `127.0.0.1` only, and the frontend answers only `localhost` unless told otherwise. Before starting the new version, add to `.env`: `BIND_HOST=0.0.0.0`, `ALLOWED_HOSTS=` your proxy's host name, and `FRONTEND_ORIGIN=` the `https://` address people use. Without these the proxy gets 502 errors. Only do this on a network you trust: with `BIND_HOST=0.0.0.0` the backend and frontend answer anyone who can reach the machine. Moving to a real install (`bash install.sh` on a fresh clone, then `./manage.sh restore` of a backup made with `./manage.sh backup`) is better.

## Configuration file
The backend reads `.env` from the PATH folder however it is started (by `deploy.sh`, by hand with `uvicorn`, or by systemd). Real environment variables override it, and `AIVU_ENV_FILE=/path/to/file` points the backend at a different file.
