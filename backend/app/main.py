"""PATH FastAPI application entrypoint."""

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select
from starlette.middleware.base import BaseHTTPMiddleware

from . import __version__, deck_build, video_export
from .config import settings
from .database import engine, init_db
from .media_auth import MediaAuthMiddleware
from .migrate import SchemaAdoptionError
from .models import Role, User
from .ollama_client import health as ollama_health
from .providers.router import bedrock_health
from .routers import (
    admin,
    announcements,
    auth,
    curriculum,
    exports,
    imports,
    learn,
    lesson_media,
    onboarding,
    professor,
    search,
    sessions,
    sources,
    speech,
    srs,
    tests,
    users,
)
from .security import hash_password, optional_admin

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("path")


def bootstrap_admin() -> None:
    """Create the configured admin account on first boot if no users exist.

    Never with a blank password (the installer creates the admin itself) and
    never with the shipped "changeme" outside development (S2).
    """
    with Session(engine) as session:
        if session.exec(select(User)).first() is not None:
            return
        if not settings.admin_password:
            log.warning(
                "No users yet and ADMIN_PASSWORD is blank: create the admin with "
                "./manage.sh user create-admin EMAIL"
            )
            return
        if settings.admin_password == "changeme" and not settings.local_mode:
            log.error(
                "Refusing to create the admin with the default password 'changeme' "
                "(LOCAL_MODE=false). Set ADMIN_PASSWORD, or run "
                "./manage.sh user create-admin EMAIL"
            )
            return
        admin_user = User(
            # Login lowercases what is typed; an ADMIN_EMAIL with capitals stored
            # as-is could never sign in (Phase 16a).
            email=settings.admin_email.strip().lower(),
            hashed_password=hash_password(settings.admin_password),
            display_name="Administrator",
            role=Role.admin,
        )
        session.add(admin_user)
        session.commit()
        log.info("Bootstrapped admin account: %s", settings.admin_email)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_db()
    except SchemaAdoptionError as exc:
        log.critical("%s", exc)  # actionable list of differences; nothing was removed
        raise SystemExit(1) from None
    bootstrap_admin()
    learn.gc_media_files()  # sweep lesson images orphaned by edits/regens/deletes
    deck_build.MEDIA_ROOT = learn.MEDIA_ROOT  # before any GC touches deck paths
    deck_build.gc_staging_dirs()  # staging dirs abandoned by a restart mid-build
    deck_build.gc_deck_dirs()  # deck dirs whose lesson/curriculum was deleted
    video_export.sweep_stale()  # video-export temp dirs orphaned by a restart
    log.info("PATH backend v%s ready (local_mode=%s)", __version__, settings.local_mode)
    yield


_docs = settings.enable_api_docs
app = FastAPI(
    title="PATH",
    version=__version__,
    lifespan=lifespan,
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)


# An `@app.exception_handler(Exception)` is run by Starlette's ServerErrorMiddleware,
# which sits OUTSIDE any app.add_middleware(...) — including CORSMiddleware below —
# so a JSONResponse built there bypasses CORS entirely and the browser reports an
# opaque "blocked by CORS policy" instead of the real 500 body. Catching here, as
# real ASGI middleware added BEFORE CORSMiddleware (so it sits inside it), means the
# error response still flows back out through CORSMiddleware and gets its headers.
# Bedrock/botocore errors are mapped to an actionable admin-facing hint.
class UnhandledErrorMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        try:
            await self.app(scope, receive, send)
        except Exception as exc:
            from .providers.bedrock import explain_bedrock_error

            detail = (
                explain_bedrock_error(exc)
                if exc.__class__.__module__.startswith("botocore")
                else str(exc)
            )
            log.exception("Unhandled error on %s %s", scope["method"], scope["path"])
            response = JSONResponse(status_code=500, content={"detail": detail})
            await response(scope, receive, send)


class MediaHeadersMiddleware(BaseHTTPMiddleware):
    """Keep generated media out of search indexes and caches it should not enter.

    Deck URLs are unguessable capabilities; an indexed one is a permanently
    public course. See docs/history/LESSON_MEDIA_PLAN.md §9.
    """

    async def dispatch(self, request, call_next):
        path = request.url.path
        # Dot-entries under the media root are server-side state (the deck
        # imagery search cache, lesson_imagery.CACHE_DIRNAME), never media.
        # StaticFiles would serve them (verified 200), so refuse them here.
        if path.startswith("/media/") and any(p.startswith(".") for p in path.split("/")[2:]):
            return Response(status_code=404)
        response = await call_next(request)
        if path.startswith("/media/"):
            response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers.setdefault("Cache-Control", "private, max-age=3600")
        return response


