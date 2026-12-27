"""Core data models (SQLModel tables).

Mirrors the planning doc's data model:
  User · Curriculum · Session · Assessment · BulletinItem · Backup

JSON-heavy fields (versioned curriculum trees, learning profiles, performance
vectors) use JSONB so Postgres can index/query them later without a migration.
"""

from datetime import UTC, datetime
from enum import Enum
from typing import Any, Optional

from sqlalchemy import Column, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    # Naive on purpose: Postgres columns here are "timestamp without time zone",
    # so values loaded back from the DB are naive. A tz-aware value from this
    # helper compared against a DB-loaded one raises "can't compare offset-naive
    # and offset-aware datetimes" (e.g. srs.get_srs_stats summing over cards).
    return datetime.now(UTC).replace(tzinfo=None)


# ── Enums ────────────────────────────────────────────────────────────────────
class Role(str, Enum):
    admin = "admin"
    user = "user"


class CurriculumStatus(str, Enum):
    draft = "draft"
    active = "active"
    published = "published"
    archived = "archived"


class AssessmentKind(str, Enum):
    mcq = "mcq"
    short_answer = "short_answer"
    essay = "essay"


class SourceOrigin(str, Enum):
    upload = "upload"
    web = "web"
    generated = "generated"


class SourceKind(str, Enum):
    pdf = "pdf"
    docx = "docx"
    pptx = "pptx"
    xlsx = "xlsx"
    txt = "txt"
    md = "md"
    url = "url"
    web_search = "web_search"


class SourceStatus(str, Enum):
    pending = "pending"
    extracting = "extracting"
    chunked = "chunked"  # Phase 0 terminal success state
    embedded = "embedded"  # Phase 1
    failed = "failed"


class AssetKind(str, Enum):
    slides = "slides"
    video = "video"


class AssetStatus(str, Enum):
    pending = "pending"
    building = "building"
    ready = "ready"
    failed = "failed"
    stale = "stale"


class LessonStatus(str, Enum):
    pending = "pending"
    compiling = "compiling"
    ready = "ready"
    failed = "failed"


