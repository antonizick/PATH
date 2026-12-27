"""LanceDB vector store for chunked knowledge sources.

Embedded LanceDB — no server process, just a local directory. Chunks live in a
table keyed by the embed descriptor ``(provider, model, dim)`` so multiple embed
spaces can coexist: switching the embed model writes a *new* table, and the old
one is drained into it lazily, one source at a time, on first query (see
``backfill.py``). Retrieval always targets the newly-configured ("active") space.

The legacy nomic 768-dim space keeps its original table name ``chunks`` so
existing installs need no data migration.

# lucent: single-table-per-space ceiling — partition per curriculum if a single
#   space grows past ~10M rows. LanceDB handles that scale well.
"""

import logging
import re
from pathlib import Path
from typing import Any, Optional

import lancedb
import pyarrow as pa

log = logging.getLogger("path.vectorstore")

# Default LanceDB path: backend/lancedb/ (gitignored)
_DB_DIR = Path(__file__).resolve().parent.parent / "lancedb"

# The original space (nomic-embed-text, 768-dim) keeps its historical table name
# so pre-Phase-C data stays visible with zero migration.
LEGACY_PROVIDER, LEGACY_MODEL, LEGACY_DIM = "ollama", "nomic-embed-text", 768
LEGACY_TABLE = "chunks"

# Metadata columns carried alongside the vector (everything but "vector").
_META_FIELDS = (
    "text",
    "source_id",
    "curriculum_id",
    "module_idx",
    "lesson_idx",
    "ordinal",
    "url",
    "credibility",
)


def _sanitize(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def table_name(provider: str, model: str, dim: int) -> str:
    """Table name for an embed space. Legacy nomic/768 → the original ``chunks``."""
    if (provider, model, dim) == (LEGACY_PROVIDER, LEGACY_MODEL, LEGACY_DIM):
        return LEGACY_TABLE
    return f"chunks__{_sanitize(provider)}__{_sanitize(model)}__{dim}"


def _schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("vector", pa.list_(pa.float32(), dim)),
            pa.field("text", pa.string()),
            pa.field("source_id", pa.int64()),
            pa.field("curriculum_id", pa.int64()),  # 0 = unassigned
            pa.field("module_idx", pa.int32()),  # -1 = unassigned
            pa.field("lesson_idx", pa.int32()),  # -1 = unassigned
            pa.field("ordinal", pa.int32()),  # chunk position within source
            pa.field("url", pa.string()),  # source URL if applicable
            pa.field("credibility", pa.float32()),  # 0.0-1.0, -1 = unscored
        ]
    )


def _get_db() -> lancedb.DBConnection:
    _DB_DIR.mkdir(parents=True, exist_ok=True)
    return lancedb.connect(str(_DB_DIR))


def _active_desc() -> tuple[str, str]:
    """(provider, model) the store reads and writes *now* — the admin's configured
    embed lane. Changing it takes effect immediately; pre-existing chunks migrate
    into it lazily per source (backfill.py) rather than in one eager rebuild."""
    from .providers.router import configured_embed

    return configured_embed()


def _ensure_table(db: lancedb.DBConnection, name: str, dim: int) -> lancedb.table.Table:
    """Open or create a chunks table.

    # lucent: open-or-create by exception, NOT `name in db.list_tables()`. As of
    #   lancedb 0.33 the membership test on the paginated response is always
    #   False — that silently broke every embed/search once before.
    """
    try:
        return db.open_table(name)
    except Exception:
        return db.create_table(name, schema=_schema(dim), exist_ok=True)


def _list_chunk_tables(db: lancedb.DBConnection) -> list[str]:
    # lucent: table_names() is deprecated in 0.33 but returns a plain list;
    #   list_tables() returns a paginated object that's awkward to iterate.
    try:
        names = list(db.table_names())
    except Exception:
        return []
    return [n for n in names if n == LEGACY_TABLE or n.startswith("chunks__")]