# Decks are self-contained static HTML: an inline <style> and <script> baked in
# at build time (deck_template.py), no CDN, no external fonts/images/fetches
# (images and audio are all same-origin /media paths). That is what makes
# 'unsafe-inline' for script/style an acceptable trade rather than a hole —
# there is nothing else in the origin's script-src for an attacker to smuggle
# in, and nonces aren't practical for HTML rendered once and served as a
# static file forever after. `frame-ancestors 'none'` + X-Frame-Options DENY:
# decks are only ever reached via top-level navigation (media_auth.py), never
# framed.
CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "media-src 'self'; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """HSTS, CSP, and the standard clickjacking/MIME-sniffing headers, on
    every response — docs/history/DEPLOYMENT_PLAN.md Phase 1 "Security headers middleware".

    HSTS is sent unconditionally, with no local/server profile gate. A
    profile flag was the plan's original idea, but there is no reliable
    "are we behind TLS" signal at this layer to gate it with: the backend
    never terminates TLS itself (Phase 2 puts that at Caddy, and today this
    instance is also reached through a Tailscale funnel that terminates TLS
    upstream and forwards plain HTTP) — so `request.url.scheme` reads "http"
    regardless of whether the browser's own connection was HTTPS. Sending it
    unconditionally is safe rather than a gap: per RFC 6797, a UA ignores
    Strict-Transport-Security unless the response arrived over an actually
    secure connection, so plain `http://localhost:8111` traffic is unaffected
    and the header only takes effect for a browser that really did connect
    over TLS (the Tailscale-fronted origin) — exactly the case it exists for.
    Deviation from the plan recorded in the docs/history/DEPLOYMENT_PLAN.md changelog.
    """

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response


app.add_middleware(MediaHeadersMiddleware)
# Ordering: added last => runs first, so the auth gate rejects before anything
# else touches the request.
app.add_middleware(MediaAuthMiddleware)
app.add_middleware(UnhandledErrorMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)
# Outermost: added last, so it wraps UnhandledErrorMiddleware too and lands on
# every response including hand-built 500 JSONResponses that bypass the inner
# middleware chain. `setdefault` throughout so it never clobbers a more
# specific choice made further in (MediaHeadersMiddleware's stricter
# Referrer-Policy for /media).
app.add_middleware(SecurityHeadersMiddleware)


for r in (
    auth,
    users,
    onboarding,
    curriculum,
    professor,
    tests,
    srs,
    admin,
    announcements,
    sessions,
    sources,
    search,
    learn,
    lesson_media,
    exports,
    imports,
    speech,
):
    app.include_router(r.router)

# Lesson images (manual editing). See upload_lesson_image in routers/learn.py.
learn.MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=learn.MEDIA_ROOT), name="media")

# Decks live under the same mount; keep the two modules pointing at one root.
deck_build.MEDIA_ROOT = learn.MEDIA_ROOT
(learn.MEDIA_ROOT / deck_build.DECKS_DIRNAME).mkdir(parents=True, exist_ok=True)


# NOT under /media: the StaticFiles mount there would swallow it (verified 404).
# The cookie it sets is still scoped Path=/media/ — a response may set a cookie
# for any path, it need not match the request URL.
@app.get("/api/media/open", tags=["media"], include_in_schema=False)
def media_open(t: str, p: str):
    """Exchange a one-time token for a scoped viewing cookie, then redirect.

    This must be reached as a *top-level navigation* (window.open / a link), not
    an XHR: that is what makes a SameSite=Lax cookie stick without HTTPS, and it
    is why the deck's audio subresources are authenticated afterwards without any
    header the browser refuses to send. See app/media_auth.py.
    """
    from fastapi.responses import RedirectResponse

    from .media_auth import require_open_token, set_media_cookie

    user_id = require_open_token(t)
    # `p` comes from a signed round-trip but is still user-supplied: confine it
    # to the decks tree so it can never redirect elsewhere.
    target = "/media/" + p.lstrip("/")
    if ".." in p or not target.startswith("/media/decks/"):
        raise HTTPException(status_code=400, detail="bad presentation path")
    response = RedirectResponse(target, status_code=302)
    set_media_cookie(response, user_id)
    return response


@app.get("/api/ping", tags=["meta"])
def ping() -> dict:
    return {"ok": True}


def _redacted_health(ollama: dict, bedrock: dict) -> dict:
    """Reachability only — what an anonymous caller is allowed to learn.

    The free-text `error` fields are the reason this exists. A botocore failure
    message routinely carries the AWS account id and the full role ARN ("User:
    arn:aws:sts::123456789012:assumed-role/path-bedrock/i-0abc is not authorized
    to perform bedrock:ListFoundationModels"), and Ollama's carries the internal
    endpoint URL — an unauthenticated map of the deployment's cloud identity and
    internal topology. Admins get the unredacted payload.

    `ollama.models` survives redaction because `deploy.sh status` reads it to
    report which configured models are installed, and it runs without a token.
    Accepted: an anonymous caller learns the local model names, which are not
    secret and are inferable from the project's defaults anyway.
    """
    return {
        "ollama": {"reachable": ollama.get("reachable", False), "models": ollama.get("models", {})},
        "bedrock": {"reachable": bedrock.get("reachable", False)},
    }


@app.get("/api/health", tags=["meta"])
def health(admin: Optional[User] = Depends(optional_admin)) -> dict:
    ollama, bedrock = ollama_health(), bedrock_health()
    # Not secret — the login page needs it to decide whether to show
    # self-serve "Create account" or require an invite link.
    base = {
        "status": "ok",
        "version": __version__,
        "registration_open": settings.allow_open_registration,
    }
    if admin is None:
        return {**base, **_redacted_health(ollama, bedrock)}
    return {**base, "local_mode": settings.local_mode, "ollama": ollama, "bedrock": bedrock}


@app.get("/", tags=["meta"])
def root() -> dict:
    return {"app": "PATH", "version": __version__, "docs": "/docs" if _docs else None}