# ── Tables ───────────────────────────────────────────────────────────────────
class User(SQLModel, table=True):
    __tablename__ = "users"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    hashed_password: str
    display_name: str = ""
    role: Role = Field(default=Role.user)
    is_active: bool = True

    # Conversational onboarding result. Free-form but typically holds:
    #   goals, motivation, prior_knowledge, pace, pedagogy[], modality, learning_style
    #   (no schedule/timeline field — PATH is self-paced, never interviewed for)
    learning_profile: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    # Display preferences, {"theme": "dark"|"light"|"system", "boost": bool} (Phase 13,
    # ADR-0033). Kept out of learning_profile because onboarding replaces that wholesale.
    ui_prefs: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )
    # Soft storage quota in MB (enforced in Phase 2 admin). None = inherit
    # BudgetDefaults.storage_quota_mb_default (see app/budgets.py); a number
    # here is an explicit per-user override an admin set on the Users tab,
    # 0 meaning unlimited. Raised 1024 -> 8192 on 2026-07-30, resolving the
    # open decision in docs/history/LESSON_MEDIA_PLAN §13.2 — that value now lives as the
    # system default on the Admin → Budget Defaults tab, not hardcoded here.
    storage_quota_mb: Optional[int] = None

    # Per-user weekly budgets on AI-cost endpoints, one pool per category —
    # see security.require_budget / app/budgets.py. Each *_limit below is an
    # override: None = inherit the admin-configured system default
    # (BudgetDefaults, Admin → Budget Defaults tab), a number is an explicit
    # per-user override set on the Users tab (0 = unlimited). ai_budget_week
    # is an ISO week string ("YYYY-Www"), not a timestamp: a weekly reset only
    # needs string equality against "this week", not a windowed query. All
    # five *_used counters share this one marker and reset together the first
    # time any of them is touched in a new week.
    ai_budget_week: str = ""
    # Curriculum builds: finalizing a curriculum (POST /curriculum). The
    # design/turn chat and design/from-sources synthesis that lead up to it
    # are billed against ai_professor_turns_* instead, so exploring in the
    # wizard never burns this scarce pool.
    ai_curriculum_builds_limit: Optional[int] = None
    ai_curriculum_builds_used: int = 0
    # Slideshow builds: the whole-curriculum bulk build only
    # (POST .../media/build). Rebuilding a single lesson's deck is unmetered.
    ai_slideshow_builds_limit: Optional[int] = None
    ai_slideshow_builds_used: int = 0
    # Video builds: POST .../media/video-export.
    ai_video_builds_limit: Optional[int] = None
    ai_video_builds_used: int = 0
    # Test generation: all 7 generate/regenerate endpoints (sync + async).
    ai_test_generations_limit: Optional[int] = None
    ai_test_generations_used: int = 0
    # Professor utilization: Professor chat turns, plus curriculum
    # design/turn and design/from-sources — the interactive/exploratory AI
    # lanes, as opposed to the "builds" they eventually produce.
    ai_professor_turns_limit: Optional[int] = None
    ai_professor_turns_used: int = 0

    # Presentation build picker defaults (docs/history/LESSON_MEDIA_PLAN). Saved the moment
    # a user picks a voice/speed/theme, so the next build — on any device —
    # starts from their last choice instead of the hardcoded picker defaults.
    media_pref_voice: str = ""
    media_pref_speed: Optional[float] = None
    media_pref_theme: str = ""
    media_pref_theme_overrides: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSONB)
    )
    # "" = never set, frontend falls back to "overview". "overview" |
    # "curriculum_coverage" once chosen — see docs/history/LESSON_MEDIA_PLAN.md §6.1.
    media_pref_detail_level: str = ""

    # MFA: TOTP secret for Google Authenticator
    mfa_secret: Optional[str] = None
    mfa_enabled: bool = False

    # Password reset: token-based, time-limited
    password_reset_token: Optional[str] = None
    password_reset_expires_at: Optional[datetime] = None

    # New-user popup + site banner (see NewUserAnnouncement / BannerAnnouncement).
    # show_new_user_popup starts true so the popup keeps showing on every login
    # until the user unchecks "show next time"; banner_dismissed_version >=
    # BannerAnnouncement.version means this user has already dismissed the
    # current banner content.
    show_new_user_popup: bool = True
    banner_dismissed_version: int = 0

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Curriculum(SQLModel, table=True):
    __tablename__ = "curricula"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="users.id", index=True)

    title: str
    subject: str = ""
    description: str = Field(default="", sa_column=Column(Text))

    # Structured JSON tree: modules -> lessons -> objectives. Versioned in-place.
    structure: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    version: int = 1

    granularity: str = "module"  # module | lesson | objective
    pedagogy: list[str] = Field(default_factory=list, sa_column=Column(JSONB))
    resources: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSONB))

    status: CurriculumStatus = Field(default=CurriculumStatus.draft)
    published: bool = False

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SessionType(str, Enum):
    design = "design"
    professor = "professor"
    general = "general"


class Session(SQLModel, table=True):
    """A logged conversation thread (design, professor, or general)."""

    __tablename__ = "sessions"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="users.id", index=True)
    curriculum_id: Optional[int] = Field(
        default=None, foreign_key="curricula.id", index=True, ondelete="CASCADE"
    )

    session_type: SessionType = Field(default=SessionType.general, index=True)
    title: str = "Untitled session"
    # Enriched messages: {role, content, timestamp, model?, tokens_generated?,
    #   tokens_prompt?, duration_ms?, structure_snapshot?}
    messages: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSONB))
    notes: str = Field(default="", sa_column=Column(Text))

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Assessment(SQLModel, table=True):
    """A generated test plus (optionally) the learner's results."""

    __tablename__ = "assessments"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="users.id", index=True)
    curriculum_id: Optional[int] = Field(
        default=None, foreign_key="curricula.id", index=True, ondelete="CASCADE"
    )

    title: str = ""
    kind: AssessmentKind = Field(default=AssessmentKind.mcq)
    topic: str = ""
    bloom_level: str = "understand"

    # Generated items. For MCQ: [{question, choices[], answer_index, explanation}]
    items: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSONB))
    # Learner answers keyed by item index -> chosen index.
    responses: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    # Per-objective mastery signal for the Phase 1 SRS engine.
    performance_vector: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))

    score: Optional[float] = None
    completed: bool = False
    # User-toggled: excluded from dashboard stat aggregates, still listed.
    suppressed: bool = False

    # Test action tracking: retake, scramble, regenerate
    parent_id: Optional[int] = Field(
        default=None,
        foreign_key="assessments.id",
        index=True,
    )
    action_origin: Optional[str] = Field(
        default=None,
        description="'original' | 'retake' | 'scramble' | 'regenerate'",
    )
    # Generation metadata for retake/regenerate. {mode, topic, bloom_level, num_questions, num_choices, source_id, csv_mode, num_distractors, num_extra}
    generation_params: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB),
    )

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class BulletinItem(SQLModel, table=True):
    """Public, forkable curriculum reference (Phase 2 surfaces the board UI)."""

    __tablename__ = "bulletin_items"

    id: Optional[int] = Field(default=None, primary_key=True)
    curriculum_id: int = Field(foreign_key="curricula.id", index=True, ondelete="CASCADE")
    publisher_id: int = Field(foreign_key="users.id", index=True)

    title: str
    summary: str = Field(default="", sa_column=Column(Text))
    rating_sum: int = 0
    rating_count: int = 0
    fork_count: int = 0
    # Snapshot detached from the live curriculum at publish time.
    snapshot: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))

    created_at: datetime = Field(default_factory=utcnow)


