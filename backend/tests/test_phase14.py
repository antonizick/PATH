"""Phase 14: exports, import and the known-bug sweep.

Everything here runs against the scratch Postgres with a fake model; no provider is called.
"""

from __future__ import annotations

import copy
import io
import json
import sqlite3
import zipfile
from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from sqlmodel import Session, select

from app import anki_export, curriculum_json
from app.migrate import migrate
from app.models import (
    Assessment,
    AssessmentKind,
    Curriculum,
    Lesson,
    LessonStatus,
    ReviewCard,
    Role,
    SessionType,
    Source,
    SourceKind,
    SourceOrigin,
    User,
    utcnow,
)
from app.models import Session as ChatSession
from app.providers.base import ChatResult
from app.readiness import normalize
from app.routers import curriculum as curriculum_router
from app.routers import exports, imports, onboarding, professor
from app.schemas import CurriculumDesignTurn


@pytest.fixture
def s(empty_database_url: str) -> Iterator[Session]:
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    with Session(eng) as session:
        yield session
    eng.dispose()


def _user(s: Session, email: str) -> User:
    u = User(email=email, hashed_password="x", role=Role.user)
    s.add(u)
    s.commit()
    s.refresh(u)
    return u


GOOD = {
    "title": "Memory",
    "subject": "Learning",
    "modules": [
        {
            "title": "Forgetting",
            "summary": "How memory fades",
            "lessons": [
                {
                    "title": "The curve",
                    "objectives": ["Explain the curve"],
                    "resources": ["Ebbinghaus"],
                },
                {"title": "Why it matters", "objectives": ["Apply it", "Compare it"]},
            ],
        },
        {
            "title": "Practice",
            "lessons": [{"title": "Retrieval", "objectives": ["Use retrieval practice"]}],
        },
    ],
}


def _seed(s: Session, owner: User) -> Curriculum:
    structure = copy.deepcopy(GOOD)
    # What synthesis stamps on a lesson: the exporter's own source id must not travel.
    structure["modules"][0]["lessons"][0]["uid"] = "abc123"
    structure["modules"][0]["lessons"][0]["sources"] = [
        {
            "source_id": 41,
            "title": "Ebbinghaus 1913",
            "url": "https://example.org/e",
            "credibility": 0.9,
        }
    ]
    structure["demo_id"] = "memory"
    cur = Curriculum(
        owner_id=owner.id,
        title="Memory",
        subject="Learning",
        description="How memory works",
        structure=structure,
        pedagogy=["Socratic"],
    )
    s.add(cur)
    s.commit()
    s.refresh(cur)
    s.add(
        Source(
            owner_id=owner.id,
            curriculum_id=cur.id,
            origin=SourceOrigin.web,
            kind=SourceKind.url,
            title="Ebbinghaus 1913",
            url="https://example.org/e",
            credibility={"score": 0.9},
            extracted_text="SECRET TEXT THAT MUST NOT BE EXPORTED",
        )
    )
    s.add(
        Lesson(
            curriculum_id=cur.id,
            module_idx=0,
            lesson_idx=0,
            lesson_uid="abc123",
            title="The curve",
            body="## The curve\n\nForgetting is fast. [1]",
            citations=[{"source_id": 41, "quote": "fast", "url": "https://example.org/e"}],
            status=LessonStatus.ready,
            completed=True,
        )
    )
    s.add(
        Assessment(
            owner_id=owner.id,
            curriculum_id=cur.id,
            title="Check 1",
            kind=AssessmentKind.mcq,
            items=[
                {
                    "question": "Forgetting is fastest...?",
                    "choices": ["at first", "after a year", "never", "at night"],
                    "answer_index": 0,
                    "explanation": "Most is lost early.",
                    "objective": "Explain the curve",
                }
            ],
            responses={"0": 0},
            score=1.0,
            completed=True,
            performance_vector={"Explain the curve": 1.0},
            generation_params={"source_id": 41},
        )
    )
    s.add(
        ReviewCard(
            user_id=owner.id,
            curriculum_id=cur.id,
            objective="Explain the curve",
            difficulty=4.2,
            stability=3.5,
            reps=2,
            interval_days=3,
            due=utcnow(),
            last_review=utcnow(),
            total_reviews=2,
            total_correct=2,
            last_item={
                "question": "Forgetting is fastest...?",
                "choices": ["at first", "after a year"],
                "answer_index": 0,
                "explanation": "",
            },
        )
    )
    s.commit()
    return cur


