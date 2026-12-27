"""Runnable check: admin recovery CLI (docs/history/DEPLOYMENT_PLAN §6.5 / Phase 1 next-action).

manage_users.py is the only way an owner recovers their own PATH when the web
UI is unreachable (lost authenticator, forgotten password, no SMTP in v1) —
so each command has to actually work, not just look plausible. Each is
attacked/verified independently against the real login endpoint:

  reset-password  wrong token refused, correct token works exactly once,
                   an expired token is refused
  clear-mfa        flips the account back to password-only login
  disable          login refused for a disabled account
  delete           requires the typed email to match (wrong confirmation is a
                   no-op), then deactivates + revokes MFA + any pending
                   reset token

Runs against the ASGI app in-process and the real DB, in rows it creates and
removes.

Run: cd backend && .venv/bin/python tests/checks/test_admin_recovery.py
"""

import sys
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ActivityLog, Role, SecuritySettings, User, utcnow  # noqa: E402
from app.security import create_mfa_secret, hash_password  # noqa: E402

import manage_users  # noqa: E402

client = TestClient(app)

RESET_EMAIL = "__recovery_reset@test.local"
DELETE_EMAIL = "__recovery_delete@test.local"
PASSWORD = "correct-horse-battery-staple"
created_emails = [RESET_EMAIL, DELETE_EMAIL]

with Session(engine) as db:
    # Force MFA enforcement off so a cleared/absent MFA account gets a plain
    # access token on login rather than mfa_setup_required — this test is
    # about the recovery CLI, not the enforcement policy.
    sec = db.exec(select(SecuritySettings)).first()
    had_sec_row = sec is not None
    original_enforce_all = sec.mfa_enforce_all if sec else False
    original_enforce_admin = sec.mfa_enforce_admin if sec else False
    if sec is None:
        sec = SecuritySettings()
    sec.mfa_enforce_all = False
    sec.mfa_enforce_admin = False
    db.add(sec)
    db.commit()

    reset_user = User(
        email=RESET_EMAIL,
        hashed_password=hash_password(PASSWORD),
        display_name="Reset Victim",
        role=Role.user,
        mfa_enabled=True,
        mfa_secret=create_mfa_secret(),
    )
    delete_user = User(
        email=DELETE_EMAIL,
        hashed_password=hash_password(PASSWORD),
        display_name="Delete Victim",
        role=Role.user,
        mfa_enabled=True,
        mfa_secret=create_mfa_secret(),
    )
    db.add(reset_user)
    db.add(delete_user)
    db.commit()
    db.refresh(reset_user)
    db.refresh(delete_user)

    def cleanup():
        for email in created_emails:
            u = db.exec(select(User).where(User.email == email)).first()
            if u:
                for log in db.exec(select(ActivityLog).where(ActivityLog.user_id == u.id)).all():
                    db.delete(log)
                db.delete(u)
        db.commit()
        if had_sec_row:
            row = db.exec(select(SecuritySettings)).first()
            row.mfa_enforce_all = original_enforce_all
            row.mfa_enforce_admin = original_enforce_admin
            db.add(row)
            db.commit()

    try:
        # ── reset-password: wrong token refused ─────────────────────────────
        r = client.post(
            "/api/auth/password-reset-confirm",
            json={"token": "not-a-real-token", "new_password": "irrelevant1"},
        )
        assert r.status_code == 400, f"garbage reset token should be refused, got {r.status_code}"

        # ── reset-password: CLI mints a working, single-use token ──────────
        rc = manage_users.cmd_reset_password([RESET_EMAIL])
        assert rc == 0, "reset-password command should succeed for a real user"
        db.refresh(reset_user)
        token = reset_user.password_reset_token
        assert token, "reset-password must write a token onto the user row"
        assert reset_user.password_reset_expires_at is not None

        new_password = "new-recovery-password-1"
        r = client.post(
            "/api/auth/password-reset-confirm", json={"token": token, "new_password": new_password}
        )
        assert (
            r.status_code == 200
        ), f"valid reset token should succeed, got {r.status_code}: {r.text}"
        db.refresh(reset_user)
        assert (
            reset_user.password_reset_token is None
        ), "token must be cleared after use (single-use)"

        # reusing the same (now-cleared) token must fail
        r = client.post(
            "/api/auth/password-reset-confirm",
            json={"token": token, "new_password": "second-attempt-1"},
        )
        assert r.status_code == 400, "a reused reset token must be refused"

        # an expired token must be refused even before use
        rc = manage_users.cmd_reset_password([RESET_EMAIL])
        assert rc == 0
        db.refresh(reset_user)
        reset_user.password_reset_expires_at = utcnow() - timedelta(minutes=1)
        db.add(reset_user)
        db.commit()
        db.refresh(reset_user)
        r = client.post(
            "/api/auth/password-reset-confirm",
            json={"token": reset_user.password_reset_token, "new_password": "third-attempt-1"},
        )
        assert r.status_code == 400, "an expired reset token must be refused"

        # ── clear-mfa: account goes back to password-only login ────────────
        assert reset_user.mfa_enabled is True
        rc = manage_users.cmd_clear_mfa([RESET_EMAIL])
        assert rc == 0
        db.refresh(reset_user)
        assert reset_user.mfa_enabled is False and reset_user.mfa_secret is None

        r = client.post("/api/auth/login", data={"username": RESET_EMAIL, "password": new_password})
        assert (
            r.status_code == 200
        ), f"login after clear-mfa should succeed, got {r.status_code}: {r.text}"
        body = r.json()
        assert body[
            "access_token"
        ], "cleared-MFA login must return a real access token, not another MFA step"
        assert body["mfa_required"] is False and body["mfa_setup_required"] is False

        # ── disable: login refused while disabled ───────────────────────────
        rc = manage_users.cmd_disable([RESET_EMAIL])
        assert rc == 0
        db.refresh(reset_user)
        assert reset_user.is_active is False

        r = client.post("/api/auth/login", data={"username": RESET_EMAIL, "password": new_password})
        assert (
            r.status_code == 403
        ), f"login for a disabled account must be refused, got {r.status_code}"

        # ── delete: wrong confirmation is a no-op ───────────────────────────
        with patch("builtins.input", return_value="not-the-right-email"):
            rc = manage_users.cmd_delete([DELETE_EMAIL])
        assert rc == 1, "mismatched delete confirmation must abort"
        db.refresh(delete_user)
        assert delete_user.is_active is True, "a rejected confirmation must not touch the account"
        assert delete_user.mfa_enabled is True

        # ── delete: correct confirmation deactivates + revokes MFA ─────────
        with patch("builtins.input", return_value=DELETE_EMAIL):
            rc = manage_users.cmd_delete([DELETE_EMAIL])
        assert rc == 0
        db.refresh(delete_user)
        assert delete_user.is_active is False
        assert delete_user.mfa_enabled is False and delete_user.mfa_secret is None
        assert delete_user.password_reset_token is None

        r = client.post("/api/auth/login", data={"username": DELETE_EMAIL, "password": PASSWORD})
        assert r.status_code == 403, "login for a deleted (deactivated) account must be refused"

        print(
            "OK — reset-password (wrong/expired/reused all refused, valid works once), "
            "clear-mfa, disable and delete all verified against the real login endpoint."
        )
    finally:
        cleanup()
