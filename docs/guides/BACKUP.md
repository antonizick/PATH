# Backups, restore, updates and uninstall

PATH keeps everything a learner has made in four places: the **database** (accounts, curricula, sessions, reviews, settings), and the folders `backend/media` (narrated decks), `backend/uploads` (files people uploaded) and `backend/lancedb` (the search index of every source). A **backup bundle** holds all four. Lose them and the work is gone, so this is worth ten minutes.

All commands run in the PATH folder (`/opt/aivu` on a server, your clone on your own computer). On a server, run them as the user who installed PATH, or with `sudo`: the data belongs to the service user `aivu`, and the bundle is read through your account.

## Make a backup
```bash
./manage.sh backup
```
It writes one file, `aivu-backup-YYYYmmdd-HHMMSS.tar`, into the backup folder (`BACKUP_DIR` in `.env`; empty means `backups/` in the PATH folder). The file and its folder are readable only by you, because the bundle holds every user's data, including password hashes. Copy it somewhere else as well (another disk, another machine): a backup on the same disk does not survive the disk.

Inside the bundle:

| File | What it is |
|---|---|
| `db.dump` | the whole database (`pg_dump -Fc`) |
| `media.tar.gz`, `uploads.tar.gz`, `lancedb.tar.gz` | the three data folders |
| `meta.json` | when and where it was made, PATH's version, the database revision (Alembic), the embedding model the search index was built with, row counts, and a SHA-256 for every file above |

The bundle does **not** contain `.env` (it holds your secrets and the database password; keep your own copy of it somewhere private), the code, the downloaded voices and models, or Ollama's models.

PATH can be running while you back up. The database dump is consistent; the folders are copied as they are, so a deck being built at that very moment may be missing or half-written. A scheduled backup at a quiet hour avoids that.

`./manage.sh backup list` shows what is in the folder. **Admin → Backups** lists the bundles PATH has made, with the schedule.

## Scheduled backups
The installer sets up a timer: **weekly**, keeping the **newest 8** bundles (older ones are deleted after each new backup). It runs `./manage.sh backup --scheduled`; the line `Backup done` in the journal (`journalctl -u aivu-backup`, or `journalctl --user -u aivu-backup` on your own computer) tells you it worked, and it records the failure there if the database was down.

Change it in `.env`, then apply:
```bash
# .env
BACKUP_SCHEDULE=daily        # or weekly, "Sun 03:00", any systemd calendar expression; off removes the timer
BACKUP_KEEP=14
BACKUP_DIR=/mnt/usb/path-backups
```
```bash
./manage.sh backup schedule apply     # writes the units from .env
./manage.sh backup schedule show      # the next run
./manage.sh backup schedule off       # same as BACKUP_SCHEDULE=off
```
On a server the timer runs as the user who owns `.env` (so it can use Docker and read the data) and is started by the system's timer manager. On your own computer it is a user timer: it runs while you are logged in, and a run missed while the computer was off happens at your next login. An update always makes its own backup first, whatever the schedule says.

## Restore
```bash
./manage.sh restore /path/to/aivu-backup-20261222-031500.tar
```
Restore works on any PATH of the same or a newer version: install PATH first on the new machine (`bash install.sh`, any answers; the demo course can be left out), then restore. In order, it:

1. checks every file against `meta.json` (a damaged or truncated bundle is refused, nothing is changed) and refuses a bundle made by a **newer** PATH than this one (update first);
2. if this PATH already holds data (more than the installer's own admin account), tells you what it would replace and **asks you to type `DELETE`**. Scripts pass `--confirm=DELETE`; `--yes` alone never deletes;
3. stops PATH, empties the database and loads the dump, replaces the three folders (owned by the service user again), and runs the migrations (`alembic upgrade head`), so a bundle from an older PATH is upgraded;
4. compares the embedding model of the bundle with this PATH's setting and says so if they differ (search keeps working; older vectors move to the new model as sources are used);
5. starts PATH again if it was running.

Then run `./manage.sh health`. Accounts, the admin password and every curriculum are the bundle's: the installer's own admin account is replaced by the one in the backup. Sign-in tokens issued before are invalid because the new install has its own `JWT_SECRET`; people just sign in again.

**No pre-restore copy is kept.** If you are not sure, `./manage.sh backup` first.

## Update
```bash
./manage.sh update            # asks once; --yes to skip, --dry-run to look, --ref=v1.2.0 for a particular release
```
Or run `bash install.sh` again on a finished install: it tells a finished install from an unfinished one (an unfinished one is resumed) and updates the finished one. Update:

1. fetches, and says **"up to date"** and stops if nothing is newer. A checkout on a release tag moves to the newest release tag of the same major version (no pre-releases); on a branch it fast-forwards to the branch's remote. It refuses if tracked files have local changes;
2. takes a **backup labelled `before update to <version>`** (if that fails, nothing is updated);
3. stops PATH, moves the code, then re-runs the installer's dependency and service steps (new packages, a rebuilt frontend, units, restart), which migrates the database when the backend starts;
4. runs the schema check and the whole verification suite, and tells you the exact commands to go back (`git checkout <old>` and `./manage.sh restore <the backup> --confirm=DELETE`) if something fails.

## Uninstall
```bash
./manage.sh uninstall         # or: bash install.sh --uninstall
```
It first prints **exactly** what it will remove, what it will not touch, and what holds your data, and asks. Your data is asked about **separately** and is deleted only if you type `DELETE` (scripts: `--yes --confirm=DELETE`; `--yes` alone keeps it):

- *Always removed:* the systemd units (PATH's and the backup timer), the database container, the Python environment, `node_modules`, the frontend build, the downloaded voices and models, `install.state.json`; on a server also Caddy's PATH configuration (your earlier Caddyfile is put back), the firewall rules for ports 80 and 443 that PATH added, and the service user `aivu`.
- *Never touched:* the PATH folder itself, `.env` (it holds the database password), your backups, Ollama and its models, Docker and every installed package. SSH access is never touched.
- *Only after typing `DELETE`:* the database volume (`DB_VOLUME`, `path_pgdata` by default) and `backend/media`, `backend/uploads`, `backend/lancedb`.

If you decline, the data folders are handed back to your account (not the service user), the volume stays, and `bash install.sh` in the same folder brings PATH back with the same data. Delete the PATH folder yourself once you no longer need it.

## Moving to a new machine
Install PATH there, copy the newest bundle over (and your `.env` if you want the same settings), `./manage.sh restore <bundle>`, then `./manage.sh health`. If the address people use changes, run `./manage.sh exposure`.

## Not covered
Backups to cloud or object storage, encryption of the bundle file itself (use an encrypted disk, or `gpg -c` the file), and Ollama's models (re-pull them: `ollama pull <model>`).
