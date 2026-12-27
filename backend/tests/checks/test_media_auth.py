"""Runnable check: /media/decks access control (docs/history/LESSON_MEDIA_PLAN §9).

The point of this feature is isolation between users, so that is what gets
asserted hardest: with the gate on, user B must not be able to fetch user A's
deck even holding a perfectly valid session cookie of their own.

Runs against the ASGI app in-process (no live server, no reload races) and
against the real DB in rows it creates and removes.

Run: cd backend && .venv/bin/python tests/checks/test_media_auth.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import media_auth  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.media_auth import MEDIA_COOKIE, _mint_session, mint_open_token  # noqa: E402
from app.models import (  # noqa: E402
    AssetKind,
    AssetStatus,
    Curriculum,
    Lesson,
    LessonAsset,
    LessonStatus,
    Role,
    User,
)
from app.routers.learn import MEDIA_ROOT  # noqa: E402
from app.security import hash_password  # noqa: E402

client = TestClient(app)
created: list = []

with Session(engine) as db:
    # Two ordinary users: one owns a deck, the other must never reach it.
    owner = db.exec(select(User).where(User.email == "__media_owner@test.local")).first()
    if not owner:
        owner = User(
            email="__media_owner@test.local",
            hashed_password=hash_password("x"),
            display_name="Owner",
            role=Role.user,
        )
        db.add(owner)
    intruder = db.exec(select(User).where(User.email == "__media_intruder@test.local")).first()
    if not intruder:
        intruder = User(
            email="__media_intruder@test.local",
            hashed_password=hash_password("x"),
            display_name="Intruder",
            role=Role.user,
        )
        db.add(intruder)
    db.commit()
    db.refresh(owner)
    db.refresh(intruder)
    admin = db.exec(select(User).where(User.role == Role.admin)).first()

    curr = Curriculum(
        owner_id=owner.id,
        title="__media_auth_test__",
        structure={"modules": [{"title": "M", "lessons": [{"title": "L"}]}]},
    )
    db.add(curr)
    db.commit()
    db.refresh(curr)
    lesson = Lesson(
        curriculum_id=curr.id,
        module_idx=0,
        lesson_idx=0,
        title="L",
        body="## S\n" + ("word " * 80),
        status=LessonStatus.ready,
        version=1,
    )
    db.add(lesson)
    db.commit()
    db.refresh(lesson)

    # A deck on disk, without paying for narration.
    rel = f"decks/{curr.id}/{lesson.id}-0123456789abcdef"
    deck_dir = MEDIA_ROOT / rel
    (deck_dir / "audio").mkdir(parents=True, exist_ok=True)
    (deck_dir / "index.html").write_text(
        "<!DOCTYPE html><html><body>deck</body></html>", encoding="utf-8"
    )
    (deck_dir / "audio" / "slide.01.mp3").write_bytes(b"\xff\xfb\x90\x00" + b"\x00" * 2048)
    asset = LessonAsset(
        lesson_id=lesson.id,
        curriculum_id=curr.id,
        kind=AssetKind.slides,
        status=AssetStatus.ready,
        slug="0123456789abcdef",
        path=rel,
        slide_count=2,
        duration_s=10.0,
        source_version=1,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)

    deck_url = f"/media/{rel}/index.html"
    audio_url = f"/media/{rel}/audio/slide.01.mp3"
    original_flag = settings.media_auth_required

    try:
        # ── Gate off (the default): local installs are untouched ─────────────
        settings.media_auth_required = False
        assert client.get(deck_url).status_code == 200, "default must not break local installs"
        assert client.get(audio_url).status_code == 200

        # Security headers apply regardless of the gate.
        r = client.get(deck_url)
        assert r.headers.get("X-Robots-Tag", "").startswith("noindex"), r.headers
        assert r.headers.get("Referrer-Policy") == "no-referrer"

        # ── Gate on ──────────────────────────────────────────────────────────
        settings.media_auth_required = True
        media_auth._owner_cache.clear()

        assert client.get(deck_url).status_code == 401, "unauthenticated deck must be refused"
        assert client.get(audio_url).status_code == 401, "narration must be refused too"

        # The owner, with a valid viewing cookie.
        client.cookies.set(MEDIA_COOKIE, _mint_session(owner.id))
        assert client.get(deck_url).status_code == 200, "owner must be able to read their deck"
        assert client.get(audio_url).status_code == 200, "and its narration"
        client.cookies.clear()

        # ── The isolation this feature exists for ────────────────────────────
        client.cookies.set(MEDIA_COOKIE, _mint_session(intruder.id))
        assert (
            client.get(deck_url).status_code == 401
        ), "a valid session for another user must NOT open this deck"
        assert client.get(audio_url).status_code == 401
        client.cookies.clear()

        # Admin may read any deck (support/debugging).
        if admin:
            client.cookies.set(MEDIA_COOKIE, _mint_session(admin.id))
            assert client.get(deck_url).status_code == 200, "admin must retain access"
            client.cookies.clear()

        # Forged / wrong-type / junk cookies are refused.
        for bad in ("", "not-a-jwt", mint_open_token(owner.id)):  # open token != session token
            client.cookies.set(MEDIA_COOKIE, bad)
            assert client.get(deck_url).status_code == 401, f"accepted a bad cookie: {bad[:20]!r}"
            client.cookies.clear()

        # Lesson images are deliberately NOT gated — they are cross-origin
        # <img> subresources in dev, where a Lax cookie is never sent. Gating
        # them would blank the reading pane for no gain. Documented in
        # media_auth.py; asserted here so the decision is deliberate.
        stray = MEDIA_ROOT / "__auth_probe.png"
        stray.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
        try:
            assert (
                client.get("/media/__auth_probe.png").status_code == 200
            ), "gating bare lesson images would break the reading pane"
        finally:
            stray.unlink(missing_ok=True)

        # ── The hand-off: one-time token -> cookie -> redirect ───────────────
        token = mint_open_token(owner.id)
        r = client.get(f"/api/media/open?t={token}&p={rel}/index.html", follow_redirects=False)
        assert r.status_code == 302, r.status_code
        assert r.headers["location"] == deck_url, r.headers["location"]
        cookie_hdr = r.headers.get("set-cookie", "")
        assert MEDIA_COOKIE in cookie_hdr, cookie_hdr
        assert "httponly" in cookie_hdr.lower(), "cookie must not be script-readable"
        assert "samesite=lax" in cookie_hdr.lower(), cookie_hdr
        assert "path=/media/" in cookie_hdr.lower(), cookie_hdr

        # And the cookie it handed out actually opens the deck.
        assert client.get(deck_url).status_code == 200, "hand-off cookie did not work"
        client.cookies.clear()

        # Expired/garbage hand-off tokens are refused.
        assert (
            client.get(
                "/api/media/open?t=garbage&p=x/index.html", follow_redirects=False
            ).status_code
            == 401
        )

        # Path traversal in the redirect target is refused.
        token = mint_open_token(owner.id)
        for bad_p in ("../../etc/passwd", "decks/../../../etc/passwd", "notdecks/x/index.html"):
            r = client.get(f"/api/media/open?t={token}&p={bad_p}", follow_redirects=False)
            assert r.status_code == 400, f"accepted traversal {bad_p!r} -> {r.status_code}"

        print(
            "media auth OK — gate blocks strangers, admits the owner, "
            "isolates a valid session of another user, and the hand-off works"
        )
    finally:
        settings.media_auth_required = original_flag
        media_auth._owner_cache.clear()
        import shutil

        shutil.rmtree(MEDIA_ROOT / "decks" / str(curr.id), ignore_errors=True)
        db.delete(asset)
        db.commit()
        db.delete(lesson)
        db.commit()
        db.delete(curr)
        db.commit()
        for u in (owner, intruder):
            db.delete(u)
        db.commit()
