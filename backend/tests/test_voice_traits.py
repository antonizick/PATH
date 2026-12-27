"""Voice traits and the speech picks (Phase 16b, ADR-0041): table-driven, no network."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app import premium_voice as pv
from app import voice_traits as vt
from app.providers import recommendations as rec
from app.routers import speech

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "openrouter_speech.json").read_text())


@pytest.mark.parametrize(
    ("model", "voice", "gender", "accent", "language"),
    [
        ("hexgrad/kokoro-82m", "bf_emma", "female", "British", "en-GB"),
        ("hexgrad/kokoro-82m", "am_adam", "male", "American", "en-US"),
        ("hexgrad/kokoro-82m", "ff_siwis", "female", "", "fr"),
        ("hexgrad/kokoro-82m", "pm_alex", "male", "", "pt-BR"),
        ("microsoft/mai-voice-2.1", "en-GB-Harry:MAI-Voice-2.1", "unspecified", "British", "en-GB"),
        ("microsoft/mai-voice-2.1", "en-IN-Priya:MAI-Voice-2.1", "female", "Indian", "en-IN"),
        ("microsoft/mai-voice-2.1", "de-DE-Klaus:MAI-Voice-2.1", "unspecified", "", "de-DE"),
        ("deepgram/aura-2", "aura-2-pandora-en", "female", "British", "en"),
        ("deepgram/aura-2", "aura-2-hyperion-en", "male", "Australian", "en"),
        ("deepgram/aura-2", "aura-2-agathe-fr", "unspecified", "", "fr"),
        ("deepgram/flux-tts", "flux-aisha-en", "unspecified", "", "en"),
        ("minimax/speech-2.8-hd", "English_Aussie_Bloke", "male", "Australian", "en"),
        ("minimax/speech-2.8-hd", "English_compelling_lady1", "female", "", "en"),
        ("minimax/speech-2.8-hd", "English_Debator", "unspecified", "", "en"),
        (
            "bytedance-seed/seed-tts-3-0",
            "multi_female_zendaya_p1_v3_uranus_bigtts",
            "female",
            "",
            "",
        ),
        ("stepfun/stepaudio-3-tts", "elegantgentle-female", "female", "", ""),
        ("stepfun/stepaudio-3-tts", "vibrant-youth", "unspecified", "", ""),
        ("mistralai/voxtral-mini-tts-3-1", "gb_jane_neutral", "unspecified", "British", "en-GB"),
        ("mistralai/voxtral-mini-tts-3-1", "voice_3150", "unspecified", "", ""),
        ("qwen/qwen3-tts-1.7b", "aiden", "male", "American", "en"),
        ("elevenlabs/eleven-v4-turbo", "george", "male", "British", "en"),
        ("elevenlabs/eleven-v4-turbo", "river", "unspecified", "American", "en"),
        # nothing published, and a first name is never a reason to guess
        ("google/gemini-2.5-pro-tts", "Kore", "unspecified", "", ""),
        ("inworld/inworld-tts-2", "Adriana", "unspecified", "", ""),
        ("x-ai/grok-voice-tts-1.0", "eve", "unspecified", "", ""),
    ],
)
def test_traits_by_family(model: str, voice: str, gender: str, accent: str, language: str) -> None:
    got = vt.traits(model, voice)
    assert (got["gender"], got["accent"], got["language"]) == (gender, accent, language)


def test_every_curated_entry_has_a_source_and_a_valid_shape() -> None:
    assert vt.tables()
    for t in vt.tables():
        assert t["source"] and ("20" in t["source"]), t["models"]  # cites where and when
        assert t["voices"]
        for name, row in t["voices"].items():
            assert row["gender"] in ("female", "male", "unspecified"), name
            assert set(row) == {"gender", "accent", "language"}, name


def test_elevenlabs_labels_path() -> None:
    got = vt.from_elevenlabs_labels({"gender": "female", "accent": "british", "language": "en"})
    assert (got["gender"], got["accent"], got["language"]) == ("female", "British", "en")
    assert vt.from_elevenlabs_labels({"gender": "neutral"})["gender"] == "unspecified"
    assert vt.from_elevenlabs_labels(None)["gender"] == "unspecified"
    key = "xi-" + "k" * 20
    body = {"voices": [{"voice_id": "v1", "name": "Alice - Educator", "category": "premade",
                        "labels": {"gender": "female", "accent": "british", "language": "en"}}]}  # fmt: skip
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=body))
    (voice,) = pv.elevenlabs_voices(key, transport=transport)
    assert voice["gender"] == "female" and voice["accent"] == "British" and "source" not in voice
    assert key not in json.dumps(voice)


def test_the_unlabelled_share_is_reported_on_a_live_shaped_fixture(capsys) -> None:
    """Models in the fixture, one per pattern family: report how much stays 'Not labelled'."""
    models = pv.offered_models(FIXTURE["models"], FIXTURE["zdr"])
    total = labelled = 0
    for m in models:
        for v in m.voices:
            t = vt.traits(m.id, v)
            total += 1
            labelled += t["gender"] != "unspecified" or bool(t["accent"])
    print(f"voice traits: {labelled}/{total} labelled, {total - labelled} Not labelled")
    assert total and 0 < labelled <= total


def test_speech_model_view_carries_picks_deck_cost_and_recommended() -> None:
    m = pv.SpeechModel(
        "elevenlabs/eleven-v4-turbo",
        "Eleven v4 Turbo",
        ["alice", "george", "river", "zed"],
        [],
        0.00004,
    )
    v = speech._model_view(m)
    assert v["usd_per_deck"] == pytest.approx(0.4) and v["deck_chars"] == 10_000
    assert v["voices"] == ["alice", "george", "river", "zed"]  # the plain list stays
    info = {x["id"]: x for x in v["voice_info"]}
    assert info["alice"]["recommended"] and info["alice"]["gender"] == "female"
    assert info["alice"]["accent"] == "British"
    assert not info["zed"]["recommended"] and info["zed"]["gender"] == "unspecified"
    (pick,) = v["picks"]
    assert (
        pick["badge"] == "best-quality"
        and pick["provisional"]
        and pick["source"].startswith("http")
    )
    assert "key" not in json.dumps(v).lower()


def test_speech_picks_are_data_and_shortlists_exist() -> None:
    picks = rec.picks("openrouter", "speech")
    assert {p["badge"] for p in picks} == {"best-value", "best-quality"}
    for p in picks:
        assert 3 <= len(p["voices"]) <= 6 and p["provisional"] and p["source"]
    assert rec.picks("elevenlabs", "speech")[0]["voices"]