# ── JSON round trip ──────────────────────────────────────────────────────────
def test_export_then_import_round_trips(s: Session) -> None:
    alice, bob = _user(s, "a@example.com"), _user(s, "b@example.com")
    cur = _seed(s, alice)
    resp = exports.export_curriculum_json(cur.id, include_progress=True, user=alice, session=s)
    doc = json.loads(resp.body)
    assert doc["format"] == "aivu.curriculum" and doc["version"] == 1
    assert "SECRET TEXT" not in resp.body.decode()  # source text is never exported
    assert "demo_id" not in json.dumps(doc)

    out = imports._import(s, bob, resp.body)
    new = s.get(Curriculum, out["id"])
    assert new.owner_id == bob.id and new.id != cur.id and new.status.value == "draft"
    assert new.title == "Memory" and new.pedagogy == ["Socratic"]
    assert [m["title"] for m in new.structure["modules"]] == ["Forgetting", "Practice"]
    assert new.structure["modules"][0]["lessons"][0]["uid"] == "abc123"
    assert all(
        spec.get("uid") for m in new.structure["modules"] for spec in m["lessons"]
    )  # missing uids are stamped
    # The exporter's source id is gone everywhere; the importer owns no source rows from it.
    assert "source_id" not in json.dumps(new.structure)
    lesson = s.exec(select(Lesson).where(Lesson.curriculum_id == new.id)).one()
    assert lesson.status == LessonStatus.ready and lesson.lesson_uid == "abc123"
    assert lesson.body.startswith("## The curve") and lesson.completed is False
    assert lesson.citations == [{"quote": "fast", "url": "https://example.org/e"}]
    assert s.exec(select(Source).where(Source.curriculum_id == new.id)).all() == []
    assert new.resources[0]["title"] == "Ebbinghaus 1913" and new.resources[0]["imported"]
    test = s.exec(select(Assessment).where(Assessment.curriculum_id == new.id)).one()
    assert test.owner_id == bob.id and test.completed and test.score == 1.0
    assert test.generation_params == {}
    card = s.exec(select(ReviewCard).where(ReviewCard.curriculum_id == new.id)).one()
    assert card.user_id == bob.id and card.reps == 2 and card.stability == 3.5
    assert out["review_cards"] == 1 and out["sources_to_add"] == 1


def test_progress_is_left_out_unless_asked(s: Session) -> None:
    alice = _user(s, "a@example.com")
    cur = _seed(s, alice)
    doc = json.loads(exports.export_curriculum_json(cur.id, False, alice, s).body)
    assert doc["review_cards"] == [] and "attempt" not in doc["tests"][0]
    bob = _user(s, "b@example.com")
    out = imports._import(s, bob, json.dumps(doc).encode())
    test = s.exec(select(Assessment).where(Assessment.curriculum_id == out["id"])).one()
    assert not test.completed and test.responses == {} and test.score is None


def test_only_the_owner_can_export(s: Session) -> None:
    alice, bob = _user(s, "a@example.com"), _user(s, "b@example.com")
    cur = _seed(s, alice)
    for fn in (exports.export_curriculum_json, exports.export_curriculum_anki):
        with pytest.raises(HTTPException) as err:
            fn(cur.id, user=bob, session=s)
        assert err.value.status_code == 404


# ── Strict import ────────────────────────────────────────────────────────────
@pytest.fixture
def doc(s: Session) -> dict:
    alice = _user(s, "a@example.com")
    cur = _seed(s, alice)
    return json.loads(exports.export_curriculum_json(cur.id, True, alice, s).body)


def _reject(data, match: str) -> None:
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    with pytest.raises(curriculum_json.ImportRejected, match=match):
        curriculum_json.parse(raw)


def test_import_refuses_files_that_are_not_ours(doc: dict) -> None:
    _reject(b"not json", "not a JSON file")
    _reject(b"[]", "not a PATH curriculum export")
    _reject({**doc, "format": "something.else"}, "not a PATH curriculum export")
    _reject({**doc, "version": 2}, "version 2")
    _reject({**doc, "version": True}, "version True")
    _reject(b'{"format": "aivu.curriculum", "version": 1, "x": NaN}', "NaN")
    _reject(b"x" * (curriculum_json.MAX_IMPORT_BYTES + 1), "larger than")


