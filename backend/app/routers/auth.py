"""Auth routes: register, login (OAuth2 password flow), current user, password reset."""

from datetime import UTC, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlmodel import Session, select

from ..activity_log import log_activity
from ..config import settings
from ..database import get_session
from ..models import ActivityLog, Invite, Role, User, utcnow
from ..schemas import (
    MFALoginVerify,
    MFASetupInitRequest,
    MFASetupResponse,
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetRequest,
    Token,
    UserRead,
    UserRegister,
)
from ..security import (
    create_access_token,
    create_mfa_secret,
    create_mfa_temporary_token,
    generate_mfa_qr,
    generate_password_reset_token,
    get_current_user,
    hash_password,
    verify_mfa_temporary_token,
    verify_password,
    verify_totp,
)
from ..security_settings import effective_admin_contact, mfa_mandated_for

router = APIRouter(prefix="/api/auth", tags=["auth"])

# ── Login / MFA throttling (Phase 1) ────────────────────────────────────────
# Windowed counts over the existing ActivityLog audit trail rather than a
# second rate-limit store — an in-process counter would be simpler still, but
# would reset on every restart/deploy and hands an attacker a free unlock;
# reusing ActivityLog costs one query and survives restarts for free.
# `# lucent: fixed-window ceiling, not a literal exponential backoff curve —
# a determined attacker can still probe once every LOCKOUT_WINDOW without
# ever crossing the threshold. Upgrade path: escalate the window itself
# per lockout trip if this proves insufficient in practice.`
ACCOUNT_LOCKOUT_THRESHOLD = (
    10  # "ten bad logins lock the account" — docs/history/DEPLOYMENT_PLAN §9 Phase 1 done-when
)
ACCOUNT_LOCKOUT_WINDOW_MINUTES = 15
IP_LOCKOUT_THRESHOLD = 30  # broader net: spraying many accounts from one source
IP_LOCKOUT_WINDOW_MINUTES = 15
MFA_LOCKOUT_THRESHOLD = 10  # guards TOTP brute-force once password auth already succeeded
MFA_LOCKOUT_WINDOW_MINUTES = 15


def _recent_events(
    session: Session,
    action: str,
    *,
    email: str | None = None,
    ip: str | None = None,
    minutes: int,
) -> int:
    cutoff = utcnow() - timedelta(minutes=minutes)
    query = select(ActivityLog).where(
        ActivityLog.action == action, ActivityLog.created_at >= cutoff
    )
    if ip is not None:
        query = query.where(ActivityLog.ip_address == ip)
    rows = session.exec(query).all()
    if email is not None:
        rows = [r for r in rows if r.extra_data.get("email") == email]
    return len(rows)


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(payload: UserRegister, session: Session = Depends(get_session)) -> User:
    email = payload.email.lower()
    existing = session.exec(select(User).where(User.email == email)).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    invite: Invite | None = None
    if not settings.allow_open_registration:
        token = (payload.invite_token or "").strip()
        if not token:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Registration requires an invite"
            )
        invite = session.exec(select(Invite).where(Invite.token == token)).first()
        if invite is None or invite.used_at is not None or invite.expires_at < utcnow():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or expired invite"
            )

    # First user ever becomes admin; everyone else is a standard user. In
    # practice bootstrap_admin() (main.py) always creates the admin before the
    # app serves its first request, so this path is a defensive fallback, not
    # the normal route to an admin account.
    is_first = session.exec(select(User)).first() is None
    user = User(
        email=email,
        hashed_password=hash_password(payload.password),
        display_name=payload.display_name or email.split("@")[0],
        role=Role.admin if is_first else Role.user,
    )
    session.add(user)
    session.flush()  # assign user.id before the invite references it

    if invite is not None:
        invite.used_at = utcnow()
        invite.used_by_id = user.id
        session.add(invite)

    session.commit()
    session.refresh(user)
    return user


