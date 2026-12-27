"""Premium narration voices: OpenRouter's /audio/speech and ElevenLabs direct (ADR-0029).

Piper is the default and the floor. This module is only the cloud half: build a
request, get raw PCM back, count what it cost. It never decides to fall back;
``tts.synthesize`` does, per segment, on any ``PremiumVoiceError``.

Rules, mirrored from Lucent2 ADR-0227/0229:

* **Zero data retention, no collection.** ``request_body`` is the only place an
  OpenRouter request is built and it always carries ``provider: {zdr: true,
  data_collection: "deny"}``. With no such route OpenRouter answers with an error,
  and Piper speaks. Only models that have a zero-retention route are offered.
* **A cap of its own.** Spend is written to ``speech_spend`` (a ledger, not the AI
  budgets) and the day's total is checked before every request.
* **Keys stay on the server.** They are read by the router, sent in a header, and
  scrubbed from every error text that leaves this module.
* **Fixed hosts.** OpenRouter and ElevenLabs URLs are constants here, not user input,
  so this does not go through the SSRF guard in ``net_fetch.py``.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import wave
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import httpx

from . import voice_traits
from .config import settings

log = logging.getLogger(__name__)

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
ELEVENLABS_BASE = "https://api.elevenlabs.io"
ELEVENLABS_MODELS = [
    {"id": "eleven_flash_v2_5", "name": "Flash v2.5 (fast, lowest cost)"},
    {"id": "eleven_turbo_v2_5", "name": "Turbo v2.5"},
    {"id": "eleven_multilingual_v2", "name": "Multilingual v2 (most expressive)"},
]
_CACHE_TTL_S = 24 * 3600
_KEYLIKE = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|xi-[A-Za-z0-9_\-]{8,}|[A-Fa-f0-9]{32,})")

# What the owner is told beside the switch. It states exactly what leaves the machine.
PRIVACY = {
    "openrouter": (
        "Turning this on sends the text of every narrated slide to OpenRouter, and from there "
        "to the company that runs the voice model you pick. Only routes that keep no copy of "
        "the text and may not use it for training are used; if there is none, Piper speaks "
        "instead. Nothing else is sent: no names, accounts or files."
    ),
    "elevenlabs": (
        "Turning this on sends the text of every narrated slide to ElevenLabs, using your own "
        "account. ElevenLabs' own retention and training terms apply; PATH cannot require "
        "zero retention on a direct account. Nothing else is sent: no names, accounts or files."
    ),
}
ENGINE_TEXT = {
    "piper": (
        "Piper: free, private and offline. A clear, steady synthetic voice that works on any "
        "machine, with no account. Nothing leaves your computer."
    ),
    "openrouter": (
        "Premium voice through OpenRouter: a natural studio-quality voice (ElevenLabs and "
        "others) with one OpenRouter key. A typical 12-minute deck is about 10,000 characters: "
        "about $0.04 with Kokoro to $0.40 with ElevenLabs Flash v2.5 (the price of each voice is "
        "shown in the list). Built once, played for free."
    ),
    "elevenlabs": (
        "ElevenLabs with your own key: the same family of voices, billed by ElevenLabs to your "
        "plan. A typical 12-minute deck is about 10,000 characters of your plan's quota; built "
        "once, played for free."
    ),
}


class PremiumVoiceError(RuntimeError):
    """The cloud voice could not speak this segment; the caller falls back to Piper."""

    def __init__(self, message: str, *, reason: str = "error"):
        super().__init__(message)
        self.reason = reason  # error | timeout | auth | no_route | cap | config


def scrub(text: str, *keys: str) -> str:
    for k in keys:
        if k and len(k) >= 4:
            text = text.replace(k, "***")
    return _KEYLIKE.sub("***", text)


# ── OpenRouter ─────────────────────────────────────────────────────────────────
@dataclass
class SpeechModel:
    id: str
    name: str
    voices: list[str]
    languages: list[str]
    usd_per_char: float

    def cost(self, text: str) -> float:
        return len(text) * self.usd_per_char

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d["usd_per_1k_chars"] = round(self.usd_per_char * 1000, 6)
        return d


_models_cache: Optional[tuple[float, list[SpeechModel]]] = None
_models_lock = threading.Lock()


def request_body(model: str, voice: str, text: str) -> dict[str, Any]:
    """The only OpenRouter speech request: always zero retention, never collection."""
    return {
        "model": model,
        "input": text,
        "voice": voice,
        "response_format": "pcm",
        "provider": {"zdr": True, "data_collection": "deny"},
    }


def offered_models(models: dict[str, Any], zdr: dict[str, Any]) -> list[SpeechModel]:
    """Speech models that have a zero-retention route, PCM output and listed voices.

    The price is the dearest zero-retention route, so the cap never undercounts.
    """
    routes = zdr.get("data") or []

    def price(model_id: str) -> Optional[float]:
        best: Optional[float] = None
        for e in routes:
            p = e.get("pricing") or {}
            if e.get("model_id") != model_id or str(p.get("completion")) != "0":
                continue
            try:
                v = float(p.get("prompt"))
            except (TypeError, ValueError):
                continue
            if v > 0 and v < float("inf"):
                best = v if best is None else max(best, v)
        return best

    out: list[SpeechModel] = []
    for m in models.get("data") or []:
        mid = m.get("id") or ""
        try:
            params = m["output_modalities"][0]["supported_parameters"]
            voices = list(params["voice"]["values"])
            formats = list(params["response_format"]["values"])
        except (KeyError, IndexError, TypeError):
            continue
        usd = price(mid)
        if not voices or "pcm" not in formats or usd is None:
            continue
        langs = (m["output_modalities"][0].get("languages")) or []
        name = (m.get("name") or mid).split(": ", 1)[-1]
        out.append(SpeechModel(mid, name, voices, list(langs), usd))
    out.sort(key=lambda x: (x.usd_per_char, x.name))
    return out


def openrouter_models(
    *, refresh: bool = False, transport: Optional[httpx.BaseTransport] = None
) -> list[SpeechModel]:
    """The priced model list. Both endpoints are public (no key); cached for a day."""
    global _models_cache
    with _models_lock:
        if _models_cache and not refresh and time.monotonic() - _models_cache[0] < _CACHE_TTL_S:
            return _models_cache[1]
    try:
        with httpx.Client(base_url=OPENROUTER_BASE, timeout=30.0, transport=transport) as c:
            models = c.get("/audio/speech/models")
            models.raise_for_status()
            zdr = c.get("/endpoints/zdr")
            zdr.raise_for_status()
            offered = offered_models(models.json(), zdr.json())
    except (httpx.HTTPError, ValueError) as exc:
        raise PremiumVoiceError(
            f"could not read OpenRouter's voice list: {type(exc).__name__}", reason="error"
        ) from None
    with _models_lock:
        _models_cache = (time.monotonic(), offered)
    return offered


def clear_cache() -> None:
    global _models_cache
    with _models_lock:
        _models_cache = None


def pcm_rate(content_type: str, default: int = 24000) -> int:
    """`audio/pcm;rate=24000;channels=1` -> 24000. Anything that is not mono PCM raises."""
    parts = [p.strip().lower() for p in content_type.split(";")]
    if parts[0] != "audio/pcm":
        raise PremiumVoiceError(
            f"the voice service answered {content_type!r}, not PCM audio", reason="error"
        )
    rate = default
    for p in parts[1:]:
        if p.startswith("rate="):
            try:
                rate = int(p[5:])
            except ValueError:
                raise PremiumVoiceError("the voice service sent a bad sample rate") from None
        elif p.startswith("channels=") and p[9:] != "1":
            raise PremiumVoiceError("the voice service sent more than one channel")
    if not 8000 <= rate <= 96000:
        raise PremiumVoiceError("the voice service sent an unusable sample rate")
    return rate


def _http_error(status: int, body: str, *keys: str) -> PremiumVoiceError:
    detail = scrub(body.strip().replace("\n", " ")[:160], *keys)
    if status in (401, 403):
        return PremiumVoiceError(f"the key was refused (HTTP {status})", reason="auth")
    if status == 402:
        return PremiumVoiceError("the account is out of credit (HTTP 402)", reason="auth")
    if status in (404, 422) or (status == 400 and "provider" in detail.lower()):
        return PremiumVoiceError(
            f"no zero-retention route for this voice (HTTP {status}): {detail}", reason="no_route"
        )
    return PremiumVoiceError(f"HTTP {status}: {detail}", reason="error")


def _post_pcm(
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict[str, Any],
    params: Optional[dict[str, str]],
    key: str,
    timeout: float,
    transport: Optional[httpx.BaseTransport],
    default_rate: int,
    on_accepted=None,
) -> tuple[bytes, int]:
    try:
        with httpx.Client(
            timeout=httpx.Timeout(connect=5.0, read=timeout, write=15.0, pool=15.0),
            transport=transport,
        ) as c:
            with c.stream("POST", url, headers=headers, json=json_body, params=params) as r:
                if r.status_code >= 400:
                    raise _http_error(r.status_code, r.read().decode("utf-8", "replace"), key)
                if on_accepted:
                    on_accepted()  # the service took the request: it is billed even if cut short
                ctype = r.headers.get("content-type", "").lower()
                if ctype.startswith("audio/pcm"):
                    rate = pcm_rate(ctype, default_rate)
                elif ctype.startswith("application/octet-stream"):
                    rate = default_rate  # raw bytes of the PCM format that was asked for
                else:
                    raise PremiumVoiceError(f"the voice service answered {ctype!r}, not PCM audio")
                data = r.read()
    except PremiumVoiceError:
        raise
    except httpx.TimeoutException:
        raise PremiumVoiceError("the voice service timed out", reason="timeout") from None
    except httpx.HTTPError as exc:
        raise PremiumVoiceError(
            f"could not reach the voice service ({type(exc).__name__})", reason="error"
        ) from None
    if len(data) < 2000:  # under ~40 ms of audio: an error body, not speech
        raise PremiumVoiceError("the voice service returned almost no audio")
    return data, rate


def openrouter_speak(
    text: str,
    model: str,
    voice: str,
    *,
    api_key: str,
    timeout: Optional[float] = None,
    transport: Optional[httpx.BaseTransport] = None,
    on_accepted=None,
) -> tuple[bytes, int]:
    """One segment of speech from OpenRouter: (PCM bytes, sample rate)."""
    if not api_key:
        raise PremiumVoiceError("no OpenRouter key is set", reason="config")
    if not model or not voice:
        raise PremiumVoiceError("no premium voice model/voice is chosen", reason="config")
    headers = {"Authorization": f"Bearer {api_key}"}
    if settings.openrouter_app_url:
        headers["HTTP-Referer"] = settings.openrouter_app_url
    if settings.openrouter_app_title:
        headers["X-OpenRouter-Title"] = settings.openrouter_app_title
    return _post_pcm(
        f"{OPENROUTER_BASE}/audio/speech",
        headers=headers,
        json_body=request_body(model, voice, text),
        params=None,
        key=api_key,
        timeout=timeout or settings.premium_voice_timeout_s,
        transport=transport,
        default_rate=24000,
        on_accepted=on_accepted,
    )


# ── ElevenLabs direct ──────────────────────────────────────────────────────────
def elevenlabs_voices(
    api_key: str, *, transport: Optional[httpx.BaseTransport] = None
) -> list[dict[str, str]]:
    """The account's voices: [{id, name, category}]."""
    if not api_key:
        raise PremiumVoiceError("no ElevenLabs key is set", reason="config")
    try:
        with httpx.Client(base_url=ELEVENLABS_BASE, timeout=20.0, transport=transport) as c:
            r = c.get("/v1/voices", headers={"xi-api-key": api_key})
    except httpx.TimeoutException:
        raise PremiumVoiceError("ElevenLabs timed out", reason="timeout") from None
    except httpx.HTTPError as exc:
        raise PremiumVoiceError(f"could not reach ElevenLabs ({type(exc).__name__})") from None
    if r.status_code >= 400:
        raise _http_error(r.status_code, r.text, api_key)
    try:
        voices = r.json()["voices"]
        return [
            {
                "id": v["voice_id"],
                "name": v.get("name") or v["voice_id"],
                "category": v.get("category") or "",
                **{
                    k: t
                    for k, t in voice_traits.from_elevenlabs_labels(v.get("labels")).items()
                    if k != "source"
                },
            }
            for v in voices
        ]
    except (KeyError, TypeError, ValueError):
        raise PremiumVoiceError("ElevenLabs sent a voice list PATH could not read") from None