def test_import_refuses_unknown_keys_at_every_level(doc: dict) -> None:
    _reject({**doc, "admin": True}, "admin")
    bad = copy.deepcopy(doc)
    bad["curriculum"]["owner_id"] = 1
    _reject(bad, "owner_id")
    bad = copy.deepcopy(doc)
    bad["lessons"][0]["status"] = "ready"
    _reject(bad, "status")
    bad = copy.deepcopy(doc)
    bad["curriculum"]["structure"]["modules"][0]["lessons"][0]["slides"] = []
    _reject(bad, "slides")


def test_import_refuses_broken_content(doc: dict) -> None:
    bad = copy.deepcopy(doc)
    bad["tests"][0]["items"][0]["answer_index"] = 9
    _reject(bad, "answer_index")
    bad = copy.deepcopy(doc)
    bad["tests"][0]["items"][0]["choices"] = ["only one"]
    _reject(bad, "question 1")
    bad = copy.deepcopy(doc)
    bad["curriculum"]["title"] = "bad\u0000title"
    _reject(bad, "NUL")
    bad = copy.deepcopy(doc)
    bad["lessons"][0]["body"] = "x" * (curriculum_json.MAX_BODY + 1)
    _reject(bad, "body")
    bad = copy.deepcopy(doc)
    bad["lessons"][0]["module_idx"] = 7
    _reject(bad, "does not have")
    bad = copy.deepcopy(doc)
    bad["lessons"].append(copy.deepcopy(bad["lessons"][0]))
    _reject(bad, "two compiled lessons")
    bad = copy.deepcopy(doc)
    bad["curriculum"]["structure"]["modules"][1]["lessons"] = []
    _reject(bad, "no lessons")
    bad = copy.deepcopy(doc)
    for m in bad["curriculum"]["structure"]["modules"]:
        for spec in m["lessons"]:
            spec["uid"] = "same"
    _reject(bad, "same uid")
    bad = copy.deepcopy(doc)
    bad["review_cards"].append(copy.deepcopy(bad["review_cards"][0]))
    _reject(bad, "same objective twice")
    bad = copy.deepcopy(doc)
    bad["review_cards"][0]["stability"] = 1e30
    _reject(bad, "stability")


def test_a_replicated_syllabus_without_objectives_still_imports(doc: dict) -> None:
    doc["curriculum"]["structure"]["modules"][1]["lessons"][0]["objectives"] = []
    curriculum_json.parse(json.dumps(doc).encode())


def test_a_failed_import_writes_nothing(s: Session, doc: dict) -> None:
    bob = _user(s, "b@example.com")
    before = len(s.exec(select(Curriculum)).all())
    doc["tests"][0]["items"][0]["answer_index"] = 9
    with pytest.raises(HTTPException) as err:
        imports._import(s, bob, json.dumps(doc).encode())
    assert err.value.status_code == 422 and "answer_index" in err.value.detail
    assert len(s.exec(select(Curriculum)).all()) == before


# ── Anki ─────────────────────────────────────────────────────────────────────
def _collection(apkg: bytes) -> sqlite3.Connection:
    zf = zipfile.ZipFile(io.BytesIO(apkg))
    assert set(zf.namelist()) >= {"collection.anki2", "media"}
    db_bytes = zf.read("collection.anki2")
    conn = sqlite3.connect(":memory:")
    conn.deserialize(db_bytes)
    return conn


