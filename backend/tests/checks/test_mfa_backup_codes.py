"""Runnable check: the MFA API does not claim a recovery capability it lacks.

docs/history/DEPLOYMENT_PLAN Phase 1 / §6.1 "MFA backup codes". `POST /api/users/me/mfa/verify`
used to return `backup_codes: []` — an empty list where a client expects recovery
codes. The decision taken (see schemas.MFAConfirm) was to remove the field rather
than implement self-service codes, because PATH's v1 recovery model is
administrative (§12 decision 5, §6.5).

That decision is only defensible if two things are true, so both are asserted
here against the real running app, independently:

  1. The claim is gone — `backup_codes` appears nowhere in the response body,
     the response model, or the generated OpenAPI schema (so it cannot be
     silently reintroduced by a response_model change).
  2. The replacement route is real AND discoverable — a user who fails MFA
     because they lost their authenticator is told, at that moment, who resets
     it; and `./manage.sh user clear-mfa` actually restores password-only login.

MFA is enabled here through the real endpoints with a real TOTP code, not by
setting flags on the row, so the assertion covers the wiring an API client sees.

Run: cd backend && .venv/bin/python tests/checks/test_mfa_backup_codes.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import pyotp  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ActivityLog, Role, SecuritySettings, User  # noqa: E402
from app.schemas import MFAConfirm  # noqa: E402
from app.security import hash_password  # noqa: E402

import manage_users  # noqa: E402

client = TestClient(app)

EMAIL = "__mfa_backup_codes@test.local"
PASSWORD = "correct-horse-battery-staple"
CONTACT = "__owner@test.local"

# ── 1. The field is gone from the contract itself ────────────────────────────
# Cheapest layer, and the one that fails first if someone re-adds the stub.
assert "backup_codes" not in MFAConfirm.model_fields, (
    "MFAConfirm must not declare backup_codes — the API would be promising "
    "recovery data it never generates. See its docstring for the decision."
)

# Layer 2: what an API client reads. Checked on the endpoint's own published
# response schema rather than the component name, so dropping/renaming the
# response model degrades to layer 3 (the live body) instead of a KeyError here.
spec = app.openapi()
content = (
    spec["paths"]["/api/users/me/mfa/verify"]["post"]["responses"]["200"]
    .get("content", {})
    .get("application/json", {})
    .get("schema", {})
)
ref = content.get("$ref", "").rsplit("/", 1)[-1]
published = spec["components"]["schemas"].get(ref, content)
assert "backup_codes" not in published.get(
    "properties", {}
), f"backup_codes leaked back into the published OpenAPI schema: {published}"

with Session(engine) as db:
    sec = db.exec(select(SecuritySettings)).first()
    had_sec_row = sec is not None
    original = (
        (sec.mfa_enforce_all, sec.mfa_enforce_admin, sec.admin_contact_email)
        if sec
        else (False, False, "")
    )
    if sec is None:
        sec = SecuritySettings()
    # Enforcement off: this check is about backup codes, not the enforcement
    # policy, and a mandated account gets mfa_setup_required instead of a token.
    sec.mfa_enforce_all = False
    sec.mfa_enforce_admin = False
    sec.admin_contact_email = CONTACT
    db.add(sec)
    db.commit()

    def drop_test_user():
        u = db.exec(select(User).where(User.email == EMAIL)).first()
        if u:
            for log in db.exec(select(ActivityLog).where(ActivityLog.user_id == u.id)).all():
                db.delete(log)
            db.delete(u)
        db.commit()

    drop_test_user()  # a previous run killed mid-flight would otherwise poison this one
    user = User(
        email=EMAIL,
        hashed_password=hash_password(PASSWORD),
        display_name="Backup Code Victim",
        role=Role.user,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    def cleanup():
        drop_test_user()
        if had_sec_row:
            row = db.exec(select(SecuritySettings)).first()
            row.mfa_enforce_all, row.mfa_enforce_admin, row.admin_contact_email = original
            db.add(row)
            db.commit()

    try:
        # ── enable MFA through the real endpoints, with a real TOTP code ────
        r = client.post("/api/auth/login", data={"username": EMAIL, "password": PASSWORD})
        assert r.status_code == 200, f"initial login failed: {r.status_code} {r.text}"
        token = r.json()["access_token"]
        auth = {"Authorization": f"Bearer {token}"}

        r = client.post("/api/users/me/mfa/setup", headers=auth, json={})
        assert r.status_code == 200, f"mfa setup failed: {r.status_code} {r.text}"
        secret = r.json()["secret"]

        r = client.post(
            "/api/users/me/mfa/verify", headers=auth, json={"code": pyotp.TOTP(secret).now()}
        )
        assert r.status_code == 200, f"mfa verify failed: {r.status_code} {r.text}"
        body = r.json()

        # ── 1b. …and gone from the live response an API client actually sees ─
        assert body == {"success": True}, (
            f"mfa/verify must return exactly success — got {body}. An empty "
            "backup_codes list is worse than no field: a client that trusts it "
            "leaves the user unrecoverable when they lose their authenticator."
        )

        db.refresh(user)
        assert user.mfa_enabled is True, "MFA should now be on for real"

        # ── 2a. The wall a locked-out user hits names the recovery route ────
        r = client.post("/api/auth/login", data={"username": EMAIL, "password": PASSWORD})
        assert r.status_code == 200 and r.json()["mfa_required"] is True
        temp = r.json()["temporary_token"]

        r = client.post("/api/auth/mfa-verify", json={"temporary_token": temp, "code": "000000"})
        assert r.status_code == 401, f"a wrong TOTP code must be refused, got {r.status_code}"
        detail = r.json()["detail"]
        assert "authenticator" in detail and CONTACT in detail, (
            "with no backup codes, the failed-MFA message is the only place a "
            f"locked-out user learns who can reset them — got: {detail!r}"
        )

        # ── 2b. …and that route actually works ──────────────────────────────
        rc = manage_users.cmd_clear_mfa([EMAIL])
        assert rc == 0, "clear-mfa should succeed for a real user"
        db.refresh(user)
        assert user.mfa_enabled is False and user.mfa_secret is None

        r = client.post("/api/auth/login", data={"username": EMAIL, "password": PASSWORD})
        assert r.status_code == 200, f"login after clear-mfa failed: {r.status_code} {r.text}"
        assert (
            r.json()["access_token"] and r.json()["mfa_required"] is False
        ), "the documented recovery route must return a real session, not another MFA step"

        print(
            "OK — backup_codes absent from model, OpenAPI schema and the live "
            "mfa/verify response; failed-MFA message names the admin contact; "
            "clear-mfa restores password-only login."
        )
    finally:
        cleanup()
