"""Narration synthesis: text segments -> per-slide mp3 + duration manifest.

Piper is the default and the floor (ADR-0017/0028). An optional premium voice
(OpenRouter or ElevenLabs, ``premium_voice.py``), XTTS or Polly is tried per segment;
any failure, timeout or the daily cap hands that segment to Piper, so a deck always
builds, offline included.

Piper is invoked as a local subprocess, not through a shared desktop speech
service: such a service speaks aloud and keeps global mutable voice state. An
unattended server building a 12-minute deck must not hijack the room or change
any other program's voice as a side effect.

Durations come from `ffprobe` on the final mp3, not from the source WAV, because
the video pipeline (Phase 5) holds each frame for exactly this number and any
drift would desync narration from slides.

Usage:
    from app.tts import synthesize, tts_health
    manifest = synthesize([{"id": "slide.01", "text": "..."}], out_dir)
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from .config import settings

log = logging.getLogger(__name__)

__all__ = [
    "synthesize",
    "tts_health",
    "TTSError",
    "xtts_references",
    "polly_voices",
    "download_piper_voice",
    "piper_voices_dir",
    "PREMIUM_ENGINES",
    "deck_voice_choices",
]

PREMIUM_ENGINES = ("openrouter", "elevenlabs")


class TTSError(RuntimeError):
    """No engine could synthesize a segment."""


# XTTS degrades badly on long inputs — it is a sentence-level model. Narration
# runs 120-220 words, so it is chunked and the chunks are concatenated.
_XTTS_CHUNK_CHARS = 400
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, check=True, **kw)


# ── XTTS ─────────────────────────────────────────────────────────────────────
def xtts_references() -> list[dict[str, str]]:
    """Available voice-reference clips, or [] when XTTS is unreachable."""
    try:
        with urllib.request.urlopen(f"{settings.xtts_base_url}/api/references", timeout=5) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return []


def _resolve_reference(name: str) -> Optional[str]:
    """Resolve a requested reference to its server-side filename.

    Falls back to the first reference still on the server when `name` was
    given but no longer matches anything — a voice deleted from the XTTS
    library after being set as the Admin default must not silently drop the
    whole build to Piper while XTTS itself is perfectly reachable.
    """
    refs = xtts_references()
    if not refs:
        return None
    for ref in refs:
        if name and name in (ref.get("filename"), ref.get("original")):
            return ref["filename"]
    if name:
        log.warning(
            "XTTS reference %r not found (deleted from the library?) — using %r instead",
            name,
            refs[0].get("original") or refs[0]["filename"],
        )
    return refs[0]["filename"]


def _chunk(text: str, limit: int = _XTTS_CHUNK_CHARS) -> list[str]:
    """Group sentences into chunks under `limit` chars, never splitting mid-sentence."""
    out: list[str] = []
    current = ""
    for sentence in _SENTENCE_RE.split(text.strip()):
        if not sentence:
            continue
        if current and len(current) + len(sentence) + 1 > limit:
            out.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        out.append(current)
    return out or [text]


def _xtts_one(text: str, reference: str, language: str = "en") -> bytes:
    data = urllib.parse.urlencode(
        {"text": text, "reference": reference, "language": language}
    ).encode()
    req = urllib.request.Request(f"{settings.xtts_base_url}/api/generate", data=data, method="POST")
    with urllib.request.urlopen(req, timeout=settings.tts_timeout_seconds) as r:
        filename = json.load(r)["filename"]
    with urllib.request.urlopen(
        f"{settings.xtts_base_url}/audio/outputs/{filename}", timeout=60
    ) as r:
        return r.read()


def _xtts_segment(text: str, reference: str, dest: Path) -> None:
    """Synthesize one segment to WAV, concatenating sentence chunks if needed."""
    chunks = _chunk(text)
    if len(chunks) == 1:
        dest.write_bytes(_xtts_one(chunks[0], reference))
        return
    with tempfile.TemporaryDirectory() as td:
        parts = []
        for i, chunk in enumerate(chunks):
            p = Path(td) / f"{i:03d}.wav"
            p.write_bytes(_xtts_one(chunk, reference))
            parts.append(p)
        listing = Path(td) / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
        _run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(listing),
                "-c",
                "copy",
                str(dest),
            ]
        )


# ── Piper ────────────────────────────────────────────────────────────────────
# Bundled with PATH: a pip dependency (`piper-tts`) plus voice files under
# `backend/voices/`, so there is no binary on PATH to depend on and no
# cross-project file reference. CPU-only — it runs on any host, GPU or not,
# which is what makes it the default engine.
_piper_voices: dict[str, Any] = {}
_piper_lock = threading.Lock()


def piper_voices_dir() -> Path:
    return Path(settings.piper_voices_path)


def _piper_model(voice: str) -> Optional[Path]:
    model = piper_voices_dir() / f"{voice}.onnx"
    return model if model.is_file() else None


def installed_piper_voices() -> list[str]:
    """Piper voices whose model file is in PATH's voices folder, sorted."""
    folder = piper_voices_dir()
    return sorted(p.stem for p in folder.glob("*.onnx")) if folder.is_dir() else []


