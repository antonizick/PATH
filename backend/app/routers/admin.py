"""Admin routes: user management, model-router configuration, service health, activity logs.

Router config is persisted in the ModelConfig DB row and read live by
resolve_model() (.env is the fallback). Reads are open to any authenticated user
(so the UI can show which model is answering); writes require admin.
"""

import json
import os
import shutil
import signal
from datetime import UTC, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..activity_log import log_activity
from ..budgets import get_or_create_defaults
from ..config import settings
from ..database import get_session
from ..models import (
    ActivityLog,
    Backup,
    BannerAnnouncement,
    BudgetDefaults,
    CurriculumLog,
    Invite,
    ModelConfig,
    NewUserAnnouncement,
    SecuritySettings,
    User,
    utcnow,
)
from ..ollama_client import health as ollama_health
from ..ollama_client import invalidate_model_cache
from ..providers.base import ModelRole
from ..providers.openai_compat import PRESETS
from ..providers.router import (
    CHAT_PROVIDERS,
    EMBED_PROVIDERS,
    SPEECH_ENGINES,
    _model_config,
    bedrock_health,
    openai_compat_health,
    resolve_provider_model,
)
from ..schemas import (
    AdminResetPassword,
    BannerContent,
    BudgetDefaultsRead,
    BudgetDefaultsUpdate,
    InviteCreate,
    InviteRead,
    NewUserPopupContent,
    SecuritySettingsRead,
    SecuritySettingsUpdate,
    UserAdmin,
    UserCreate,
    UserEmailChange,
    UserEmailChangeResult,
    UserUpdate,
)
from ..security import (
    generate_invite_token,
    get_current_user,
    hash_password,
    normalise_email,
    require_admin,
)
from ..security_settings import effective_admin_contact, get_or_create_security_settings

router = APIRouter(prefix="/api/admin", tags=["admin"])


class ModelRouterConfig(BaseModel):
    model_professor: Optional[str] = None
    model_fast: Optional[str] = None
    model_embed: Optional[str] = None
    model_pin: Optional[str] = None
    provider_professor: Optional[str] = None
    provider_fast: Optional[str] = None
    provider_embed: Optional[str] = None
    bedrock_model_professor: Optional[str] = None
    bedrock_model_fast: Optional[str] = None
    bedrock_model_embed: Optional[str] = None
    bedrock_region: Optional[str] = None
    # Write-only: blank/omitted on PUT means "leave the stored value unchanged".
    bedrock_access_key: Optional[str] = None
    bedrock_secret_key: Optional[str] = None
    # Advanced per-lane overrides — raw JSON merged into Converse's
    # additionalModelRequestFields, plus an optional output-token ceiling.
    # See ModelConfig / providers/bedrock.py for the rationale.
    bedrock_extra_professor: Optional[str] = None
    bedrock_extra_fast: Optional[str] = None
    bedrock_extra_embed: Optional[str] = None
    bedrock_max_tokens_professor: Optional[int] = None
    bedrock_max_tokens_fast: Optional[int] = None
    # ── Speech / narration lane (docs/history/LESSON_MEDIA_PLAN Phase 7) ──────────────────
    provider_speech: Optional[str] = None  # piper | openrouter | elevenlabs | xtts | polly
    speech_voice_piper: Optional[str] = None
    speech_voice_xtts: Optional[str] = None
    speech_voice_polly: Optional[str] = None
    polly_engine: Optional[str] = None
    # Premium voice (ADR-0029). The ElevenLabs key is write-only like the other keys.
    speech_model_openrouter: Optional[str] = None
    speech_voice_openrouter: Optional[str] = None
    speech_model_elevenlabs: Optional[str] = None
    speech_voice_elevenlabs: Optional[str] = None
    elevenlabs_api_key: Optional[str] = None
    speech_daily_cap_usd: Optional[float] = Field(default=None, ge=0, le=1000)
    piper_length_scale: Optional[float] = Field(default=None, ge=0.5, le=2.0)
    # ── OpenAI-compatible provider (ADR-0025) ────────────────────────────────
    openai_compat_preset: Optional[str] = None  # openrouter | openai | custom
    openai_compat_base_url: Optional[str] = None  # "" = the preset's URL
    # Write-only like the Bedrock keys: blank/omitted keeps the stored value.
    openai_compat_api_key: Optional[str] = None
    openai_compat_model_professor: Optional[str] = None
    openai_compat_model_fast: Optional[str] = None
    openai_compat_model_embed: Optional[str] = None
    fastembed_model: Optional[str] = None


def _compat_url(preset: str, base_url: str) -> str:
    return (base_url or PRESETS.get(preset, PRESETS["custom"])["base_url"]).rstrip("/")


def _get_or_create_config(session: Session) -> ModelConfig:
    """Get model config from database, or create default."""
    config = session.exec(select(ModelConfig)).first()
    if not config:
        config = ModelConfig()
        session.add(config)
        session.commit()
        session.refresh(config)
    return config


