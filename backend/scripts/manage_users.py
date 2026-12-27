#!/usr/bin/env python3
"""Admin recovery CLI for user accounts (docs/history/DEPLOYMENT_PLAN §6.5 / Phase 1).

Root-shell-trusted, same as manage_invites.py: with no SMTP in v1, this is
how an owner recovers their own PATH without ever being permanently locked
out — a lost authenticator or a forgotten password should never require
touching the database by hand.

Run: cd backend && .venv/bin/python scripts/manage_users.py <command> [args]
     reset-password <email>   prints a one-time reset link, expires in 1h
     clear-mfa <email>        disables MFA so the owner can sign in and re-enroll
     list                     id / email / role / active / mfa, one line each
     disable <email>          deactivate the account (reversible via the Admin UI)
     change-email <old> <new> correct a login's address: normalised, must be unused;
                               ends that person's sessions (sign-in tokens carry
                               the email), keeps everything else (ADR-0040)
     create-admin <email>     create an administrator; the password is read from
                               stdin (first line), never from the command line.
                               An existing admin with that email is left as it is.
     delete <email>           deactivate + revoke MFA and any pending reset token;
                               this app has no hard user-delete (FK-heavy: curricula,
                               activity logs, decks), so "delete" is the stronger of
                               two soft states, not row removal. Asks for confirmation.
"""

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.activity_log import log_activity  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import engine  # noqa: E402
from app.models import Role, User, utcnow  # noqa: E402
from app.security import (  # noqa: E402
    generate_password_reset_token,
    hash_password,
    normalise_email,
)

RESET_TOKEN_HOURS = 1


def _find(db: Session, email: str) -> User | None:
    return db.exec(select(User).where(User.email == email.lower())).first()


def cmd_reset_password(argv: list[str]) -> int:
    if not argv:
        print("usage: manage_users.py reset-password <email>")
        return 1
    with Session(engine) as db:
        user = _find(db, argv[0])
        if user is None:
            print(f"No user with email {argv[0]}")
            return 1

        email = user.email
        token = generate_password_reset_token()
        user.password_reset_token = token
        user.password_reset_expires_at = utcnow() + timedelta(hours=RESET_TOKEN_HOURS)
        db.add(user)
        db.commit()

    link = f"{settings.frontend_origin}/reset-password?token={token}"
    print(f"Password reset link for {email} (expires in {RESET_TOKEN_HOURS}h):")
    print(f"  {link}")
    return 0


def cmd_clear_mfa(argv: list[str]) -> int:
    if not argv:
        print("usage: manage_users.py clear-mfa <email>")
        return 1
    with Session(engine) as db:
        user = _find(db, argv[0])
        if user is None:
            print(f"No user with email {argv[0]}")
            return 1
        if not user.mfa_enabled:
            print(f"{user.email} does not have MFA enabled — nothing to clear.")
            return 0
        email = user.email

        user.mfa_enabled = False
        user.mfa_secret = None
        user.updated_at = utcnow()
        db.add(user)
        db.commit()

    print(f"MFA cleared for {email}. They can sign in with just their password and re-enroll.")
    return 0


def cmd_list(argv: list[str]) -> int:
    with Session(engine) as db:
        users = db.exec(select(User).order_by(User.id)).all()
        if not users:
            print("No users.")
            return 0
        for u in users:
            state = "active" if u.is_active else "disabled"
            mfa = "mfa" if u.mfa_enabled else "no-mfa"
            print(f"  #{u.id}  {u.email}  [{u.role.value}, {state}, {mfa}]")
    return 0


def cmd_disable(argv: list[str]) -> int:
    if not argv:
        print("usage: manage_users.py disable <email>")
        return 1
    with Session(engine) as db:
        user = _find(db, argv[0])
        if user is None:
            print(f"No user with email {argv[0]}")
            return 1
        email = user.email
        user.is_active = False
        user.updated_at = utcnow()
        db.add(user)
        db.commit()

    print(f"{email} disabled. Re-enable from Admin → Users any time.")
    return 0