class Backup(SQLModel, table=True):
    __tablename__ = "backups"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: Optional[int] = Field(default=None, foreign_key="users.id", index=True)
    label: str = ""
    location: str = ""  # filesystem path or object-store key
    size_bytes: int = 0
    created_at: datetime = Field(default_factory=utcnow)


class Invite(SQLModel, table=True):
    """Single-use registration invite (Phase 1 — closed registration).

    Validity is time- and use-bound only — not tied to the issuing admin's
    live role. Once minted, an invite was authorized by whoever held admin at
    creation time; demoting or deactivating that admin later does not
    retroactively revoke links already handed out (there is no re-check of
    created_by_id's current role at redemption). Re-deriving validity from the
    issuer's live state would silently invalidate outstanding invites on an
    unrelated admin-roster change — a support-desk footgun for no security
    gain, since the grant was legitimate at mint time either way.
    """

    __tablename__ = "invites"

    id: Optional[int] = Field(default=None, primary_key=True)
    token: str = Field(index=True, unique=True)
    created_by_id: int = Field(foreign_key="users.id", index=True)
    used_by_id: Optional[int] = Field(default=None, foreign_key="users.id")
    used_at: Optional[datetime] = None
    expires_at: datetime
    created_at: datetime = Field(default_factory=utcnow)


class ActivityLog(SQLModel, table=True):
    """System activity log for audit trail + admin dashboard."""

    __tablename__ = "activity_logs"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: Optional[int] = Field(default=None, foreign_key="users.id", index=True)
    action: str = Field(
        index=True
    )  # login, logout, create_curriculum, create_test, create_user, update_user, delete_user, etc.
    resource_type: Optional[str] = None  # curriculum, assessment, user, etc.
    resource_id: Optional[int] = None
    description: str = ""
    # Extra data: status codes, error messages, etc.
    extra_data: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    ip_address: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow, index=True)


class CurriculumLog(SQLModel, table=True):
    """Detailed structured curriculum operation logs for performance monitoring + debugging.

    Persists output from CurriculumLogger (see curriculum_log.py). Records every curriculum
    design_turn and synthesis operation with full timing, LLM metrics, and error context.

    Indexed by user_id, curriculum_id, operation, and status for efficient filtering.
    Accessible via /api/admin/curriculum-logs (admin only) and Admin Panel UI.

    Fields:
    - operation: "design_turn", "synthesize_from_sources"
    - status: "pending", "completed", or "failed"
    - checkpoints: [{checkpoint, elapsed_ms, metadata}] — per-step timing
    - llm_calls: [{step, model, prompt_tokens, generated_tokens, duration_ms}]
    - context: {subject, message_count, source_count} — operation metadata
    - error: Full exception text if status="failed"

    See LOGGING.md for admin documentation and SQL query examples.
    """

    __tablename__ = "curriculum_logs"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    curriculum_id: Optional[int] = Field(
        default=None, foreign_key="curricula.id", index=True, ondelete="CASCADE"
    )
    operation: str = Field(index=True)  # design_turn, synthesize_from_sources, etc.
    status: str = Field(default="pending", index=True)  # pending, completed, failed
    started_at: datetime = Field(default_factory=utcnow, index=True)
    ended_at: Optional[datetime] = None
    duration_ms: float = 0.0
    context: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSONB)
    )  # subject, source_count, etc.
    checkpoints: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSONB)
    )  # timing details
    llm_calls: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSONB)
    )  # model, tokens, timing
    result_preview: Optional[str] = None
    structure_generated: bool = False
    error: Optional[str] = None