def test_apkg_is_a_valid_anki_package(s: Session) -> None:
    alice = _user(s, "a@example.com")
    cur = _seed(s, alice)
    # A retake repeats the question; an essay and a malformed item come along too.
    s.add(
        Assessment(
            owner_id=alice.id,
            curriculum_id=cur.id,
            kind=AssessmentKind.mcq,
            items=[
                {"question": "Forgetting is fastest...?", "choices": ["a", "b"], "answer_index": 0},
                {"question": "<script>alert(1)</script> bad?", "choices": ["x"], "answer_index": 5},
                {"question": "Pick <b>one</b>", "choices": ["A & B", "C"], "answer_index": 1},
            ],
        )
    )
    s.add(
        Assessment(
            owner_id=alice.id,
            curriculum_id=cur.id,
            kind=AssessmentKind.essay,
            items=[
                {
                    "question": "Discuss spacing.",
                    "model_answer": "Spacing beats cramming.",
                    "rubric": [
                        {"criterion": "Accuracy", "weight": 100, "description": "Right facts"}
                    ],
                    "objective": "Use spacing",
                }
            ],
        )
    )
    s.commit()
    data = exports.export_curriculum_anki(cur.id, user=alice, session=s)
    assert data.headers["x-anki-notes"] == "3"
    assert data.headers["content-disposition"].endswith('.apkg"')
    conn = _collection(data.body)
    assert conn.execute("select count(*) from notes").fetchone()[0] == 3
    assert conn.execute("select count(*) from cards").fetchone()[0] == 3
    rows = {r[0].split("\x1f")[0]: r for r in conn.execute("select flds, tags from notes")}
    first = next(r for q, r in rows.items() if q.startswith("Forgetting is fastest"))
    fields = first[0].split("\x1f")
    assert "<ol" in fields[0] and "<li>at first</li>" in fields[0]
    assert "<b>A.</b> at first" in fields[1] and fields[2] == "Most is lost early."
    assert (
        fields[3] == "Explain the curve" and "Ebbinghaus 1913 (https://example.org/e)" in fields[4]
    )
    assert "Memory" in first[1] and "Explain_the_curve" in first[1]
    # The text of a question is escaped, never trusted as markup, and "A & B" survives.
    pick = next(r for q, r in rows.items() if q.startswith("Pick"))
    assert "&lt;b&gt;one&lt;/b&gt;" in pick[0] and "A &amp; B" in pick[0]
    assert not any("script" in q for q in rows)


def test_apkg_guids_are_stable_so_a_reimport_updates(s: Session) -> None:
    alice = _user(s, "a@example.com")
    cur = _seed(s, alice)
    tests = list(s.exec(select(Assessment)).all())
    one = anki_export.build_notes(cur, tests, [])
    two = anki_export.build_notes(cur, tests, [])
    assert [n.guid for n in one] == [n.guid for n in two]


def test_anki_export_without_questions_says_so(s: Session) -> None:
    alice = _user(s, "a@example.com")
    cur = Curriculum(owner_id=alice.id, title="Empty")
    s.add(cur)
    s.commit()
    with pytest.raises(HTTPException) as err:
        exports.export_curriculum_anki(cur.id, user=alice, session=s)
    assert err.value.status_code == 409 and "Generate a test" in err.value.detail


# ── Designer finalize ────────────────────────────────────────────────────────
def _fake_chat(monkeypatch: pytest.MonkeyPatch, replies: list[str]) -> list[list[dict]]:
    calls: list[list[dict]] = []

    def fake(messages, **kwargs):
        calls.append(messages)
        return ChatResult(content=replies[min(len(calls), len(replies)) - 1], model="fake")

    monkeypatch.setattr(curriculum_router, "chat_with_meta", fake)
    return calls


FLAT = {"title": "x", "modules": [{"title": "T", "objectives": ["o"], "resources": [], "uid": "u"}]}
TURN = [{"role": "user", "content": "Build it"}]


def _finalize(s: Session, user: User, messages=TURN, session_id=None):
    return curriculum_router.design_turn(
        CurriculumDesignTurn(
            messages=messages, finalize=True, subject="Memory", session_id=session_id
        ),
        user=user,
        db=s,
    )


def test_finalize_retries_once_with_the_error(s: Session, monkeypatch) -> None:
    calls = _fake_chat(monkeypatch, [json.dumps(FLAT), json.dumps(GOOD)])
    out = _finalize(s, _user(s, "a@example.com"))
    assert out.structure == GOOD and len(calls) == 2
    assert "has no lessons" in calls[1][-1]["content"]


def test_finalize_good_first_try_makes_one_call(s: Session, monkeypatch) -> None:
    calls = _fake_chat(monkeypatch, [json.dumps(GOOD)])
    assert _finalize(s, _user(s, "a@example.com")).structure == GOOD and len(calls) == 1


def test_finalize_falls_back_to_the_last_good_draft(s: Session, monkeypatch) -> None:
    u = _user(s, "a@example.com")
    chat = ChatSession(
        owner_id=u.id,
        session_type=SessionType.design,
        messages=[
            {"role": "assistant", "content": "draft", "structure_snapshot": GOOD},
            {"role": "assistant", "content": "later", "structure_snapshot": FLAT},
        ],
    )
    s.add(chat)
    s.commit()
    _fake_chat(monkeypatch, [json.dumps(FLAT)])
    out = _finalize(s, u, session_id=chat.id)
    assert out.structure == GOOD and "kept the last complete outline" in out.reply


