"""Phase 1 offline checks: chunker + vectorstore (no Ollama/Postgres needed)."""

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# ── Chunker tests ───────────────────────────────────────────────────────────
from app.chunking import chunk_text

sample = "word " * 2000  # 10000 chars
result = chunk_text(sample)
assert len(result) > 1, f"Expected multiple chunks, got {len(result)}"
assert all(len(c) <= 3200 for c in result), "Chunk exceeds max size"
for i in range(len(result) - 1):
    tail = result[i][-100:]
    assert tail in result[i + 1], f"Chunk {i} tail not found in chunk {i+1}"
assert chunk_text("") == []
assert chunk_text("   ") == []
assert chunk_text("short") == ["short"]
print(f"[PASS] Chunker: {len(result)} chunks from {len(sample)} chars, overlap verified")


# ── Vectorstore tests (synthetic vectors) ───────────────────────────────────
import random

import app.vectorstore as vs

tmp = Path(tempfile.mkdtemp())
vs._DB_DIR = tmp / "test_lancedb"

try:
    random.seed(42)
    vecs = [[random.random() for _ in range(vs.LEGACY_DIM)] for _ in range(5)]
    texts = [f"chunk {i} about machine learning" for i in range(5)]

    n = vs.add_chunks(source_id=1, curriculum_id=10, chunks=texts, vectors=vecs)
    assert n == 5, f"Expected 5 added, got {n}"

    results = vs.search(vecs[0], curriculum_id=10, k=3)
    assert len(results) == 3, f"Expected 3 results, got {len(results)}"
    assert results[0]["text"] == texts[0], f"Top result mismatch: {results[0]['text']}"
    assert results[0]["source_id"] == 1

    deleted = vs.delete_by_source(1)
    assert deleted == 5, f"Expected 5 deleted, got {deleted}"

    results = vs.search(vecs[0], curriculum_id=10, k=3)
    assert len(results) == 0, f"Expected 0 after delete, got {len(results)}"

    print("[PASS] Vectorstore: add(5) + search(top-3) + delete(5) with synthetic vectors")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\nAll Phase 1 offline checks passed.")
