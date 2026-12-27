"""Runnable check: Ollama fast-lane model name is one source of truth
(docs/history/DEPLOYMENT_PLAN §9 Phase 0, item 4).

Before this fix, the Ollama fast-lane model name (``model_fast`` — distinct
from ``bedrock_model_fast``, fixed in item 3) disagreed across the repo:
``.env.example``, ``README.md`` and ``CLAUDE.md`` all named ``qwen3-30b-a3b``
(a 3B-active MoE that fits 24 GB VRAM, per CLAUDE.md's explicit reasoning),
while ``config.py`` and ``models.py`` both defaulted to ``qwen3.5:latest``.

Asserts ``config.py`` and ``.env.example`` now agree on the same value (since
Phase 03, ADR-0023, ``models.py`` holds "" and inherits ``config.py``), and that README.md/CLAUDE.md still mention it (catching a
one-sided fix that changes the code but leaves the docs stale, or vice
versa).

Note: the plan's item 4 also calls for "a verify assertion that every model
the router resolves is one the installer pulled" — that belongs in
verify.sh, which doesn't exist until Phase 9, and is out of scope for this
check (see docs/history/DEPLOYMENT_PLAN.md §9 Phase 0 item 4 / §15.1 for the deferral).

Run: cd backend && .venv/bin/python tests/checks/test_fast_model_name.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.config import settings  # noqa: E402
from app.models import ModelConfig  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_EXAMPLE = REPO_ROOT / ".env.example"
README = REPO_ROOT / "README.md"

OLD_STALE_NAME = "qwen3.5:latest"


def main() -> None:
    canonical = settings.model_fast
    assert (
        canonical != OLD_STALE_NAME
    ), f"config.py settings.model_fast is still the stale {OLD_STALE_NAME!r}"

    bare = ModelConfig()
    assert bare.model_fast == "", (
        f"models.py ModelConfig.model_fast default {bare.model_fast!r} should be '' "
        "(inherit config.py), not a second copy of the default"
    )

    env_line = next(
        (line for line in ENV_EXAMPLE.read_text().splitlines() if line.startswith("MODEL_FAST=")),
        None,
    )
    assert env_line is not None, "MODEL_FAST= not found in .env.example"
    env_value = env_line.split("=", 1)[1].split("#", 1)[0].strip()
    assert (
        env_value == canonical
    ), f".env.example MODEL_FAST={env_value!r} disagrees with config.py's {canonical!r}"

    # CLAUDE.md is agent guidance and no longer lists the default model (Phase 02).
    for doc in (README,):
        assert canonical in doc.read_text(), (
            f"{doc.name} no longer mentions the canonical fast-model name {canonical!r} "
            "— code and docs have drifted apart again"
        )

    print(
        f"OK: config.py, .env.example and README.md agree (models.py inherits) "
        f"on model_fast={canonical!r}."
    )


if __name__ == "__main__":
    main()