def _router_config(config: ModelConfig) -> dict:
    # Show what is in effect: an empty/NULL row field inherits .env (ADR-0023),
    # so every env-backed field goes through the router's own merge and the
    # Admin UI never renders a blank or a stale code default. Saving the form
    # then makes those values durable in the row.
    cfg = _model_config()
    provider_professor, _ = resolve_provider_model(ModelRole.professor)
    provider_fast, _ = resolve_provider_model(ModelRole.fast)
    provider_embed, _ = resolve_provider_model(ModelRole.embed)
    resolved = {
        role.value: dict(zip(("provider", "model"), resolve_provider_model(role)))
        for role in (ModelRole.professor, ModelRole.fast, ModelRole.embed)
    }
    return {
        "model_professor": cfg["professor"],
        "model_fast": cfg["fast"],
        "model_embed": cfg["embed"],
        "model_pin": config.model_pin or None,
        "provider_professor": provider_professor,
        "provider_fast": provider_fast,
        "provider_embed": provider_embed,
        "embed_serving_provider": cfg["embed_serving_provider"],
        "embed_serving_model": cfg["embed_serving_model"],
        "bedrock_model_professor": cfg["bedrock_model_professor"],
        "bedrock_model_fast": cfg["bedrock_model_fast"],
        "bedrock_model_embed": cfg["bedrock_model_embed"],
        "bedrock_region": cfg["bedrock_region"],
        # Secrets never leave the server — only whether one is stored.
        "bedrock_access_key_set": bool(config.bedrock_access_key),
        "bedrock_secret_set": bool(config.bedrock_secret_key),
        "bedrock_extra_professor": config.bedrock_extra_professor,
        "bedrock_extra_fast": config.bedrock_extra_fast,
        "bedrock_extra_embed": config.bedrock_extra_embed,
        "bedrock_max_tokens_professor": config.bedrock_max_tokens_professor,
        "bedrock_max_tokens_fast": config.bedrock_max_tokens_fast,
        "provider_speech": cfg["provider_speech"],
        "speech_voice_piper": cfg["speech_voice_piper"],
        "speech_voice_xtts": cfg["speech_voice_xtts"],
        "speech_voice_polly": cfg["speech_voice_polly"],
        "polly_engine": cfg["polly_engine"],
        "speech_model_openrouter": cfg["speech_model_openrouter"],
        "speech_voice_openrouter": cfg["speech_voice_openrouter"],
        "speech_model_elevenlabs": cfg["speech_model_elevenlabs"],
        "speech_voice_elevenlabs": cfg["speech_voice_elevenlabs"],
        "elevenlabs_api_key_set": bool(cfg["elevenlabs_api_key"]),  # S3: never the key
        "speech_daily_cap_usd": cfg["speech_daily_cap_usd"],
        "piper_length_scale": cfg["piper_length_scale"],
        "openai_compat_preset": cfg["openai_compat_preset"],
        "openai_compat_base_url": cfg["openai_compat_base_url"],
        "openai_compat_effective_url": _compat_url(
            cfg["openai_compat_preset"], cfg["openai_compat_base_url"]
        ),
        # Secrets never leave the server (S3) — only whether one is in effect
        # and where it comes from.
        "openai_compat_api_key_set": bool(cfg["openai_compat_api_key"]),
        "openai_compat_api_key_source": (
            "admin"
            if config.openai_compat_api_key
            else ("env" if cfg["openai_compat_api_key"] else "")
        ),
        "openai_compat_model_professor": cfg["openai_compat_model_professor"],
        "openai_compat_model_fast": cfg["openai_compat_model_fast"],
        "openai_compat_model_embed": cfg["openai_compat_model_embed"],
        "fastembed_model": cfg["fastembed_model"],
        "presets": {k: v["base_url"] for k, v in PRESETS.items()},
        "resolved": resolved,
    }