def _find_table(db: lancedb.DBConnection, provider: str, model: str) -> Optional[str]:
    """Existing table for an embed space, matched by provider+model (dim-agnostic
    — one model has one dim, so at most one table matches)."""
    if (provider, model) == (LEGACY_PROVIDER, LEGACY_MODEL) and LEGACY_TABLE in _list_chunk_tables(
        db
    ):
        return LEGACY_TABLE
    prefix = f"chunks__{_sanitize(provider)}__{_sanitize(model)}__"
    for n in _list_chunk_tables(db):
        if n.startswith(prefix):
            return n
    return None


def add_chunks(
    source_id: int,
    curriculum_id: Optional[int],
    chunks: list[str],
    vectors: list[list[float]],
    *,
    url: Optional[str] = None,
    credibility: float = -1.0,
    module_idx: int = -1,
    lesson_idx: int = -1,
    embed_desc: Optional[tuple[str, str]] = None,
) -> int:
    """Store chunks + vectors. Targets the active space unless *embed_desc* is
    given (the backfill job passes its target). Returns number of chunks added."""
    if not chunks or not vectors:
        return 0

    provider, model = embed_desc or _active_desc()
    dim = len(vectors[0])
    db = _get_db()
    table = _ensure_table(db, table_name(provider, model, dim), dim)

    rows = [
        {
            "vector": vec,
            "text": text,
            "source_id": source_id,
            "curriculum_id": curriculum_id or 0,
            "module_idx": module_idx,
            "lesson_idx": lesson_idx,
            "ordinal": i,
            "url": url or "",
            "credibility": credibility,
        }
        for i, (text, vec) in enumerate(zip(chunks, vectors))
    ]

    table.add(rows)
    log.info(
        "Added %d chunks for source %d (%s/%s, %dd)", len(rows), source_id, provider, model, dim
    )
    return len(rows)


def search(
    query_vector: list[float],
    curriculum_id: Optional[int] = None,
    source_id: Optional[int] = None,
    k: int = 5,
    max_distance: Optional[float] = None,
) -> list[dict[str, Any]]:
    """Retrieve top-k chunks by vector similarity from the active space.

    The query vector must come from the active embed model (embeddings.batch_embed
    guarantees this), so its dimension selects the matching table.

    Before searching, any chunks this query's scope still holds in an older embed
    space are migrated in (no-op once the spaces match, which is the steady state).
    Every retrieval path in the app is scoped by curriculum or source, which is
    what makes migrating just this slice sufficient.
    """
    from .backfill import ensure_scope

    ensure_scope(curriculum_id=curriculum_id, source_id=source_id)

    provider, model = _active_desc()
    dim = len(query_vector)
    db = _get_db()
    try:
        table = db.open_table(table_name(provider, model, dim))
    except Exception:
        return []
    query = table.search(query_vector).limit(k)

    if curriculum_id is not None:
        query = query.where(f"curriculum_id = {curriculum_id}")

    if source_id is not None:
        query = query.where(f"source_id = {source_id}")

    results = query.to_list()

    out = [
        {
            "text": r["text"],
            "source_id": r["source_id"],
            "curriculum_id": r["curriculum_id"],
            "ordinal": r["ordinal"],
            "url": r["url"],
            "credibility": r["credibility"],
            "score": r.get("_distance", 0.0),
        }
        for r in results
    ]
    if max_distance is not None:
        out = [r for r in out if r["score"] <= max_distance]
    return out


def delete_by_source(source_id: int) -> int:
    """Remove all chunks for a source across every embed space. Returns count."""
    db = _get_db()
    total = 0
    for name in _list_chunk_tables(db):
        try:
            table = db.open_table(name)
            before = table.count_rows(f"source_id = {source_id}")
            if before:
                table.delete(f"source_id = {source_id}")
                total += before
        except Exception:  # noqa: BLE001 — a bad table must not block the rest
            continue
    if total:
        log.info("Deleted %d chunks for source %d", total, source_id)
    return total


