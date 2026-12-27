"""Just-in-time embedding migration.

Changing the embed model takes effect immediately: new ingestion and every query
go straight to the newly-configured ("active") space. Chunks already stored in
the previous ("legacy") space migrate lazily — a source is re-embedded the first
time a query actually needs it, and never otherwise. Sources nobody touches again
cost nothing.

This works because every retrieval path in the app is scoped by ``curriculum_id``
or ``source_id`` (see the call sites in routers/{search,learn,professor,tests}.py),
so the exact slice a query needs is known before the search runs.

Migration state is the data itself: a source with rows in the active space is
migrated. That holds only because each source is written in a single ``store_rows``
call, so a source is never half-present.

Two escape hatches remain for the admin:
  * ``drain_all()`` — migrate everything left, for when you want the old space
    gone (e.g. before decommissioning a provider) rather than amortised.
  * ``reclaim()``  — drain, then drop the legacy table and point the legacy
    pointer at the active space.

# lucent: in-process locks + in-memory drain progress — single backend process.
#   Move the lock to a DB advisory lock and progress to a table before running
#   more than one worker.
"""

import logging
import threading
from pathlib import Path
from typing import Any, Optional

from . import vectorstore as vs
from .embeddings import batch_embed
from .providers.router import configured_embed, legacy_embed, set_legacy_embed

log = logging.getLogger("path.backfill")

_BATCH = 64

# A source larger than this is migrated in the background instead of blocking the
# request that triggered it. That query runs without the source; the next one has
# it. Whole-source atomicity is preserved either way — only the waiting changes.
_INLINE_MAX_CHUNKS = 2000

_locks: dict[tuple[str, str, int], threading.Lock] = {}
_locks_guard = threading.Lock()

_drain_lock = threading.Lock()
_drain: dict[str, Any] = {"status": "idle", "done": 0, "total": 0, "error": ""}


def _desc_str(desc: tuple[str, str]) -> str:
    return f"{desc[0]}/{desc[1]}"


def _lock_for(to: tuple[str, str], source_id: int) -> threading.Lock:
    """Per-(space, source) lock — two concurrent queries touching the same cold
    source must not both re-embed it into duplicate rows. Per-source rather than
    global so an unrelated query never waits behind someone else's migration."""
    key = (to[0], to[1], source_id)
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = _locks[key] = threading.Lock()
        return lock


def _migrate_source(
    frm: tuple[str, str], to: tuple[str, str], source_id: int, *, inline: bool = True
) -> int:
    """Re-embed one source from *frm* into *to*. Returns chunks migrated.

    Idempotent and safe to call from any request thread.
    """
    if vs.has_source(*to, source_id):
        return 0

    with _lock_for(to, source_id):
        if vs.has_source(*to, source_id):  # another thread won the race while we waited
            return 0

        pending = vs.count_source_rows(*frm, source_id)
        if pending == 0:
            return 0

        if inline and pending > _INLINE_MAX_CHUNKS:
            log.info(
                "Source %d too large to migrate inline (%d chunks) — backgrounding",
                source_id,
                pending,
            )
            threading.Thread(
                target=_migrate_source,
                args=(frm, to, source_id),
                kwargs={"inline": False},
                daemon=True,
            ).start()
            return 0  # the background thread blocks on this lock until we exit

        rows = vs.read_source_rows(*frm, source_id)
        vectors: list[list[float]] = []
        for i in range(0, len(rows), _BATCH):
            vectors.extend(
                batch_embed([r["text"] for r in rows[i : i + _BATCH]], provider=to[0], model=to[1])
            )

        # One add for the whole source — a partial write would read as "migrated".
        vs.store_rows(*to, [{**r, "vector": v} for r, v in zip(rows, vectors)])
        log.info(
            "Migrated source %d: %d chunks %s → %s",
            source_id,
            len(rows),
            _desc_str(frm),
            _desc_str(to),
        )
        return len(rows)