def cmd_delete(argv: list[str]) -> int:
    if not argv:
        print("usage: manage_users.py delete <email>")
        return 1
    email = argv[0]
    confirm = input(f"Type the email address to confirm deleting {email}: ")
    if confirm.strip().lower() != email.strip().lower():
        print("Confirmation did not match — aborted.")
        return 1

    with Session(engine) as db:
        user = _find(db, email)
        if user is None:
            print(f"No user with email {email}")
            return 1
        found_email = user.email
        user.is_active = False
        user.mfa_enabled = False
        user.mfa_secret = None
        user.password_reset_token = None
        user.password_reset_expires_at = None
        user.updated_at = utcnow()
        db.add(user)
        db.commit()

    print(f"{found_email} deleted (deactivated and locked out; no data was removed).")
    return 0


def cmd_change_email(argv: list[str]) -> int:
    """Same rules as Admin → Users ✎ (PUT /api/admin/users/{id}/email)."""
    if len(argv) != 2:
        print("usage: manage_users.py change-email <old-email> <new-email>")
        return 1
    try:
        new = normalise_email(argv[1])
    except ValueError as e:
        print(f"Refused: {e}")
        return 1
    with Session(engine) as db:
        user = _find(db, argv[0].strip())
        if user is None:
            print(f"No user with email {argv[0]}")
            return 1
        old = user.email
        if new == old:
            print(f"{old} already has that address; nothing changed.")
            return 0
        other = db.exec(select(User).where(func.lower(User.email) == new)).first()
        if other is not None and other.id != user.id:
            print(f"Refused: {new} is already used by another account (#{other.id}).")
            return 1
        user.email = new
        user.updated_at = utcnow()
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            print(f"Refused: {new} is already used by another account.")
            return 1
        log_activity(
            db,
            None,
            action="update_user_email",
            resource_type="user",
            resource_id=user.id,
            description=f"CLI (manage.sh user change-email) changed the email of user "
            f"#{user.id} from {old} to {new}",
            extra_data={"old_email": old, "new_email": new, "by": "cli"},
        )
    print(f"Changed {old} → {new}. They are signed out everywhere; sign in with {new}.")
    print("Courses, progress, password and MFA are unchanged.")
    return 0


MIN_ADMIN_PASSWORD = 12  # the installer's Q3 rule enforces more (install/lib/questions.sh)


def cmd_create_admin(argv: list[str]) -> int:
    """Used by install.sh's admin step (Phase 09). Exit 0 = the admin exists."""
    if len(argv) != 1 or "@" not in argv[0]:
        print("usage: manage_users.py create-admin <email>   (password on stdin)")
        return 1
    email = argv[0].strip().lower()
    with Session(engine) as db:
        user = _find(db, email)
        if user is not None:
            if user.role == Role.admin and user.is_active:
                print(f"{email} is already an administrator; password unchanged.")
                return 0
            print(f"{email} exists but is not an active administrator; not changed.")
            return 1
        password = sys.stdin.readline().rstrip("\n")
        if len(password) < MIN_ADMIN_PASSWORD:
            print(f"Refused: the password must have at least {MIN_ADMIN_PASSWORD} characters.")
            return 1
        db.add(
            User(
                email=email,
                hashed_password=hash_password(password),
                display_name="Administrator",
                role=Role.admin,
            )
        )
        db.commit()
    print(f"Created administrator {email}.")
    return 0


COMMANDS = {
    "create-admin": cmd_create_admin,
    "change-email": cmd_change_email,
    "reset-password": cmd_reset_password,
    "clear-mfa": cmd_clear_mfa,
    "list": cmd_list,
    "disable": cmd_disable,
    "delete": cmd_delete,
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(f"usage: manage_users.py [{'|'.join(COMMANDS)}]")
        sys.exit(1)
    sys.exit(COMMANDS[sys.argv[1]](sys.argv[2:]))
