#!/usr/bin/env python3
"""The database half of `./manage.sh backup | restore` (Phase 12, ADR-0033).

manage.sh does the file work (pg_dump, tar, checksums); this script answers the
questions only the application can: which Alembic revision and embed space the
data belongs to, whether the database already holds someone's data, and the
`backups` table that Admin → Backups lists.

    cd backend && .venv/bin/python scripts/backup_tool.py meta --dir D --kind K   # JSON for meta.json (hashes D's files)
    ...                                  backup_tool.py verify --dir D     # exit 0 when D's files match its meta.json
    ...                                  backup_tool.py describe --dir D [--embed-only]
    ...                                  backup_tool.py compat --dir D     # exit 0 when this PATH can read D's schema
    ...                                  backup_tool.py populated     # exit 0 when it holds more than the installer's own admin
    ...                                  backup_tool.py register --label L --location P --size N
    ...                                  backup_tool.py forget --location P
    ...                                  backup_tool.py embed          # "provider|model" the app uses now
    ...                                  backup_tool.py migrate        # alembic upgrade head (adopts an old database)

It only reads, except `register`, `forget` and `migrate`. It never opens the
vector store (a listing of its folder is enough), so running it as another user
than the service user cannot leave files behind in it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import sys
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True  # run as root by a timer: leave no root-owned .pyc in the app
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlalchemy as sa  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import __version__  # noqa: E402
from app.database import engine  # noqa: E402
from app.models import Backup  # noqa: E402


def embed_space() -> dict:
    """The active embed space (provider, model) and the dimensions on disk for it.

    The dimension is in the vector tables' names (`chunks__<provider>__<model>__<dim>`,
    app/vectorstore.py); the legacy nomic space is the table `chunks`, 768 wide.
    """
    from app import vectorstore
    from app.providers.router import configured_embed

    provider, model = configured_embed()
    store = Path(vectorstore._DB_DIR)
    tables = (
        sorted(p.name[: -len(".lance")] for p in store.glob("*.lance")) if store.is_dir() else []
    )
    dims = []
    for name in tables:
        if name == vectorstore.LEGACY_TABLE:
            if (provider, model) == (vectorstore.LEGACY_PROVIDER, vectorstore.LEGACY_MODEL):
                dims.append(vectorstore.LEGACY_DIM)
        elif name.startswith(
            f"chunks__{vectorstore._sanitize(provider)}__{vectorstore._sanitize(model)}__"
        ):
            dims.append(int(name.rsplit("__", 1)[1]))
    return {
        "provider": provider,
        "model": model,
        "dim": dims[0] if dims else None,
        "tables": tables,
    }


def alembic_revision() -> str | None:
    with engine.connect() as conn:
        if "alembic_version" not in sa.inspect(conn).get_table_names():
            return None
        return conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()


def counts() -> dict:
    out = {}
    with engine.connect() as conn:
        tables = set(sa.inspect(conn).get_table_names())
        for t in ("users", "curricula", "sources"):
            out[t] = (
                conn.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar() if t in tables else 0
            )
    return out


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def cmd_meta(a: argparse.Namespace) -> int:
    from app.migrate import head_revision

    files = {
        p.name: {"sha256": _sha256(p), "bytes": p.stat().st_size}
        for p in sorted(Path(a.dir).iterdir())
        if p.is_file() and p.name != "meta.json"
    }
    print(
        json.dumps(
            {
                "format": 1,
                "kind": a.kind,
                "created": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z"),
                "host": socket.gethostname(),
                "path_version": __version__,
                "alembic_revision": alembic_revision(),
                "alembic_head": head_revision(),
                "embed_space": embed_space(),
                "counts": counts(),
                "files": files,
            },
            indent=2,
        )
    )
    return 0


def _read_meta(d: str) -> dict:
    return json.loads((Path(d) / "meta.json").read_text())


def cmd_verify(a: argparse.Namespace) -> int:
    meta, bad = _read_meta(a.dir), []
    for name, info in meta.get("files", {}).items():
        p = Path(a.dir) / name
        if not p.is_file():
            bad.append(f"{name}: missing")
        elif _sha256(p) != info["sha256"]:
            bad.append(f"{name}: checksum differs")
    for line in bad:
        print(line, file=sys.stderr)
    return 1 if bad or not meta.get("files") else 0


def cmd_describe(a: argparse.Namespace) -> int:
    m = _read_meta(a.dir)
    e = m["embed_space"]
    if a.embed_only:
        print(f"{e['provider']}|{e['model']}|{e.get('dim') or ''}")
        return 0
    c = m.get("counts", {})
    print(f"made {m['created']} on {m['host']} ({m['kind']}), PATH {m['path_version']}")
    print(
        f"database revision {m['alembic_revision']}; embed space {e['provider']}/{e['model']} ({e.get('dim') or '?'} dims)"
    )
    print(
        f"{c.get('users', 0)} users, {c.get('curricula', 0)} curricula, {c.get('sources', 0)} sources"
    )
    return 0


def cmd_compat(a: argparse.Namespace) -> int:
    """A bundle whose revision this code has never heard of came from a newer PATH."""
    from alembic.script import ScriptDirectory
    from alembic.util.exc import CommandError

    from app.migrate import alembic_config

    rev = _read_meta(a.dir).get("alembic_revision")
    if rev is None:
        return 0  # a pre-Alembic database: the backend adopts it
    try:
        ScriptDirectory.from_config(alembic_config()).get_revision(rev)
    except CommandError:
        return 1
    return 0


def cmd_populated(_: argparse.Namespace) -> int:
    c = counts()
    print(f"{c['users']} users, {c['curricula']} curricula, {c['sources']} sources")
    # A fresh install holds one account (the installer's admin); that is nothing to protect.
    return 0 if (c["users"] > 1 or c["curricula"] or c["sources"]) else 1


def cmd_register(a: argparse.Namespace) -> int:
    with Session(engine) as db:
        db.add(Backup(label=a.label, location=a.location, size_bytes=a.size))
        db.commit()
    return 0


def cmd_forget(a: argparse.Namespace) -> int:
    with Session(engine) as db:
        for row in db.exec(select(Backup).where(Backup.location == a.location)).all():
            db.delete(row)
        db.commit()
    return 0


def cmd_embed(_: argparse.Namespace) -> int:
    e = embed_space()
    print(f"{e['provider']}|{e['model']}|{e['dim'] or ''}")
    return 0


def cmd_migrate(_: argparse.Namespace) -> int:
    from app.migrate import migrate

    print(migrate(engine))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("populated", cmd_populated), ("embed", cmd_embed), ("migrate", cmd_migrate)):
        sub.add_parser(name).set_defaults(fn=fn)
    m = sub.add_parser("meta")
    m.add_argument("--dir", required=True)
    m.add_argument("--kind", default="manual")
    m.set_defaults(fn=cmd_meta)
    for name, fn in (("verify", cmd_verify), ("describe", cmd_describe), ("compat", cmd_compat)):
        v = sub.add_parser(name)
        v.add_argument("--dir", required=True)
        if name == "describe":
            v.add_argument("--embed-only", action="store_true")
        v.set_defaults(fn=fn)
    r = sub.add_parser("register")
    r.add_argument("--label", required=True)
    r.add_argument("--location", required=True)
    r.add_argument("--size", type=int, default=0)
    r.set_defaults(fn=cmd_register)
    f = sub.add_parser("forget")
    f.add_argument("--location", required=True)
    f.set_defaults(fn=cmd_forget)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