def delete_by_curriculum(curriculum_id: int) -> int:
    """Remove all chunks for a curriculum across every embed space. Returns count."""
    db = _get_db()
    total = 0
    for name in _list_chunk_tables(db):
        try:
            table = db.open_table(name)
            before = table.count_rows(f"curriculum_id = {curriculum_id}")
            if before:
                table.delete(f"curriculum_id = {curriculum_id}")
                total += before
        except Exception:  # noqa: BLE001 — a bad table must not block the rest
            continue
    if total:
        log.info("Deleted %d chunks for curriculum %d", total, curriculum_id)
    return total


# ── Cross-space migration support ─────────────────────────────────────────────
#
# All of these work at *source* granularity. A source is the natural migration
# unit: chunks are written per source (add_chunks) and deleted per source
# (delete_by_source), so source ids partition a space with no overlap. That means
# "this source has rows in the target space" is a sufficient migrated/not flag —
# no migration-state table — provided each source is written in a single add.


def _scan(
    provider: str, model: str, where: str, columns: Optional[list[str]] = None
) -> list[dict[str, Any]]:
    """Filtered scan of an embed space with optional column projection.

    # lucent: `.limit(0)` means unlimited in lancedb 0.33's query builder. Kept
    #   because projection+filter push down to the scan — a full `.to_arrow()`
    #   would pull every vector into RAM, which is the thing this design exists
    #   to avoid.
    """
    db = _get_db()
    name = _find_table(db, provider, model)
    if not name:
        return []
    try:
        query = db.open_table(name).search().where(where).limit(0)
        if columns:
            query = query.select(columns)
        return query.to_arrow().to_pylist()
    except Exception:  # noqa: BLE001 — a missing/corrupt space reads as empty
        return []


def source_ids_for_curriculum(provider: str, model: str, curriculum_id: int) -> list[int]:
    """Distinct source ids holding chunks for a curriculum in this embed space."""
    rows = _scan(provider, model, f"curriculum_id = {int(curriculum_id)}", columns=["source_id"])
    return sorted({r["source_id"] for r in rows})


def all_source_ids(provider: str, model: str) -> list[int]:
    """Every distinct source id in an embed space (drives the drain-all job)."""
    rows = _scan(provider, model, "source_id >= 0", columns=["source_id"])
    return sorted({r["source_id"] for r in rows})


def read_source_rows(provider: str, model: str, source_id: int) -> list[dict[str, Any]]:
    """All rows (vector + metadata) for one source in an embed space.

    # lucent: one source's chunks are held in memory at once — bounded by a single
    #   document. Stream in slices if a single source ever exceeds available RAM.
    """
    return _scan(provider, model, f"source_id = {int(source_id)}")


def count_source_rows(provider: str, model: str, source_id: int) -> int:
    db = _get_db()
    name = _find_table(db, provider, model)
    if not name:
        return 0
    try:
        return db.open_table(name).count_rows(f"source_id = {int(source_id)}")
    except Exception:
        return 0


def has_source(provider: str, model: str, source_id: int) -> bool:
    """Whether a source's chunks already live in this embed space."""
    return count_source_rows(provider, model, source_id) > 0


def count_rows(provider: str, model: str) -> int:
    db = _get_db()
    name = _find_table(db, provider, model)
    if not name:
        return 0
    try:
        return db.open_table(name).count_rows()
    except Exception:
        return 0


def store_rows(provider: str, model: str, rows: list[dict[str, Any]]) -> int:
    """Append complete rows (each with a fresh ``vector`` + the metadata fields)
    to an embed space, used by the backfill job. One call per source keeps the
    "has rows = fully migrated" flag honest. Returns number stored."""
    if not rows:
        return 0
    dim = len(rows[0]["vector"])
    db = _get_db()
    table = _ensure_table(db, table_name(provider, model, dim), dim)
    clean = [{"vector": r["vector"], **{k: r[k] for k in _META_FIELDS}} for r in rows]
    table.add(clean)
    return len(clean)