class ModelConfig(SQLModel, table=True):
    """Persistent model router configuration (survives restarts).

    Precedence for every router field (ADR-0023): a set value here wins; an
    empty string (or NULL) means "not chosen yet" and the router falls back to
    .env (app/config.py). So the bare row that opening Admin -> Model Router
    creates inherits .env instead of baking in code defaults; an admin save
    makes the shown (resolved) values durable. "The database is the
    configuration; .env seeds it."
    """

    __tablename__ = "model_config"

    id: Optional[int] = Field(default=None, primary_key=True)
    model_professor: str = ""
    model_fast: str = ""
    model_embed: str = ""
    model_pin: Optional[str] = None
    updated_at: datetime = Field(default_factory=utcnow)

    # ── Provider selection (per-role: "ollama" | "bedrock" | "openai_compat";
    # the embed lane may also be "fastembed", the built-in CPU embedder) ─────
    # NULL = "not explicitly set" -> the router falls back to .env
    # (settings.bedrock_provider_*). A non-NULL value here always wins over
    # .env, including once an admin save persists the resolved default back —
    # "the database is the configuration; .env seeds it once" (docs/history/DEPLOYMENT_PLAN
    # §9 Phase 0, item 2). Was `str = "ollama"`: a bare ModelConfig() (e.g. the
    # one set_legacy_embed()/_get_or_create_config() create on first touch)
    # used to bake in a concrete "ollama" default that silently masked .env
    # forever, on all three lanes, from the moment the row existed.
    provider_professor: Optional[str] = None
    provider_fast: Optional[str] = None
    provider_embed: Optional[str] = None

    # Bedrock model IDs per role (kept separate from the Ollama names so
    # switching provider back and forth preserves both selections).
    # Code defaults live in app/config.py (bedrock_model_*); "" inherits them.
    bedrock_model_professor: str = ""
    bedrock_model_fast: str = ""
    bedrock_model_embed: str = ""

    # ── Speech / narration lane (docs/history/LESSON_MEDIA_PLAN Phase 7) ──────────────────
    # piper: bundled, CPU-only, runs anywhere — the default.
    # xtts:  voice-cloned, needs the XTTS service (GPU for usable speed).
    # polly: AWS, no local compute at all; costs money, uses the Bedrock creds.
    # "" inherits .env (speech_provider, piper_voice, polly_voice, polly_engine).
    provider_speech: str = ""
    speech_voice_piper: str = ""
    speech_voice_xtts: str = ""  # reference clip; blank = first available
    speech_voice_polly: str = ""
    polly_engine: str = ""  # standard | neural | generative | long-form
    # Premium voice (ADR-0029): provider_speech = "openrouter" | "elevenlabs" turns it on.
    # "" / NULL inherit .env like every router field (ADR-0023).
    speech_model_openrouter: str = ""
    speech_voice_openrouter: str = ""
    speech_model_elevenlabs: str = ""
    speech_voice_elevenlabs: str = ""
    elevenlabs_api_key: str = ""  # write-only in the API (S3)
    speech_daily_cap_usd: Optional[float] = None  # None inherits PREMIUM_VOICE_DAILY_CAP_USD
    piper_length_scale: Optional[float] = None  # None inherits PIPER_LENGTH_SCALE

    # Bedrock credentials — optional; blank falls back to boto3's default chain
    # (env vars → IAM instance role). Secret is redacted on GET (admin router).
    bedrock_region: str = ""  # "" inherits .env BEDROCK_REGION
    bedrock_access_key: str = ""
    bedrock_secret_key: str = ""

    # ── Bedrock advanced overrides (per lane) ────────────────────────────────
    # Raw JSON merged into Converse's additionalModelRequestFields — the escape
    # hatch for any model's reasoning/thinking toggle we haven't hard-coded a
    # default for (each vendor uses a different field shape). Empty = no extra
    # fields beyond the built-in per-model-family defaults in bedrock.py.
    bedrock_extra_professor: str = ""
    bedrock_extra_fast: str = ""
    bedrock_extra_embed: str = ""
    # Per-lane output-token ceiling override. None = provider default (8192).
    # Reasoning models can burn the whole budget on hidden thinking before any
    # visible text — bump this (or add a thinking-disable override above) if a
    # lane keeps hitting the "spent its budget with no output" error.
    bedrock_max_tokens_professor: Optional[int] = None
    bedrock_max_tokens_fast: Optional[int] = None

    # ── OpenAI-compatible provider (ADR-0004, ADR-0025) ──────────────────────
    # "" inherits .env (openai_compat_*). The key is write-only in the admin API
    # and redacted everywhere (S3). A blank model uses the preset's measured
    # Best value pick (providers/model_recommendations.toml).
    openai_compat_preset: str = ""  # openrouter | openai | custom
    openai_compat_base_url: str = ""
    openai_compat_api_key: str = ""
    openai_compat_model_professor: str = ""
    openai_compat_model_fast: str = ""
    openai_compat_model_embed: str = ""
    # Built-in CPU embedder model (ADR-0009); "" inherits .env FASTEMBED_MODEL.
    fastembed_model: str = ""

    # ── Embed serving descriptor (Phase C) ───────────────────────────────────
    # What the vector store is CURRENTLY populated with — distinct from the
    # configured embed lane above. Retrieval + normal ingestion use these so
    # query and stored vectors share one space. Changing the configured embed
    # model only flips these after an admin-triggered re-index completes.
    # "" = never re-indexed: inherit .env (embed_serving_*), as before a row existed.
    embed_serving_provider: str = ""
    embed_serving_model: str = ""


