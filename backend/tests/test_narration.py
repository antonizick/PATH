"""Narration voices (Phase 08, ADR-0029): catalogue, zero-retention routing, cap, fallback.

No network and no model: the cloud voice is a fake server behind ``httpx.MockTransport``
and Piper is replaced by a generated tone, so what is tested is PATH's own rules.
ffmpeg is needed (the pipeline encodes and times every segment); CI installs it.
"""

from __future__ import annotations

import json
import logging
import math
import struct
import time
import wave
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import database, piper_voices, tts
from app import premium_voice as pv
from app.config import settings
from app.migrate import migrate
from app.models import ModelConfig
from app.providers import router

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "openrouter_speech.json").read_text())
ROOT = Path(__file__).resolve().parents[2]
KEY = "sk-or-v1-" + "fake" * 8  # obviously fake
EL_KEY = "xi-" + "fake" * 6  # obviously fake


def pcm(seconds: float = 0.6, rate: int = 24000) -> bytes:
    n = int(seconds * rate)
    return b"".join(
        struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * i / rate))) for i in range(n)
    )


# ── the voice list ────────────────────────────────────────────────────────────
def test_checksum_file_is_generated_from_the_catalogue() -> None:
    body = (ROOT / "install" / "voices.sha256").read_text()
    lines = [x for x in body.splitlines() if x and not x.startswith("#")]
    assert "\n".join(lines) + "\n" == piper_voices.sha256sum_lines()


def test_default_voice_may_be_used_commercially() -> None:
    default = piper_voices.get(settings.piper_voice)
    assert default and default["commercial"] and default["name"] == piper_voices.DEFAULT_VOICE
    # a restricted voice is flagged in plain words, never silently offered
    alan = piper_voices.get("en_GB-alan-medium")
    assert alan and not alan["commercial"] and "non-commercial" in alan["licence"]
    for v in piper_voices.CATALOGUE:
        assert len(v["onnx_sha256"]) == 64 and len(v["json_sha256"]) == 64, v["name"]


def test_verify_detects_a_wrong_or_missing_file(tmp_path: Path) -> None:
    assert "missing" in piper_voices.verify(tmp_path, "en_GB-cori-medium")
    (tmp_path / "en_GB-cori-medium.onnx").write_bytes(b"x")
    (tmp_path / "en_GB-cori-medium.onnx.json").write_bytes(b"{}")
    assert "checksum" in piper_voices.verify(tmp_path, "en_GB-cori-medium")
    # an operator's own voice (not in the list) is only checked for presence
    (tmp_path / "mine.onnx").write_bytes(b"x")
    (tmp_path / "mine.onnx.json").write_bytes(b"{}")
    assert piper_voices.verify(tmp_path, "mine") == ""


def test_download_refuses_a_voice_outside_the_list(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "piper_voices_dir", str(tmp_path))
    with pytest.raises(tts.TTSError, match="not in PATH's voice list"):
        tts.download_piper_voice("en_US-evil-medium")


# ── OpenRouter: zero retention and the price list ─────────────────────────────
def test_every_request_demands_zero_retention_and_no_collection() -> None:
    body = pv.request_body("elevenlabs/eleven-flash-v2.5", "george", "Hello.")
    assert body["provider"] == {"zdr": True, "data_collection": "deny"}
    assert body["response_format"] == "pcm" and body["input"] == "Hello."


def test_only_models_with_a_zero_retention_route_are_offered() -> None:
    offered = {m.id: m for m in pv.offered_models(FIXTURE["models"], FIXTURE["zdr"])}
    assert "elevenlabs/eleven-flash-v2.5" in offered
    assert "stepfun/stepaudio-3-tts" not in offered  # no ZDR route in the list
    assert offered["elevenlabs/eleven-flash-v2.5"].usd_per_char == pytest.approx(0.00004)
    # the dearest zero-retention route prices a model, so the cap never undercounts
    assert offered["hexgrad/kokoro-82m"].usd_per_char == pytest.approx(0.000004)
    cheapest_first = [m.usd_per_char for m in pv.offered_models(FIXTURE["models"], FIXTURE["zdr"])]
    assert cheapest_first == sorted(cheapest_first)