def ensure_scope(*, curriculum_id: Optional[int] = None, source_id: Optional[int] = None) -> None:
    """Migrate whatever this query's scope still holds in the legacy space.

    No-op in the steady state (legacy == active), which is one cheap cached config
    read. Failures are logged, not raised: a query degraded to the chunks already
    migrated beats a 500.
    """
    frm, to = legacy_embed(), configured_embed()
    if frm == to:
        return

    if source_id is not None:
        ids = [source_id]
    elif curriculum_id is not None:
        ids = vs.source_ids_for_curriculum(*frm, curriculum_id)
    else:
        # No unscoped retrieval exists today. If one is ever added it needs
        # drain_all() first — there is no slice to migrate here.
        log.warning("Unscoped search during embed migration — results limited to migrated sources")
        return

    for sid in ids:
        try:
            _migrate_source(frm, to, sid)
        except Exception:  # noqa: BLE001 — one bad source must not fail the query
            log.exception("Lazy migration failed for source %d", sid)


# ── Admin: drain + reclaim ────────────────────────────────────────────────────


def status() -> dict[str, Any]:
    """Migration state for Admin → Model Router."""
    frm, to = legacy_embed(), configured_embed()
    with _drain_lock:
        st = dict(_drain)
    st["active"] = _desc_str(to)
    st["legacy"] = _desc_str(frm)
    st["migrating"] = frm != to
    if frm != to:
        remaining = [s for s in vs.all_source_ids(*frm) if not vs.has_source(*to, s)]
        st["pending_sources"] = len(remaining)
        st["legacy_rows"] = vs.count_rows(*frm)
    else:
        st["pending_sources"] = 0
        st["legacy_rows"] = 0
    return st


def drain_all(*, reclaim_after: bool = False) -> dict[str, Any]:
    """Migrate every source still in the legacy space, in the background.

    Optional — lazy migration covers what is actually used. Run this only to
    retire the old space. Billable per token on a hosted target, and unlike the
    lazy path it pays for sources that may never be queried.
    """
    with _drain_lock:
        if _drain["status"] == "running":
            return status()
    frm, to = legacy_embed(), configured_embed()
    if frm == to:
        return {
            **status(),
            "message": "Nothing to migrate — the active embed space is already the only one.",
        }

    with _drain_lock:
        _drain.update(status="running", done=0, total=0, error="")
    threading.Thread(target=_run_drain, args=(frm, to, reclaim_after), daemon=True).start()
    return status()


def _run_drain(frm: tuple[str, str], to: tuple[str, str], reclaim_after: bool) -> None:
    try:
        ids = vs.all_source_ids(*frm)
        with _drain_lock:
            _drain["total"] = len(ids)
        for n, sid in enumerate(ids, 1):
            _migrate_source(frm, to, sid, inline=False)
            with _drain_lock:
                _drain["done"] = n

        if reclaim_after:
            _reclaim(frm, to)
        with _drain_lock:
            _drain["status"] = "done"
        log.info("Drain complete: %s → %s (%d sources)", _desc_str(frm), _desc_str(to), len(ids))
    except Exception as exc:  # noqa: BLE001 — report without touching the legacy space
        log.exception("Drain failed")
        with _drain_lock:
            _drain.update(status="error", error=str(exc))


def _reclaim(frm: tuple[str, str], to: tuple[str, str]) -> None:
    """Drop the legacy space once everything is migrated. Refuses if anything is
    left — dropping it would destroy chunks recoverable only by re-ingesting the
    original documents."""
    leftover = [s for s in vs.all_source_ids(*frm) if not vs.has_source(*to, s)]
    if leftover:
        raise RuntimeError(
            f"{len(leftover)} source(s) not yet migrated — refusing to drop the legacy embed space"
        )
    set_legacy_embed(*to)  # persists + drops the config cache
    vs.drop_space(*frm)
    log.info("Reclaimed legacy embed space %s", _desc_str(frm))


def reclaim() -> dict[str, Any]:
    """Drain everything remaining, then drop the legacy space."""
    return drain_all(reclaim_after=True)


