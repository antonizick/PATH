"""Local model tier catalogue (spec §10.2 R1, ADR-0026).

The data is ``install/model-tiers.tsv``, shared with the installer so the two
can never disagree. This module only parses it and picks the tier for a GPU.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

TIERS_FILE = Path(__file__).resolve().parents[3] / "install" / "model-tiers.tsv"
COLUMNS = (
    "id",
    "min_vram_mb",
    "label",
    "download_gb",
    "professor",
    "fast",
    "embed",
    "professor_tok_s",
    "fast_tok_s",
    "note",
)


def _num(value: str) -> Optional[float]:
    return None if value in ("", "-") else float(value)


def catalogue(path: Path = TIERS_FILE) -> list[dict[str, Any]]:
    if not path.is_file():  # e.g. the compose image copies backend/ only (ADR-0020)
        return []
    tiers = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        row = dict(zip(COLUMNS, line.split("\t")))
        row["min_vram_mb"] = int(row["min_vram_mb"])
        for key in ("download_gb", "professor_tok_s", "fast_tok_s"):
            row[key] = _num(row.get(key, "-"))
        tiers.append(row)
    return tiers


def tier_for(vram_mb: int, tiers: Optional[list[dict[str, Any]]] = None) -> Optional[dict]:
    """The largest tier whose minimum fits (the installer's tier_lookup rule)."""
    tiers = catalogue() if tiers is None else tiers
    fits = [t for t in tiers if vram_mb >= t["min_vram_mb"]]
    return max(fits, key=lambda t: t["min_vram_mb"]) if fits else None


def detect_vram_mb() -> int:
    """Total VRAM of the first NVIDIA GPU, 0 when none or no driver (as preflight.sh)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return 0
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout
        return int(out.split()[0])
    except (subprocess.SubprocessError, OSError, ValueError, IndexError):
        return 0