class SpeechSpend(SQLModel, table=True):
    """One premium-voice request that the service accepted (ADR-0029).

    A ledger of its own, outside the AI budgets: the premium voice has a daily
    cap, and this is what the cap adds up. ``usd`` is the estimate at the
    published per-character price, charged even if the audio was cut short.
    """

    __tablename__ = "speech_spend"

    id: Optional[int] = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    engine: str = ""  # openrouter | elevenlabs
    model: str = ""
    chars: int = 0
    usd: float = 0.0
    note: str = ""  # "audition" or the deck it was built for; never the text


class BudgetDefaults(SQLModel, table=True):
    """System-wide default storage/AI budgets (singleton row, mirrors ModelConfig).

    A user's own storage_quota_mb / ai_*_limit fields are overrides — None
    means "inherit the matching *_default field here" (see app/budgets.py).
    Admin-editable on the Admin → Budget Defaults tab; changing a default here
    immediately re-applies to every user who has never been given an explicit
    override, with no per-user migration needed.
    """

    __tablename__ = "budget_defaults"

    id: Optional[int] = Field(default=None, primary_key=True)
    storage_quota_mb_default: int = 8192
    ai_curriculum_builds_limit_default: int = 2
    ai_slideshow_builds_limit_default: int = 2
    ai_video_builds_limit_default: int = 2
    ai_test_generations_limit_default: int = 10
    ai_professor_turns_limit_default: int = 100
    updated_at: datetime = Field(default_factory=utcnow)


class NewUserAnnouncement(SQLModel, table=True):
    """New-account welcome popup (singleton row, mirrors ModelConfig).

    Shown to a user on login while their own User.show_new_user_popup is
    true; they can suppress it for good from the popup's checkbox. Content
    is admin-edited HTML (Admin -> New User Popup tab), sanitized client-side
    before rendering.
    """

    __tablename__ = "new_user_announcement"

    id: Optional[int] = Field(default=None, primary_key=True)
    html_content: str = Field(default="", sa_column=Column(Text))
    is_enabled: bool = False
    updated_at: datetime = Field(default_factory=utcnow)
    updated_by_id: Optional[int] = Field(default=None, foreign_key="users.id")


class BannerAnnouncement(SQLModel, table=True):
    """Site-wide banner shown on every page (singleton row, mirrors ModelConfig).

    `version` bumps whenever the admin changes html_content, which makes
    every user's per-account dismissal (User.banner_dismissed_version) stale
    so the banner reappears for everyone — no per-user migration needed.
    """

    __tablename__ = "banner_announcement"

    id: Optional[int] = Field(default=None, primary_key=True)
    html_content: str = Field(default="", sa_column=Column(Text))
    is_enabled: bool = False
    version: int = 1
    updated_at: datetime = Field(default_factory=utcnow)
    updated_by_id: Optional[int] = Field(default=None, foreign_key="users.id")


class SecuritySettings(SQLModel, table=True):
    """Login-security policy (singleton row, mirrors ModelConfig).

    mfa_enforce_all takes priority over mfa_enforce_admin (both booleans are
    independent switches, OR'd together — see security_settings.mfa_mandated_for).
    admin_contact_email blank falls back to config.settings.admin_email.
    """

    __tablename__ = "security_settings"

    id: Optional[int] = Field(default=None, primary_key=True)
    mfa_enforce_admin: bool = False
    mfa_enforce_all: bool = False
    admin_contact_email: str = ""
    updated_at: datetime = Field(default_factory=utcnow)
    updated_by_id: Optional[int] = Field(default=None, foreign_key="users.id")


