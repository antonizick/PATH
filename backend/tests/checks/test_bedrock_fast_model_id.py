"""Runnable check: Bedrock fast-model default is a valid Converse ID
(docs/history/DEPLOYMENT_PLAN §9 Phase 0, item 3).

Before this fix, `ModelConfig.bedrock_model_fast` (models.py) and
`.env.example`'s `BEDROCK_MODEL_FAST` both defaulted to the short alias
`us.anthropic.claude-haiku-4-5`, which `config.py`'s own Python-level default
already documented as invalid on Converse — the three sources disagreed. A
Converse-valid cross-region inference-profile ID always carries a
date/version suffix ending `-v1:0`; a short alias never does.

Since Phase 03 (ADR-0023) models.py no longer duplicates the default: a bare
ModelConfig() holds "" and inherits config.py, and migrations.py is gone, so
config.py and .env.example are the two sources left to agree.

Run: cd backend && .venv/bin/python tests/checks/test_bedrock_fast_model_id.py
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.config import settings  # noqa: E402
from app.models import ModelConfig  # noqa: E402

OLD_BROKEN_ALIAS = "us.anthropic.claude-haiku-4-5"
FULL_ID_PATTERN = re.compile(r"^us\.anthropic\.claude-haiku-4-5-\d{8}-v1:0$")

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_EXAMPLE = REPO_ROOT / ".env.example"


def assert_valid_id(label: str, value: str) -> None:
    assert value != OLD_BROKEN_ALIAS, f"{label} is still the invalid short alias {value!r}"
    assert FULL_ID_PATTERN.match(value), (
        f"{label} = {value!r} doesn't look like a valid Converse inference-profile "
        f"ID (expected the '-v1:0'-suffixed full form)"
    )


def main() -> None:
    assert_valid_id("config.py settings.bedrock_model_fast", settings.bedrock_model_fast)

    bare = ModelConfig()
    assert bare.bedrock_model_fast == "", (
        f"models.py default {bare.bedrock_model_fast!r} should be '' (inherit config.py), "
        "not a second copy of the default"
    )

    env_line = next(
        (
            line
            for line in ENV_EXAMPLE.read_text().splitlines()
            if line.startswith("BEDROCK_MODEL_FAST=")
        ),
        None,
    )
    assert env_line is not None, "BEDROCK_MODEL_FAST= not found in .env.example"
    env_value = env_line.split("=", 1)[1].split("#", 1)[0].strip()
    assert_valid_id(".env.example BEDROCK_MODEL_FAST", env_value)
    assert env_value == settings.bedrock_model_fast, (
        f".env.example value {env_value!r} disagrees with config.py default "
        f"{settings.bedrock_model_fast!r} — copying .env.example verbatim must not "
        f"reintroduce the broken alias"
    )

    print(
        "OK: config.py and .env.example agree on a valid full-inference-profile "
        "bedrock_model_fast default; models.py inherits it."
    )


if __name__ == "__main__":
    main()
