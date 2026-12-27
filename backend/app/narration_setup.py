"""Installer helper for the narration step (Phase 08): `python -m app.narration_setup ...`.

    voice [NAME]                       make sure a Piper voice is present and verified, then
                                       speak one sentence with it (offline, no database)
    premium openrouter|elevenlabs      prove a key with one real, tiny request and pick a voice
                                       (key in the environment variable AIVU_NARRATION_KEY)
    write --env-file FILE              merge settings read as JSON from stdin into FILE (by key,
                                       mode 0600); a value "@env:NAME" is taken from that variable

Prints machine-readable lines the installer reads: ``OK ...``, ``PICK engine model voice`` and,
on failure, ``FAIL <key>|<detail>`` (keys from install/FAILURES.md) with a non-zero exit.
A key is never printed. Runs before the database exists, so nothing is recorded in the ledger.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

SENTENCE = "PATH will read your lessons aloud."


def _fail(key: str, detail: str) -> int:
    print(f"FAIL {key}|{detail}")
    return 1


def voice(name: str) -> int:
    import shutil

    from . import piper_voices, tts
    from .config import settings

    name = name or settings.piper_voice
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return _fail(
            "package", "ffmpeg and ffprobe are needed to encode narration but are not installed"
        )
    try:
        if piper_voices.verify(tts.piper_voices_dir(), name):
            tts.download_piper_voice(name)
    except tts.TTSError as exc:
        text = str(exc)
        if "checksum" in text or "was removed" in text:
            return _fail("verify", text)
        if "could not be downloaded" in text:
            return _fail("network", text)
        return _fail("unknown", text)
    try:
        with tempfile.TemporaryDirectory() as td:
            m = tts.synthesize(
                [{"id": "s", "text": SENTENCE}], td, engine="piper", voice=f"piper:{name}"
            )
    except Exception as exc:  # noqa: BLE001 - report, never traceback, into the installer
        return _fail("verify", f"the voice {name} was installed but could not speak: {exc}")
    seconds = m["total_duration_s"]
    if seconds < 0.8:
        return _fail("verify", f"the voice {name} produced only {seconds}s of audio")
    print(f"OK piper {name} {seconds}s")
    return 0


def premium(engine: str) -> int:
    from . import premium_voice as pv

    key = os.environ.get("AIVU_NARRATION_KEY", "").strip()
    if not key:
        return _fail("provider-auth", f"no {engine} key was given")
    try:
        if engine == "openrouter":
            models = [m for m in pv.openrouter_models() if m.voices]
            if not models:
                return _fail("network", "OpenRouter lists no voice with a zero-retention route")
            pick = models[0]  # cheapest first
            voice_name = pick.voices[0]
            pv.openrouter_speak(SENTENCE, pick.id, voice_name, api_key=key)
            print(f"PICK openrouter {pick.id} {voice_name}")
        else:
            voices = pv.elevenlabs_voices(key)
            if not voices:
                return _fail("provider-auth", "the ElevenLabs account has no voices")
            pv.elevenlabs_speak(SENTENCE, voices[0]["id"], "eleven_flash_v2_5", api_key=key)
            print(f"PICK elevenlabs eleven_flash_v2_5 {voices[0]['id']}")
    except pv.PremiumVoiceError as exc:
        kind = {"auth": "provider-auth", "timeout": "network"}.get(exc.reason, "unknown")
        if exc.reason == "error" and "reach" in str(exc):
            kind = "network"
        return _fail(kind, pv.scrub(str(exc), key))
    print(f"OK {engine}")
    return 0


_SAFE_VALUE = re.compile(r"[A-Za-z0-9_./:@+-]*")
_ALLOWED = {
    "PIPER_VOICE",
    "PIPER_AUTO_DOWNLOAD",
    "SPEECH_PROVIDER",
    "SPEECH_MODEL_OPENROUTER",
    "SPEECH_VOICE_OPENROUTER",
    "SPEECH_MODEL_ELEVENLABS",
    "SPEECH_VOICE_ELEVENLABS",
    "OPENROUTER_API_KEY",
    "ELEVENLABS_API_KEY",
}


def write(env_file: str) -> int:
    """Merge the narration settings into .env, next to what the ai step wrote (same merge)."""
    from scripts.installer_ai import merge_env

    try:
        raw = json.load(sys.stdin)
        assert isinstance(raw, dict)
    except (ValueError, AssertionError):
        return _fail("unknown", "the narration settings were not valid JSON")
    values: dict[str, str] = {}
    for name, value in raw.items():
        if name not in _ALLOWED:
            return _fail("unknown", f"{name} is not a narration setting")
        if isinstance(value, str) and value.startswith("@env:"):
            value = os.environ.get(value[5:], "")
            if not value:
                continue  # a secret that is not set is simply left out
        if not isinstance(value, str) or "\n" in value or "\r" in value:
            return _fail("unknown", f"{name} has a value that cannot be written to .env")
        if not name.endswith("_API_KEY") and not _SAFE_VALUE.fullmatch(value):
            return _fail("unknown", f"{name} has characters that are not allowed")
        values[name] = value
    merge_env(Path(env_file), values)
    print(f"OK wrote {', '.join(k for k in values if not k.endswith('_API_KEY'))} to {env_file}")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["voice"]:
        return voice(argv[1] if len(argv) > 1 else "")
    if argv[:1] == ["write"] and len(argv) == 3 and argv[1] == "--env-file":
        return write(argv[2])
    if argv[:1] == ["premium"] and len(argv) == 2 and argv[1] in ("openrouter", "elevenlabs"):
        return premium(argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