@router.post("/login")
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: Session = Depends(get_session),
    request: Request = None,
) -> dict:
    # OAuth2 form uses "username"; we treat it as the email.
    email = form_data.username.lower()
    ip = request.client.host if request else None

    if (
        ip is not None
        and _recent_events(session, "login_failed", ip=ip, minutes=IP_LOCKOUT_WINDOW_MINUTES)
        >= IP_LOCKOUT_THRESHOLD
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed logins from this address. Try again in {IP_LOCKOUT_WINDOW_MINUTES} minutes.",
            headers={"Retry-After": str(IP_LOCKOUT_WINDOW_MINUTES * 60)},
        )
    if (
        _recent_events(session, "login_failed", email=email, minutes=ACCOUNT_LOCKOUT_WINDOW_MINUTES)
        >= ACCOUNT_LOCKOUT_THRESHOLD
    ):
        log_activity(
            session,
            None,
            action="login_blocked",
            description=f"Login blocked for {email} (account locked)",
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts on this account. Try again in {ACCOUNT_LOCKOUT_WINDOW_MINUTES} minutes.",
            headers={"Retry-After": str(ACCOUNT_LOCKOUT_WINDOW_MINUTES * 60)},
        )

    # Distinct failure modes so a deactivated or never-registered account gets
    # denied outright (rather than issuing a token that only fails on the next
    # request) and a message pointing at the configured admin contact — see
    # security_settings.effective_admin_contact. Wrong-password stays a plain
    # generic message. Deliberately not unified with the two account-state
    # cases: PATH is a small single-tenant deployment where the UX win of
    # naming the reason outweighs the (small) account-enumeration cost.
    user = session.exec(select(User).where(User.email == email)).first()
    contact = effective_admin_contact(session)

    if user is None:
        log_activity(
            session,
            None,
            action="login_failed",
            description=f"Login attempt for unregistered email {email}",
            extra_data={"email": email, "reason": "no_account"},
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"No account found for {email}. If you believe this is a mistake, contact {contact}.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        log_activity(
            session,
            user.id,
            action="login_blocked_inactive",
            description=f"Login attempt for inactive account {user.email}",
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This account is inactive. If you believe this is a mistake, contact {contact}.",
        )

    if not verify_password(form_data.password, user.hashed_password):
        log_activity(
            session,
            None,
            action="login_failed",
            description=f"Failed login attempt for {email}",
            extra_data={"email": email},
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # If MFA is enabled, return temporary token for MFA verification
    if user.mfa_enabled:
        temp_token = create_mfa_temporary_token(user.email, user.hashed_password)
        return {
            "mfa_required": True,
            "mfa_setup_required": False,
            "temporary_token": temp_token,
            "access_token": None,
            "token_type": "bearer",
        }

    # MFA mandated (Admin -> Settings) but not yet enabled on this account:
    # guided forced setup before any access token is issued — no other part
    # of the system is reachable until POST /mfa-setup-confirm completes.
    if mfa_mandated_for(session, user):
        temp_token = create_mfa_temporary_token(user.email, user.hashed_password)
        log_activity(
            session,
            user.id,
            action="login_mfa_setup_required",
            description=f"User {user.email} must set up MFA before continuing",
            ip_address=ip,
        )
        return {
            "mfa_required": False,
            "mfa_setup_required": True,
            "temporary_token": temp_token,
            "access_token": None,
            "token_type": "bearer",
        }

    # Log successful login
    log_activity(
        session,
        user.id,
        action="login",
        description=f"User {user.email} logged in",
        ip_address=ip,
    )

    # Otherwise, return access token immediately
    token = create_access_token(subject=user.email, role=user.role.value)
    return {
        "mfa_required": False,
        "mfa_setup_required": False,
        "temporary_token": None,
        "access_token": token,
        "token_type": "bearer",
    }


@router.post("/mfa-verify", response_model=Token)
def mfa_verify(
    payload: MFALoginVerify,
    session: Session = Depends(get_session),
    request: Request = None,
) -> Token:
    """Verify TOTP during login (requires temporary token).

    Reachable only after a correct password, so this guards the 6-digit TOTP
    itself against brute force — a real attack once a password has leaked,
    not merely a symmetric mirror of the password lockout above.
    """
    ip = request.client.host if request else None
    email = verify_mfa_temporary_token(payload.temporary_token)
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired MFA token",
        )

    if (
        _recent_events(session, "mfa_failed", email=email, minutes=MFA_LOCKOUT_WINDOW_MINUTES)
        >= MFA_LOCKOUT_THRESHOLD
    ):
        log_activity(
            session,
            None,
            action="login_blocked",
            description=f"MFA verification blocked for {email} (too many failed codes)",
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed codes. Try again in {MFA_LOCKOUT_WINDOW_MINUTES} minutes.",
            headers={"Retry-After": str(MFA_LOCKOUT_WINDOW_MINUTES * 60)},
        )

    user = session.exec(select(User).where(User.email == email)).first()
    if not user or not user.mfa_enabled or not user.mfa_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA not configured",
        )

    if not verify_totp(user.mfa_secret, payload.code):
        log_activity(
            session,
            user.id,
            action="mfa_failed",
            description=f"Failed MFA code for {user.email}",
            extra_data={"email": email},
            ip_address=ip,
        )
        # There are no backup codes (see schemas.MFAConfirm) — this message is
        # the only place a user who lost their authenticator learns the real
        # recovery route. Safe to name the contact: reaching here required a
        # temp token, i.e. the correct password.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication code. If you have lost your authenticator, "
            f"contact {effective_admin_contact(session)} to have it reset.",
        )

    log_activity(
        session,
        user.id,
        action="login",
        description=f"User {user.email} logged in (MFA)",
        ip_address=ip,
    )
    token = create_access_token(subject=user.email, role=user.role.value)
    return Token(access_token=token)