def elevenlabs_speak(
    text: str,
    voice_id: str,
    model_id: str,
    *,
    api_key: str,
    timeout: Optional[float] = None,
    transport: Optional[httpx.BaseTransport] = None,
    on_accepted=None,
) -> tuple[bytes, int]:
    if not api_key:
        raise PremiumVoiceError("no ElevenLabs key is set", reason="config")
    if not voice_id:
        raise PremiumVoiceError("no ElevenLabs voice is chosen", reason="config")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", voice_id):
        raise PremiumVoiceError("the ElevenLabs voice id is not valid", reason="config")
    return _post_pcm(
        f"{ELEVENLABS_BASE}/v1/text-to-speech/{voice_id}",
        headers={"xi-api-key": api_key},
        json_body={"text": text, "model_id": model_id or "eleven_flash_v2_5"},
        params={"output_format": "pcm_24000"},
        key=api_key,
        timeout=timeout or settings.premium_voice_timeout_s,
        transport=transport,
        default_rate=24000,
        on_accepted=on_accepted,
    )


def pcm_to_wav(pcm: bytes, rate: int, dest: Path) -> None:
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm[: len(pcm) - (len(pcm) % 2)])


# ── The spending cap ───────────────────────────────────────────────────────────
def _day_start() -> datetime:
    from .models import utcnow

    n = utcnow()
    return n.replace(hour=0, minute=0, second=0, microsecond=0)


