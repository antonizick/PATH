#!/usr/bin/env python3
"""Admin CLI for registration invites (docs/history/DEPLOYMENT_PLAN Phase 1 — closed registration).

Registration is closed by default (ALLOW_OPEN_REGISTRATION=false): new
accounts need a single-use link minted here or from Admin -> Invites in the
UI. Runs as whoever owns the box, so it's trusted the way the rest of the
§6.5 admin-recovery CLI is.

Run: cd backend && .venv/bin/python scripts/manage_invites.py create [--hours N]
     cd backend && .venv/bin/python scripts/manage_invites.py list
"""

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session, select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import engine  # noqa: E402
from app.models import Invite, Role, User, utcnow  # noqa: E402
from app.security import generate_invite_token  # noqa: E402


def _link(token: str) -> str:
    return f"{settings.frontend_origin}/login?token={token}"


def cmd_create(argv: list[str]) -> int:
    hours = settings.invite_token_expire_hours
    if "--hours" in argv:
        hours = int(argv[argv.index("--hours") + 1])

    with Session(engine) as db:
        admin = db.exec(select(User).where(User.role == Role.admin, User.is_active == True)).first()  # noqa: E712
        if admin is None:
            print("No active admin account exists yet — nothing to attribute this invite to.")
            return 1
        admin_email = admin.email

        invite = Invite(
            token=generate_invite_token(),
            created_by_id=admin.id,
            expires_at=utcnow() + timedelta(hours=hours),
        )
        db.add(invite)
        db.commit()
        db.refresh(invite)

    print(f"Invite created (expires in {hours}h, attributed to {admin_email}):")
    print(f"  {_link(invite.token)}")
    return 0


def cmd_list(argv: list[str]) -> int:
    with Session(engine) as db:
        invites = db.exec(select(Invite).order_by(Invite.created_at.desc())).all()
        if not invites:
            print("No invites.")
            return 0
        for inv in invites:
            if inv.used_at is not None:
                state = f"used by user #{inv.used_by_id} at {inv.used_at.isoformat()}"
            elif inv.expires_at < utcnow():
                state = "expired"
            else:
                state = f"pending, expires {inv.expires_at.isoformat()}"
            print(f"  {inv.token}  [{state}]")
    return 0


COMMANDS = {"create": cmd_create, "list": cmd_list}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(f"usage: manage_invites.py [{'|'.join(COMMANDS)}]")
        sys.exit(1)
    sys.exit(COMMANDS[sys.argv[1]](sys.argv[2:]))