@router.post("/mfa-setup-init", response_model=MFASetupResponse)
def mfa_setup_init(
    payload: MFASetupInitRequest,
    session: Session = Depends(get_session),
) -> MFASetupResponse:
    """Begin guided forced MFA setup (mfa_setup_required from /login).

    Uses the same temp token as /mfa-verify — issued only after a correct
    password, so this cannot be reached without already proving the account's
    credentials.
    """
    email = verify_mfa_temporary_token(payload.temporary_token)
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session — please sign in again",
        )

    user = session.exec(select(User).where(User.email == email)).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session — please sign in again",
        )
    if user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is already enabled — sign in normally",
        )

    secret = create_mfa_secret()
    user.mfa_secret = secret
    session.add(user)
    session.commit()

    return MFASetupResponse(
        secret=secret, qr_code=generate_mfa_qr(secret, user.email), manual_entry_key=secret
    )


@router.post("/mfa-setup-confirm", response_model=Token)
def mfa_setup_confirm(
    payload: MFALoginVerify,
    session: Session = Depends(get_session),
    request: Request = None,
) -> Token:
    """Complete guided forced MFA setup: verify the code, enable MFA, issue a
    real access token. Same brute-force guard as /mfa-verify."""
    ip = request.client.host if request else None
    email = verify_mfa_temporary_token(payload.temporary_token)
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session — please sign in again",
        )

    if (
        _recent_events(session, "mfa_failed", email=email, minutes=MFA_LOCKOUT_WINDOW_MINUTES)
        >= MFA_LOCKOUT_THRESHOLD
    ):
        log_activity(
            session,
            None,
            action="login_blocked",
            description=f"MFA setup blocked for {email} (too many failed codes)",
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed codes. Try again in {MFA_LOCKOUT_WINDOW_MINUTES} minutes.",
            headers={"Retry-After": str(MFA_LOCKOUT_WINDOW_MINUTES * 60)},
        )

    user = session.exec(select(User).where(User.email == email)).first()
    if not user or not user.is_active or user.mfa_enabled or not user.mfa_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No MFA setup in progress — start again from the sign-in page",
        )

    if not verify_totp(user.mfa_secret, payload.code):
        log_activity(
            session,
            user.id,
            action="mfa_failed",
            description=f"Failed MFA setup code for {user.email}",
            extra_data={"email": email},
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication code"
        )

    user.mfa_enabled = True
    session.add(user)
    session.commit()

    log_activity(
        session,
        user.id,
        action="login",
        description=f"User {user.email} logged in (MFA setup completed)",
        ip_address=ip,
    )
    token = create_access_token(subject=user.email, role=user.role.value)
    return Token(access_token=token)


@router.get("/me", response_model=UserRead)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.post("/password-reset-request")
def request_password_reset(
    payload: PasswordResetRequest,
    session: Session = Depends(get_session),
) -> dict:
    """Request a password reset token (sent via email in production)."""
    user = session.exec(select(User).where(User.email == payload.email.lower())).first()
    if not user:
        # Security: don't reveal whether email exists
        return {"message": "If that email exists, a reset link has been sent"}

    token = generate_password_reset_token()
    user.password_reset_token = token
    user.password_reset_expires_at = utcnow() + timedelta(hours=24)
    session.add(user)
    session.commit()

    # Phase 1: email integration. For now, log the token.
    print(f"Password reset for {user.email}: {token}")

    return {"message": "If that email exists, a reset link has been sent"}


@router.post("/password-reset-confirm")
def confirm_password_reset(
    payload: PasswordResetConfirm,
    session: Session = Depends(get_session),
) -> dict:
    """Complete password reset with token."""
    user = session.exec(select(User).where(User.password_reset_token == payload.token)).first()

    if not user or not user.password_reset_expires_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token",
        )

    expires = user.password_reset_expires_at
    if expires.tzinfo is not None:  # column was migrated to timestamptz on older DBs
        expires = expires.astimezone(UTC).replace(tzinfo=None)
    if utcnow() > expires:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset token expired",
        )

    user.hashed_password = hash_password(payload.new_password)
    user.password_reset_token = None
    user.password_reset_expires_at = None
    session.add(user)
    session.commit()

    return {"message": "Password reset successfully"}


@router.post("/change-password")
def change_password(
    payload: PasswordChange,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    """Authenticated user changes their own password."""
    if not verify_password(payload.current_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect",
        )

    user.hashed_password = hash_password(payload.new_password)
    session.add(user)
    session.commit()

    return {"message": "Password changed successfully"}
