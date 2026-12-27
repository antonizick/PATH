"""Runnable check: JWT default expiry (docs/history/DEPLOYMENT_PLAN Phase 1, JWT-lifetime bullet).

Asserts a freshly issued access token's `exp` claim matches the configured
48h default, and that the prior 7-day default is gone. There is no refresh
token or revocation mechanism anywhere in this app, so this expiry is the
sole session-length control — a regression back to 7 days silently widens a
leaked token's exposure window.

Run: cd backend && .venv/bin/python tests/checks/test_jwt_expiry.py
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jose import jwt  # noqa: E402

from app.config import settings  # noqa: E402
from app.security import create_access_token  # noqa: E402

SEVEN_DAYS_MINUTES = 60 * 24 * 7
FORTY_EIGHT_HOURS_MINUTES = 60 * 48


def main() -> None:
    assert settings.access_token_expire_minutes == FORTY_EIGHT_HOURS_MINUTES, (
        f"expected 48h default ({FORTY_EIGHT_HOURS_MINUTES} min), "
        f"got {settings.access_token_expire_minutes}"
    )
    assert (
        settings.access_token_expire_minutes != SEVEN_DAYS_MINUTES
    ), "old 7-day default is still active"

    issued_at = datetime.now(timezone.utc)
    token = create_access_token(subject="jwt-expiry-check@path.local", role="user")
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])

    expires_at = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    actual_minutes = (expires_at - issued_at).total_seconds() / 60

    assert abs(actual_minutes - FORTY_EIGHT_HOURS_MINUTES) < 1, (
        f"token exp claim is {actual_minutes:.1f} min from issuance, "
        f"expected ~{FORTY_EIGHT_HOURS_MINUTES}"
    )

    print("OK: access_token_expire_minutes is 48h, and issued tokens honor it.")


if __name__ == "__main__":
    main()
