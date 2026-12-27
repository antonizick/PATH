"""Authentication for generated media (`/media/decks/**`).

docs/history/LESSON_MEDIA_PLAN.md §9. Decks are narrated course material — 100+ MB per
curriculum — served today from unguessable but *unauthenticated* URLs. A
capability URL cannot be revoked: deleting a user or rotating every JWT leaves
their old deck links working forever.

**Why the obvious fix does not work.** PATH authenticates with a Bearer token in
localStorage. A browser cannot attach an `Authorization` header to an `<audio>`
or `<img>` subresource, and a deck is a standalone page whose narration loads as
subresources. Putting `Depends(get_current_user)` in front of `/media` would 401
every narration file in every deck.

**What works instead — one-time token → scoped cookie → redirect:**

1. The SPA (authenticated, Bearer) asks for a short-lived one-time token.
2. `window.open` navigates to `/media/open?t=…` — a *top-level* GET navigation
   to the backend's own origin.
3. This module validates the token, sets an HttpOnly `SameSite=Lax` cookie, and
   redirects to the deck.
4. Every `audio/slide.NN.mp3` is then same-origin to the deck page, so the
   cookie rides along automatically.

`SameSite=Lax` suffices precisely because step 2 is a top-level navigation — no
`SameSite=None; Secure`, and therefore no HTTPS requirement in development.

**Scope: `/media/decks/**` only.** Bare lesson images (`/media/<hash>.png`) are
referenced by `<img>` from the SPA on a *different* origin in dev (:8111 →
:8110), where a Lax cookie is not sent. Gating them would break the reading pane
for no security gain worth that cost — they stay 128-bit capability URLs. The
`server` profile puts everything behind one origin, at which point they can be
gated too.

Gating happens in middleware in front of the existing `StaticFiles` mount rather
than in a replacement route, so HTTP Range requests keep working and audio
seeking is unaffected.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Optional

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from jose import JWTError, jwt
from sqlmodel import Session, select
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings
from .models import Curriculum, User

log = logging.getLogger(__name__)

__all__ = [
    "MediaAuthMiddleware",
    "mint_open_token",
    "read_open_token",
    "set_media_cookie",
    "MEDIA_COOKIE",
    "PROTECTED_PREFIX",
]

MEDIA_COOKIE = "path_media"
PROTECTED_PREFIX = "/media/decks/"
_OPEN_TTL = timedelta(seconds=60)  # one-time hand-off, deliberately tiny
_SESSION_TTL = timedelta(hours=8)  # a viewing session, not a login


def mint_open_token(user_id: int) -> str:
    """Short-lived token for the deck-open hand-off (URL-visible, so 60 s)."""
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "typ": "media_open", "iat": now, "exp": now + _OPEN_TTL},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def read_open_token(token: str) -> Optional[int]:
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if claims.get("typ") != "media_open":
            return None
        return int(claims["sub"])
    except (JWTError, KeyError, TypeError, ValueError):
        return None


def _mint_session(user_id: int) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "typ": "media_session", "iat": now, "exp": now + _SESSION_TTL},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def _read_session(token: str) -> Optional[int]:
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if claims.get("typ") != "media_session":
            return None
        return int(claims["sub"])
    except (JWTError, KeyError, TypeError, ValueError):
        return None


def set_media_cookie(response, user_id: int) -> None:
    """Attach the viewing-session cookie.

    HttpOnly so script cannot read it; Lax so it survives the top-level
    navigation that sets it and every same-origin subresource afterwards, without
    requiring HTTPS in development.
    """
    response.set_cookie(
        MEDIA_COOKIE,
        _mint_session(user_id),
        max_age=int(_SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=settings.media_cookie_secure,
        path="/media/",
    )


# ── Ownership ────────────────────────────────────────────────────────────────
# /media/decks/<curriculum_id>/<lesson_id>-<slug>/... — the curriculum id is
# right there in the path, so ownership is one indexed lookup. Cached briefly
# because a single deck view issues one request per slide.
_owner_cache: dict[int, tuple[float, Optional[int]]] = {}
_OWNER_TTL = 60.0


def _curriculum_owner(curriculum_id: int) -> Optional[int]:
    import time

    from .database import engine

    now = time.monotonic()
    hit = _owner_cache.get(curriculum_id)
    if hit and now - hit[0] < _OWNER_TTL:
        return hit[1]
    try:
        with Session(engine) as db:
            curr = db.get(Curriculum, curriculum_id)
            owner = curr.owner_id if curr else None
    except Exception:  # noqa: BLE001 — a DB blip must not 500 a media fetch
        return None
    _owner_cache[curriculum_id] = (now, owner)
    return owner


def _user_id_from_api_token(token: str) -> Optional[int]:
    """Resolve a normal PATH API token to a user id.

    The login JWT carries the *email* in `sub` (see security.get_current_user),
    so this is a lookup rather than a claim read.
    """
    from .database import engine

    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        email = claims.get("sub")
        if not email:
            return None
        with Session(engine) as db:
            user = db.exec(select(User).where(User.email == email)).first()
            return user.id if user and user.is_active else None
    except (JWTError, Exception):  # noqa: BLE001 — any failure is "not authenticated"
        return None


def _is_admin(user_id: int) -> bool:
    from .database import engine
    from .models import Role

    try:
        with Session(engine) as db:
            user = db.get(User, user_id)
            return bool(user and user.role == Role.admin and user.is_active)
    except Exception:  # noqa: BLE001
        return False


def _may_read(user_id: int, path: str) -> bool:
    """Does this user own the curriculum this deck belongs to?"""
    parts = path[len(PROTECTED_PREFIX) :].split("/", 2)
    if not parts or not parts[0].isdigit():
        return False
    owner = _curriculum_owner(int(parts[0]))
    if owner is None:
        return False
    return owner == user_id or _is_admin(user_id)


class MediaAuthMiddleware(BaseHTTPMiddleware):
    """Gate `/media/decks/**` on the viewing-session cookie (or a Bearer token).

    Disabled by default (`media_auth_required=False`) so a single-user local
    install is unaffected; the deployment `server` profile turns it on. Even when
    disabled the hand-off endpoint still sets the cookie, so enabling it later
    does not require any client change.
    """

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not settings.media_auth_required or not path.startswith(PROTECTED_PREFIX):
            return await call_next(request)

        user_id = None
        cookie = request.cookies.get(MEDIA_COOKIE)
        if cookie:
            user_id = _read_session(cookie)
        if user_id is None:
            # Non-browser callers (tests, curl, the ZIP exporter) can still use
            # the normal API token.
            auth = request.headers.get("Authorization", "")
            if auth.lower().startswith("bearer "):
                user_id = _user_id_from_api_token(auth.split(" ", 1)[1])

        if user_id is None or not _may_read(user_id, path):
            log.info("Blocked unauthenticated media request: %s", path)
            return JSONResponse(
                {"detail": "This presentation requires sign-in. Open it from the Learn screen."},
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        return await call_next(request)


def require_open_token(token: str) -> int:
    user_id = read_open_token(token)
    if user_id is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "This link has expired — reopen the presentation from Learn.",
        )
    return user_id