def test_finalize_never_borrows_another_learners_draft(s: Session, monkeypatch) -> None:
    owner, other = _user(s, "a@example.com"), _user(s, "b@example.com")
    chat = ChatSession(
        owner_id=owner.id,
        session_type=SessionType.design,
        messages=[{"role": "assistant", "content": "d", "structure_snapshot": GOOD}],
    )
    s.add(chat)
    s.commit()
    _fake_chat(monkeypatch, [json.dumps(FLAT)])
    out = _finalize(s, other, session_id=chat.id)
    assert out.structure == FLAT and "looks incomplete" in out.reply


def test_finalize_after_an_assistant_turn_appends_a_user_turn(s: Session, monkeypatch) -> None:
    calls = _fake_chat(monkeypatch, [json.dumps(GOOD)])
    transcript = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "what level?"},
    ]
    _finalize(s, _user(s, "a@example.com"), messages=transcript)
    assert calls[0][-1]["role"] == "user" and "curriculum JSON" in calls[0][-1]["content"]


# ── Synthesis from several sources ──────────────────────────────────────────
def test_synthesis_resolves_provenance_from_rows_not_from_the_model() -> None:
    def src(i: int, score: float | None) -> Source:
        return Source(
            id=i,
            owner_id=1,
            kind=SourceKind.url,
            title=f"S{i}",
            url=f"https://e.org/{i}",
            credibility={"score": score} if score is not None else {},
        )

    by_num = {1: src(11, 0.9), 2: src(12, 0.4), 3: src(13, None)}
    structure = copy.deepcopy(GOOD)
    lessons = [spec for m in structure["modules"] for spec in m["lessons"]]
    lessons[0]["source_refs"] = [1, "2", 2, 99, "x", None]  # duplicate, unknown and junk refs
    lessons[1]["source_refs"] = [3]
    lessons[0]["sources"] = [{"source_id": 666, "title": "forged", "credibility": 1.0}]
    out = curriculum_router._resolve_lesson_sources(structure, by_num)
    assert [x["source_id"] for x in lessons[0]["sources"]] == [11, 12]
    assert lessons[0]["sources"][1]["credibility"] == 0.4
    assert lessons[1]["sources"][0]["credibility"] is None
    assert not any("source_refs" in spec for spec in lessons)
    assert curriculum_router.check_structure(out) == []


# ── Readiness, onboarding, Professor ────────────────────────────────────────
def test_readiness_counts_what_the_learner_said_even_if_the_model_denies_it() -> None:
    said = [{"role": "user", "content": "I want to pass the GSEC exam and I'm a beginner."}]
    denied = {"goals": False, "level": False, "depth": False, "scope": False, "pedagogy": False}
    r = normalize(denied, said)
    assert r["goals"] and r["level"] and not r["depth"]
    assert normalize(None, [], subject="Memory")["goals"]  # the stated subject counts as a goal
    assert normalize({"depth": True}, [])["depth"]  # a model "yes" still stands
    assert normalize(None, [{"role": "assistant", "content": "are you a beginner?"}])["met"] == 0


def test_onboarding_profile_keeps_only_what_the_learner_said() -> None:
    raw = {
        "pace": "<what the learner said, else null>",
        "pedagogy": ["<each method>", "Feynman", ""],
        "modality": None,
        "learning_style": " examples first ",
        "notes": "",
    }
    assert onboarding.clean_profile(raw) == {
        "pedagogy": ["Feynman"],
        "learning_style": "examples first",
    }
    assert onboarding.clean_profile({"pace": "unknown", "x": "n/a"}) == {}


def test_onboarding_prompt_does_not_hand_the_model_values_to_copy() -> None:
    from app.prompts import ONBOARDING_SYSTEM

    assert '"pace": "moderate"' not in ONBOARDING_SYSTEM
    assert "never ask it again" in ONBOARDING_SYSTEM


