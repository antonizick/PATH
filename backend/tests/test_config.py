"""Settings read the same .env however the backend is started (spec §10.2 R4, Phase 03)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app import config

BACKEND = Path(__file__).resolve().parents[1]
PROBE = "from app.config import settings as s; print(s.backend_port, s.model_fast)"


def _probe(env_file: str | None, cwd: Path, **env: str) -> str:
    base = {k: v for k, v in os.environ.items() if k not in ("AIVU_ENV_FILE", "MODEL_FAST")}
    if env_file is not None:
        base["AIVU_ENV_FILE"] = env_file
    out = subprocess.run(
        [sys.executable, "-c", PROBE], cwd=cwd, capture_output=True, text=True, check=True,
        env={**base, "PYTHONPATH": str(BACKEND), **env},
    )  # fmt: skip
    return out.stdout.strip()


def test_default_env_file_is_the_repo_root_dotenv(monkeypatch) -> None:
    monkeypatch.delenv("AIVU_ENV_FILE", raising=False)
    assert config.REPO_ROOT == BACKEND.parent
    assert config.env_file() == str(BACKEND.parent / ".env")


def test_env_file_is_read_from_any_working_directory(tmp_path: Path) -> None:
    dotenv = tmp_path / "custom.env"
    dotenv.write_text("BACKEND_PORT=9123\nMODEL_FAST=from-file   # inline comment\n")
    elsewhere = tmp_path / "somewhere-else"
    elsewhere.mkdir()
    assert _probe(str(dotenv), elsewhere) == "9123 from-file"
    assert _probe(str(dotenv), BACKEND) == "9123 from-file"


def test_environment_variables_win_over_the_file(tmp_path: Path) -> None:
    dotenv = tmp_path / "custom.env"
    dotenv.write_text("BACKEND_PORT=9123\nMODEL_FAST=from-file\n")
    assert _probe(str(dotenv), tmp_path, MODEL_FAST="from-env") == "9123 from-env"


def test_missing_env_file_falls_back_to_defaults(tmp_path: Path) -> None:
    assert _probe(str(tmp_path / "absent.env"), tmp_path) == "8110 qwen3:30b-a3b"