class Source(SQLModel, table=True):
    """Ingested knowledge source (upload, URL, or generated)."""

    __tablename__ = "sources"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="users.id", index=True)
    curriculum_id: Optional[int] = Field(
        default=None, foreign_key="curricula.id", index=True, ondelete="CASCADE"
    )

    origin: SourceOrigin = Field(default=SourceOrigin.upload)
    kind: SourceKind
    title: str
    url: Optional[str] = None
    file_path: Optional[str] = None  # relative to uploads dir
    bytes: int = 0

    status: SourceStatus = Field(default=SourceStatus.pending)
    # {score: 0-1, rationale: str, signals: [...]}
    credibility: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    error: Optional[str] = None
    # Extracted text stored inline for Phase 0 simplicity.
    # lucent: Text column ceiling — move to sidecar files if sources routinely exceed ~10 MB extracted text
    extracted_text: Optional[str] = Field(default=None, sa_column=Column(Text))

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ReviewCard(SQLModel, table=True):
    """FSRS spaced repetition card — one per (user, curriculum, objective)."""

    __tablename__ = "review_cards"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    curriculum_id: int = Field(foreign_key="curricula.id", index=True, ondelete="CASCADE")
    objective: str  # objective key from performance_vector

    difficulty: float = 0.0
    stability: float = 0.0
    reps: int = 0
    lapses: int = 0
    interval_days: int = 0
    due: datetime = Field(default_factory=utcnow)
    last_review: Optional[datetime] = None

    # Last question shown for this card (from assessment items)
    last_item: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    # Aggregate stats
    total_reviews: int = 0
    total_correct: int = 0

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Lesson(SQLModel, table=True):
    """Compiled lesson content (RAG-grounded markdown with citations).

    # lucent: single-owner ceiling — split content vs. per-user progress
    #   when curricula become shareable/forkable
    """

    __tablename__ = "lessons"

    id: Optional[int] = Field(default=None, primary_key=True)
    curriculum_id: int = Field(foreign_key="curricula.id", index=True, ondelete="CASCADE")
    module_idx: int
    lesson_idx: int
    # Stable identity: matches the `uid` on the lesson spec in curriculum.structure.
    # Position (module_idx/lesson_idx) is addressing only; uid survives edits.
    lesson_uid: Optional[str] = Field(default=None, index=True)
    title: str

    body: str = Field(default="", sa_column=Column(Text))
    # [{source_id, quote, url}]
    citations: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSONB))
    model: str = ""
    version: int = 1
    status: LessonStatus = Field(default=LessonStatus.pending)
    completed: bool = False
    edited: bool = False  # manually edited — regenerate must warn before overwriting
    last_viewed_at: Optional[datetime] = None

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class LessonAsset(SQLModel, table=True):
    """A generated presentation for one lesson — narrated web-slides or video.

    One row per (lesson, kind). Separate from Lesson rather than columns on it:
    the two kinds have independent lifecycles (delete the video, keep the deck),
    and a failed build must not touch the lesson the student is reading.

    See docs/history/LESSON_MEDIA_PLAN.md §3.
    """

    __tablename__ = "lesson_assets"
    __table_args__ = (UniqueConstraint("lesson_id", "kind", name="uq_lesson_asset_kind"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    lesson_id: int = Field(foreign_key="lessons.id", index=True, ondelete="CASCADE")
    # Denormalized so curriculum-level list/build/delete is one query rather than
    # a join through lessons.
    curriculum_id: int = Field(foreign_key="curricula.id", index=True, ondelete="CASCADE")
    kind: AssetKind
    status: AssetStatus = Field(default=AssetStatus.pending)

    # Unguessable URL segment. /media is an unauthenticated StaticFiles mount, so
    # this is what keeps one student's decks off another's guessable path.
    # lucent: unguessable-path ceiling — upgrade to an authed streaming route or
    #   signed short-TTL tokens before any multi-user/public deployment.
    slug: str = Field(default="", index=True)
    path: str = ""  # dir relative to MEDIA_ROOT

    spec: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    coverage: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))

    slide_count: int = 0
    duration_s: float = 0.0
    bytes: int = 0
    voice: str = ""
    model: str = ""
    provider: str = ""
    # Lesson.version at build time. Differs from the live lesson -> stale badge.
    source_version: int = 0
    error: Optional[str] = None

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
