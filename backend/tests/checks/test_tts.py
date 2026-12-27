"""Runnable check: narration synthesis produces real, correctly-timed mp3 files.

This one actually synthesizes — a string assertion cannot tell you the audio is
silent, truncated, or mistimed, and Phase 5 holds video frames for exactly these
durations. Uses whichever engine is up (XTTS if reachable, else Piper) and skips
with a clear message if neither is.

Run: cd backend && .venv/bin/python tests/checks/test_tts.py
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.config import settings  # noqa: E402
from app.tts import TTSError, _chunk, synthesize, tts_health  # noqa: E402

health = tts_health()
print(
    f"lane={health['selected']['engine']}:{health['selected']['voice']} | "
    f"xtts={health['xtts']['available']} piper={health['piper']['available']} "
    f"installed={health['piper']['installed']} ffmpeg={health['ffmpeg']}"
)

# ── Pure: sentence chunking for XTTS ─────────────────────────────────────────
long_text = ("A firewall evaluates rules from the top. " * 30).strip()
chunks = _chunk(long_text)
assert len(chunks) > 1, "long narration must be chunked for XTTS"
assert all(len(c) <= 420 for c in chunks), [len(c) for c in chunks]
assert "".join(chunks).replace(" ", "") == long_text.replace(" ", ""), "chunking must be lossless"
# A single short sentence stays whole.
assert _chunk("Short one.") == ["Short one."]
# No chunk may end mid-sentence.
assert all(c.rstrip().endswith((".", "!", "?")) for c in chunks[:-1]), chunks[:1]

if not health["ffmpeg"]:
    print("SKIP: ffmpeg/ffprobe not on PATH")
    sys.exit(0)
if not (health["xtts"]["available"] or health["piper"]["available"]):
    print(
        f"SKIP: no TTS engine available. XTTS at {health['xtts']['url']} is down and "
        f"Piper voice {health['piper']['voice']!r} was not found in "
        f"{health['piper']['voices_dir']}."
    )
    sys.exit(0)

# ── Real synthesis ───────────────────────────────────────────────────────────
SEGMENTS = [
    {"id": "slide.01", "text": "Rules are evaluated in order, starting at the top of the table."},
    {
        "id": "slide.02",
        "text": "The first rule that fits the packet decides its fate, and "
        "evaluation stops right there. No later rule is consulted.",
    },
]

with tempfile.TemporaryDirectory() as td:
    out = Path(td)
    manifest = synthesize(SEGMENTS, out)

    assert len(manifest["segments"]) == 2, manifest
    assert manifest["engine"] in ("xtts", "piper", "polly", "mixed"), manifest["engine"]

    # The reported voice must match the engine that actually ran. XTTS can be
    # reachable and still 503 while loading its model, in which case every
    # segment silently falls back to Piper — reporting the XTTS clip there would
    # tell the student they got a cloned voice they did not get.
    engines_used = {s["engine"] for s in manifest["segments"]}
    if engines_used == {"piper"}:
        assert manifest["voice"].startswith(
            "piper:"
        ), f"all segments used Piper but voice is {manifest['voice']!r}"
    elif engines_used == {"xtts"}:
        assert not manifest["voice"].startswith("piper:"), manifest["voice"]
    elif engines_used == {"polly"}:
        assert manifest["voice"].startswith("polly:"), manifest["voice"]
    elif len(engines_used) > 1:
        assert manifest["voice"].startswith("mixed:"), manifest["voice"]

    for seg in manifest["segments"]:
        mp3 = out / seg["path"]
        assert mp3.is_file(), f"{mp3} missing"
        assert mp3.stat().st_size > 1000, f"{mp3} is suspiciously small ({mp3.stat().st_size}B)"
        assert (
            seg["duration_s"] > 0.5
        ), f"{seg['id']} is {seg['duration_s']}s — silent or truncated?"
        # It must be a real decodable mp3, not a renamed WAV or an ffmpeg stub.
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name,channels",
                "-of",
                "default=noprint_wrappers=1",
                str(mp3),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert "codec_name=mp3" in probe, probe
        assert "channels=1" in probe, f"narration must be mono: {probe}"
        # A well-formed mp3 of pure silence passes every check above. It does not
        # pass this one.
        vol = subprocess.run(
            ["ffmpeg", "-i", str(mp3), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
        ).stderr
        mean = float(
            next(l for l in vol.splitlines() if "mean_volume:" in l)
            .split("mean_volume:")[1]
            .split("dB")[0]
        )
        assert mean > -50, f"{seg['id']} is effectively silent (mean {mean} dB)"

    # Longer text must yield longer audio — catches a stub that emits a fixed clip.
    d1, d2 = (s["duration_s"] for s in manifest["segments"])
    assert d2 > d1, (
        f"segment 2 is {len(SEGMENTS[1]['text'])} chars vs {len(SEGMENTS[0]['text'])}, "
        f"but {d2}s vs {d1}s"
    )
    assert manifest["total_duration_s"] == round(d1 + d2, 3)

    # Duration must be plausible for the word count (140-200 wpm typical).
    words = sum(len(s["text"].split()) for s in SEGMENTS)
    wpm = words / (manifest["total_duration_s"] / 60)
    assert 60 < wpm < 320, (
        f"{wpm:.0f} words/min is not human-plausible ({words}w in "
        f"{manifest['total_duration_s']}s)"
    )

    # audio_meta.json is what Phase 5 reads for frame timing.
    meta = out / "audio_meta.json"
    assert meta.is_file() and '"total_duration_s"' in meta.read_text()

    # Idempotence: a re-run must not re-synthesize.
    again = synthesize(SEGMENTS, out)
    assert all(s["engine"] == "cached" for s in again["segments"]), again
    assert again["total_duration_s"] == manifest["total_duration_s"], "cached durations must match"

    # Empty text is skipped, not fatal — a title slide may carry no narration.
    partial = synthesize([{"id": "slide.99", "text": "   "}], out)
    assert partial["segments"] == [], partial

    print(
        f"synthesis OK — engine={manifest['engine']} voice={manifest['voice']} "
        f"{manifest['total_duration_s']}s for {words} words ({wpm:.0f} wpm)"
    )

# ── Speed: atempo must actually change pace, not just accept the parameter ──
if health["piper"]["available"]:
    with tempfile.TemporaryDirectory() as td_base, tempfile.TemporaryDirectory() as td_fast:
        base = synthesize(SEGMENTS[:1], td_base, engine="piper")
        fast = synthesize(SEGMENTS[:1], td_fast, engine="piper", speed=1.5)
        d_base = base["segments"][0]["duration_s"]
        d_fast = fast["segments"][0]["duration_s"]
        # atempo=1.5 should cut duration by roughly a third; wide slack for
        # ffmpeg frame rounding on a short clip.
        ratio = d_base / d_fast
        assert (
            1.3 < ratio < 1.7
        ), f"speed=1.5 gave ratio {ratio:.2f} (base {d_base}s, fast {d_fast}s)"
        print(f"speed OK — base {d_base}s -> 1.5x {d_fast}s (ratio {ratio:.2f})")

# ── Forcing an unavailable engine falls back to bundled Piper (tts.py: deliberate) ──
if not health["xtts"]["available"] and health["piper"]["available"]:
    with tempfile.TemporaryDirectory() as td:
        res = synthesize(SEGMENTS[:1], td, engine="xtts")
        assert [x["engine"] for x in res["segments"]] == ["piper"], res

with tempfile.TemporaryDirectory() as td:
    try:
        synthesize(SEGMENTS[:1], td, voice="piper:no-such-voice")
    except TTSError as exc:
        # An unknown voice is never downloaded (only the checksum-pinned list is, ADR-0029);
        # it must surface as one clean TTSError with an actionable message.
        assert "not in PATH's voice list" in str(exc) and "Admin -> Speech" in str(exc), str(exc)
    else:
        raise AssertionError("a missing Piper model must raise TTSError")

# ── Phase 7: the Admin Speech lane decides the engine ────────────────────────
import app.tts as tts_mod  # noqa: E402
from app.providers.router import resolve_speech  # noqa: E402

engine, lane_voice = resolve_speech()
assert engine in ("piper", "openrouter", "elevenlabs", "xtts", "polly"), engine
assert engine == health["selected"]["engine"], "health must report the live lane"

# A bad provider value in config must degrade to piper, never crash a build:
# piper is bundled, so there is always a floor.
import app.providers.router as router_mod  # noqa: E402

real_cfg = router_mod._model_config
router_mod._model_config = lambda: {**real_cfg(), "provider_speech": "nonsense-engine"}
try:
    assert resolve_speech()[0] == "piper", "unknown speech provider must fall back to piper"
finally:
    router_mod._model_config = real_cfg

# `engine="auto"` follows the lane rather than a hard-coded preference order.
real_resolve = tts_mod.resolve_speech if hasattr(tts_mod, "resolve_speech") else None
router_mod._model_config = lambda: {
    **real_cfg(),
    "provider_speech": "piper",
    "speech_voice_piper": health["piper"]["voice"],
}
try:
    with tempfile.TemporaryDirectory() as td:
        m = synthesize(SEGMENTS[:1], td)  # engine defaults to "auto"
        assert m["segments"][0]["engine"] == "piper", m
        assert m["voice"] == f"piper:{health['piper']['voice']}", m["voice"]
finally:
    router_mod._model_config = real_cfg

# Piper lives inside PATH now — no host binary, no cross-project file reference.
from app.tts import piper_voices_dir  # noqa: E402

backend_root = Path(__file__).resolve().parents[2]
assert piper_voices_dir().is_relative_to(
    backend_root
), f"voices must live under the backend, not {piper_voices_dir()}"
import piper as _piper_pkg  # noqa: E402

assert "site-packages" in _piper_pkg.__file__, "piper must come from the venv, not the host"

# ── Cadence: rate + inserted sentence pauses ─────────────────────────────────
from app.tts import _pause_after  # noqa: E402

# Pause selection is pure and deterministic.
assert _pause_after("Is order policy?", "Yes.") == settings.piper_beat_pause_s, "a question lands"
assert (
    _pause_after("It is the whole game.", "But a rule can never fire.")
    == settings.piper_beat_pause_s
), "a pivot gets room"
assert (
    _pause_after("Rules evaluate top down.", "They stop at the first match.")
    == settings.piper_sentence_pause_s
), "ordinary break"
assert settings.piper_sentence_pause_s < settings.piper_beat_pause_s
assert settings.piper_length_scale < 1.0, "narration should be brisker than Piper's default"

if health["piper"]["available"]:
    import wave as _wave

    CADENCE = (
        "A firewall evaluates rules from the top. Does that mean order is policy? "
        "Yes, and it is the whole game."
    )
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        from app.tts import _piper_segment  # noqa: E402

        wav_path = out / "cadence.wav"
        _piper_segment(CADENCE, health["piper"]["voice"], wav_path)

        with _wave.open(str(wav_path), "rb") as w:
            rate, width, frames = w.getframerate(), w.getsampwidth(), w.getnframes()
            raw = w.readframes(frames)

        # Find runs of digital silence — the gaps we wrote between sentences.
        # Model output is never bit-exact zero, so true zero runs are ours alone.
        import array

        samples = array.array("h")
        samples.frombytes(raw)
        runs, run = [], 0
        for v in samples:
            if v == 0:
                run += 1
            else:
                if run:
                    runs.append(run / rate)
                run = 0
        if run:
            runs.append(run / rate)
        gaps = [r for r in runs if r >= settings.piper_sentence_pause_s * 0.8]
        assert len(gaps) >= 2, f"expected a pause between each of 3 sentences, found {gaps}"
        assert (
            max(gaps) >= settings.piper_beat_pause_s * 0.8
        ), f"the question should get the longer beat: {gaps}"
        print(
            f"cadence OK — rate {settings.piper_length_scale}, "
            f"{len(gaps)} inserted pauses {[round(g, 2) for g in gaps]}"
        )

print("tts checks passed")