def drop_space(provider: str, model: str) -> bool:
    """Drop an embed space's table (reclaiming a fully-drained old space)."""
    db = _get_db()
    name = _find_table(db, provider, model)
    if not name:
        return False
    try:
        db.drop_table(name)
        return True
    except Exception:
        return False


if __name__ == "__main__":
    """Runnable check: add + search + delete + a second space, no Ollama needed."""
    import random
    import shutil
    import sys
    import tempfile

    tmp = Path(tempfile.mkdtemp())
    try:
        # Patch the *running* module (this file is loaded as __main__), not a
        # re-import, so add_chunks/search use the temp DB and never the real one.
        mod = sys.modules[__name__]
        mod._DB_DIR = tmp / "test_lancedb"
        mod._active_desc = lambda: (LEGACY_PROVIDER, LEGACY_MODEL)

        from . import backfill  # search() re-reads this attribute on every call

        backfill.ensure_scope = lambda **kw: None  # no router/DB in this check

        random.seed(42)
        vecs = [[random.random() for _ in range(LEGACY_DIM)] for _ in range(5)]
        texts = [f"chunk {i} about machine learning" for i in range(5)]

        assert add_chunks(1, 10, texts, vecs) == 5
        assert table_name(LEGACY_PROVIDER, LEGACY_MODEL, LEGACY_DIM) == "chunks"

        results = search(vecs[0], curriculum_id=10, k=3)
        assert len(results) == 3 and results[0]["text"] == texts[0] and results[0]["source_id"] == 1

        # A second (Bedrock/Titan 1024) space is a distinct table.
        assert (
            table_name("bedrock", "amazon.titan-embed-text-v2:0", 1024)
            == "chunks__bedrock__amazon-titan-embed-text-v2-0__1024"
        )
        tvecs = [[random.random() for _ in range(1024)] for _ in range(3)]
        assert (
            store_rows(
                "bedrock",
                "amazon.titan-embed-text-v2:0",
                [
                    {
                        "vector": tvecs[i],
                        "text": texts[i],
                        "source_id": 1,
                        "curriculum_id": 10,
                        "module_idx": -1,
                        "lesson_idx": -1,
                        "ordinal": i,
                        "url": "",
                        "credibility": -1.0,
                    }
                    for i in range(3)
                ],
            )
            == 3
        )
        assert (
            count_rows(
                "bedrock",
                "amazon.titan-embed-text-v2:0",
            )
            == 3
        )
        assert len(read_source_rows("ollama", "nomic-embed-text", 1)) == 5

        # Migration primitives: scoped scans, per-source probes.
        add_chunks(2, 10, ["other source"], [[random.random() for _ in range(LEGACY_DIM)]])
        assert source_ids_for_curriculum(LEGACY_PROVIDER, LEGACY_MODEL, 10) == [1, 2]
        assert source_ids_for_curriculum(LEGACY_PROVIDER, LEGACY_MODEL, 99) == []
        assert all_source_ids(LEGACY_PROVIDER, LEGACY_MODEL) == [1, 2]
        assert count_source_rows(LEGACY_PROVIDER, LEGACY_MODEL, 1) == 5
        assert has_source(LEGACY_PROVIDER, LEGACY_MODEL, 2) is True
        # source 2 exists in the legacy space but not the Titan one — the "needs
        # migration" signal, with no migration-state table involved.
        assert has_source("bedrock", "amazon.titan-embed-text-v2:0", 2) is False
        assert read_source_rows(LEGACY_PROVIDER, LEGACY_MODEL, 1)[0]["text"] == texts[0]

        # delete_by_source clears every space.
        assert delete_by_source(1) == 8
        assert search(vecs[0], curriculum_id=10, k=3)[0]["source_id"] == 2

        # delete_by_curriculum clears the remaining source-2 chunk across every space.
        assert delete_by_curriculum(10) == 1
        assert search(vecs[0], curriculum_id=10, k=3) == []

        assert drop_space("bedrock", "amazon.titan-embed-text-v2:0") is True

        print("OK: legacy space + second dim space + per-source migration probes passed")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
