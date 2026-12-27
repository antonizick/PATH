"""Live acceptance for Phase 04 (``make test-live``; excluded from ``make check``).

Lanes set to ``openai_compat`` pointing at the local Ollama's OpenAI-compatible
endpoint run Professor chat, test generation and embeddings end to end through
PATH's real routes, and budgets (S5) count the calls. The built-in CPU embedder
is exercised the same way. Costs nothing: local models only. Needs Ollama at
OLLAMA_BASE_URL with LIVE_CHAT_MODEL (default qwen3:4b-instruct) and
nomic-embed-text, and network once for the fastembed model download.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import httpx
import pytest
import sqlalchemy as sa
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import database, vectorstore
from app.config import settings
from app.database import get_session
from app.main import app
from app.migrate import migrate
from app.models import ModelConfig, User
from app.providers import router
from app.security import get_current_user

pytestmark = pytest.mark.live

OLLAMA = os.environ.get("OLLAMA_BASE_URL", settings.ollama_base_url).rstrip("/")
CHAT = os.environ.get("LIVE_CHAT_MODEL", "qwen3:4b-instruct")


@pytest.fixture
def live(empty_database_url, monkeypatch, tmp_path) -> Iterator[tuple[TestClient, Session, User]]:
    try:
        httpx.get(f"{OLLAMA}/api/tags", timeout=3).raise_for_status()
    except httpx.HTTPError:
        pytest.skip(f"no Ollama at {OLLAMA}")
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)
    # modules that imported the engine by name (the Professor saves the reply after streaming)
    from app import security
    from app.routers import professor

    monkeypatch.setattr(professor, "engine", eng)
    monkeypatch.setattr(security, "engine", eng)
    monkeypatch.setattr(vectorstore, "_DB_DIR", tmp_path / "lancedb")
    monkeypatch.setattr(settings, "fastembed_cache_dir", str(tmp_path.parent / "aivu-fastembed"))
    with Session(eng) as s:
        s.add(
            ModelConfig(
                provider_professor="openai_compat",
                provider_fast="openai_compat",
                provider_embed="openai_compat",
                openai_compat_preset="custom",
                openai_compat_base_url=f"{OLLAMA}/v1",
                openai_compat_model_professor=CHAT,
                openai_compat_model_fast=CHAT,
                openai_compat_model_embed="nomic-embed-text",
            )
        )
        user = User(email="learner@example.test", hashed_password="x")
        s.add(user)
        s.commit()
        s.refresh(user)
        router.invalidate_model_cache()

        def session_override():
            with Session(eng) as inner:
                yield inner

        app.dependency_overrides[get_session] = session_override

        def current_user(session: Session = Depends(get_session)) -> User:
            return session.get(User, user.id)  # in the request's session, as in production

        app.dependency_overrides[get_current_user] = current_user
        try:
            yield TestClient(app), s, user
        finally:
            app.dependency_overrides.clear()
            router.invalidate_model_cache()
            eng.dispose()


def test_professor_chat_streams_through_openai_compat(live) -> None:
    c, s, user = live
    assert router.resolve_provider_model(router.ModelRole.professor) == ("openai_compat", CHAT)
    r = c.post(
        "/api/professor/chat",
        json={
            "messages": [{"role": "user", "content": "In one sentence: what is a prime number?"}]
        },
    )
    assert r.status_code == 200, r.text
    assert "prime" in r.text.lower() or "divisible" in r.text.lower()
    s.refresh(user)
    assert user.ai_professor_turns_used == 1  # S5: budgets count the new provider


def test_test_generation_through_openai_compat(live) -> None:
    c, s, user = live
    r = c.post(
        "/api/tests/generate",
        json={
            "topic": "The water cycle",
            "kind": "mcq",
            "num_questions": 3,
            "bloom_level": "remember",
        },
    )
    assert r.status_code == 201, r.text
    items = r.json()["items"]
    assert len(items) >= 1 and all(len(i["choices"]) == 4 for i in items)
    s.refresh(user)
    assert user.ai_test_generations_used == 1


def test_embeddings_store_and_retrieve_through_openai_compat(live) -> None:
    from app.embeddings import batch_embed

    assert router.configured_embed() == ("openai_compat", "nomic-embed-text")
    docs = ["Plants release oxygen made by splitting water.", "Rome is the capital of Italy."]
    vecs = batch_embed(docs)
    assert len(vecs) == 2 and len(vecs[0]) == 768
    vectorstore.add_chunks(source_id=1, curriculum_id=7, chunks=docs, vectors=vecs)
    hits = vectorstore.search(
        batch_embed(["Where does plant oxygen come from?"])[0], curriculum_id=7, k=1
    )
    assert hits and "oxygen" in hits[0]["text"]


def test_cpu_embedder_lane(live) -> None:
    from app.embeddings import batch_embed

    c, s, _ = live
    s.execute(
        sa.update(ModelConfig).values(
            provider_embed="fastembed", fastembed_model="BAAI/bge-small-en-v1.5"
        )
    )
    s.commit()
    router.invalidate_model_cache()
    assert router.configured_embed() == ("fastembed", "BAAI/bge-small-en-v1.5")
    vecs = batch_embed(["Plants release oxygen made by splitting water.", "Rome is in Italy."])
    assert len(vecs[0]) == 384
    vectorstore.add_chunks(
        source_id=2, curriculum_id=8, chunks=["oxygen from water", "Rome"], vectors=vecs
    )
    hits = vectorstore.search(
        batch_embed(["Where does plant oxygen come from?"])[0], curriculum_id=8, k=1
    )
    assert hits and "oxygen" in hits[0]["text"]
