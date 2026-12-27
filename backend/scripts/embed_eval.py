"""Compare embedders on the retrieval fixtures: recall@1, recall@3, MRR, latency.

Two fixtures: ``retrieval_fixture.json`` (ADR-0009, 24 easy queries, kept so earlier
numbers stay comparable) and ``retrieval_fixture_hard.json`` (Phase 16b, 112 queries
against near-miss sibling passages, which is where "better" separates from "good").

Usage (from backend/):
    .venv/bin/python scripts/embed_eval.py ollama:nomic-embed-text
    .venv/bin/python scripts/embed_eval.py openai:http://localhost:11434/v1:nomic-embed-text
    .venv/bin/python scripts/embed_eval.py fastembed:BAAI/bge-small-en-v1.5

``openai:`` reads the key from $OPENAI_COMPAT_API_KEY (never a flag, so it stays
out of shell history). Needs only the standard library, plus fastembed for the
``fastembed:`` kind. Prints one Markdown table row per embedder.
"""

import json
import math
import os
import sys
import time
import urllib.request
from pathlib import Path

FIXTURES = {
    "easy": Path(__file__).resolve().parent.parent
    / "tests"
    / "fixtures"
    / "retrieval_fixture.json",
    "hard": Path(__file__).resolve().parent.parent
    / "tests"
    / "fixtures"
    / "retrieval_fixture_hard.json",
}


def _post(url: str, body: dict, key: str = "") -> dict:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, json.dumps(body).encode(), headers)
    with urllib.request.urlopen(req, timeout=300) as r:  # noqa: S310 — fixed local/admin URLs
        return json.load(r)


def embedder(spec: str):
    kind, _, rest = spec.partition(":")
    if kind == "ollama":
        base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        return lambda texts: _post(f"{base}/api/embed", {"model": rest, "input": texts})[
            "embeddings"
        ]
    if kind == "openai":
        base, _, model = rest.rpartition(":")
        key = os.environ.get("OPENAI_COMPAT_API_KEY", "")

        def run(texts):
            data = _post(f"{base}/embeddings", {"model": model, "input": texts}, key)["data"]
            return [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]

        return run
    if kind == "fastembed":
        from fastembed import TextEmbedding

        model = TextEmbedding(rest)
        return lambda texts: [list(map(float, v)) for v in model.embed(texts)]
    raise SystemExit(f"unknown embedder kind: {kind}")


def cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)) or 1.0)


def evaluate(spec: str, name: str = "easy", run=None) -> dict:
    fx = json.loads(FIXTURES[name].read_text())
    run = run or embedder(spec)
    passages = [p["text"] for p in fx["passages"]]
    queries = [q["q"] for q in fx["queries"]]
    run(["warm up"])  # model load is not retrieval latency
    t0 = time.monotonic()
    pv = run(passages)
    t1 = time.monotonic()
    qv = run(queries)
    t2 = time.monotonic()
    ids = [p["id"] for p in fx["passages"]]
    r1 = r3 = mrr = 0.0
    for q, v in zip(fx["queries"], qv):
        ranked = [i for _, i in sorted(((-cosine(v, p), i) for p, i in zip(pv, ids)))]
        rank = ranked.index(q["relevant"]) + 1
        r1 += rank == 1
        r3 += rank <= 3
        mrr += 1 / rank
    n = len(queries)
    return {
        "embedder": spec,
        "fixture": name,
        "n": n,
        "dim": len(pv[0]),
        "recall@1": r1 / n,
        "recall@3": r3 / n,
        "mrr": mrr / n,
        "passages_ms": int((t1 - t0) * 1000),
        "query_ms": int((t2 - t1) * 1000 / n),
    }


if __name__ == "__main__":
    print("| Embedder | Fixture | Dim | Recall@1 | Recall@3 | MRR | passages | per query |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for spec in sys.argv[1:]:
        run = embedder(spec)  # load once; both fixtures share the model
        for name in FIXTURES:
            r = evaluate(spec, name, run)
            print(
                f"| {r['embedder']} | {name} ({r['n']}) | {r['dim']} | {r['recall@1']:.2f} "
                f"| {r['recall@3']:.2f} | {r['mrr']:.3f} | {r['passages_ms']} ms "
                f"| {r['query_ms']} ms |",
                flush=True,
            )
