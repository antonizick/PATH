"""Presentation voices (Phase 16d, ADR-0042): the Settings voice, Piper and premium choices.

Reuses the premium fake lane from test_narration (OpenRouter on, Piper replaced by a
tone, the cloud behind ``httpx.MockTransport``). The build routes' background work is
replaced by a recorder, so what is tested is the voice token and its validation.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_narration import EL_KEY, KEY, SEGMENTS, _engines, lane  # noqa: F401 - lane is a fixture

from app import premium_voice as pv
from app import tts
from app.config import settings
from app.migrate import alembic_config, migrate
from app.models import Curriculum, Lesson, LessonStatus, ModelConfig, Role, User
from app.providers import router

PIPER = ("en_GB-cori-medium", "en_US-lessac-medium")


def _set(eng: sa.Engine, **fields) -> None:
    with Session(eng) as s:
        row = s.exec(select(ModelConfig)).first()
        for k, v in fields.items():
            setattr(row, k, v)
        s.add(row)
        s.commit()
    router.invalidate_model_cache()


def _elevenlabs_ready(eng: sa.Engine) -> None:
    _set(
        eng,
        elevenlabs_api_key=EL_KEY,
        speech_voice_elevenlabs="george",
        speech_model_elevenlabs="eleven_flash_v2_5",
    )


@pytest.fixture
def voices(lane: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:  # noqa: F811
    """Two installed Piper voices and one cloned XTTS voice; Piper records what it was asked."""
    folder = tmp_path / "voices"
    folder.mkdir()
    for name in PIPER:
        (folder / f"{name}.onnx").write_bytes(b"x")
    monkeypatch.setattr(settings, "piper_voices_dir", str(folder))
    monkeypatch.setattr(tts, "xtts_references", lambda: [{"filename": "me.wav", "original": "me"}])
    spoken: list[str] = []
    tone = tts._piper_segment

    def piper(text: str, voice: str, dest: Path) -> None:
        spoken.append(voice)
        tone(text, voice, dest)

    monkeypatch.setattr(tts, "_piper_segment", piper)
    lane["piper_voices"] = spoken
    return lane


# ── task 1: reproduce, then the fix ──────────────────────────────────────────
def test_the_old_ui_token_skipped_the_premium_voice(voices: dict, tmp_path: Path) -> None:
    # What the old Voice list sent: the .env Piper voice. It bypasses the Speech lane.
    m = tts.synthesize(SEGMENTS[:2], tmp_path / "old", voice=f"piper:{settings.piper_voice}")
    assert _engines(m) == ["piper", "piper"] and voices["calls"] == []


@pytest.mark.parametrize("voice", [None, "premium:openrouter"])
def test_settings_default_and_premium_token_speak_premium_and_are_charged(
    voices: dict, tmp_path: Path, voice: str | None
) -> None:
    m = tts.synthesize(SEGMENTS[:3], tmp_path / "p", voice=voice)
    assert _engines(m) == ["openrouter"] * 3
    assert m["voice"] == "openrouter:elevenlabs/eleven-flash-v2.5/george"
    assert pv.spent_today() == pytest.approx(sum(len(s["text"]) for s in SEGMENTS[:3]) * 0.00004)


def test_a_premium_token_obeys_the_cap(voices: dict, tmp_path: Path) -> None:
    _set(voices["engine"], speech_daily_cap_usd=0.0)
    m = tts.synthesize(SEGMENTS[:2], tmp_path / "cap", voice="premium:openrouter")
    assert _engines(m) == ["piper", "piper"] and m["premium"]["reason"] == "cap"
    assert voices["calls"] == [] and pv.spent_today() == 0.0


def test_the_other_premium_engine_can_be_chosen_with_settings_voice(
    voices: dict, tmp_path: Path
) -> None:
    _elevenlabs_ready(voices["engine"])  # ready, though OpenRouter stays the lane
    m = tts.synthesize(SEGMENTS[:2], tmp_path / "el", voice="premium:elevenlabs")
    assert _engines(m) == ["elevenlabs", "elevenlabs"]
    assert voices["calls"][0]["model_id"] == "eleven_flash_v2_5"
    assert m["voice"] == "elevenlabs:eleven_flash_v2_5/george"


def test_a_premium_engine_not_ready_at_build_time_falls_back_to_piper(
    voices: dict, tmp_path: Path
) -> None:
    m = tts.synthesize(SEGMENTS[:2], tmp_path / "nr", voice="premium:elevenlabs")  # no key
    assert _engines(m) == ["piper", "piper"] and m["premium"]["reason"] == "config"
    assert voices["calls"] == []


def test_an_installed_piper_voice_is_used(voices: dict, tmp_path: Path) -> None:
    m = tts.synthesize(SEGMENTS[:1], tmp_path / "pp", voice="piper:en_US-lessac-medium")
    assert m["voice"] == "piper:en_US-lessac-medium" and voices["calls"] == []


def test_piper_fallback_and_labels_follow_the_admin_piper_voice(
    voices: dict, tmp_path: Path
) -> None:
    _set(voices["engine"], speech_voice_piper="en_US-lessac-medium", speech_daily_cap_usd=0.0)
    tts.synthesize(SEGMENTS[:1], tmp_path / "fb")  # the premium cap is 0: Piper speaks
    assert voices["piper_voices"] == ["en_US-lessac-medium"]
    assert tts.tts_health()["piper"]["voice"] == "en_US-lessac-medium"
    _set(voices["engine"], provider_speech="piper")
    choices = tts.deck_voice_choices()
    assert choices[0] == {
        "value": "",
        "label": "Settings default (en_US-lessac-medium, Piper)",
        "group": "settings",
    }
    assert [c["value"] for c in choices if c["group"] == "piper"][0] == "piper:en_US-lessac-medium"


# ── the choices list ─────────────────────────────────────────────────────────
def test_the_list_starts_on_settings_and_offers_only_ready_premium_engines(voices: dict) -> None:
    choices = tts.deck_voice_choices()
    assert (
        choices[0]["value"] == "" and choices[0]["label"] == "Settings default (george, OpenRouter)"
    )
    assert [c["value"] for c in choices if c["group"] == "premium"] == ["premium:openrouter"]
    assert [c["value"] for c in choices if c["group"] == "piper"] == [f"piper:{p}" for p in PIPER]
    assert [c["value"] for c in choices if c["group"] == "cloned"] == ["me"]

    _elevenlabs_ready(voices["engine"])
    premium = [c for c in tts.deck_voice_choices() if c["group"] == "premium"]
    assert [c["value"] for c in premium] == ["premium:openrouter", "premium:elevenlabs"]
    assert premium[1]["label"] == "george (ElevenLabs, premium)"

    _set(voices["engine"], openai_compat_preset="custom")  # OpenRouter no longer has a key
    premium = [c for c in tts.deck_voice_choices() if c["group"] == "premium"]
    assert [c["value"] for c in premium] == ["premium:elevenlabs"]


def test_the_list_holds_no_key_price_or_cap(voices: dict) -> None:
    _elevenlabs_ready(voices["engine"])
    body = json.dumps(tts.deck_voice_choices())
    assert KEY not in body and EL_KEY not in body
    assert "$" not in body and "usd" not in body.lower() and "cap" not in body.lower()


def test_an_active_premium_lane_that_is_not_ready_is_labelled_as_piper(voices: dict) -> None:
    _set(voices["engine"], provider_speech="elevenlabs")  # no ElevenLabs key
    assert (
        tts.deck_voice_choices()[0]["label"] == f"Settings default ({settings.piper_voice}, Piper)"
    )


# ── over HTTP: a learner, both build routes and compile ──────────────────────
@pytest.fixture
def learner_api(voices: dict, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    from app.database import get_session
    from app.main import app
    from app.routers import learn, lesson_media
    from app.security import get_current_user

    eng = voices["engine"]
    with Session(eng) as s:
        user = User(email="learner@example.test", hashed_password="x", role=Role.user)
        s.add(user)
        s.commit()
        s.refresh(user)
        modules = [{"title": "M", "lessons": [{"title": "L", "objectives": ["o"]}]}]
        curr = Curriculum(owner_id=user.id, title="C", structure={"modules": modules})
        s.add(curr)
        s.commit()
        s.refresh(curr)
        s.add(
            Lesson(
                curriculum_id=curr.id,
                module_idx=0,
                lesson_idx=0,
                title="L",
                status=LessonStatus.ready,
            )
        )
        s.commit()
        cid, uid = curr.id, user.id

    def session_override():
        with Session(eng) as inner:
            yield inner

    def current_user():
        with Session(eng) as inner:
            return inner.get(User, uid)

    builds: list = []
    monkeypatch.setattr(lesson_media, "run_media_build", lambda *a, **k: builds.append(k["voice"]))
    monkeypatch.setattr(learn, "_run_compile_background", lambda *a: builds.append(a[-1]))
    # The recorders never finish a job, so the "already running" guards are switched off.
    monkeypatch.setattr(lesson_media, "build_active", lambda cid: False)
    monkeypatch.setattr(learn, "compile_active", lambda cid: False)
    monkeypatch.setattr(learn, "_compile_jobs", {})
    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_current_user] = current_user
    try:
        yield {"client": TestClient(app), "cid": cid, "builds": builds}
    finally:
        app.dependency_overrides.clear()


def _post_all(api: dict, voice) -> list[int]:
    c, cid = api["client"], api["cid"]
    return [
        c.post(f"/api/learn/{cid}/media/build", json={"voice": voice}).status_code,
        c.post(f"/api/learn/{cid}/lesson/0/0/media", json={"voice": voice}).status_code,
        c.post(f"/api/learn/compile/{cid}", json={"voice": voice}).status_code,
    ]


def test_the_media_payload_carries_the_voice_list(learner_api: dict) -> None:
    got = learner_api["client"].get(f"/api/learn/{learner_api['cid']}/media")
    assert got.status_code == 200, got.text
    voices = got.json()["voices"]
    assert voices[0]["group"] == "settings" and voices[0]["value"] == ""
    assert {"value": "premium:openrouter", "label": "george (OpenRouter, premium)",
            "group": "premium"} in voices  # fmt: skip
    assert KEY not in got.text


@pytest.mark.parametrize(
    "voice",
    [
        "piper:../x",
        "piper:../../etc/x",
        "piper:en_US-amy-medium",  # in the catalogue, not installed
        "premium:elevenlabs",  # not ready
        "premium:bogus",
        "polly:Joanna",  # Polly is not the lane
        "anything at all",
    ],
)
def test_a_voice_not_offered_is_refused_on_every_route(learner_api: dict, voice: str) -> None:
    assert _post_all(learner_api, voice) == [422, 422, 422]
    assert learner_api["builds"] == []


@pytest.mark.parametrize(
    ("voice", "sent"),
    [(None, None), ("", None), ("premium:openrouter", "premium:openrouter"),
     ("piper:en_US-lessac-medium", "piper:en_US-lessac-medium"), ("me", "me")],
)  # fmt: skip
def test_offered_voices_reach_the_build(learner_api: dict, voice, sent) -> None:
    assert _post_all(learner_api, voice) == [200, 200, 200]
    assert learner_api["builds"] == [sent] * 3


# ── the one-time reset ───────────────────────────────────────────────────────
def test_saved_voices_reset_once_and_nothing_else_changes(empty_database_url: str) -> None:
    eng = sa.create_engine(empty_database_url)
    try:
        with eng.begin() as conn:
            command.upgrade(alembic_config(conn), "0005")
        with Session(eng) as s:  # the 0005 schema is today's: 0006 changes data only
            s.add(User(email="a@x.test", hashed_password="h", media_pref_voice="piper:en_GB-cori-medium",
                       media_pref_theme="dusk", media_pref_speed=1.25))  # fmt: skip
            s.add(User(email="b@x.test", hashed_password="h"))
            s.commit()
        assert migrate(eng) == "upgraded"
        with eng.connect() as c:
            rows = c.execute(
                sa.text(
                    "SELECT email, media_pref_voice, media_pref_theme, media_pref_speed "
                    "FROM users ORDER BY email"
                )
            ).all()
        assert [tuple(r) for r in rows] == [
            ("a@x.test", "", "dusk", 1.25),
            ("b@x.test", "", "", None),
        ]
    finally:
        eng.dispose()
