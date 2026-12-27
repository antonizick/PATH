"""Runnable check: closed registration (docs/history/DEPLOYMENT_PLAN Phase 1, next-action item).

With ALLOW_OPEN_REGISTRATION=false (the default), /api/auth/register must
refuse anyone without a valid, unused, unexpired, admin-minted invite token.
Each defensive layer is attacked independently: no token, a garbage token, an
expired token, and reusing an already-consumed token. Then the legitimate path
(a fresh admin-minted invite) is proven to work exactly once.

Runs against the ASGI app in-process and the real DB, in rows it creates and
removes.

Run: cd backend && .venv/bin/python tests/checks/test_invite_registration.py
"""

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ActivityLog, Invite, Role, User, utcnow  # noqa: E402
from app.security import generate_invite_token, hash_password  # noqa: E402
from app.security import require_admin  # noqa: E402

client = TestClient(app)
created_emails = ["__invite_a@test.local", "__invite_b@test.local", "__invite_c@test.local"]

original_flag = settings.allow_open_registration
settings.allow_open_registration = False  # exercise the closed default regardless of local .env

with Session(engine) as db:
    admin = User(
        email="__invite_admin@test.local",
        hashed_password=hash_password("x"),
        display_name="Invite Admin",
        role=Role.admin,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)

    def cleanup():
        for inv in db.exec(select(Invite).where(Invite.created_by_id == admin.id)).all():
            db.delete(inv)
        db.commit()
        for email in created_emails + [admin.email]:
            u = db.exec(select(User).where(User.email == email)).first()
            if u:
                for log in db.exec(select(ActivityLog).where(ActivityLog.user_id == u.id)).all():
                    db.delete(log)
                db.delete(u)
        db.commit()

    try:
        # ── Layer 1: no token at all ─────────────────────────────────────────
        r = client.post(
            "/api/auth/register",
            json={
                "email": created_emails[0],
                "password": "hunter22",
            },
        )
        assert r.status_code == 403, f"missing token must be refused, got {r.status_code}: {r.text}"

        # ── Layer 2: garbage token ───────────────────────────────────────────
        r = client.post(
            "/api/auth/register",
            json={
                "email": created_emails[0],
                "password": "hunter22",
                "invite_token": "not-a-real-token",
            },
        )
        assert r.status_code == 403, f"garbage token must be refused, got {r.status_code}: {r.text}"

        # ── Layer 3: expired token ───────────────────────────────────────────
        expired = Invite(
            token=generate_invite_token(),
            created_by_id=admin.id,
            expires_at=utcnow() - timedelta(hours=1),
        )
        db.add(expired)
        db.commit()
        r = client.post(
            "/api/auth/register",
            json={
                "email": created_emails[0],
                "password": "hunter22",
                "invite_token": expired.token,
            },
        )
        assert r.status_code == 403, f"expired token must be refused, got {r.status_code}: {r.text}"
        assert (
            db.exec(select(User).where(User.email == created_emails[0])).first() is None
        ), "expired-token registration must not have created an account"

        # ── Legitimate path: a fresh, valid invite works exactly once ───────
        valid = Invite(
            token=generate_invite_token(),
            created_by_id=admin.id,
            expires_at=utcnow() + timedelta(hours=1),
        )
        db.add(valid)
        db.commit()
        r = client.post(
            "/api/auth/register",
            json={
                "email": created_emails[1],
                "password": "hunter22",
                "invite_token": valid.token,
            },
        )
        assert r.status_code == 201, f"valid invite must succeed, got {r.status_code}: {r.text}"
        new_user = r.json()
        assert new_user["email"] == created_emails[1]
        assert new_user["role"] == "user"  # not the first user in this DB -> not auto-admin

        db.refresh(valid)
        assert valid.used_at is not None, "invite must be marked used"
        assert valid.used_by_id == new_user["id"]

        # ── Layer 4: single-use — the same token must not work twice ────────
        r = client.post(
            "/api/auth/register",
            json={
                "email": created_emails[2],
                "password": "hunter22",
                "invite_token": valid.token,
            },
        )
        assert r.status_code == 403, f"reused invite must be refused, got {r.status_code}: {r.text}"
        assert (
            db.exec(select(User).where(User.email == created_emails[2])).first() is None
        ), "reused-token registration must not have created a second account"

        # ── Admin surface: POST /api/admin/invites actually mints a usable one ─
        app.dependency_overrides[require_admin] = lambda: admin
        try:
            r = client.post("/api/admin/invites", json={})
            assert r.status_code == 201, r.text
            minted = r.json()
            assert minted["status"] == "pending"
            assert minted["created_by_email"] == admin.email

            r2 = client.get("/api/admin/invites")
            assert r2.status_code == 200
            assert any(i["token"] == minted["token"] for i in r2.json())
        finally:
            app.dependency_overrides.pop(require_admin, None)

        r = client.post(
            "/api/auth/register",
            json={
                "email": created_emails[2],
                "password": "hunter22",
                "invite_token": minted["token"],
            },
        )
        assert r.status_code == 201, f"admin-minted invite must work, got {r.status_code}: {r.text}"

        # ── Open-registration flag genuinely reopens signup ──────────────────
        settings.allow_open_registration = True
        r = client.post(
            "/api/auth/register", json={"email": "__invite_open@test.local", "password": "hunter22"}
        )
        assert r.status_code == 201, "ALLOW_OPEN_REGISTRATION=true must not require a token"
        db.delete(db.exec(select(User).where(User.email == "__invite_open@test.local")).first())
        db.commit()

        print(
            "invite-registration checks passed: missing/garbage/expired/reused tokens all "
            "blocked independently; a fresh admin-minted invite works exactly once"
        )
    finally:
        settings.allow_open_registration = original_flag
        cleanup()