def admin_piper_voice() -> str:
    """The Piper voice chosen in Admin -> Narration, else the ``.env`` default."""
    from .providers.router import resolve_speech_piper

    return resolve_speech_piper() or settings.piper_voice


def download_piper_voice(voice: str) -> Path:
    """Fetch a catalogue voice into PATH's own voices dir and verify its checksums.

    Idempotent. A voice outside the curated list (``piper_voices.CATALOGUE``) is
    never downloaded: only its pinned bytes are trusted (S8).
    """
    from piper.download_voices import download_voice

    from . import piper_voices

    target = piper_voices_dir()
    target.mkdir(parents=True, exist_ok=True)
    existing = _piper_model(voice)
    if existing and not piper_voices.verify(target, voice):
        return existing
    if piper_voices.get(voice) is None:
        raise TTSError(
            f"Piper voice {voice!r} is not in PATH's voice list, so it is not downloaded. "
            "Choose one from Admin -> Speech, or copy its .onnx and .onnx.json files into "
            f"{target} yourself."
        )
    log.info("Downloading Piper voice %s -> %s", voice, target)
    try:
        download_voice(voice, target)
    except Exception as exc:  # noqa: BLE001 — piper raises ValueError/HTTP errors
        # Callers get one error type with an actionable message rather than
        # piper's internals leaking through.
        raise TTSError(f"Piper voice {voice!r} could not be downloaded: {exc}") from exc
    problem = piper_voices.verify(target, voice)
    if problem:
        for suffix in (".onnx", ".onnx.json"):
            (target / f"{voice}{suffix}").unlink(missing_ok=True)  # never keep unverified bytes
        raise TTSError(f"Piper voice {voice!r} was downloaded but {problem}; it was removed.")
    model = _piper_model(voice)
    if not model:
        raise TTSError(f"Piper voice {voice!r} did not download into {target}")
    return model


def _load_piper(voice: str):
    """Load (and cache) a Piper voice. Models are ~60 MB and reused across
    segments, so loading per call would dominate synthesis time."""
    from piper import PiperVoice

    with _piper_lock:
        if voice in _piper_voices:
            return _piper_voices[voice]
        model = _piper_model(voice)
        if not model:
            if not settings.piper_auto_download:
                raise TTSError(
                    f"Piper voice {voice!r} not found in {piper_voices_dir()}. "
                    "Run ./setup, or enable piper_auto_download."
                )
            model = download_piper_voice(voice)
        _piper_voices[voice] = PiperVoice.load(model)
        return _piper_voices[voice]


# Sentences that should land before the next one starts: a question invites a
# beat, and a pivot word signals the speaker is changing direction.
_PIVOT_RE = re.compile(
    r"^(but|however|so|now|instead|conversely|then|meanwhile|in practice|"
    r"the catch|the problem|worse|better|crucially|importantly)\b",
    re.I,
)