@router.get("/model-router")
def get_model_router(
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    config = _get_or_create_config(session)
    from ..tts import tts_health

    out = {
        **_router_config(config),
        "ollama": ollama_health(),
        "bedrock": bedrock_health(),
        "speech": tts_health(),
    }
    # Only contact the OpenAI-compatible server when a lane uses it: opening the
    # admin page must not reach out to OpenRouter on an install that never chose it.
    if "openai_compat" in {r["provider"] for r in out["resolved"].values()}:
        out["openai_compat"] = openai_compat_health()
    return out


@router.get("/model-router/speech-voices")
def list_speech_voices(_: User = Depends(require_admin)) -> dict:
    """Voices selectable per engine, for the Admin Speech dropdowns.

    Piper voices are whatever is downloaded plus a curated shortlist that
    ./setup can fetch on demand; XTTS lists uploaded reference clips; Polly is
    queried live (empty when unreachable or IAM-denied).
    """
    from ..tts import piper_voices_dir, polly_voices, xtts_references

    installed = (
        sorted(p.stem for p in piper_voices_dir().glob("*.onnx"))
        if piper_voices_dir().is_dir()
        else []
    )
    from ..piper_voices import CATALOGUE

    suggested = [v["name"] for v in CATALOGUE]
    return {
        "piper": {
            "installed": installed,
            "downloadable": [v for v in suggested if v not in installed],
        },
        "xtts": [r.get("original") or r.get("filename") for r in xtts_references()],
        "polly": polly_voices(),
    }


@router.get("/model-router/bedrock-models")
def list_bedrock_models(_: User = Depends(require_admin)) -> dict:
    """Account's usable Bedrock models for the admin dropdowns (text + embedding).
    Ids are already in the correct Converse form (bare or inference-profile)."""
    from ..providers.router import bedrock_models

    return bedrock_models()


@router.put("/model-router")
def update_model_router(
    cfg: ModelRouterConfig,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    config = _get_or_create_config(session)
    updates = cfg.model_dump(exclude_unset=True)
    for field in (
        "bedrock_access_key",
        "bedrock_secret_key",
        "openai_compat_api_key",
        "elevenlabs_api_key",
    ):
        if not updates.get(field):
            updates.pop(field, None)  # write-only: blank means "keep the stored value"
    _validate_providers(updates)
    # A stored key belongs to the server it was entered for. If the admin points
    # the provider somewhere else without giving a new key, forget the old one
    # rather than send an OpenRouter key to a self-hosted box (S3).
    current = _model_config()
    before = _compat_url(current["openai_compat_preset"], current["openai_compat_base_url"])
    after = _compat_url(
        updates.get("openai_compat_preset") or current["openai_compat_preset"],
        updates.get("openai_compat_base_url", current["openai_compat_base_url"]) or "",
    )
    compat_changed = before != after or "openai_compat_api_key" in updates
    if before != after and "openai_compat_api_key" not in updates and config.openai_compat_api_key:
        updates["openai_compat_api_key"] = ""
    for field in ("bedrock_extra_professor", "bedrock_extra_fast", "bedrock_extra_embed"):
        raw = updates.get(field)
        if raw:
            try:
                if not isinstance(json.loads(raw), dict):
                    raise ValueError("must be a JSON object")
            except (ValueError, TypeError) as exc:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{field}: invalid JSON — {exc}")
    # Reject an unknown engine at the boundary. resolve_speech() also degrades to
    # piper defensively, but storing nonsense that silently does something else
    # is worse than a 400.
    if updates.get("provider_speech") and updates["provider_speech"] not in SPEECH_ENGINES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "provider_speech must be one of: " + ", ".join(SPEECH_ENGINES),
        )
    if updates.get("polly_engine") and updates["polly_engine"] not in (
        "standard",
        "neural",
        "generative",
        "long-form",
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "polly_engine must be one of: standard, neural, generative, long-form",
        )
    # bedrock_max_tokens_* are nullable INTEGER columns — None must stay None, not "".
    int_fields = {
        "bedrock_max_tokens_professor",
        "bedrock_max_tokens_fast",
        "speech_daily_cap_usd",  # nullable floats: None inherits .env
        "piper_length_scale",
    }
    for field, value in updates.items():
        setattr(config, field, value if (value is not None or field in int_fields) else "")
    config.updated_at = utcnow()
    session.add(config)
    session.commit()
    session.refresh(config)
    invalidate_model_cache()  # next resolve_model() re-reads the DB immediately
    if compat_changed or {"bedrock_access_key", "bedrock_secret_key", "bedrock_region"} & set(
        updates
    ):
        from ..providers.inventory import clear_cache

        clear_cache()

    # Log the change
    log_activity(
        session,
        admin.id,
        action="update_model_config",
        description="Updated model router config",
        extra_data=_router_config(config),
    )

    return _router_config(config)


def _validate_providers(updates: dict) -> None:
    """Refuse unknown providers, presets and URLs at the boundary (a typo must
    not silently route a lane somewhere else)."""
    for lane in ("professor", "fast", "embed"):
        value = updates.get(f"provider_{lane}")
        allowed = EMBED_PROVIDERS if lane == "embed" else CHAT_PROVIDERS
        if value and value not in allowed:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"provider_{lane} must be one of: {', '.join(allowed)}",
            )
    preset = updates.get("openai_compat_preset")
    if preset and preset not in PRESETS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"openai_compat_preset must be one of: {', '.join(PRESETS)}",
        )
    url = (updates.get("openai_compat_base_url") or "").strip()
    if url:
        # Admin-only setting, so no SSRF guard (spec S4's stated exception): a
        # self-hosted server on this machine or the LAN is the point.
        from urllib.parse import urlparse

        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "openai_compat_base_url must be an http(s) URL such as http://localhost:11434/v1",
            )
        updates["openai_compat_base_url"] = url.rstrip("/")
    for field in ("openai_compat_api_key", "bedrock_access_key", "bedrock_secret_key"):
        if any(c.isspace() for c in updates.get(field) or ""):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{field} must not contain spaces")


@router.get("/model-router/inventory")
def model_inventory(
    provider: str,
    lane: str,
    refresh: bool = False,
    _: User = Depends(require_admin),
) -> dict:
    """Priced, filtered model list for one provider and lane (ADR-0015).

    Fetched on demand and cached for a day; ``refresh=true`` re-fetches."""
    from ..providers.inventory import inventory

    if lane not in ("professor", "fast", "embed"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "lane must be professor, fast or embed")
    allowed = EMBED_PROVIDERS if lane == "embed" else CHAT_PROVIDERS
    if provider not in allowed:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"provider must be one of: {', '.join(allowed)}"
        )
    return inventory(provider, lane, refresh)


@router.get("/model-router/embed-picks")
def embed_picks(_: User = Depends(require_admin)) -> dict:
    """The overall Best value / Best quality embedders across providers (Phase 16b)."""
    from ..providers.inventory import SWITCH_NOTE, overall_embed_picks

    return {"picks": overall_embed_picks(), "switch_note": SWITCH_NOTE}


class LaneTest(BaseModel):
    lane: str


@router.post("/model-router/test")
def test_lane(req: LaneTest, admin: User = Depends(require_admin)) -> dict:
    """One real call on the saved configuration of a lane: a 5-token chat for
    Professor/Fast, one embedding for Embed. Errors come back as text (keys
    redacted), never as a 500, so the button can show them."""
    import time

    from ..providers.router import embed_provider_for, get_provider

    try:
        role = ModelRole(req.lane)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "lane must be professor, fast or embed")
    if role not in (ModelRole.professor, ModelRole.fast, ModelRole.embed):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "lane must be professor, fast or embed")
    provider_name, model = resolve_provider_model(role)
    out: dict = {"lane": role.value, "provider": provider_name, "model": model}
    if not model:
        return {**out, "ok": False, "error": "No model chosen for this lane."}
    t0 = time.monotonic()
    try:
        if role == ModelRole.embed:
            vec = embed_provider_for(provider_name).embed("PATH connection test", model)
            out.update(ok=bool(vec), dim=len(vec))
        else:
            provider, _ = get_provider(role)
            result = provider.chat_with_meta(
                [{"role": "user", "content": "Reply with the single word OK."}],
                model,
                options={"num_predict": 5, "temperature": 0},
                think=False,
            )
            out.update(ok=True, reply=result.content.strip()[:40])
    except Exception as exc:  # noqa: BLE001 — reported to the admin, not raised
        from ..providers.bedrock import explain_bedrock_error

        msg = (
            explain_bedrock_error(exc)
            if exc.__class__.__module__.startswith("botocore")
            else str(exc)
        )
        out.update(ok=False, error=msg[:500] or type(exc).__name__)
    out["latency_ms"] = int((time.monotonic() - t0) * 1000)
    return out