def test_openrouter_speak_sends_the_key_and_the_zdr_body() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, content=pcm(), headers={"content-type": "audio/pcm;rate=24000"})

    data, rate = pv.openrouter_speak(
        "Hello there.", "elevenlabs/eleven-flash-v2.5", "george", api_key=KEY,
        transport=httpx.MockTransport(handler),
    )  # fmt: skip
    assert rate == 24000 and len(data) > 2000
    req = seen[0]
    assert req.url.host == "openrouter.ai" and req.url.path.endswith("/audio/speech")
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(req.content)["provider"] == {"zdr": True, "data_collection": "deny"}


@pytest.mark.parametrize(
    ("status", "reason"), [(401, "auth"), (402, "auth"), (404, "no_route"), (500, "error")]
)
def test_errors_are_classified_and_never_echo_the_key(status: int, reason: str) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=f"nope {KEY} bad")

    with pytest.raises(pv.PremiumVoiceError) as e:
        pv.openrouter_speak("Hi.", "m/x", "v", api_key=KEY, transport=httpx.MockTransport(handler))
    assert e.value.reason == reason
    assert KEY not in str(e.value)


def test_timeout_and_non_pcm_answers_are_errors() -> None:
    def slow(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(pv.PremiumVoiceError) as e:
        pv.openrouter_speak("Hi.", "m/x", "v", api_key=KEY, transport=httpx.MockTransport(slow))
    assert e.value.reason == "timeout"

    def html(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>", headers={"content-type": "text/html"})

    with pytest.raises(pv.PremiumVoiceError, match="not PCM"):
        pv.openrouter_speak("Hi.", "m/x", "v", api_key=KEY, transport=httpx.MockTransport(html))


def test_elevenlabs_speak_and_voices() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["xi-api-key"] == EL_KEY
        if req.url.path == "/v1/voices":
            return httpx.Response(200, json={"voices": [{"voice_id": "abc", "name": "Rachel"}]})
        assert req.url.path == "/v1/text-to-speech/abc"
        assert req.url.params["output_format"] == "pcm_24000"
        assert json.loads(req.content)["model_id"] == "eleven_flash_v2_5"
        return httpx.Response(200, content=pcm(), headers={"content-type": "audio/pcm"})

    t = httpx.MockTransport(handler)
    assert pv.elevenlabs_voices(EL_KEY, transport=t)[0]["name"] == "Rachel"
    data, rate = pv.elevenlabs_speak("Hi.", "abc", "eleven_flash_v2_5", api_key=EL_KEY, transport=t)
    assert rate == 24000 and len(data) > 2000
    with pytest.raises(pv.PremiumVoiceError, match="not valid"):
        pv.elevenlabs_speak("Hi.", "../x", "m", api_key=EL_KEY, transport=t)


def test_scrub_removes_keys() -> None:
    assert KEY not in pv.scrub(f"failed with {KEY}", KEY)
    assert EL_KEY not in pv.scrub(f"failed with {EL_KEY}")


# ── a deck build with a premium voice: cap, fallback, ledger ──────────────────
@pytest.fixture
def lane(
    empty_database_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[dict]:
    """A migrated scratch database, the openrouter lane on, Piper replaced by a tone."""
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)
    for attr in ("openai_compat_api_key", "openrouter_api_key", "elevenlabs_api_key"):
        monkeypatch.setattr(settings, attr, "")

    with Session(eng) as s:
        s.add(
            ModelConfig(
                provider_speech="openrouter",
                openai_compat_preset="openrouter",
                openai_compat_api_key=KEY,
                speech_model_openrouter="elevenlabs/eleven-flash-v2.5",
                speech_voice_openrouter="george",
                speech_daily_cap_usd=1.0,
            )
        )
        s.commit()
    router.invalidate_model_cache()
    offered = pv.offered_models(FIXTURE["models"], FIXTURE["zdr"])
    monkeypatch.setattr(pv, "_models_cache", (time.monotonic(), offered))

    def piper_tone(text: str, voice: str, dest: Path) -> None:
        with wave.open(str(dest), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(pcm(0.5, 22050))

    monkeypatch.setattr(tts, "_piper_segment", piper_tone)
    state = {"calls": [], "mode": "ok", "ok_left": 10**6}

    def handler(req: httpx.Request) -> httpx.Response:
        state["calls"].append(json.loads(req.content))
        if state["mode"] == "down" or state["ok_left"] <= 0:
            raise httpx.ConnectError("network is down", request=req)
        state["ok_left"] -= 1
        return httpx.Response(200, content=pcm(), headers={"content-type": "audio/pcm;rate=24000"})

    monkeypatch.setattr(tts, "_premium_transport", httpx.MockTransport(handler))
    state["engine"] = eng
    yield state
    router.invalidate_model_cache()
    eng.dispose()


SEGMENTS = [
    {"id": f"s{i}", "text": f"Slide number {i} says something worth hearing."} for i in range(5)
]


def _engines(manifest: dict) -> list[str]:
    return [s["engine"] for s in manifest["segments"]]


def test_a_premium_deck_is_spoken_by_the_premium_voice_and_charged(
    lane: dict, tmp_path: Path
) -> None:
    m = tts.synthesize(SEGMENTS, tmp_path / "a", note="test")
    assert _engines(m) == ["openrouter"] * 5
    assert m["voice"] == "openrouter:elevenlabs/eleven-flash-v2.5/george"
    assert m["premium"]["fallbacks"] == 0
    assert all(c["provider"] == {"zdr": True, "data_collection": "deny"} for c in lane["calls"])
    assert all((tmp_path / "a" / f"{s['id']}.mp3").stat().st_size > 1000 for s in SEGMENTS)
    chars = sum(len(s["text"]) for s in SEGMENTS)
    assert pv.spent_today() == pytest.approx(chars * 0.00004)


def test_losing_the_network_midway_finishes_the_deck_in_piper(lane: dict, tmp_path: Path) -> None:
    lane["ok_left"] = 2
    m = tts.synthesize(SEGMENTS, tmp_path / "b")
    assert _engines(m) == ["openrouter", "openrouter", "piper", "piper", "piper"]
    assert m["premium"]["fallbacks"] == 3
    assert m["engine"] == "mixed"
    # three failures in a row and the cloud voice is left alone for the rest of the build
    assert len(lane["calls"]) == 2 + 3


def test_a_dead_network_never_stops_a_deck(lane: dict, tmp_path: Path) -> None:
    lane["mode"] = "down"
    ten = [{"id": f"t{i}", "text": f"Slide {i} is read aloud."} for i in range(10)]
    m = tts.synthesize(ten, tmp_path / "c")
    assert set(_engines(m)) == {"piper"} and len(m["segments"]) == 10
    assert len(lane["calls"]) == 3  # rested after three failures, not ten
    assert pv.spent_today() == 0.0  # nothing the service did not accept is charged


def test_the_daily_cap_hands_the_rest_to_piper(lane: dict, tmp_path: Path) -> None:
    chars = len(SEGMENTS[0]["text"])
    pv.record_spend("openrouter", "m", 1, 1.0 - 2.5 * chars * 0.00004)  # room for two segments
    m = tts.synthesize(SEGMENTS, tmp_path / "d")
    assert _engines(m) == ["openrouter", "openrouter", "piper", "piper", "piper"]
    assert m["premium"]["reason"] == "cap" and len(lane["calls"]) == 2
    assert pv.spent_today() <= 1.0 + 1e-9


def test_a_model_without_a_zero_retention_route_is_never_asked(lane: dict, tmp_path: Path) -> None:
    with Session(lane["engine"]) as s:
        row = s.exec(select(ModelConfig)).first()
        row.speech_model_openrouter = "stepfun/stepaudio-3-tts"
        s.add(row)
        s.commit()
    router.invalidate_model_cache()
    m = tts.synthesize(SEGMENTS[:2], tmp_path / "e")
    assert set(_engines(m)) == {"piper"} and lane["calls"] == []
    assert m["premium"]["reason"] == "no_route"


def test_no_key_or_wrong_server_means_piper_without_a_request(lane: dict, tmp_path: Path) -> None:
    with Session(lane["engine"]) as s:
        row = s.exec(select(ModelConfig)).first()
        row.openai_compat_preset = (
            "custom"  # a key typed for another server is not sent to OpenRouter
        )
        s.add(row)
        s.commit()
    router.invalidate_model_cache()
    m = tts.synthesize(SEGMENTS[:2], tmp_path / "f")
    assert set(_engines(m)) == {"piper"} and lane["calls"] == []
    assert m["premium"]["reason"] == "config"


def test_the_key_never_reaches_logs_or_the_manifest(lane: dict, tmp_path: Path, caplog) -> None:
    lane["mode"] = "down"
    with caplog.at_level(logging.DEBUG):
        tts.synthesize(SEGMENTS[:3], tmp_path / "g")
    assert KEY not in caplog.text
    assert KEY not in (tmp_path / "g" / "audio_meta.json").read_text()
    view = tts.tts_health()
    assert KEY not in json.dumps(view)


def test_audio_is_stored_once_and_a_rebuild_does_not_bill_again(lane: dict, tmp_path: Path) -> None:
    out = tmp_path / "h"
    tts.synthesize(SEGMENTS, out)
    first = len(lane["calls"])
    spent = pv.spent_today()
    m = tts.synthesize(SEGMENTS, out)  # same folder: every segment is already there
    assert _engines(m) == ["cached"] * 5
    assert len(lane["calls"]) == first and pv.spent_today() == spent


def test_elevenlabs_lane_speaks_and_is_capped_like_the_other(
    lane: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(lane["engine"]) as s:
        row = s.exec(select(ModelConfig)).first()
        row.provider_speech = "elevenlabs"
        row.elevenlabs_api_key = EL_KEY
        row.speech_voice_elevenlabs = "abc123"
        row.speech_model_elevenlabs = "eleven_flash_v2_5"
        s.add(row)
        s.commit()
    router.invalidate_model_cache()
    m = tts.synthesize(SEGMENTS[:2], tmp_path / "i")
    assert _engines(m) == ["elevenlabs", "elevenlabs"]
    assert (
        lane["calls"][0]["model_id"] == "eleven_flash_v2_5" and "provider" not in lane["calls"][0]
    )
    assert pv.spent_today() == pytest.approx(
        sum(len(s["text"]) for s in SEGMENTS[:2]) / 1000 * settings.elevenlabs_usd_per_1k_chars
    )


# ── Admin -> Speech over HTTP ─────────────────────────────────────────────────
@pytest.fixture
def api(lane: dict, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from app.database import get_session
    from app.main import app
    from app.models import Role, User
    from app.security import get_current_user, require_admin

    eng = lane["engine"]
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
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_keys_are_write_only_and_the_engine_is_validated(api: TestClient, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    put = api.put(
        "/api/admin/model-router",
        json={
            "provider_speech": "elevenlabs",
            "elevenlabs_api_key": EL_KEY,
            "speech_daily_cap_usd": 0.5,
        },
    )
    assert put.status_code == 200, put.text
    got = api.get("/api/admin/model-router")
    for body in (put.text, got.text, api.get("/api/admin/speech/info").text):
        assert EL_KEY not in body and KEY not in body
    assert put.json()["elevenlabs_api_key_set"] is True
    assert put.json()["speech_daily_cap_usd"] == 0.5
    assert EL_KEY not in caplog.text
    # blank keeps the stored key; an unknown engine is a 400, not a silent Piper
    assert api.put("/api/admin/model-router", json={"elevenlabs_api_key": ""}).json()[
        "elevenlabs_api_key_set"
    ]
    assert api.put("/api/admin/model-router", json={"provider_speech": "azure"}).status_code == 400
    assert api.put("/api/admin/model-router", json={"piper_length_scale": 9}).status_code == 422


def test_openrouter_list_shows_only_priced_zero_retention_models(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = api.get("/api/admin/speech/openrouter-models").json()["models"]
    ids = [m["id"] for m in got]
    assert "elevenlabs/eleven-flash-v2.5" in ids and "stepfun/stepaudio-3-tts" not in ids
    flash = next(m for m in got if m["id"] == "elevenlabs/eleven-flash-v2.5")
    assert flash["usd_per_1k_chars"] == pytest.approx(0.04) and flash["voices"]


def test_the_audition_is_billed_and_obeys_the_cap(lane: dict, api: TestClient) -> None:
    body = {"engine": "openrouter", "model": "elevenlabs/eleven-flash-v2.5", "voice": "george"}
    r = api.post("/api/admin/speech/audition", json=body)
    assert (
        r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and len(r.content) > 1000
    )
    assert lane["calls"][0]["provider"] == {"zdr": True, "data_collection": "deny"}
    assert pv.spent_today() > 0
    pv.record_spend("openrouter", "m", 1, 5.0)  # over the $1 cap
    r = api.post("/api/admin/speech/audition", json=body)
    assert r.status_code == 400 and "cap" in r.json()["detail"]
    assert len(lane["calls"]) == 1


def _clip_seconds(content: bytes, tmp_path: Path) -> float:
    f = tmp_path / "clip.mp3"
    f.write_bytes(content)
    return tts._duration(f)


def test_the_piper_sample_follows_the_pace_on_screen(
    lane: dict, api: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Nothing is saved: the pace in the request, not the stored one, shapes the clip."""
    seen: list[float] = []

    def piper_paced(text: str, voice: str, dest: Path, length_scale: float | None = None) -> None:
        scale = length_scale if length_scale is not None else 0.8  # the saved default
        seen.append(scale)
        with wave.open(str(dest), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(pcm(scale, 22050))

    monkeypatch.setattr(tts, "_piper_segment", piper_paced)
    voice = piper_voices.DEFAULT_VOICE
    url = "/api/admin/speech/audition"

    def hear(**extra: float) -> float:
        r = api.post(url, json={"engine": "piper", "voice": voice, **extra})
        assert r.status_code == 200, r.text
        return _clip_seconds(r.content, tmp_path)

    fast, slow, saved = hear(length_scale=0.6), hear(length_scale=1.4), hear()
    assert fast < saved < slow and slow > fast * 2
    assert seen == [0.6, 1.4, 0.8]
    for bad in (0.4, 2.1):
        r = api.post(url, json={"engine": "piper", "voice": voice, "length_scale": bad})
        assert r.status_code == 422


def test_the_premium_sample_follows_the_sample_pace_and_is_billed_once(
    lane: dict, api: TestClient, tmp_path: Path
) -> None:
    body = {"engine": "openrouter", "model": "elevenlabs/eleven-flash-v2.5", "voice": "george"}
    url = "/api/admin/speech/audition"
    normal = _clip_seconds(api.post(url, json=body).content, tmp_path)
    fast = _clip_seconds(api.post(url, json={**body, "speed": 1.5}).content, tmp_path)
    slow = _clip_seconds(api.post(url, json={**body, "speed": 0.75}).content, tmp_path)
    assert fast < normal < slow
    assert fast == pytest.approx(normal / 1.5, rel=0.15)
    assert len(lane["calls"]) == 3  # one billed request per press, whatever the pace
    for bad in (0.4, 2.5):
        assert api.post(url, json={**body, "speed": bad}).status_code == 422
    assert len(lane["calls"]) == 3


def test_only_listed_piper_voices_can_be_downloaded(api: TestClient) -> None:
    assert api.post("/api/admin/speech/piper-voices/en_US-evil-medium/install").status_code == 404
    info = api.get("/api/admin/speech/info").json()
    assert {v["name"] for v in info["piper"]["voices"]} >= {"en_GB-cori-medium"}
    assert (
        "OpenRouter" in info["privacy"]["openrouter"]
        and "ElevenLabs" in info["privacy"]["elevenlabs"]
    )
