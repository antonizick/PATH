"""Runs every script in tests/checks/ as one pytest test.

The scripts predate pytest: each is a top-level program that exits non-zero on
the first failed assertion. Running each in a subprocess keeps every assertion
exactly as written (ADR-0019) while giving `make check` one pass/fail per file.
They share one scratch database per session; each script cleans up its own rows.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
CHECKS = sorted((BACKEND / "tests" / "checks").glob("test_*.py"))


# Scripts that need something CI lacks (WSL alpha box, Chromium, a voice) skip
# themselves and exit 0; tests needing a real model belong under @pytest.mark.live.
@pytest.mark.parametrize("script", CHECKS, ids=lambda p: p.stem)
def test_check(script: Path, scratch_database_url: str) -> None:
    env = {
        **os.environ,
        "DATABASE_URL": scratch_database_url,
        "PYTHONPATH": str(BACKEND),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=BACKEND, env=env, capture_output=True, text=True, timeout=600,
    )  # fmt: skip
    assert (
        proc.returncode == 0
    ), f"{script.name} exited {proc.returncode}\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
