"""Admin -> Speech: the voice list, the premium voice pickers and the audition (ADR-0029).

Everything here is admin-only. Keys are read from the server's own configuration and
never appear in a response (S3). An audition is a real, billed request: it obeys the
daily cap and is written to the same ledger as a deck build.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import piper_voices, premium_voice, tts, voice_traits
from ..models import User
from ..providers import recommendations as rec
from ..providers.router import premium_voice_settings
from ..security import require_admin

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin/speech", tags=["admin"])

AUDITION_TEXT = (
    "Hello. This is how your lessons will sound. A slide deck is read aloud one slide at a time."
)


def _installed() -> set[str]:
    d = tts.piper_voices_dir()
    return {p.stem for p in d.glob("*.onnx")} if d.is_dir() else set()


@router.get("/info")
def info(_: User = Depends(require_admin)) -> dict:
    """The voice catalogue, the text shown beside the switch, and today's spend."""
    cfg = premium_voice_settings()
    try:
        spent: Optional[float] = round(premium_voice.spent_today(), 4)
    except Exception:  # noqa: BLE001 - the page still loads without the ledger
        spent = None
    return {
        "piper": {
            "voices": piper_voices.listing(_installed()),
            "default": piper_voices.DEFAULT_VOICE,
            "length_scale": cfg["length_scale"],
        },
        "privacy": premium_voice.PRIVACY,
        "engine_text": premium_voice.ENGINE_TEXT,
        "premium": {
            "cap_usd": cfg["cap_usd"],
            "spent_today_usd": spent,
            "openrouter_key_set": bool(cfg["openrouter"]["key"]),
            "openrouter_preset_ok": cfg["openrouter"]["preset_ok"],
            "elevenlabs_key_set": bool(cfg["elevenlabs"]["key"]),
            "elevenlabs_models": premium_voice.ELEVENLABS_MODELS,
        },
    }


@router.get("/openrouter-models")
def openrouter_models(refresh: bool = Query(False), _: User = Depends(require_admin)) -> dict:
    """Speech models with a zero-retention route, cheapest first, with price and voices."""
    try:
        models = premium_voice.openrouter_models(refresh=refresh)
    except premium_voice.PremiumVoiceError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    views = [_model_view(m) for m in models]
    views.sort(key=lambda v: not v["picks"])  # picks first, then the cheapest-first order
    return {"models": views}


DECK_CHARS = 10_000  # a typical 12-minute deck, as ENGINE_TEXT says


def _model_view(m: premium_voice.SpeechModel) -> dict:
    """One speech model with its picks, per-deck cost and per-voice traits (Phase 16b).

    ``voices`` stays the plain list of ids for older callers; ``voice_info`` carries
    ``{id, gender, accent, language, recommended}`` for the filters.
    """
    mine = [p for p in rec.picks("openrouter", "speech") if p["model"] == m.id]
    shortlist = {v for p in mine for v in p.get("voices", [])}
    out = m.public()
    out["voice_info"] = [
        {
            "id": v,
            **{k: t for k, t in voice_traits.traits(m.id, v).items() if k != "source"},
            "recommended": v in shortlist,
        }
        for v in m.voices
    ]
    out["usd_per_deck"] = round(m.usd_per_char * DECK_CHARS, 4)
    out["deck_chars"] = DECK_CHARS
    out["picks"] = [
        {k: p.get(k) for k in ("label", "why", "provisional", "source", "measured")}
        | {"badge": p["badge"]}
        for p in mine
    ]
    return out


@router.get("/elevenlabs-voices")
def elevenlabs_voices(_: User = Depends(require_admin)) -> dict:
    cfg = premium_voice_settings()["elevenlabs"]
    try:
        voices = premium_voice.elevenlabs_voices(cfg["key"])
        picks = rec.picks("elevenlabs", "speech")
        shortlist = {v for p in picks for v in p.get("voices", [])}
        for v in voices:
            v["recommended"] = v["name"].split(" ")[0].split("-")[0].strip().lower() in shortlist
        return {
            "voices": voices,
            "picks": [
                {k: p.get(k) for k in ("label", "why", "provisional", "source")} for p in picks
            ],
        }
    except premium_voice.PremiumVoiceError as exc:
        code = (
            status.HTTP_400_BAD_REQUEST if exc.reason == "config" else status.HTTP_502_BAD_GATEWAY
        )
        raise HTTPException(code, str(exc)) from None


@router.post("/piper-voices/{name}/install")
def install_piper_voice(name: str, _: User = Depends(require_admin)) -> dict:
    """Download one catalogue voice and verify its checksums."""
    if piper_voices.get(name) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That voice is not in PATH's voice list.")
    try:
        tts.download_piper_voice(name)
    except tts.TTSError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    return {"name": name, "installed": True}


class Audition(BaseModel):
    engine: Literal["piper", "openrouter", "elevenlabs"]
    model: str = Field(default="", max_length=120)
    voice: str = Field(default="", max_length=120)
    # The pace on screen, saved or not. Omitted: the saved Piper pace / natural pace.
    length_scale: Optional[float] = Field(default=None, ge=0.5, le=2.0)  # Piper, lower is faster
    speed: Optional[float] = Field(default=None, ge=0.5, le=2.0)  # premium, tempo multiplier


@router.post("/audition")
def audition(body: Audition, _: User = Depends(require_admin)) -> Response:
    """A short sample in the chosen voice, as mp3. Premium samples are billed and capped."""
    try:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "audition"
            if body.engine == "piper":
                if piper_voices.get(body.voice) is None and body.voice not in _installed():
                    raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a Piper voice.")
                out.mkdir()
                wav = out / "a.wav"
                tts._piper_segment(AUDITION_TEXT, body.voice, wav, body.length_scale)
                tts._to_mp3(wav, out / "a.mp3")
                m = {"segments": [{"path": "a.mp3"}]}
            else:
                cfg = premium_voice_settings()
                lane = cfg[body.engine]
                plan = {**lane, "cap": cfg["cap_usd"], "model": body.model, "voice": body.voice}
                if body.engine == "openrouter" and not lane["preset_ok"]:
                    raise premium_voice.PremiumVoiceError(
                        "the AI provider is not set to OpenRouter", reason="config"
                    )
                if not lane["key"]:
                    raise premium_voice.PremiumVoiceError(
                        f"no {body.engine} key is set", reason="config"
                    )
                out.mkdir()
                wav = out / "a.wav"
                tts._premium_segment(body.engine, plan, AUDITION_TEXT, wav, "audition")
                tts._to_mp3(wav, out / "a.mp3", speed=body.speed)
                m = {"segments": [{"path": "a.mp3"}]}
            return Response((out / m["segments"][0]["path"]).read_bytes(), media_type="audio/mpeg")
    except premium_voice.PremiumVoiceError as exc:
        code = status.HTTP_400_BAD_REQUEST if exc.reason in ("config", "cap") else 502
        raise HTTPException(code, str(exc)) from None
    except (tts.TTSError, subprocess.CalledProcessError, OSError) as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Could not make a sample: {exc}"
        ) from None