def test_professor_lists_retrieved_sources_when_the_answer_cites_none() -> None:
    chunks = [
        {"text": "Savings were 66.6 % at 20 minutes.", "url": "https://e.org/a"},
        {"text": "Retention falls fast.", "url": ""},
    ]
    note = professor.uncited_sources_note("It falls quickly.", chunks)
    assert "did not mark which claim" in note
    assert "[1]" in note and "https://e.org/a" in note and "uploaded source" in note
    assert professor.uncited_sources_note("It falls quickly [2].", chunks) == ""
    assert professor.uncited_sources_note("No chunks were found.", []) == ""


# ── Grading confidence note ─────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("resolved", "noted"),
    [
        (("ollama", "qwen3:8b"), True),
        (("ollama", "qwen3:4b-instruct"), True),
        (("ollama", "llama3"), True),  # size unknown: say so rather than guess it is large
        (("ollama", "qwen3:30b-a3b"), False),
        (("ollama", "qwen3.6:27b"), False),
        (("openai_compat", "anthropic/claude-haiku-5.5"), False),
        (("bedrock", "amazon.nova-lite-v1:0"), False),
    ],
)
def test_small_local_graders_carry_a_confidence_note(monkeypatch, resolved, noted) -> None:
    from app.providers import router as provider_router
    from app.routers import tests as tests_router

    monkeypatch.setattr(provider_router, "resolve_provider_model", lambda role: resolved)
    note = tests_router.grading_confidence_note()
    assert (note is not None) is noted
    if noted:
        assert resolved[1] in note and "guide, not a verdict" in note


# ── Research proposal fallback ──────────────────────────────────────────────
def test_a_research_proposal_is_offered_once_when_the_model_never_proposes() -> None:
    ready, early = {"ready": True}, {"ready": False}
    fb = curriculum_router._fallback_research_proposal
    p = fb("Memory", ready, [], [])
    assert p and p["query"] == "Memory" and p["reason"]
    assert fb("Memory", early, [], []) is None  # interview not finished
    assert fb("Memory", ready, ["a source"], []) is None  # the learner already attached material
    assert fb("", ready, [], []) is None
    assert fb("Memory", ready, [], [{"research_proposal": {"query": "x"}}]) is None  # once only


def test_design_turn_uses_the_fallback_proposal(s: Session, monkeypatch) -> None:
    reply = 'Tell me more. <READINESS>{"goals": true, "level": true, "depth": true, "scope": true}'
    _fake_chat(monkeypatch, [reply])
    u = _user(s, "a@example.com")
    turn = CurriculumDesignTurn(messages=TURN, subject="Memory")
    first = curriculum_router.design_turn(turn, user=u, db=s)
    assert first.research_proposal and first.research_proposal["query"] == "Memory"
    again = curriculum_router.design_turn(
        CurriculumDesignTurn(messages=TURN, subject="Memory", session_id=first.session_id),
        user=u,
        db=s,
    )
    assert again.research_proposal is None


# ── Over HTTP: routing, auth wiring and the multipart upload ────────────────
def test_import_and_exports_work_through_the_http_routes(s: Session, monkeypatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.database import get_session
    from app.security import get_current_user

    alice, bob = _user(s, "a@example.com"), _user(s, "b@example.com")
    cur = _seed(s, alice)
    app = FastAPI()
    app.include_router(exports.router)
    app.include_router(imports.router)
    who = {"u": alice}
    app.dependency_overrides[get_session] = lambda: s
    app.dependency_overrides[get_current_user] = lambda: who["u"]
    http = TestClient(app)

    anki = http.get(f"/api/export/curriculum/{cur.id}/anki")
    assert anki.status_code == 200 and anki.content[:2] == b"PK"
    assert anki.headers["content-disposition"] == 'attachment; filename="Memory.apkg"'
    export = http.get(f"/api/export/curriculum/{cur.id}/json")
    assert export.status_code == 200 and export.headers["content-disposition"].endswith(
        '.path.json"'
    )

    who["u"] = bob
    assert http.get(f"/api/export/curriculum/{cur.id}/json").status_code == 404
    ok = http.post("/api/import/curriculum", files={"file": ("m.path.json", export.content)})
    assert ok.status_code == 201 and ok.json()["title"] == "Memory"
    bad = http.post("/api/import/curriculum", files={"file": ("x.json", b'{"format": "nope"}')})
    assert bad.status_code == 422 and "not a PATH curriculum export" in bad.json()["detail"]