if __name__ == "__main__":
    """Runnable check: lazy migration end-to-end against a fake embedder.

    Run from backend/: python3 -m app.backfill
    """
    import random
    import shutil
    import sys
    import tempfile
    import time

    OLD, NEW = ("ollama", "nomic-embed-text"), ("bedrock", "titan-v2")
    OLD_DIM, NEW_DIM = 768, 1024
    calls = {"texts": 0}

    def fake_embed(texts, *, provider=None, model=None):
        calls["texts"] += len(texts)
        return [[random.random() for _ in range(NEW_DIM)] for _ in texts]

    tmp = Path(tempfile.mkdtemp())
    try:
        mod = sys.modules[__name__]
        # vectorstore.search() does `from .backfill import ensure_scope`; without
        # this it would import a second, unpatched copy of this module.
        sys.modules[f"{__package__}.backfill"] = mod
        vs._DB_DIR = tmp / "lancedb"
        mod.batch_embed = fake_embed
        mod.configured_embed = lambda: NEW
        vs._active_desc = lambda: NEW
        legacy = [OLD]  # mutable so reclaim's set_legacy_embed can flip it
        mod.legacy_embed = lambda: legacy[0]
        mod.set_legacy_embed = lambda p, m: legacy.__setitem__(0, (p, m))

        # Seed the OLD space: sources 1 and 2 in curriculum 10, source 3 elsewhere.
        random.seed(7)
        for sid, cid, n in ((1, 10, 5), (2, 10, 3), (3, 20, 4)):
            vs.add_chunks(
                sid,
                cid,
                [f"s{sid} chunk {i}" for i in range(n)],
                [[random.random() for _ in range(OLD_DIM)] for _ in range(n)],
                embed_desc=OLD,
            )

        st = status()
        assert st["migrating"] and st["pending_sources"] == 3, st

        # A curriculum-scoped query migrates only that curriculum's sources.
        qv = [random.random() for _ in range(NEW_DIM)]
        hits = vs.search(qv, curriculum_id=10, k=10)
        assert calls["texts"] == 8, calls  # sources 1+2 only, not 3
        assert len(hits) == 8 and {h["source_id"] for h in hits} == {1, 2}
        assert vs.count_source_rows(*NEW, 3) == 0  # untouched source cost nothing

        # Re-querying is free — presence in the new space is the migrated flag.
        vs.search(qv, curriculum_id=10, k=10)
        assert calls["texts"] == 8, calls

        # Source-scoped query migrates just that source.
        assert vs.search(qv, source_id=3, k=10) and calls["texts"] == 12, calls

        # Metadata survives the migration.
        row = [r for r in vs.read_source_rows(*NEW, 1) if r["ordinal"] == 0][0]
        assert row["text"] == "s1 chunk 0" and row["curriculum_id"] == 10

        # Concurrent cold queries must not double-write.
        vs.add_chunks(
            4,
            30,
            [f"s4 chunk {i}" for i in range(6)],
            [[random.random() for _ in range(OLD_DIM)] for _ in range(6)],
            embed_desc=OLD,
        )
        threads = [
            threading.Thread(target=vs.search, args=(qv,), kwargs={"curriculum_id": 30, "k": 10})
            for _ in range(4)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert vs.count_source_rows(*NEW, 4) == 6, vs.count_source_rows(*NEW, 4)
        assert calls["texts"] == 18, calls

        # Oversized sources go to the background rather than blocking the query.
        mod._INLINE_MAX_CHUNKS = 2
        vs.add_chunks(
            5,
            40,
            [f"s5 chunk {i}" for i in range(4)],
            [[random.random() for _ in range(OLD_DIM)] for _ in range(4)],
            embed_desc=OLD,
        )
        assert vs.search(qv, source_id=5, k=10) == []  # this query runs without it
        for _ in range(50):
            if vs.count_source_rows(*NEW, 5) == 4:
                break
            time.sleep(0.1)
        assert vs.count_source_rows(*NEW, 5) == 4, "background migration did not finish"
        mod._INLINE_MAX_CHUNKS = 2000

        # Reclaim: everything already migrated, so the old space can go.
        _reclaim(OLD, NEW)
        assert legacy[0] == NEW
        assert vs.count_rows(*OLD) == 0 and status()["migrating"] is False

        # Refuses to drop a space that still holds unmigrated sources.
        legacy[0] = OLD
        vs.add_chunks(
            9, 50, ["orphan"], [[random.random() for _ in range(OLD_DIM)]], embed_desc=OLD
        )
        try:
            _reclaim(OLD, NEW)
            raise AssertionError("reclaim should refuse to drop unmigrated chunks")
        except RuntimeError:
            pass

        print(
            f"OK: lazy per-source migration — {calls['texts']} chunks embedded, "
            f"only what was queried; concurrency, background handoff, reclaim guard all passed"
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