def _pause_after(sentence: str, next_sentence: Optional[str]) -> float:
    """How long to rest after this sentence, in seconds.

    Piper produces one chunk per sentence with no gap between them, which is the
    single biggest reason unbroken narration sounds mechanical. A person pauses
    slightly after every sentence and noticeably longer after a question or
    before changing direction — that is all this reproduces.
    """
    s = sentence.rstrip()
    if s.endswith(("?", ":")):
        return settings.piper_beat_pause_s
    if next_sentence and _PIVOT_RE.match(next_sentence.lstrip()):
        return settings.piper_beat_pause_s
    return settings.piper_sentence_pause_s


def _piper_segment(text: str, voice: str, dest: Path, length_scale: Optional[float] = None) -> None:
    """Speak `text` to a wav. `length_scale` (lower is faster) overrides the saved pace."""
    import wave

    from piper import SynthesisConfig

    loaded = _load_piper(voice)
    from .providers.router import premium_voice_settings

    if length_scale is None:
        length_scale = premium_voice_settings()["length_scale"]
    cfg = SynthesisConfig(length_scale=length_scale)
    # `synthesize` yields one chunk per sentence, so the sentence boundaries are
    # handed to us — the split below only decides how long each rest should be.
    sentences = [x for x in _SENTENCE_RE.split(text.strip()) if x.strip()]
    chunks = list(loaded.synthesize(text, syn_config=cfg))
    if not chunks:
        raise TTSError(f"Piper produced no audio for {len(text)} chars of narration")

    first = chunks[0]
    with wave.open(str(dest), "wb") as wav:
        wav.setnchannels(first.sample_channels)
        wav.setsampwidth(first.sample_width)
        wav.setframerate(first.sample_rate)
        for i, chunk in enumerate(chunks):
            wav.writeframes(chunk.audio_int16_bytes)
            if i == len(chunks) - 1:
                break  # no trailing silence — slide advance already provides it
            this_s = sentences[i] if i < len(sentences) else ""
            next_s = sentences[i + 1] if i + 1 < len(sentences) else None
            gap = _pause_after(this_s, next_s)
            silence = (
                b"\x00" * int(chunk.sample_rate * gap) * chunk.sample_width * chunk.sample_channels
            )
            wav.writeframes(silence)


# ── Polly ────────────────────────────────────────────────────────────────────
# No local compute at all — the escape hatch for a host with no GPU and no
# ability to run a side service. Costs money per character; never invoked
# unless the Speech lane selects it.
def _polly_client():
    import boto3

    from .providers.router import polly_settings

    cfg = polly_settings()
    kw: dict[str, Any] = {"region_name": cfg["region"]}
    if cfg["access_key"]:
        kw.update(aws_access_key_id=cfg["access_key"], aws_secret_access_key=cfg["secret_key"])
    return boto3.client("polly", **kw), cfg["engine"]


def polly_voices() -> list[str]:
    """Available Polly voice ids, or [] when unreachable/unauthorized."""
    try:
        client, engine = _polly_client()
        out = client.describe_voices(LanguageCode="en-US")["Voices"]
        return sorted(v["Id"] for v in out if engine in v.get("SupportedEngines", []))
    except Exception:  # noqa: BLE001 — availability probe, never fatal
        return []


def _polly_segment(text: str, voice: str, dest: Path) -> None:
    """Polly returns mp3 directly, so this writes the final file — no transcode."""
    client, engine = _polly_client()
    audio = b""
    # Polly caps a request at 3000 billed characters; narration is well under
    # that, but the same sentence chunker keeps long input safe.
    for chunk in _chunk(text, 2800):
        resp = client.synthesize_speech(
            Text=chunk, OutputFormat="mp3", VoiceId=voice, Engine=engine
        )
        audio += resp["AudioStream"].read()
    dest.write_bytes(audio)


