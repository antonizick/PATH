"""Runnable check: login throttling and lockout (docs/history/DEPLOYMENT_PLAN Phase 1).

Attacks each layer independently: per-account lockout (the plan's own
"ten bad logins lock the account" — a correct password must still be refused
once the threshold trips) and per-IP lockout (a brand-new, never-tried email
from the same source is refused once that source's total failure count crosses
its own, higher threshold — the net that catches spraying many accounts from
one address).

Runs against the ASGI app in-process and the real DB, in rows it creates and
removes.

Run: cd backend && .venv/bin/python tests/checks/test_login_lockout.py
"""

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ActivityLog, Role, User, utcnow  # noqa: E402
from app.routers.auth import ACCOUNT_LOCKOUT_THRESHOLD, IP_LOCKOUT_THRESHOLD  # noqa: E402
from app.security import hash_password  # noqa: E402

client = TestClient(app)

TEST_EMAIL = "__lockout_victim@test.local"
TEST_PASSWORD = "correct-horse-battery-staple"
FAKE_EMAILS = [f"__lockout_ip_{i}@test.local" for i in range(5)]

with Session(engine) as db:
    victim = User(
        email=TEST_EMAIL,
        hashed_password=hash_password(TEST_PASSWORD),
        display_name="Victim",
        role=Role.user,
    )
    db.add(victim)
    db.commit()
    db.refresh(victim)

    def cleanup():
        cutoff = utcnow() - timedelta(hours=1)
        involved = {TEST_EMAIL, *FAKE_EMAILS}
        for log in db.exec(select(ActivityLog).where(ActivityLog.created_at >= cutoff)).all():
            if log.user_id == victim.id or log.extra_data.get("email") in involved:
                db.delete(log)
        db.commit()
        db.delete(victim)
        db.commit()

    try:
        # ── Per-account lockout ──────────────────────────────────────────────
        for i in range(ACCOUNT_LOCKOUT_THRESHOLD):
            r = client.post("/api/auth/login", data={"username": TEST_EMAIL, "password": "wrong"})
            assert (
                r.status_code == 401
            ), f"attempt {i + 1} expected 401, got {r.status_code}: {r.text}"

        # Threshold reached: even the CORRECT password must now be refused.
        r = client.post("/api/auth/login", data={"username": TEST_EMAIL, "password": TEST_PASSWORD})
        assert r.status_code == 429, f"expected account lockout, got {r.status_code}: {r.text}"
        assert "Retry-After" in r.headers, "lockout response must tell the client when to retry"

        print(
            f"account lockout OK — correct password refused once {ACCOUNT_LOCKOUT_THRESHOLD} failures accrue"
        )

        # ── Per-IP lockout ───────────────────────────────────────────────────
        # TEST_EMAIL's ACCOUNT_LOCKOUT_THRESHOLD failed attempts above already
        # count toward this same source IP's total; the blocked 11th attempt
        # does not (blocked attempts aren't logged as login_failed). Spread the
        # remainder across never-before-seen emails so no single one trips its
        # own account lockout before the IP-wide threshold does.
        remaining = IP_LOCKOUT_THRESHOLD - ACCOUNT_LOCKOUT_THRESHOLD
        assert (
            remaining > 0
        ), "IP_LOCKOUT_THRESHOLD must exceed ACCOUNT_LOCKOUT_THRESHOLD for this test to be valid"
        per_email = max(1, remaining // 4)
        sent = 0
        for email in FAKE_EMAILS[:4]:
            for _ in range(per_email):
                r = client.post("/api/auth/login", data={"username": email, "password": "wrong"})
                assert (
                    r.status_code == 401
                ), f"expected 401 while under the IP threshold, got {r.status_code}"
                sent += 1
        while sent < remaining:
            r = client.post(
                "/api/auth/login", data={"username": FAKE_EMAILS[3], "password": "wrong"}
            )
            assert r.status_code == 401
            sent += 1

        # A fifth, completely fresh email from the same source IP: zero prior
        # failures of its own, refused purely on the IP-wide count.
        r = client.post("/api/auth/login", data={"username": FAKE_EMAILS[4], "password": "wrong"})
        assert r.status_code == 429, f"expected IP-wide lockout, got {r.status_code}: {r.text}"

        print(
            f"IP lockout OK — a brand-new email is refused once its source IP accrues {IP_LOCKOUT_THRESHOLD} failures"
        )
    finally:
        cleanup()
