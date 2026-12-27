"""Authentication & authorization: password hashing, JWT, RBAC dependencies."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Optional

import pyotp
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from fastapi.security.utils import get_authorization_scheme_param
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlmodel import Session, select
from starlette.requests import Request

from .budgets import effective_budget_limit
from .config import settings
from .database import engine, get_session
from .models import Role, User, utcnow

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def normalise_email(raw: str) -> str:
    """The one place an email address is cleaned up before it is stored or compared.

    Strips, lowercases and sanity-checks the shape (ADR-0040). Login looks
    accounts up by the lowercased address, so an address stored any other way
    could never sign in. Local-first: reserved TLDs such as admin@path.local
    are fine; only the shape is checked. Raises ValueError with a plain message.
    """
    email = (raw or "").strip().lower()
    local, at, domain = email.partition("@")
    if (
        not at
        or not local
        or "@" in domain
        or "." not in domain
        or domain.startswith(".")
        or domain.endswith(".")
        or len(email) > 254
        or any(c.isspace() or not c.isprintable() for c in email)
    ):
        raise ValueError("Enter a valid email address, like name@example.com")
    return email


def create_access_token(subject: str, role: str) -> str:
    expire = datetime.now(UTC) + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {"sub": subject, "role": role, "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


_credentials_error = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: Session = Depends(get_session),
) -> User:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        email: Optional[str] = payload.get("sub")
        if email is None:
            raise _credentials_error
    except JWTError:
        raise _credentials_error

    user = session.exec(select(User).where(User.email == email)).first()
    if user is None or not user.is_active:
        raise _credentials_error
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != Role.admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return user


# category -> used column. The matching limit (an admin override, or the
# system default when unset) is resolved live via budgets.effective_budget_limit.
# Every metered endpoint is tagged with exactly one category via
# require_budget(category) below.
_USED_FIELDS: dict[str, str] = {
    "curriculum": "ai_curriculum_builds_used",
    "slideshow": "ai_slideshow_builds_used",
    "video": "ai_video_builds_used",
    "test": "ai_test_generations_used",
    "professor": "ai_professor_turns_used",
}


def _current_iso_week() -> str:
    year, week, _ = utcnow().date().isocalendar()
    return f"{year}-W{week:02d}"


def require_budget(category: str):
    """Dependency factory: like get_current_user, but also enforces one
    per-user weekly AI-cost budget, keyed by `category`.

    Swapped in for get_current_user on every endpoint that triggers a
    Bedrock/Ollama call — a public PATH is a metered AI endpoint, and this is
    what stops one compromised or careless account running up the owner's
    bill (docs/history/DEPLOYMENT_PLAN §6.6 / Phase 1). Because it is a dependency,
    FastAPI resolves it before the route body runs, so a background-job
    endpoint (jobs.run_async / BackgroundTasks) never queues work for a
    request this rejects, and a streaming endpoint never opens its
    StreamingResponse.

    Five independent pools (`budgets.CATEGORY_FIELDS`) rather than one flat
    counter: a full curriculum build and a professor chat turn cost wildly
    different amounts of Bedrock time, so capping them as the same "1
    request" either starves chat or leaves builds unbounded. Each pool's
    limit is an admin-tunable per-user override (User.ai_<category>_*_limit)
    that falls back to an admin-tunable system default (BudgetDefaults) when
    the user has none — see budgets.effective_budget_limit.

    Admins are exempt: in this single-tenant deployment the admin is the
    owner paying the AWS bill, and self-throttling the one account driving
    the Phase 10 first-run demo would be counterproductive. The budget exists
    to bound a compromised or malicious *other* account, not the owner.

    Fixed weekly reset (UTC ISO week, tracked as a "YYYY-Www" string) rather
    than a rolling window — a per-call timestamp table would allow a true
    rolling window, but "budget" is naturally a per-week concept for these
    categories (2 curriculum builds/week etc.), and a string-equality check
    is far cheaper than a windowed query on every metered request. All five
    categories share one `ai_budget_week` marker, so the first metered call
    of a new week resets every pool at once, not just the one it hit.
    """
    used_field = _USED_FIELDS[category]

    def _check(
        user: User = Depends(get_current_user), session: Session = Depends(get_session)
    ) -> User:
        if user.role == Role.admin:
            return user
        week = _current_iso_week()
        if user.ai_budget_week != week:
            user.ai_budget_week = week
            for uf in _USED_FIELDS.values():
                setattr(user, uf, 0)
        limit = effective_budget_limit(session, user, category)
        used = getattr(user, used_field)
        if limit and used >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Weekly {category} budget reached ({limit}/week). Resets Monday 00:00 UTC.",
            )
        setattr(user, used_field, used + 1)
        session.add(user)
        session.commit()
        return user

    return _check


def optional_admin(request: Request) -> Optional[User]:
    """The caller if they are an authenticated admin, else None. Never raises.

    For endpoints that must stay publicly reachable — the health probe, which
    uptime monitors and deploy.sh hit without a token — but whose full detail is
    admin-only. Reads the header itself rather than depending on oauth2_scheme,
    so a missing/non-bearer Authorization header yields None instead of a 401,
    and opens a DB session only when a token is actually present (an anonymous
    liveness probe must not need the database to answer).
    """
    scheme, token = get_authorization_scheme_param(request.headers.get("Authorization", ""))
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        email: Optional[str] = payload.get("sub")
    except JWTError:
        return None
    if not email:
        return None
    with Session(engine) as session:
        user = session.exec(select(User).where(User.email == email)).first()
        if user is None or not user.is_active or user.role != Role.admin:
            return None
        return user


def generate_password_reset_token() -> str:
    """Generate a secure, time-limited password reset token."""
    return secrets.token_urlsafe(32)


def generate_invite_token() -> str:
    """Generate a single-use registration invite token."""
    return secrets.token_urlsafe(32)


def create_mfa_secret() -> str:
    """Generate a TOTP secret for Google Authenticator."""
    return pyotp.random_base32()


def verify_totp(secret: str, code: str) -> bool:
    """Verify a TOTP code against a secret."""
    try:
        totp = pyotp.TOTP(secret)
        # Allow ±1 time window for clock skew
        return totp.verify(code, valid_window=1)
    except Exception:
        return False


def get_totp_uri(secret: str, email: str, issuer: str = "PATH") -> str:
    """Generate provisioning URI for Google Authenticator."""
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=email, issuer_name=issuer)


def generate_mfa_qr(secret: str, email: str) -> str:
    """Base64 data-URI PNG QR code for TOTP provisioning (Google Authenticator etc)."""
    import base64
    import io

    import qrcode

    qr = qrcode.QRCode()
    qr.add_data(get_totp_uri(secret, email))
    qr.make()
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    b64 = base64.b64encode(buffer.getvalue()).decode()
    return f"data:image/png;base64,{b64}"


def create_mfa_temporary_token(email: str, password_hash: str) -> str:
    """Create a temporary token for MFA verification during login."""
    expire = datetime.now(UTC) + timedelta(minutes=5)
    payload = {"sub": email, "type": "mfa_temp", "exp": expire, "pwd": password_hash[:8]}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def verify_mfa_temporary_token(token: str) -> Optional[str]:
    """Verify and extract email from MFA temporary token."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != "mfa_temp":
            return None
        return payload.get("sub")
    except JWTError:
        return None