# ── Premium voice (OpenRouter / ElevenLabs) ──────────────────────────────────
# Per segment: check the daily cap, ask the cloud, count what it cost. Raises
# PremiumVoiceError for anything that should hand the segment to Piper.
def _premium_plan(engine: str) -> dict[str, Any]:
    """Resolve what the premium engine needs, or raise PremiumVoiceError(config)."""
    from . import premium_voice as pv
    from .providers.router import premium_voice_settings

    cfg = premium_voice_settings()
    lane = cfg[engine]
    if engine == "openrouter" and not lane["preset_ok"]:
        raise pv.PremiumVoiceError(
            "the AI provider is not set to OpenRouter, so there is no OpenRouter key to use",
            reason="config",
        )
    if not lane["key"]:
        raise pv.PremiumVoiceError(f"no {engine} key is set", reason="config")
    if not lane["voice"] or not lane["model"]:
        raise pv.PremiumVoiceError(f"no {engine} voice is chosen", reason="config")
    return {"cap": cfg["cap_usd"], **lane}


def _premium_segment(engine: str, plan: dict[str, Any], text: str, dest: Path, note: str) -> None:
    from . import premium_voice as pv

    model, voice, key = plan["model"], plan["voice"], plan["key"]
    if engine == "openrouter":
        priced = {m.id: m for m in pv.openrouter_models()}.get(model)
        if priced is None:
            raise pv.PremiumVoiceError(
                f"{model} has no zero-retention route, so it is not used", reason="no_route"
            )
        cost = priced.cost(text)
    else:
        cost = len(text) / 1000 * settings.elevenlabs_usd_per_1k_chars
    pv.check_cap(plan["cap"], cost)

    def charge() -> None:
        pv.record_spend(engine, model, len(text), cost, note)

    speak = pv.openrouter_speak if engine == "openrouter" else pv.elevenlabs_speak
    kwargs = {"api_key": key, "on_accepted": charge, "transport": _premium_transport}
    pcm, rate = (
        speak(text, model, voice, **kwargs)
        if engine == "openrouter"
        else speak(text, voice, model, **kwargs)
    )
    pv.pcm_to_wav(pcm, rate, dest)


_premium_transport = None  # tests point the premium clients at a fake server


# ── Encoding / probing ───────────────────────────────────────────────────────
# atempo's single-filter range — outside this, ffmpeg needs chained instances,
# which the API layer (schemas.MediaBuildRequest) avoids by clamping there first.
# Clamped again here so a direct synthesize() caller can't feed ffmpeg garbage.
MIN_SPEED = 0.5
MAX_SPEED = 2.0


def _to_mp3(src: Path, mp3: Path, *, speed: Optional[float] = None) -> None:
    """Encode `src` (wav, or Polly's already-mp3 output) to the final mp3.

    Speed is a uniform post-synthesis tempo change via ffmpeg's atempo filter —
    the only lever that works the same way across all three engines. Piper alone
    has a native generation-time rate knob (`piper_length_scale`); this stacks on
    top of whatever pace that already produces rather than replacing it.
    """
    cmd = ["ffmpeg", "-y", "-i", str(src), "-ac", "1"]
    if speed and abs(speed - 1.0) > 1e-6:
        speed = max(MIN_SPEED, min(MAX_SPEED, speed))
        cmd += ["-filter:a", f"atempo={speed}"]
    cmd += ["-c:a", "libmp3lame", "-b:a", settings.deck_audio_bitrate, str(mp3)]
    _run(cmd)


def _duration(path: Path) -> float:
    out = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ]
    ).stdout
    try:
        return round(float(out.strip()), 3)
    except ValueError:
        return 0.0


# ── Public API ───────────────────────────────────────────────────────────────
def _premium_ready(cfg: dict[str, Any], engine: str) -> bool:
    """Set up in Settings (key, model, voice; OpenRouter also needs its preset),
    whether or not it is the active lane. Mirrors what ``_premium_plan`` demands."""
    lane = cfg[engine]
    if engine == "openrouter" and not lane["preset_ok"]:
        return False
    return bool(lane["key"] and lane["voice"] and lane["model"])


