"""Runnable check: per-user, per-category weekly AI budgets (docs/history/DEPLOYMENT_PLAN Phase 1).

Exercises app.security.require_budget("test") directly (deterministic, no
network) for the exhaustion/reset/admin-exemption/system-default-inheritance
logic, then proves the real wiring on a live endpoint: a budget-exhausted
user hitting POST /api/tests/generate/async gets 429 before any background
job is ever created — the whole point of enforcing this as a FastAPI
dependency rather than inside the job worker.

Run: cd backend && .venv/bin/python tests/checks/test_ai_budget.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.budgets import get_or_create_defaults  # noqa: E402
from app.database import engine  # noqa: E402
from app.jobs import jobs as job_store  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Role, User, utcnow  # noqa: E402
from app.security import get_current_user, hash_password, require_budget  # noqa: E402

client = TestClient(app)
TEST_EMAIL = "__budget_user@test.local"
check_test = require_budget("test")

with Session(engine) as db:
    user = User(
        email=TEST_EMAIL,
        hashed_password=hash_password("x"),
        display_name="Budget Test",
        role=Role.user,
        ai_test_generations_limit=2,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    def cleanup():
        db.delete(user)
        db.commit()

    try:
        # ── Direct unit checks on require_budget("test") ─────────────────────
        u = check_test(user, db)
        assert u.ai_test_generations_used == 1, u.ai_test_generations_used
        u = check_test(user, db)
        assert u.ai_test_generations_used == 2, u.ai_test_generations_used

        # Budget of 2 now exhausted — the 3rd call must be refused.
        try:
            check_test(user, db)
            assert False, "3rd call must have raised"
        except HTTPException as exc:
            assert exc.status_code == 429, exc.status_code

        # A new UTC week resets every category's counter, not just the one
        # that triggered the reset — they share one ai_budget_week marker.
        user.ai_budget_week = "2000-W01"  # force a stale week
        user.ai_professor_turns_used = 42
        u = check_test(user, db)
        assert (
            u.ai_test_generations_used == 1
        ), "week rollover must reset the counter, not accumulate"
        assert (
            u.ai_professor_turns_used == 0
        ), "week rollover must reset every category, not just the hit one"

        # 0 = unlimited.
        user.ai_test_generations_limit = 0
        user.ai_test_generations_used = 999
        u = check_test(user, db)  # must not raise regardless of count
        assert u is user

        # Admins are exempt outright — never even touches the counter.
        admin = User(
            email="__budget_admin@test.local",
            hashed_password=hash_password("x"),
            display_name="Admin",
            role=Role.admin,
            ai_test_generations_limit=1,
            ai_test_generations_used=5,
        )
        a = check_test(admin, db)
        assert a.ai_test_generations_used == 5, "admin path must not increment or reset the counter"

        print(
            "require_budget('test') unit checks passed: exhaustion blocks, week rollover resets "
            "every category together, 0 = unlimited, admins exempt"
        )

        # No override (None) falls back to the admin-configured system default
        # (BudgetDefaults, Admin -> Budget Defaults tab) rather than blocking outright.
        defaults = get_or_create_defaults(db)
        original_default = defaults.ai_test_generations_limit_default
        try:
            defaults.ai_test_generations_limit_default = 1
            db.add(defaults)
            db.commit()

            user.ai_test_generations_limit = None  # no override -> inherit the system default
            user.ai_test_generations_used = 0
            u = check_test(user, db)
            assert u.ai_test_generations_used == 1, u.ai_test_generations_used
            try:
                check_test(user, db)
                assert False, "2nd call must have raised once the inherited default (1) is hit"
            except HTTPException as exc:
                assert exc.status_code == 429, exc.status_code
        finally:
            defaults.ai_test_generations_limit_default = original_default
            db.add(defaults)
            db.commit()

        print(
            "no-override check passed: None inherits the live BudgetDefaults value "
            "(system default restored after the test)"
        )

        # ── Real wiring: a budget-exhausted user is blocked before any job is queued ──
        year, week, _ = utcnow().date().isocalendar()
        user.ai_test_generations_limit = 1
        user.ai_test_generations_used = 1  # already at the cap
        user.ai_budget_week = f"{year}-W{week:02d}"
        db.add(user)
        db.commit()

        jobs_before = len(job_store._jobs)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            r = client.post("/api/tests/generate/async", json={"topic": "x"})
        finally:
            app.dependency_overrides.pop(get_current_user, None)

        assert (
            r.status_code == 429
        ), f"expected 429 from the real endpoint, got {r.status_code}: {r.text}"
        assert (
            len(job_store._jobs) == jobs_before
        ), "a rejected request must never create a background job"

        print(
            "wiring check passed: POST /api/tests/generate/async refuses a budget-exhausted "
            "user before queuing any work"
        )
    finally:
        cleanup()
