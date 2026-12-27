# Pre-Alembic database fixtures

Plain-SQL dumps of databases created by older PATH commits, used by
`tests/test_migrations.py` to prove that adoption (`app/migrate.py`, ADR-0022)
upgrades them without data loss. All data is fake (`*@fixture.test`).

| File | Commit | Why |
|---|---|---|
| `8749f65.sql` | first commit (2026-06-21) | oldest schema: lacks most later columns and tables |
| `309f6a8.sql` | rebrand to PATH (2026-08-03) | the era of the WSL alpha install (owner question 1) |
| `45eabf4.sql` | last pre-Alembic schema (2026-12-22) | what the live instance and recent installs have |

Each was made by running that commit's own startup (`init_db()` and, where it
exists, `run_migrations()`), then `seed.py` with the commit's backend on
`PYTHONPATH`, then `pg_dump --no-owner --no-privileges --no-comments --inserts`:

```bash
git archive <commit> backend | tar -x -C /tmp/old-<commit>
cd /tmp/old-<commit>/backend
DATABASE_URL=postgresql://test:test@127.0.0.1:<port>/old \
  ~/aivu/backend/.venv/bin/python -c "from app.database import init_db; init_db(); \
  from app.migrations import run_migrations; run_migrations()"
DATABASE_URL=... PYTHONPATH=. ~/aivu/backend/.venv/bin/python <repo>/backend/tests/fixtures/pre_alembic/seed.py
pg_dump -U test --no-owner --no-privileges --no-comments --inserts old > <commit>.sql
```
(`SET transaction_timeout`, `\restrict` and comment lines were stripped so any Postgres 16 client can load them.)