def _premium_health(engine: str) -> dict[str, Any]:
    """Is the premium voice on, set up, and how much of today's cap is left. No key shown."""
    from . import premium_voice as pv
    from .providers.router import premium_voice_settings

    cfg = premium_voice_settings()
    out: dict[str, Any] = {
        "on": engine in PREMIUM_ENGINES,
        "engine": engine,
        "cap_usd": cfg["cap_usd"],
    }
    if out["on"]:
        out["ready"] = _premium_ready(cfg, engine)
        try:
            out["spent_today_usd"] = round(pv.spent_today(), 4)
        except Exception:  # noqa: BLE001 - a health probe never fails the page
            out["spent_today_usd"] = None
    return out


def tts_health() -> dict[str, Any]:
    """What can actually synthesize right now, and which lane is selected.

    Surfaced in the build UI so a degraded (or costed) voice is visible before a
    build rather than discovered after it.
    """
    from .providers.router import resolve_speech

    engine, voice = resolve_speech()
    refs = xtts_references()
    piper_voice = admin_piper_voice()
    have_piper = bool(_piper_model(piper_voice)) or settings.piper_auto_download
    return {
        "selected": {"engine": engine, "voice": voice},
        "xtts": {
            "available": bool(refs),
            "url": settings.xtts_base_url,
            "references": [r.get("original") or r.get("filename") for r in refs],
        },
        "piper": {
            # Bundled: a missing model is downloadable, not a hard absence.
            "available": have_piper,
            "voice": piper_voice,
            "voices_dir": str(piper_voices_dir()),
            "installed": installed_piper_voices(),
        },
        "polly": {
            "available": bool(polly_voices()) if engine == "polly" else None,
            "voice": settings.polly_voice,
            "engine": settings.polly_engine,
        },
        "premium": _premium_health(engine),
        "ffmpeg": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
    }


_VENDOR = {"piper": "Piper", "openrouter": "OpenRouter", "elevenlabs": "ElevenLabs"}


def deck_voice_choices() -> list[dict[str, str]]:
    """The presentation Voice list (ADR-0042): what a build may ask for, and nothing else.

    ``value`` is the token a build sends; the build routes accept only these (or
    null). The Settings default (``""``, sent as null) follows the Speech lane at
    build time. A premium option names only its engine, so the billed model and
    voice always come from Settings. No key, price or cap value is listed.
    """
    from .providers.router import premium_voice_settings, resolve_speech

    engine, lane_voice = resolve_speech()
    cfg = premium_voice_settings()
    piper = admin_piper_voice()
    installed = installed_piper_voices()
    refs = [r.get("original") or r.get("filename") for r in xtts_references()]
    refs = [r for r in refs if r]

    # What the Settings default will actually speak with, so the label tells the truth.
    if engine in PREMIUM_ENGINES and _premium_ready(cfg, engine):
        default = f"{cfg[engine]['voice']}, {_VENDOR[engine]}"
    elif engine == "xtts" and refs:
        default = f"{lane_voice or refs[0]}, cloned"
    elif engine == "polly":
        default = f"{lane_voice or settings.polly_voice}, Polly"
    else:
        default = f"{piper}, Piper"
    out = [{"value": "", "label": f"Settings default ({default})", "group": "settings"}]

    for name in sorted(installed, key=lambda n: n != piper):  # the admin's Piper voice first
        out.append({"value": f"piper:{name}", "label": name, "group": "piper"})
    for eng in PREMIUM_ENGINES:
        if _premium_ready(cfg, eng):
            label = f"{cfg[eng]['voice']} ({_VENDOR[eng]}, premium)"
            out.append({"value": f"premium:{eng}", "label": label, "group": "premium"})
    for ref in refs:
        label = re.sub(r"\.wav$", "", ref, flags=re.I)
        out.append({"value": ref, "label": f"{label} (cloned)", "group": "cloned"})
    if engine == "polly":  # today's behaviour: Polly only while it is the lane
        pv = lane_voice or settings.polly_voice
        out.append({"value": f"polly:{pv}", "label": f"{pv} (Polly)", "group": "polly"})
    return out