@router.get("/model-router/tiers")
def model_tiers(_: User = Depends(require_admin)) -> dict:
    """The local model tier catalogue and the tier this machine fits."""
    from ..providers.tiers import catalogue, detect_vram_mb, tier_for

    vram, tiers = detect_vram_mb(), catalogue()
    tier = tier_for(vram, tiers)
    return {"vram_mb": vram, "suggested": tier["id"] if tier else None, "tiers": tiers}


# First-run banner (Phase 11). lane_presence asks Ollama / the provider, which takes
# a moment, so its answer is kept briefly; ?fresh=1 (the banner's "Check again") skips it.
_SETUP_TTL_S = 60.0
_setup_cache: dict = {}


@router.get("/setup-status")
def setup_status(
    fresh: bool = False,
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    """What a new owner still has to set up: AI lanes (verify check 18), other users."""
    import time

    from ..providers.tiers import catalogue, detect_vram_mb, tier_for
    from ..verify.checks import lane_presence

    now = time.monotonic()
    if fresh or now - _setup_cache.get("at", -_SETUP_TTL_S) >= _SETUP_TTL_S:
        try:
            lines, missing = lane_presence()
        except Exception as exc:  # noqa: BLE001 - a provider error is a finding, not a 500
            lines, missing = [], [f"the AI provider could not be checked ({type(exc).__name__})"]
        lanes = []
        for line in lines:
            role, provider, model = line.split("\t")
            lanes.append({"role": role, "provider": provider, "model": model})
            if not model:
                missing.append(f"{role}: no model chosen")
        tier = tier_for(detect_vram_mb(), catalogue())
        _setup_cache.update(
            at=now, lanes=lanes, problems=missing, suggested_tier=tier["label"] if tier else None
        )
    users = session.exec(select(func.count()).select_from(User)).one()
    invites = session.exec(select(func.count()).select_from(Invite)).one()
    return {
        "ai_ready": not _setup_cache["problems"],
        "problems": _setup_cache["problems"],
        "lanes": _setup_cache["lanes"],
        "suggested_tier": _setup_cache["suggested_tier"],
        "users": users,
        "invites": invites,
    }


@router.get("/model-router/embed-migration")
def get_embed_migration(_: User = Depends(get_current_user)) -> dict:
    """Lazy embed-migration state: active vs legacy space, sources still pending."""
    from ..backfill import status

    return status()


class DrainRequest(BaseModel):
    reclaim: bool = False


@router.post("/model-router/embed-migration")
def start_embed_drain(
    req: DrainRequest,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    """Optional eager drain of the legacy embed space.

    Not required: sources migrate on first query. This exists to retire the old
    space on demand, and unlike the lazy path it pays to re-embed sources that may
    never be queried — billable per token on a hosted (Bedrock) target.
    """
    from ..backfill import drain_all

    result = drain_all(reclaim_after=req.reclaim)
    log_activity(
        session,
        admin.id,
        action="drain_embed_space",
        description=f"Started embed drain {result.get('legacy', '?')} → {result.get('active', '?')}"
        + (" (reclaim)" if req.reclaim else ""),
        extra_data={
            "status": result.get("status"),
            "message": result.get("message"),
            "reclaim": req.reclaim,
        },
    )
    return result


# ── Budget Defaults ───────────────────────────────────────────────────────────


@router.get("/budget-defaults", response_model=BudgetDefaultsRead)
def get_budget_defaults(
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> BudgetDefaults:
    """System-wide default storage/AI budgets — what a user with no per-account
    override on the Users tab is actually held to."""
    return get_or_create_defaults(session)


@router.put("/budget-defaults", response_model=BudgetDefaultsRead)
def update_budget_defaults(
    payload: BudgetDefaultsUpdate,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> BudgetDefaults:
    defaults = get_or_create_defaults(session)
    changes = []
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(defaults, field, value)
        changes.append(f"{field}={value}")
    if changes:
        defaults.updated_at = utcnow()
        session.add(defaults)
        session.commit()
        session.refresh(defaults)
        log_activity(
            session,
            admin.id,
            action="update_budget_defaults",
            resource_type="budget_defaults",
            resource_id=defaults.id,
            description=f"Updated system budget defaults: {', '.join(changes)}",
        )
    return defaults


# ── New user popup ───────────────────────────────────────────────────────────


def _get_or_create_announcement(session: Session) -> NewUserAnnouncement:
    announcement = session.exec(select(NewUserAnnouncement)).first()
    if not announcement:
        announcement = NewUserAnnouncement()
        session.add(announcement)
        session.commit()
        session.refresh(announcement)
    return announcement


@router.get("/new-user-popup", response_model=NewUserPopupContent)
def get_new_user_popup_admin(
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    announcement = _get_or_create_announcement(session)
    return NewUserPopupContent(
        html_content=announcement.html_content, is_enabled=announcement.is_enabled
    )


@router.put("/new-user-popup", response_model=NewUserPopupContent)
def update_new_user_popup(
    body: NewUserPopupContent,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
):
    announcement = _get_or_create_announcement(session)
    announcement.html_content = body.html_content
    announcement.is_enabled = body.is_enabled
    announcement.updated_at = utcnow()
    announcement.updated_by_id = admin.id
    session.add(announcement)
    session.commit()
    session.refresh(announcement)
    log_activity(
        session,
        admin.id,
        action="update_new_user_popup",
        resource_type="new_user_announcement",
        resource_id=announcement.id,
        description=f"Updated new user popup (enabled={announcement.is_enabled})",
    )
    return NewUserPopupContent(
        html_content=announcement.html_content, is_enabled=announcement.is_enabled
    )


# ── Site banner ───────────────────────────────────────────────────────────────


def _get_or_create_banner(session: Session) -> BannerAnnouncement:
    banner = session.exec(select(BannerAnnouncement)).first()
    if not banner:
        banner = BannerAnnouncement()
        session.add(banner)
        session.commit()
        session.refresh(banner)
    return banner


@router.get("/banner", response_model=BannerContent)
def get_banner_admin(
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    banner = _get_or_create_banner(session)
    return BannerContent(html_content=banner.html_content, is_enabled=banner.is_enabled)


@router.put("/banner", response_model=BannerContent)
def update_banner(
    body: BannerContent,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
):
    banner = _get_or_create_banner(session)
    if body.html_content != banner.html_content:
        # Content changed — bump version so every user's dismissal goes stale and
        # the banner reappears for everyone, without touching the user table.
        banner.version += 1
    banner.html_content = body.html_content
    banner.is_enabled = body.is_enabled
    banner.updated_at = utcnow()
    banner.updated_by_id = admin.id
    session.add(banner)
    session.commit()
    session.refresh(banner)
    log_activity(
        session,
        admin.id,
        action="update_banner",
        resource_type="banner_announcement",
        resource_id=banner.id,
        description=f"Updated site banner (enabled={banner.is_enabled}, version={banner.version})",
    )
    return BannerContent(html_content=banner.html_content, is_enabled=banner.is_enabled)


# ── Security settings (MFA enforcement, admin contact) ─────────────────────────


@router.get("/security-settings", response_model=SecuritySettingsRead)
def get_security_settings(
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
) -> SecuritySettings:
    return get_or_create_security_settings(session)


@router.put("/security-settings", response_model=SecuritySettingsRead)
def update_security_settings(
    body: SecuritySettingsUpdate,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> SecuritySettings:
    row = get_or_create_security_settings(session)
    changes = []
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
        changes.append(f"{field}={value}")
    if changes:
        row.updated_at = utcnow()
        row.updated_by_id = admin.id
        session.add(row)
        session.commit()
        session.refresh(row)
        log_activity(
            session,
            admin.id,
            action="update_security_settings",
            resource_type="security_settings",
            resource_id=row.id,
            description=f"Updated security settings: {', '.join(changes)}",
        )
    return row


# ── User Management ───────────────────────────────────────────────────────────


def _user_admin(u: User) -> UserAdmin:
    return UserAdmin(
        id=u.id,
        email=u.email,
        display_name=u.display_name,
        role=u.role,
        is_active=u.is_active,
        storage_quota_mb=u.storage_quota_mb,
        ai_curriculum_builds_limit=u.ai_curriculum_builds_limit,
        ai_curriculum_builds_used=u.ai_curriculum_builds_used,
        ai_slideshow_builds_limit=u.ai_slideshow_builds_limit,
        ai_slideshow_builds_used=u.ai_slideshow_builds_used,
        ai_video_builds_limit=u.ai_video_builds_limit,
        ai_video_builds_used=u.ai_video_builds_used,
        ai_test_generations_limit=u.ai_test_generations_limit,
        ai_test_generations_used=u.ai_test_generations_used,
        ai_professor_turns_limit=u.ai_professor_turns_limit,
        ai_professor_turns_used=u.ai_professor_turns_used,
        mfa_enabled=u.mfa_enabled,
        created_at=u.created_at.isoformat(),
        updated_at=u.updated_at.isoformat(),
    )


@router.get("/users", response_model=list[UserAdmin])
def list_users(
    skip: int = 0,
    limit: int = 100,
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> list[UserAdmin]:
    """List all users (paginated)."""
    users = session.exec(select(User).offset(skip).limit(limit)).all()
    return [_user_admin(u) for u in users]


@router.post("/users", response_model=UserAdmin, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> UserAdmin:
    """Admin creates a new user account."""
    # Login looks accounts up by the lowercased address, so a mixed-case one
    # stored as typed could never sign in (fixed in Phase 16a).
    try:
        email = normalise_email(payload.email)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    existing = session.exec(select(User).where(User.email == email)).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    # Use temporary password or require password reset
    if payload.temporary_password:
        hashed = hash_password(payload.temporary_password)
    else:
        # Create account with a random password; user must reset via password-reset flow
        hashed = hash_password("")

    user = User(
        email=email,
        hashed_password=hashed,
        display_name=payload.display_name or email.split("@")[0],
        role=payload.role,
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    # Log user creation
    log_activity(
        session,
        admin.id,
        action="create_user",
        resource_type="user",
        resource_id=user.id,
        description=f"Admin {admin.email} created user {user.email} with role {user.role.value}",
    )

    return _user_admin(user)


@router.get("/users/{user_id}", response_model=UserAdmin)
def get_user(
    user_id: int,
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> UserAdmin:
    """Retrieve a specific user by ID."""
    user = session.exec(select(User).where(User.id == user_id)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    return _user_admin(user)


@router.put("/users/{user_id}", response_model=UserAdmin)
def update_user(
    user_id: int,
    payload: UserUpdate,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> UserAdmin:
    """Admin updates user metadata."""
    user = session.exec(select(User).where(User.id == user_id)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    changes = []
    if payload.display_name is not None:
        user.display_name = payload.display_name
        changes.append(f"display_name={payload.display_name}")
    if payload.role is not None:
        user.role = payload.role
        changes.append(f"role={payload.role.value}")
    if payload.is_active is not None:
        user.is_active = payload.is_active
        changes.append(f"active={payload.is_active}")

    # These 6 are nullable overrides: omitted = untouched, null = clear the
    # override (inherit the system default), a number = set it explicitly.
    # exclude_unset is what lets "sent as null" and "not sent at all" mean
    # different things — `payload.field is not None` alone can't tell them apart.
    provided = payload.model_dump(exclude_unset=True)
    for field in (
        "storage_quota_mb",
        "ai_curriculum_builds_limit",
        "ai_slideshow_builds_limit",
        "ai_video_builds_limit",
        "ai_test_generations_limit",
        "ai_professor_turns_limit",
    ):
        if field in provided:
            value = provided[field]
            setattr(user, field, value)
            changes.append(f"{field}={value if value is not None else 'default'}")

    user.updated_at = utcnow()
    session.add(user)
    session.commit()
    session.refresh(user)

    # Log the update
    if changes:
        log_activity(
            session,
            admin.id,
            action="update_user",
            resource_type="user",
            resource_id=user_id,
            description=f"Updated user {user.email}: {', '.join(changes)}",
        )

    return _user_admin(user)


EMAIL_TAKEN = "That email is already used by another account"


@router.put("/users/{user_id}/email", response_model=UserEmailChangeResult)
def change_user_email(
    user_id: int,
    payload: UserEmailChange,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> UserEmailChangeResult:
    """Admin changes the email (sign-in identity) of any account, their own included.

    Sign-in tokens carry the email (security.create_access_token), so every
    token the person holds stops working: they sign in again with the new
    address. Everything else hangs off the user id and is untouched (ADR-0040).
    """
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    try:
        new = normalise_email(payload.email)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    old, actor = user.email, admin.email  # admin may be this same row: read first
    self_changed = user.id == admin.id
    if new == old:
        return UserEmailChangeResult(user=_user_admin(user), changed=False, self_changed=False)
    other = session.exec(select(User).where(func.lower(User.email) == new)).first()
    if other is not None and other.id != user.id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=EMAIL_TAKEN)

    # Read before the change: blank admin_contact_email falls back to ADMIN_EMAIL.
    contact_row = get_or_create_security_settings(session)
    was_contact = (
        not contact_row.admin_contact_email
        and effective_admin_contact(session).strip().lower() == old.lower()
    )
    user.email = new
    user.updated_at = utcnow()
    session.add(user)
    try:
        session.commit()
    except IntegrityError:  # a concurrent change took the address first
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=EMAIL_TAKEN)
    session.refresh(user)
    log_activity(
        session,
        admin.id,
        action="update_user_email",
        resource_type="user",
        resource_id=user.id,
        description=f"Admin {actor} changed the email of user #{user.id} from {old} to {new}",
        extra_data={"old_email": old, "new_email": new, "by_admin_id": admin.id},
    )
    note = None
    if was_contact:
        note = (
            f"{old} was the contact address shown on sign-in errors (ADMIN_EMAIL). "
            "Set the contact explicitly in Admin → Settings."
        )
    return UserEmailChangeResult(
        user=_user_admin(user), changed=True, self_changed=self_changed, contact_note=note
    )


@router.post("/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    payload: AdminResetPassword,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    """Admin resets a user's password to a new value."""
    user = session.exec(select(User).where(User.id == user_id)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    user.hashed_password = hash_password(payload.new_password)
    user.updated_at = utcnow()
    session.add(user)
    session.commit()

    # Log the action
    log_activity(
        session,
        admin.id,
        action="reset_user_password",
        resource_type="user",
        resource_id=user_id,
        description=f"Admin {admin.email} reset password for user {user.email}",
    )

    return {"message": f"Password reset for {user.email}"}


@router.post("/users/{user_id}/remove-mfa")
def remove_user_mfa(
    user_id: int,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    """Admin removes MFA from a user account."""
    user = session.exec(select(User).where(User.id == user_id)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    if not user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User does not have MFA enabled",
        )

    user.mfa_enabled = False
    user.mfa_secret = None
    user.updated_at = utcnow()
    session.add(user)
    session.commit()

    # Log the action
    log_activity(
        session,
        admin.id,
        action="remove_user_mfa",
        resource_type="user",
        resource_id=user_id,
        description=f"Admin {admin.email} removed MFA from user {user.email}",
    )

    return {"message": f"MFA removed from {user.email}"}


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> None:
    """Admin soft-deletes a user by deactivating their account."""
    user = session.exec(select(User).where(User.id == user_id)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # Soft delete: deactivate instead of removing
    user.is_active = False
    user.updated_at = utcnow()
    session.add(user)
    session.commit()

    # Log the activity
    log_activity(
        session,
        admin.id,
        action="delete_user",
        resource_type="user",
        resource_id=user_id,
        description=f"Deactivated user {user.email}",
    )


@router.delete("/users/{user_id}/purge", status_code=status.HTTP_204_NO_CONTENT)
def purge_user(
    user_id: int,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> None:
    """Permanently delete a deactivated user and every trace of their data.

    Removes all owned curricula (structure, lessons, review cards, chat
    sessions, assessments, sources — DB rows, uploaded files, and LanceDB
    vectors), any standalone data outside a curriculum, and the user row
    itself. Irreversible, so it's gated on the account already being
    deactivated via DELETE /users/{user_id} — an admin has to make that call
    explicitly first, which also keeps this off the default "delete" button.
    """
    user = session.exec(select(User).where(User.id == user_id)).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Deactivate the user before permanently deleting them",
        )
    if user.id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete your own account"
        )

    from ..deck_build import gc_deck_dirs
    from ..models import Assessment, BulletinItem, Curriculum, ReviewCard, Source
    from ..models import Session as ChatSession
    from ..vectorstore import delete_by_curriculum, delete_by_source
    from .curriculum import purge_curriculum_records
    from .learn import gc_media_files
    from .sources import UPLOADS_ROOT

    email = user.email
    curriculum_ids = [
        c.id for c in session.exec(select(Curriculum).where(Curriculum.owner_id == user_id)).all()
    ]
    for cid in curriculum_ids:
        purge_curriculum_records(session, cid)

    # Sources uploaded/researched but never attached to a curriculum.
    orphan_sources = session.exec(select(Source).where(Source.owner_id == user_id)).all()
    for src in orphan_sources:
        if src.file_path:
            full_path = UPLOADS_ROOT / src.file_path
            if full_path.exists():
                full_path.unlink()
        session.delete(src)

    # Owner-scoped rows the per-curriculum purge above doesn't reach: general/
    # professor chats, standalone assessments, stray review cards, logs from
    # a curriculum that's since been deleted, bulletin posts.
    session.query(ChatSession).filter(ChatSession.owner_id == user_id).delete()
    session.query(Assessment).filter(Assessment.owner_id == user_id).delete()
    session.query(ReviewCard).filter(ReviewCard.user_id == user_id).delete()
    session.query(CurriculumLog).filter(CurriculumLog.user_id == user_id).delete()
    session.query(BulletinItem).filter(BulletinItem.publisher_id == user_id).delete()

    # Audit/reference rows: keep the record, drop the dangling reference.
    session.query(ActivityLog).filter(ActivityLog.user_id == user_id).update({"user_id": None})
    session.query(Invite).filter(Invite.used_by_id == user_id).update({"used_by_id": None})
    session.query(Invite).filter(Invite.created_by_id == user_id).delete()
    session.query(NewUserAnnouncement).filter(NewUserAnnouncement.updated_by_id == user_id).update(
        {"updated_by_id": None}
    )
    session.query(BannerAnnouncement).filter(BannerAnnouncement.updated_by_id == user_id).update(
        {"updated_by_id": None}
    )
    session.query(SecuritySettings).filter(SecuritySettings.updated_by_id == user_id).update(
        {"updated_by_id": None}
    )

    session.delete(user)

    log_activity(
        session,
        admin.id,
        action="purge_user",
        resource_type="user",
        resource_id=user_id,
        description=f"Admin {admin.email} permanently deleted user {email} and all associated data",
    )

    session.commit()

    for cid in curriculum_ids:
        delete_by_curriculum(cid)  # LanceDB chunks have no DB row to cascade from
    for src in orphan_sources:
        delete_by_source(src.id)
    gc_media_files()
    gc_deck_dirs()  # decks cascade in the DB; their files do not

    user_dir = UPLOADS_ROOT / str(user_id)
    if user_dir.is_dir():
        shutil.rmtree(user_dir, ignore_errors=True)


# ── Invites (Phase 1 — closed registration) ───────────────────────────────────


def _invite_read(invite: Invite, session: Session) -> InviteRead:
    creator = session.get(User, invite.created_by_id)
    redeemer = session.get(User, invite.used_by_id) if invite.used_by_id else None
    if invite.used_at is not None:
        state = "used"
    elif invite.expires_at < utcnow():
        state = "expired"
    else:
        state = "pending"
    return InviteRead(
        id=invite.id,
        token=invite.token,
        status=state,
        created_by_email=creator.email if creator else "unknown",
        used_by_email=redeemer.email if redeemer else None,
        used_at=invite.used_at.isoformat() if invite.used_at else None,
        expires_at=invite.expires_at.isoformat(),
        created_at=invite.created_at.isoformat(),
    )


@router.post("/invites", response_model=InviteRead, status_code=status.HTTP_201_CREATED)
def create_invite(
    payload: InviteCreate,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> InviteRead:
    """Mint a single-use, expiring registration link. See models.Invite."""
    hours = payload.expires_hours or settings.invite_token_expire_hours
    invite = Invite(
        token=generate_invite_token(),
        created_by_id=admin.id,
        expires_at=utcnow() + timedelta(hours=hours),
    )
    session.add(invite)
    session.commit()
    session.refresh(invite)

    log_activity(
        session,
        admin.id,
        action="create_invite",
        resource_type="invite",
        resource_id=invite.id,
        description=f"Admin {admin.email} created a registration invite (expires in {hours}h)",
    )

    return _invite_read(invite, session)


@router.get("/invites", response_model=list[InviteRead])
def list_invites(
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> list[InviteRead]:
    invites = session.exec(select(Invite).order_by(Invite.created_at.desc())).all()
    return [_invite_read(i, session) for i in invites]


# ── Activity Logs ────────────────────────────────────────────────────────────


class ActivityLogResponse(BaseModel):
    id: int
    user_id: Optional[int]
    user_email: Optional[str] = None  # Added for display
    user_name: Optional[str] = None  # Added for display
    action: str
    resource_type: Optional[str]
    resource_id: Optional[int]
    description: str
    extra_data: dict
    ip_address: Optional[str]
    created_at: str


class CurriculumLogResponse(BaseModel):
    id: int
    user_id: int
    user_email: str
    user_name: Optional[str]
    curriculum_id: Optional[int]
    operation: str
    status: str
    started_at: str
    ended_at: Optional[str]
    duration_ms: float
    context: dict
    checkpoints: list[dict]
    llm_calls: list[dict]
    result_preview: Optional[str]
    structure_generated: bool
    error: Optional[str]


@router.get("/activity-logs", response_model=list[ActivityLogResponse])
def get_activity_logs(
    skip: int = 0,
    limit: int = 100,
    days: int = 7,
    action: Optional[str] = None,
    user_id: Optional[int] = None,
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> list[ActivityLogResponse]:
    """Get activity logs (last N days, optionally filtered by action or user)."""
    cutoff = datetime.now(UTC) - timedelta(days=days)

    query = select(ActivityLog).where(ActivityLog.created_at >= cutoff)

    if action:
        query = query.where(ActivityLog.action == action)
    if user_id:
        query = query.where(ActivityLog.user_id == user_id)

    logs = session.exec(
        query.order_by(ActivityLog.created_at.desc()).offset(skip).limit(limit)
    ).all()

    result = []
    for log in logs:
        user = session.get(User, log.user_id) if log.user_id else None
        result.append(
            ActivityLogResponse(
                id=log.id,
                user_id=log.user_id,
                user_email=user.email if user else None,
                user_name=user.display_name if user else None,
                action=log.action,
                resource_type=log.resource_type,
                resource_id=log.resource_id,
                description=log.description,
                extra_data=log.extra_data,
                ip_address=log.ip_address,
                created_at=log.created_at.isoformat(),
            )
        )

    return result


@router.get("/curriculum-logs", response_model=list[CurriculumLogResponse])
def get_curriculum_logs(
    skip: int = 0,
    limit: int = 50,
    user_id: Optional[int] = None,
    curriculum_id: Optional[int] = None,
    subject: Optional[str] = None,
    operation: Optional[str] = None,
    status: Optional[str] = None,
    days: int = 30,
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> list[CurriculumLogResponse]:
    """Get detailed curriculum operation logs with filtering (admin only).

    Returns structured logs of curriculum design and synthesis operations, including:
    - Timing breakdown (checkpoints per step)
    - LLM metrics (model, prompt/generated tokens, duration)
    - Context (subject, source count, message count)
    - Status (completed or failed with error)

    Useful for:
    - Diagnosing slow operations (check checkpoints)
    - Tracking token usage and model selection
    - Debugging failed synthesis operations
    - Understanding which curriculum features were used

    See LOGGING.md for full documentation.
    """
    cutoff = datetime.now(UTC) - timedelta(days=days)

    query = select(CurriculumLog).where(CurriculumLog.started_at >= cutoff)

    if user_id:
        query = query.where(CurriculumLog.user_id == user_id)
    if curriculum_id:
        query = query.where(CurriculumLog.curriculum_id == curriculum_id)
    if subject:
        query = query.where(
            func.jsonb_extract_path_text(CurriculumLog.context, "subject") == subject
        )
    if operation:
        query = query.where(CurriculumLog.operation == operation)
    if status:
        query = query.where(CurriculumLog.status == status)

    logs = session.exec(
        query.order_by(CurriculumLog.started_at.desc()).offset(skip).limit(limit)
    ).all()

    result = []
    for log in logs:
        user = session.get(User, log.user_id)
        result.append(
            CurriculumLogResponse(
                id=log.id,
                user_id=log.user_id,
                user_email=user.email if user else "unknown",
                user_name=user.display_name if user else None,
                curriculum_id=log.curriculum_id,
                operation=log.operation,
                status=log.status,
                started_at=log.started_at.isoformat(),
                ended_at=log.ended_at.isoformat() if log.ended_at else None,
                duration_ms=log.duration_ms,
                context=log.context,
                checkpoints=log.checkpoints,
                llm_calls=log.llm_calls,
                result_preview=log.result_preview,
                structure_generated=log.structure_generated,
                error=log.error,
            )
        )

    return result


@router.get("/backups")
def list_backups(
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    """Admin → Backups: the schedule, the retention and the bundles `./manage.sh backup` made.

    The files live where only the installing user (or root) can read them, so this
    lists the `backups` rows that manage.sh registers and removes; it never touches
    the disk. Settings come from .env (BACKUP_DIR / BACKUP_KEEP / BACKUP_SCHEDULE)."""
    rows = session.exec(select(Backup).order_by(Backup.created_at.desc()).limit(100)).all()
    return {
        "schedule": settings.backup_schedule or "off",
        "keep": settings.backup_keep,
        "directory": settings.backup_dir or "<install folder>/backups",
        "backups": [
            {
                "id": b.id,
                "label": b.label,
                "location": b.location,
                "size_bytes": b.size_bytes,
                "created_at": b.created_at,
            }
            for b in rows
        ],
    }


@router.post("/restart")
def restart_backend(
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    """Gracefully restart the backend process."""
    # Log the restart action
    log_activity(
        session,
        admin.id,
        action="restart_backend",
        description=f"Admin {admin.email} initiated backend restart",
    )

    # Send SIGTERM to this worker; the uvicorn reload watcher spawns a fresh one.
    import threading
    import time

    def restart():
        time.sleep(0.5)
        os.kill(os.getpid(), signal.SIGTERM)

    thread = threading.Thread(target=restart, daemon=True)
    thread.start()

    return {"message": "Backend restart initiated. Server will restart in a moment."}
