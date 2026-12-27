"""Gender, accent and language of a premium voice, for the Admin filters (Phase 16b, ADR-0041).

OpenRouter's model data carries only the *names* of a model's voices. Traits come from
two places and nowhere else:

* **Pattern rules** (below): what a vendor encodes in its own voice ids, such as Kokoro's
  ``bf_`` (British female) or Microsoft's ``en-GB-``. Only the vendor's own wording counts.
* **Curated tables** (``voice_traits.toml``): labels a vendor *published* for voices whose
  ids say nothing, each citing its source and the date it was read.

Anything else is ``unspecified`` / "Not labelled". A gender is never guessed from a first
name. Output: ``{gender: female|male|unspecified, accent, language, source}``.
"""

from __future__ import annotations

import functools
import re
import tomllib
from pathlib import Path
from typing import Any

DATA_FILE = Path(__file__).with_name("voice_traits.toml")
UNSPECIFIED = {"gender": "unspecified", "accent": "", "language": "", "source": ""}

# BCP-47 region -> the accent a listener would name. Only English gets an accent.
_EN_ACCENT = {
    "US": "American",
    "GB": "British",
    "AU": "Australian",
    "IN": "Indian",
    "IE": "Irish",
    "CA": "Canadian",
    "ZA": "South African",
    "NZ": "New Zealander",
    "PH": "Filipino",
    "SG": "Singaporean",
}
_KOKORO_LANG = {
    "a": ("en-US", "American"),
    "b": ("en-GB", "British"),
    "e": ("es", ""),
    "f": ("fr", ""),
    "h": ("hi", ""),
    "i": ("it", ""),
    "j": ("ja", ""),
    "p": ("pt-BR", ""),
    "z": ("zh", ""),
}
_GENDER_WORDS = {
    "female": "female",
    "woman": "female",
    "girl": "female",
    "lady": "female",
    "queen": "female",
    "male": "male",
    "man": "male",
    "boy": "male",
    "gentleman": "male",
    "bloke": "male",
}
SRC_KOKORO = (
    "Kokoro voice-id convention (hexgrad/Kokoro-82M VOICES.md): first letter language, second f/m"
)
SRC_LOCALE = "the locale in the voice id (Microsoft/Deepgram/Mistral naming)"
SRC_WORDS = "the vendor's own wording in the voice id (man, woman, girl, female...)"


@functools.cache
def _data() -> dict[str, Any]:
    loaded = tomllib.loads(DATA_FILE.read_text(encoding="utf-8"))
    return loaded if loaded.get("version") == 1 else {"table": []}


def tables() -> list[dict[str, Any]]:
    return _data().get("table", [])


def _out(gender: str, accent: str, language: str, source: str) -> dict[str, str]:
    return {"gender": gender, "accent": accent, "language": language, "source": source}


def _accent_of(language: str) -> str:
    lang, _, region = language.partition("-")
    return _EN_ACCENT.get(region, "") if lang == "en" else ""


def _curated(model_id: str, key: str) -> dict[str, str] | None:
    for t in tables():
        if any(model_id.startswith(m) for m in t["models"]):
            row = t["voices"].get(key)
            if row:
                return _out(row["gender"], row["accent"], row["language"], t["source"])
    return None


def _words_gender(voice: str) -> str:
    """Gender from the vendor's own word in a descriptive id: English_Aussie_Bloke, ...-female."""
    parts = re.split(r"[^A-Za-z]+|(?<=[a-z])(?=[A-Z])", voice)
    found = {_GENDER_WORDS[p.lower()] for p in parts if p and p.lower() in _GENDER_WORDS}
    return found.pop() if len(found) == 1 else "unspecified"


def traits(model_id: str, voice: str) -> dict[str, str]:
    """Traits of one voice of one OpenRouter speech model. Never raises."""
    mid = model_id.lower()
    if mid.startswith("hexgrad/kokoro"):
        m = re.fullmatch(r"([a-z])([fm])_[a-z_]+", voice)
        if m and m.group(1) in _KOKORO_LANG:
            lang, accent = _KOKORO_LANG[m.group(1)]
            return _out("female" if m.group(2) == "f" else "male", accent, lang, SRC_KOKORO)
    elif mid.startswith("microsoft/mai-voice"):
        m = re.fullmatch(r"([a-z]{2}-[A-Z]{2})-([A-Za-z]+):.*", voice)
        if m:
            base = _curated(mid, f"{m.group(1)}-{m.group(2)}")
            if base:
                return base
            return _out("unspecified", _accent_of(m.group(1)), m.group(1), SRC_LOCALE)
    elif mid.startswith("deepgram/"):
        m = re.fullmatch(r"(aura-2|flux)-([a-z]+)-([a-z]{2})", voice)
        if m:
            if mid == "deepgram/aura-2" and m.group(3) == "en":
                hit = _curated(mid, m.group(2))
                if hit:
                    return hit
            return _out("unspecified", "", m.group(3), SRC_LOCALE)
    elif mid.startswith("mistralai/voxtral"):
        m = re.fullmatch(r"(en|gb|fr)_[a-z]+(_[a-z]+)?", voice)
        if m:
            lang, accent = {"en": ("en", ""), "gb": ("en-GB", "British"), "fr": ("fr", "")}[m[1]]
            return _out("unspecified", accent, lang, SRC_LOCALE)
    elif mid.startswith("minimax/"):
        if voice.startswith("English_"):
            accent = "Australian" if "Aussie" in voice else ""
            return _out(_words_gender(voice), accent, "en", SRC_WORDS)
    elif mid.startswith("bytedance-seed/seed-tts"):
        m = re.match(r"(multi|zh|en|ja|es|id|pt)_(male|female)_", voice)
        if m:
            return _out(m.group(2), "", "" if m.group(1) == "multi" else m.group(1), SRC_WORDS)
    elif mid.startswith("stepfun/"):
        g = _words_gender(voice)
        if g != "unspecified":
            return _out(g, "", "", SRC_WORDS)
    else:
        hit = _curated(mid, voice.lower() if mid.startswith("elevenlabs/") else voice)
        if hit:
            return hit
    return dict(UNSPECIFIED)


def from_elevenlabs_labels(labels: dict[str, Any] | None) -> dict[str, str]:
    """Traits from ``labels`` that ElevenLabs returns with each voice of an account."""
    labels = labels or {}
    gender = labels.get("gender")
    return _out(
        gender if gender in ("female", "male") else "unspecified",
        str(labels.get("accent") or "").title(),
        str(labels.get("language") or ""),
        "ElevenLabs voice labels (its /v1/voices response)",
    )
