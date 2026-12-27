"""The curated Piper voice list: what Admin -> Speech and the installer offer (ADR-0029).

One table, checksum-pinned. ``install/voices.sha256`` is generated from it
(``tests/test_narration.py`` fails when they disagree), so ``deps.sh`` and the app
verify the same bytes. A voice outside this list can still be used if its files
are already in the voices folder; it is just not offered and not downloaded.

Licences are read from each voice's MODEL_CARD on huggingface.co/rhasspy/piper-voices
(checked 2026-12-22). ``commercial`` is True only for a licence that plainly allows
commercial use (CC0, CC BY 4.0). The rest are flagged at the picker rather than hidden.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, TypedDict


class PiperVoice(TypedDict):
    name: str
    language: str
    accent: str
    quality: str
    mb: int  # download size of the .onnx, rounded
    licence: str
    commercial: bool
    onnx_sha256: str
    json_sha256: str


CATALOGUE: list[PiperVoice] = [
    {
        "name": "en_GB-cori-medium",
        "language": "English",
        "accent": "British, female",
        "quality": "medium",
        "mb": 63,
        "licence": "CC BY 4.0 (Hi-Fi TTS, NVIDIA; reader Cori Samuel)",
        "commercial": True,
        "onnx_sha256": "2e0a55e140de672aa19b182602b407607bd2e6c35fc6020c0b1516053c02e995",
        "json_sha256": "7204f5ead17759278419129290e51ebb414f09f7ac6cd0e567532592956bbbac",
    },
    {
        "name": "en_GB-alba-medium",
        "language": "English",
        "accent": "Scottish, female",
        "quality": "medium",
        "mb": 63,
        "licence": "CC BY 4.0",
        "commercial": True,
        "onnx_sha256": "1f9da809b6da1ef4190bb5dd6cce4f4af803274539e9cf9e0693085150bac3d7",
        "json_sha256": "ed4b1f015a8aae5eb26d4bdeed7b712c660f5698a0dd954aa6df9c8be60b900b",
    },
    {
        "name": "en_GB-alan-medium",
        "language": "English",
        "accent": "British, male",
        "quality": "medium",
        "mb": 63,
        "licence": "All rights reserved (Mycroft AI): personal and non-commercial use only",
        "commercial": False,
        "onnx_sha256": "149984ff0aedb53d9d5a0051f5ce5d0532bca5237d7a8f16ec624d4d98904dd1",
        "json_sha256": "7031e69a78c5341023de991664157704abc5c2e1e8068cdf0e91c7338fcfe685",
    },
    {
        "name": "de_DE-thorsten-medium",
        "language": "German",
        "accent": "Germany, male",
        "quality": "medium",
        "mb": 63,
        "licence": "CC0 (public domain)",
        "commercial": True,
        "onnx_sha256": "fd270eb3d1ebf91d763f8a0f949b1b1bebdfefaea18c3aaf8577dd34536e064f",
        "json_sha256": "e5bb7410dcbbcc0be6f4544f6bc66612b315ab5cb3099ec44bb46d860bc7cca9",
    },
    {
        "name": "es_ES-davefx-medium",
        "language": "Spanish",
        "accent": "Spain, male",
        "quality": "medium",
        "mb": 63,
        "licence": "CC0 (public domain)",
        "commercial": True,
        "onnx_sha256": "d2c9224e122321aac3c33343957fff4d0f465226cb74c66b0f520ca3f8c0dd07",
        "json_sha256": "7d82d069eccca0f87963bd23c33166fe1ef6d24a6b231543931bfe692397f256",
    },
    {
        "name": "fr_FR-siwis-medium",
        "language": "French",
        "accent": "France, female",
        "quality": "medium",
        "mb": 63,
        "licence": "CC BY 4.0",
        "commercial": True,
        "onnx_sha256": "b1d946fd68d0347155fa59bce0a018924abbef3c1561181db45ca463d83963ef",
        "json_sha256": "3b3efdbcdcae930c40d8255527170ec5c87bf05e510b67f53d75fd028df40f43",
    },
    {
        "name": "it_IT-paola-medium",
        "language": "Italian",
        "accent": "Italy, female",
        "quality": "medium",
        "mb": 63,
        "licence": "CC0 (public domain)",
        "commercial": True,
        "onnx_sha256": "f9b8658aa8c01f8280aa88488f6e7643a639b6225a81514c40440a01f6364a20",
        "json_sha256": "10e46e8534dd2d4051f1534ba6542f189f854454acea44a6d45ff464a83260fa",
    },
    {
        "name": "pt_BR-faber-medium",
        "language": "Portuguese",
        "accent": "Brazil, male",
        "quality": "medium",
        "mb": 63,
        "licence": "CC0 (public domain)",
        "commercial": True,
        "onnx_sha256": "75e913eb463db0b6ac7ddf68d3e4c9ac19ace36dc3b710a81039b448352b8ffc",
        "json_sha256": "6b6801319e5a70aa4d75c63343515f55d1cd671ecd1ac511586bc16216812261",
    },
]

DEFAULT_VOICE = "en_GB-cori-medium"
_BY_NAME = {v["name"]: v for v in CATALOGUE}


def get(name: str) -> PiperVoice | None:
    return _BY_NAME.get(name)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify(voices_dir: Path, name: str) -> str:
    """Check a voice's files against the pinned checksums.

    Returns "" when both match, or what is wrong. A voice that is not in the
    catalogue is only checked for presence (an operator's own file).
    """
    onnx, cfg = voices_dir / f"{name}.onnx", voices_dir / f"{name}.onnx.json"
    for f in (onnx, cfg):
        if not f.is_file():
            return f"{f.name} is missing"
    pinned = get(name)
    if pinned is None:
        return ""
    for f, want in ((onnx, pinned["onnx_sha256"]), (cfg, pinned["json_sha256"])):
        if sha256_file(f) != want:
            return f"{f.name} does not match its pinned checksum"
    return ""


def sha256sum_lines() -> str:
    """The body of install/voices.sha256 (sha256sum format), generated from CATALOGUE."""
    out = []
    for v in CATALOGUE:
        out.append(f"{v['onnx_sha256']}  {v['name']}.onnx")
        out.append(f"{v['json_sha256']}  {v['name']}.onnx.json")
    return "\n".join(out) + "\n"


def listing(installed: set[str]) -> list[dict[str, Any]]:
    """The catalogue for the Admin picker, each marked installed or not."""
    return [{**v, "installed": v["name"] in installed} for v in CATALOGUE]


if __name__ == "__main__":  # regenerate install/voices.sha256
    print(
        "# Pinned SHA-256 of the narration voices the installer verifies (sha256sum format).\n"
        "# GENERATED from backend/app/piper_voices.py (CATALOGUE): edit that, then run\n"
        "#   cd backend && .venv/bin/python -m app.piper_voices > ../install/voices.sha256\n"
        "# Source: huggingface.co/rhasspy/piper-voices (the .onnx hash equals the LFS oid HuggingFace lists).\n"
        + sha256sum_lines(),
        end="",
    )