def synthesize(
    segments: list[dict[str, str]],
    out_dir: Path | str,
    *,
    voice: Optional[str] = None,
    speed: Optional[float] = None,
    engine: str = "auto",
    skip_existing: bool = True,
    note: str = "",
) -> dict[str, Any]:
    """Synthesize `[{"id", "text"}, …]` to `{out_dir}/{id}.mp3`.

    `voice` overrides the lane: an XTTS reference name, `piper:<model>`,
    `polly:<VoiceId>`, or `premium:<engine>` (model and voice from Settings).
    Callers that take `voice` from a client validate it against
    `deck_voice_choices()` first. `engine` is auto (use the Admin Speech lane) | openrouter |
    elevenlabs | xtts | piper | polly. A premium engine speaks a segment only when its
    key, voice and the daily cap allow it; otherwise (and after three failures in a
    row) Piper speaks, and the manifest says how many segments fell back and why. `speed` is a playback-rate multiplier (1.0 = engine's normal
    pace) applied uniformly to whichever engine ends up used — see `_to_mp3`.

    Returns a manifest: per-segment path/duration/engine plus totals. Raises
    TTSError only when a segment cannot be synthesized by *any* engine — a deck
    with a missing narration track is not shippable.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise TTSError("ffmpeg/ffprobe not on PATH — required to encode and time narration")

    from .providers.router import resolve_speech

    # `engine="auto"` (the default) defers to the Admin model router, so the
    # Speech lane is the single place narration is chosen — same as Professor,
    # Fast and Embed. An explicit engine/voice still overrides, for tests and
    # for a per-build voice picked in the UI.
    piper_voice = admin_piper_voice()  # also the fallback voice under any other lane
    polly_voice = settings.polly_voice
    if voice and voice.startswith("piper:"):
        engine, piper_voice = "piper", voice.split(":", 1)[1]
    elif voice and voice.startswith("polly:"):
        engine, polly_voice = "polly", voice.split(":", 1)[1]
    elif voice and voice.startswith("premium:"):
        # Only the engine comes from the caller; model, voice and key come from Settings.
        engine, voice = voice.split(":", 1)[1], None
        if engine not in PREMIUM_ENGINES:
            raise TTSError(f"unknown premium voice engine {engine!r}")
    elif engine == "auto":
        engine, lane_voice = resolve_speech()
        if lane_voice:
            if engine == "piper":
                piper_voice = lane_voice
            elif engine == "polly":
                polly_voice = lane_voice
            elif engine not in PREMIUM_ENGINES:
                voice = lane_voice

    reference = _resolve_reference(voice or settings.xtts_reference) if engine == "xtts" else None
    if engine == "xtts" and not reference:
        # Selected but unreachable: fall through to Piper rather than failing the
        # build. Piper is bundled, so there is always something to fall back to.
        log.warning(
            "XTTS selected but unavailable at %s — using Piper for this build",
            settings.xtts_base_url,
        )
        engine = "piper"

    premium: dict[str, Any] = {
        "engine": engine if engine in PREMIUM_ENGINES else "",
        "fallbacks": 0,
    }
    plan: dict[str, Any] = {}
    rested = False  # the premium voice stops being tried for the rest of this build
    failures = 0
    if premium["engine"]:
        from .premium_voice import PremiumVoiceError

        try:
            plan = _premium_plan(engine)
        except PremiumVoiceError as exc:
            log.warning(
                "Premium voice %s cannot start (%s) - using Piper for this build", engine, exc
            )
            rested, premium["reason"] = True, exc.reason

    results: list[dict[str, Any]] = []
    for seg in segments:
        seg_id, text = seg["id"], (seg.get("text") or "").strip()
        mp3 = out_dir / f"{seg_id}.mp3"

        if skip_existing and mp3.is_file() and mp3.stat().st_size > 0:
            results.append(
                {"id": seg_id, "path": mp3.name, "duration_s": _duration(mp3), "engine": "cached"}
            )
            continue
        if not text:
            log.warning("TTS segment %s has no text — skipping", seg_id)
            continue

        used = ""
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / f"{seg_id}.wav"
            # Polly returns mp3 directly, but still lands in the scratch dir, not
            # `mp3`, so a speed change always gets one ffmpeg pass through
            # `_to_mp3` below rather than needing its own separate branch.
            polly_mp3 = Path(td) / f"{seg_id}.polly.mp3"
            if premium["engine"] and not rested:
                from .premium_voice import PremiumVoiceError

                try:
                    _premium_segment(engine, plan, text, wav, note)
                    used, failures = engine, 0
                except PremiumVoiceError as exc:
                    failures += 1
                    premium["reason"] = exc.reason
                    # A bad key, a missing route or the cap will not change within a build;
                    # a flaky network is retried twice more before the cloud voice rests.
                    if exc.reason in ("auth", "config", "no_route", "cap") or failures >= 3:
                        rested = True
                    log.warning("Premium voice failed on %s (%s) - Piper speaks it", seg_id, exc)
            if used:
                pass
            elif engine == "polly":
                try:
                    _polly_segment(text, polly_voice, polly_mp3)
                    used = "polly"
                except Exception as exc:  # noqa: BLE001 — cloud fault falls back
                    log.warning("Polly failed on %s (%s) — falling back to Piper", seg_id, exc)
            elif engine == "xtts" and reference:
                try:
                    _xtts_segment(text, reference, wav)
                    used = "xtts"
                except Exception as exc:  # noqa: BLE001 — any XTTS fault falls back
                    log.warning("XTTS failed on %s (%s) — falling back to Piper", seg_id, exc)
            if not used:
                # Piper is the floor: bundled, CPU-only, always present.
                try:
                    _piper_segment(text, piper_voice, wav)
                    used = "piper"
                except (TTSError, subprocess.CalledProcessError, OSError) as exc:
                    raise TTSError(f"No engine could synthesize {seg_id}: {exc}") from exc
            _to_mp3(polly_mp3 if used == "polly" else wav, mp3, speed=speed)
        if premium["engine"] and used != engine:
            premium["fallbacks"] += 1

        results.append(
            {"id": seg_id, "path": mp3.name, "duration_s": _duration(mp3), "engine": used}
        )

    engines = {r["engine"] for r in results} - {"cached"}
    # Report the voice that was actually used, not the one that was requested.
    # XTTS can be reachable but return 503 while its model loads, so every
    # segment falls back to Piper while `reference` still holds an XTTS clip —
    # naming that clip here would tell the student they got a cloned voice they
    # did not get.
    labels = {
        "xtts": str(reference),
        "piper": f"piper:{piper_voice}",
        "polly": f"polly:{polly_voice}",
    }
    if premium["engine"]:
        labels[engine] = f"{engine}:{plan.get('model', '')}/{plan.get('voice', '')}"
    if len(engines) > 1:
        voice_label = "mixed: " + " + ".join(labels[e] for e in sorted(engines))
    elif engines:
        voice_label = labels[next(iter(engines))]
    else:  # everything came from cache — fall back to what was requested
        voice_label = labels.get(engine, f"piper:{piper_voice}")
    manifest = {
        "segments": results,
        "total_duration_s": round(sum(r["duration_s"] for r in results), 3),
        "engine": "mixed" if len(engines) > 1 else (engines.pop() if engines else "cached"),
        "voice": voice_label,
    }
    if premium["engine"]:
        manifest["premium"] = {k: v for k, v in premium.items() if v not in ("", None)}
    (out_dir / "audio_meta.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
