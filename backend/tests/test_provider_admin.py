"""Admin → Model Router for the OpenAI-compatible provider (Phase 04).

Acceptance: keys never appear in API responses, logs or activity records (S3).
Also: a stored key is forgotten when the server changes, providers/presets/URLs
are validated, the per-lane Test reports errors as text, and the inventory
filters, prices and badges models (ADR-0015) without calling a real server.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import database
from app.config import settings
from app.database import get_session
from app.main import app
from app.migrate import migrate
from app.models import ActivityLog, ModelConfig, Role, User
from app.providers import inventory, router
from app.providers import openai_compat as oc
from app.security import get_current_user, require_admin

KEY = "sk-or-v1-feedfacecafebeef0123SECRET"
FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "openrouter_models.json").read_text())


def fake_openrouter(request: httpx.Request) -> httpx.Response:
    """Stands in for openrouter.ai: model lists, chat, embeddings, and a 401 for a bad key."""
    if request.headers.get("authorization") == "Bearer bad-key":
        return httpx.Response(401, json={"error": {"message": "Invalid key bad-key"}})
    path = request.url.path
    if path.endswith("/embeddings/models"):
        return httpx.Response(200, json={"data": FIXTURE["embedding_models"]})
    if path.endswith("/models"):
        return httpx.Response(200, json={"data": FIXTURE["models"]})
    if path.endswith("/embeddings"):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 8}]})
    body = json.loads(request.content)
    return httpx.Response(
        200,
        json={
            "model": body["model"],
            "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1},
        },
    )


@pytest.fixture
def client(
    empty_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, Session]]:
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)
    for attr in ("openai_compat_api_key", "openrouter_api_key", "openai_compat_base_url"):
        monkeypatch.setattr(settings, attr, "")
    monkeypatch.setattr(settings, "openai_compat_preset", "openrouter")
    real_init = oc.OpenAICompatProvider.__init__

    def init(self, *a, **kw):
        kw["transport"] = httpx.MockTransport(fake_openrouter)
        real_init(self, *a, **kw)

    monkeypatch.setattr(oc.OpenAICompatProvider, "__init__", init)
    router.invalidate_model_cache()
    inventory.clear_cache()
    with Session(eng) as s:
        admin = User(email="admin@example.test", hashed_password="x", role=Role.admin)
        s.add(admin)
        s.commit()
        s.refresh(admin)

        def session_override():
            with Session(eng) as inner:
                yield inner

        app.dependency_overrides[get_session] = session_override
        app.dependency_overrides[require_admin] = lambda: admin
        app.dependency_overrides[get_current_user] = lambda: admin
        try:
            yield TestClient(app), s
        finally:
            app.dependency_overrides.clear()
            router.invalidate_model_cache()
            inventory.clear_cache()
            eng.dispose()


def test_key_never_leaves_the_server(client, caplog: pytest.LogCaptureFixture) -> None:
    c, s = client
    caplog.set_level(logging.DEBUG)
    put = c.put(
        "/api/admin/model-router",
        json={
            "provider_professor": "openai_compat",
            "provider_fast": "openai_compat",
            "openai_compat_preset": "openrouter",
            "openai_compat_api_key": KEY,
        },
    )
    assert put.status_code == 200, put.text
    assert put.json()["openai_compat_api_key_set"] is True
    get = c.get("/api/admin/model-router")
    test = c.post("/api/admin/model-router/test", json={"lane": "professor"})
    inv = c.get("/api/admin/model-router/inventory?provider=openai_compat&lane=fast")
    health = c.get("/api/health")
    for resp in (put, get, test, inv, health):
        assert KEY not in resp.text and "SECRET" not in resp.text, resp.request.url
    assert test.json()["ok"] is True and get.json()["openai_compat"]["reachable"] is True
    s.expire_all()
    for log in s.exec(select(ActivityLog)).all():
        assert KEY not in json.dumps(log.extra_data or {}) and KEY not in (log.description or "")
    assert KEY not in caplog.text
    # the key is stored (it has to be used) and was sent as the bearer token
    assert s.exec(select(ModelConfig)).first().openai_compat_api_key == KEY


def test_bad_key_error_is_reported_redacted(client) -> None:
    c, _ = client
    c.put(
        "/api/admin/model-router",
        json={"provider_fast": "openai_compat", "openai_compat_api_key": "bad-key"},
    )
    r = c.post("/api/admin/model-router/test", json={"lane": "fast"}).json()
    assert r["ok"] is False and "rejected the API key" in r["error"]
    assert "bad-key" not in r["error"]


def test_blank_key_keeps_and_new_server_forgets(client) -> None:
    c, s = client
    c.put("/api/admin/model-router", json={"openai_compat_api_key": KEY})
    c.put("/api/admin/model-router", json={"openai_compat_api_key": "", "model_fast": "x"})
    s.expire_all()
    assert s.exec(select(ModelConfig)).first().openai_compat_api_key == KEY
    r = c.put(
        "/api/admin/model-router",
        json={
            "openai_compat_preset": "custom",
            "openai_compat_base_url": "http://localhost:1234/v1",
        },
    )
    assert r.json()["openai_compat_api_key_set"] is False
    s.expire_all()
    assert s.exec(select(ModelConfig)).first().openai_compat_api_key == ""
    # a new key given together with the new server is kept
    c.put(
        "/api/admin/model-router",
        json={"openai_compat_base_url": "http://localhost:5678/v1", "openai_compat_api_key": "k2"},
    )
    s.expire_all()
    assert s.exec(select(ModelConfig)).first().openai_compat_api_key == "k2"


@pytest.mark.parametrize(
    "payload",
    [
        {"provider_professor": "fastembed"},
        {"provider_fast": "openrouter"},
        {"provider_embed": "nope"},
        {"openai_compat_preset": "azure"},
        {"openai_compat_base_url": "file:///etc/passwd"},
        {"openai_compat_base_url": "localhost:1234"},
        {"openai_compat_api_key": "has space"},
    ],
)
def test_validation(client, payload) -> None:
    c, _ = client
    assert c.put("/api/admin/model-router", json=payload).status_code == 400


def test_embed_lane_accepts_cpu_embedder(client) -> None:
    c, _ = client
    r = c.put("/api/admin/model-router", json={"provider_embed": "fastembed"})
    assert r.status_code == 200 and r.json()["resolved"]["embed"]["provider"] == "fastembed"


def test_inventory_filters_prices_and_badges(client) -> None:
    c, _ = client
    c.put("/api/admin/model-router", json={"openai_compat_api_key": KEY})
    inv = c.get("/api/admin/model-router/inventory?provider=openai_compat&lane=professor").json()
    assert inv["error"] is None and inv["kind"] == "openrouter"
    rows = {m["id"]: m for m in inv["models"]}
    haiku = rows["anthropic/claude-haiku-5.5"]
    assert haiku["capable"] and haiku["badges"] == ["Best value"]
    assert (haiku["price_in"], haiku["price_out"]) == (0.1, 0.5)
    lesson = next(e for e in haiku["estimates"] if e["label"] == "per lesson written")
    assert lesson["usd"] == pytest.approx((10000 * 0.1 + 2500 * 0.5) / 1e6)
    assert rows["anthropic/claude-sonnet-5.5"]["badges"] == ["Best quality"]
    assert inv["suggested"] == "anthropic/claude-haiku-5.5"
    reasons = {mid: m["reason"] for mid, m in rows.items() if not m["capable"]}
    assert "text in and give text out" in reasons["google/gemini-nano-banana-3"]
    assert "needs 32,000" in reasons["tencent/hy-mt2-30b-a3b"]
    assert "No JSON mode" in reasons["juice/juice-1"]
    assert "Measured as unsuitable" in reasons["deepseek/deepseek-r1-0528"]
    assert rows["~unbiased/pareto-latest"]["price_in"] is None  # -1 = variable, no guess
    # capable models first, badged ones at the top
    assert inv["models"][0]["badges"]
    emb = c.get("/api/admin/model-router/inventory?provider=openai_compat&lane=embed").json()
    assert {m["id"] for m in emb["models"] if m["capable"]} == {
        "cohere/embed-english-v3.0",
        "amazon/titan-embed-text-v2",
    }


def test_unlisted_pick_is_dropped() -> None:
    listing = [{"id": "anthropic/claude-sonnet-5.5"}]
    kept = inventory.picks_for("openrouter", "professor", listing)
    assert [p["badge"] for p in kept] == ["best-quality"]


def test_inventory_is_cached_until_refresh(client, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = client
    calls = []
    real = oc.OpenAICompatProvider.list_models

    def counting(self, embeddings=False):
        calls.append(embeddings)
        return real(self, embeddings)

    monkeypatch.setattr(oc.OpenAICompatProvider, "list_models", counting)
    url = "/api/admin/model-router/inventory?provider=openai_compat&lane=fast"
    c.get(url)
    c.get(url)
    c.get("/api/admin/model-router/inventory?provider=openai_compat&lane=professor")
    assert len(calls) == 1  # one fetch serves both text lanes for a day
    c.get(url + "&refresh=true")
    assert len(calls) == 2


def test_inventory_and_test_reject_bad_input(client) -> None:
    c, _ = client
    assert (
        c.get("/api/admin/model-router/inventory?provider=fastembed&lane=fast").status_code == 400
    )
    assert c.get("/api/admin/model-router/inventory?provider=ollama&lane=speech").status_code == 400
    assert c.post("/api/admin/model-router/test", json={"lane": "speech"}).status_code == 400


def test_tiers_endpoint(client) -> None:
    c, _ = client
    r = c.get("/api/admin/model-router/tiers").json()
    assert [t["id"] for t in r["tiers"]] == ["cpu", "8gb", "12gb", "24gb"]
    assert r["suggested"] in {"cpu", "8gb", "12gb", "24gb"}


def test_admin_page_does_not_contact_unused_provider(client, monkeypatch) -> None:
    c, _ = client
    monkeypatch.setattr(
        router, "openai_compat_health", lambda: pytest.fail("contacted an unused provider")
    )
    r = c.get("/api/admin/model-router").json()
    assert "openai_compat" not in r


# ── Phase 16b: embed-lane picks ─────────────────────────────────────────────
def test_embed_picks_exist_for_every_provider_kind() -> None:
    from app.providers import recommendations as rec

    for kind in ("fastembed", "ollama", "openrouter", "openai", "bedrock"):
        badges = {p["badge"] for p in rec.picks(kind, "embed")}
        assert "best-value" in badges, kind
    # Best value is the default model and stays the pre-existing local defaults
    assert rec.default_model("fastembed", "embed") == "BAAI/bge-small-en-v1.5"
    assert rec.default_model("ollama", "embed") == "nomic-embed-text:latest"
    # hosted picks are provisional with a source; measured local ones are not
    for p in rec.picks("openrouter", "embed") + rec.picks("openai", "embed"):
        assert p["provisional"] is True and p["source"].startswith("http")
    assert not any(p.get("provisional") for p in rec.picks("ollama", "embed"))


def test_unlisted_hosted_embed_pick_is_dropped() -> None:
    kept = inventory.picks_for("openrouter", "embed", [{"id": "qwen/qwen3-embedding-8b"}])
    assert [p["badge"] for p in kept] == ["best-value"]
    assert kept[0]["source"] and kept[0]["provisional"]


def test_uninstalled_ollama_pick_is_shown_with_pull_command(monkeypatch) -> None:
    listing = [
        {
            "id": "nomic-embed-text:latest",
            "name": "nomic-embed-text:latest",
            "kind": "embedding",
            "context": None,
            "price_in": 0.0,
            "price_out": 0.0,
            "price_source": "local",
            "text_io": None,
            "json_mode": None,
            "size_gb": 0.27,
        }
    ]
    monkeypatch.setattr(inventory, "models", lambda *a, **k: (listing, 0.0))
    inv = inventory.inventory("ollama", "embed")
    rows = {m["id"]: m for m in inv["models"]}
    mx = rows["mxbai-embed-large:latest"]
    assert mx["installed"] is False and mx["badges"] == ["Best quality"]
    assert "ollama pull mxbai-embed-large" in mx["note"] and "0.669 GB" in mx["note"]
    assert rows["nomic-embed-text:latest"]["badges"] == ["Best value"]
    assert rows["nomic-embed-text:latest"].get("installed") is None
    assert "re-embeds" in inv["switch_note"]


def test_overall_embed_picks_come_from_the_data() -> None:
    got = {p["badge"]: p for p in inventory.overall_embed_picks()}
    assert got["best-value"]["kind"] == "fastembed"
    assert got["best-quality"]["model"] == "mxbai-embed-large:latest"