def spent_today() -> float:
    """USD spent on premium voices since 00:00 UTC. An unreadable ledger raises:
    when the count cannot be known, nothing is spent (the caller falls back)."""
    from sqlmodel import Session, func, select

    from . import database
    from .models import SpeechSpend

    with Session(database.engine) as s:
        total = s.exec(
            select(func.coalesce(func.sum(SpeechSpend.usd), 0.0)).where(
                SpeechSpend.created_at >= _day_start()
            )
        ).one()
    return float(total or 0.0)


def record_spend(engine_name: str, model: str, chars: int, usd: float, note: str = "") -> None:
    from sqlmodel import Session

    from . import database
    from .models import SpeechSpend

    with Session(database.engine) as s:
        s.add(SpeechSpend(engine=engine_name, model=model, chars=chars, usd=usd, note=note))
        s.commit()


def seconds_until_reset() -> int:
    from .models import utcnow

    return int((_day_start() + timedelta(days=1) - utcnow()).total_seconds())


def check_cap(cap_usd: float, estimate: float) -> None:
    """Raise PremiumVoiceError(reason="cap") when this request would pass the cap."""
    try:
        spent = spent_today()
    except Exception as exc:  # noqa: BLE001 - an unreadable ledger refuses to spend
        raise PremiumVoiceError(
            f"the spending ledger could not be read ({type(exc).__name__})", reason="cap"
        ) from None
    if spent + estimate > cap_usd + 1e-9:
        raise PremiumVoiceError(
            f"the daily premium-voice cap of ${cap_usd:.2f} is reached (${spent:.2f} spent today)",
            reason="cap",
        )
