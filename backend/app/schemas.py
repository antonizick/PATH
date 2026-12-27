"""Request/response schemas (the API contract, decoupled from DB models)."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from .models import (
    AssessmentKind,
    CurriculumStatus,
    LessonStatus,
    Role,
    SessionType,
    SourceKind,
    SourceOrigin,
    SourceStatus,
)
from .security import normalise_email


# ── Auth ─────────────────────────────────────────────────────────────────────
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# Local-first: accept any "x@y" address, including reserved TLDs like .local
# (the bootstrap admin itself is admin@path.local). We only sanity-check shape.
class UserRegister(BaseModel):
    email: str
    password: str
    display_name: str = ""
    # Required unless the deployment has ALLOW_OPEN_REGISTRATION set.
    invite_token: Optional[str] = None

    @field_validator("email")
    @classmethod
    def _looks_like_email(cls, v: str) -> str:
        return normalise_email(v)

    @field_validator("password")
    @classmethod
    def _min_password(cls, v: str) -> str:
        if len(v) < 6:
            raise ValueError("Password must be at least 6 characters")
        return v


class UserRead(BaseModel):
    id: int
    email: str
    display_name: str
    role: Role
    learning_profile: dict[str, Any]
    ui_prefs: dict[str, Any] = {}
    storage_quota_mb: Optional[int] = None  # None = inherits the system default
    mfa_enabled: bool
    is_active: bool


class UserAdmin(BaseModel):
    """Admin view of user (includes metadata for admin CRUD).

    storage_quota_mb and the five ai_*_limit fields are the user's own
    override — None means "inherit the system default" (GET
    /api/admin/budget-defaults); the admin UI resolves the value it displays
    by combining the two client-side.
    """

    id: int
    email: str
    display_name: str
    role: Role
    is_active: bool
    storage_quota_mb: Optional[int] = None
    ai_curriculum_builds_limit: Optional[int] = None
    ai_curriculum_builds_used: int
    ai_slideshow_builds_limit: Optional[int] = None
    ai_slideshow_builds_used: int
    ai_video_builds_limit: Optional[int] = None
    ai_video_builds_used: int
    ai_test_generations_limit: Optional[int] = None
    ai_test_generations_used: int
    ai_professor_turns_limit: Optional[int] = None
    ai_professor_turns_used: int
    mfa_enabled: bool
    created_at: str
    updated_at: str


class UserCreate(BaseModel):
    """Admin creates a user account."""

    email: str
    display_name: str = ""
    role: Role = Role.user
    temporary_password: str = ""  # If empty, user must reset via password-reset flow


class UserEmailChange(BaseModel):
    """Admin changes the email (the sign-in identity) of any account (Phase 16a, ADR-0040).

    Validated by the handler with security.normalise_email so a bad address
    comes back as one plain 422 message rather than a pydantic error list.
    """

    email: str


class UserEmailChangeResult(BaseModel):
    user: "UserAdmin"
    changed: bool  # False when the address was already this one (no-op)
    self_changed: bool  # the acting admin changed their own address: sign in again
    contact_note: Optional[str] = None  # the old address was the fallback admin contact


class UserUpdate(BaseModel):
    """Admin updates user metadata.

    storage_quota_mb and the five ai_*_limit fields are read with
    exclude_unset by the handler, so each one has 3 distinct states: field
    omitted = leave the user's existing override untouched; field sent as
    null = clear the override (user goes back to inheriting the system
    default); field sent as a number = set an explicit override (0 = unlimited).
    """

    display_name: Optional[str] = None
    role: Optional[Role] = None
    storage_quota_mb: Optional[int] = Field(default=None, ge=0)  # 0 = unlimited
    ai_curriculum_builds_limit: Optional[int] = Field(default=None, ge=0)  # 0 = unlimited
    ai_slideshow_builds_limit: Optional[int] = Field(default=None, ge=0)  # 0 = unlimited
    ai_video_builds_limit: Optional[int] = Field(default=None, ge=0)  # 0 = unlimited
    ai_test_generations_limit: Optional[int] = Field(default=None, ge=0)  # 0 = unlimited
    ai_professor_turns_limit: Optional[int] = Field(default=None, ge=0)  # 0 = unlimited
    is_active: Optional[bool] = None


class BudgetDefaultsRead(BaseModel):
    """System-wide default storage/AI budgets — Admin -> Budget Defaults tab."""

    storage_quota_mb_default: int
    ai_curriculum_builds_limit_default: int
    ai_slideshow_builds_limit_default: int
    ai_video_builds_limit_default: int
    ai_test_generations_limit_default: int
    ai_professor_turns_limit_default: int


class BudgetDefaultsUpdate(BaseModel):
    """Admin updates one or more system-wide budget defaults (0 = unlimited)."""

    storage_quota_mb_default: Optional[int] = Field(default=None, ge=0)
    ai_curriculum_builds_limit_default: Optional[int] = Field(default=None, ge=0)
    ai_slideshow_builds_limit_default: Optional[int] = Field(default=None, ge=0)
    ai_video_builds_limit_default: Optional[int] = Field(default=None, ge=0)
    ai_test_generations_limit_default: Optional[int] = Field(default=None, ge=0)
    ai_professor_turns_limit_default: Optional[int] = Field(default=None, ge=0)


class NewUserPopupContent(BaseModel):
    """Admin read/write for the new-user popup (Admin -> New User Popup tab)."""

    html_content: str
    is_enabled: bool


class NewUserPopupRead(BaseModel):
    """User-facing popup content — omitted entirely (endpoint returns null) when
    the popup is disabled or this user has already suppressed it."""

    html_content: str


class SecuritySettingsRead(BaseModel):
    """Admin read/write for login-security policy (Admin -> Settings tab)."""

    mfa_enforce_admin: bool
    mfa_enforce_all: bool
    admin_contact_email: str


class SecuritySettingsUpdate(BaseModel):
    mfa_enforce_admin: Optional[bool] = None
    mfa_enforce_all: Optional[bool] = None
    admin_contact_email: Optional[str] = None


class BannerContent(BaseModel):
    """Admin read/write for the site banner (Admin -> Banner tab)."""

    html_content: str
    is_enabled: bool


class BannerRead(BaseModel):
    """User-facing banner content + version, so the client can tell a fresh
    dismissal from a stale one after the admin edits the content."""

    html_content: str
    version: int


class PasswordResetRequest(BaseModel):
    """User requests a password reset link."""

    email: str


class PasswordResetConfirm(BaseModel):
    """User confirms password reset with token."""

    token: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _min_password(cls, v: str) -> str:
        if len(v) < 6:
            raise ValueError("Password must be at least 6 characters")
        return v


class PasswordChange(BaseModel):
    """User changes their own password."""

    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _min_password(cls, v: str) -> str:
        if len(v) < 6:
            raise ValueError("Password must be at least 6 characters")
        return v


class AdminResetPassword(BaseModel):
    """Admin resets a user's password directly."""

    new_password: str

    @field_validator("new_password")
    @classmethod
    def _min_password(cls, v: str) -> str:
        if len(v) < 6:
            raise ValueError("Password must be at least 6 characters")
        return v


class InviteCreate(BaseModel):
    """Admin mints a single-use registration invite."""

    expires_hours: Optional[int] = Field(default=None, gt=0)


class InviteRead(BaseModel):
    id: int
    token: str
    status: str  # pending | used | expired
    created_by_email: str
    used_by_email: Optional[str] = None
    used_at: Optional[str] = None
    expires_at: str
    created_at: str


class MFASetupResponse(BaseModel):
    """Response when initiating MFA setup."""

    secret: str
    qr_code: str  # base64-encoded QR code image
    manual_entry_key: str  # fallback key for manual entry


class MFAVerify(BaseModel):
    """Verify MFA token during setup."""

    code: str  # 6-digit TOTP code


# Deliberately carries no recovery-code field (docs/history/DEPLOYMENT_PLAN Phase 1, §6.1):
# PATH's v1 recovery model is administrative, not self-service — §12 decision 5,
# the same reason there is no email password reset. A lost authenticator is
# cleared by the owner with `./manage.sh user clear-mfa <email>` (§6.5, proven by
# test_admin_recovery.py). Self-service codes would be a second long-lived
# TOTP-bypass secret on an internet-facing login surface, and the only
# self-service recovery path in a product that deliberately has none.
# lucent: no self-service MFA recovery; add hashed single-use codes here (plus a
# display-once UI in settings and /mfa-setup) if PATH ever gains users who
# cannot reach the owner.
class MFAConfirm(BaseModel):
    """Confirm MFA setup is complete. Carries no backup codes — see above."""

    success: bool


class MFALoginResponse(BaseModel):
    """Response when MFA is required for login."""

    mfa_required: bool
    temporary_token: str  # Can only be used with /mfa-verify


class MFALoginVerify(BaseModel):
    """Verify TOTP during login."""

    temporary_token: str
    code: str  # 6-digit TOTP code


class MFASetupInitRequest(BaseModel):
    """Begin forced first-time MFA setup during a mandated login (see
    mfa_setup_required in POST /api/auth/login)."""

    temporary_token: str


class LearningProfileUpdate(BaseModel):
    learning_profile: dict[str, Any]


class UiPrefsUpdate(BaseModel):
    theme: Literal["dark", "light", "system"] = "dark"
    boost: bool = False


# ── Onboarding ───────────────────────────────────────────────────────────────
class OnboardingTurn(BaseModel):
    # Full running transcript the client maintains; server stays stateless.
    messages: list[dict[str, str]]


class OnboardingReply(BaseModel):
    reply: str
    done: bool = False
    profile: Optional[dict[str, Any]] = None


# ── Curriculum ───────────────────────────────────────────────────────────────
class CurriculumCreate(BaseModel):
    title: str
    subject: str = ""
    description: str = ""
    session_id: Optional[int] = None


class CurriculumDesignTurn(BaseModel):
    messages: list[dict[str, str]]
    subject: str = ""
    session_id: Optional[int] = None
    # Attached materials (uploads + accepted web sources) the architect should be
    # aware of this turn. Owner-scoped server-side; only those with text are used.
    source_ids: list[int] = []
    # When true, the learner is done collaborating. The architect must output
    # only <CURRICULUM> JSON — no questions, no <READINESS>, no prose.
    finalize: bool = False


class CurriculumDesignReply(BaseModel):
    reply: str
    structure: Optional[dict[str, Any]] = None
    session_id: int = 0
    readiness: Optional[dict[str, Any]] = None  # 6-dim checklist + met/total/ready
    # Set when the architect proposes web research this turn: {query, reason}.
    # The client gates it (approve/skip); approved queries run the research pipeline.
    research_proposal: Optional[dict[str, Any]] = None


class CurriculumFromSources(BaseModel):
    """Synthesize a curriculum from ingested sources, woven with the design dialogue."""

    source_ids: list[int]
    subject: str = ""
    guidance: str = ""  # optional steer: focus, audience, depth
    messages: list[dict[str, str]] = []  # design conversation — clarified intent to weave in
    session_id: Optional[int] = None
    replicate: bool = False  # mirror the document's structure verbatim; no synthesis


class CurriculumUpdate(BaseModel):
    title: Optional[str] = None
    subject: Optional[str] = None
    description: Optional[str] = None
    structure: Optional[dict[str, Any]] = None
    pedagogy: Optional[list[str]] = None
    granularity: Optional[str] = None
    status: Optional[CurriculumStatus] = None


class CurriculumRead(BaseModel):
    id: int
    owner_id: int
    title: str
    subject: str
    description: str
    structure: dict[str, Any]
    version: int
    granularity: str
    pedagogy: list[str]
    resources: list[dict[str, Any]]
    status: CurriculumStatus
    published: bool
    updated_at: datetime


# ── Professor ────────────────────────────────────────────────────────────────
class ProfessorChat(BaseModel):
    curriculum_id: Optional[int] = None
    session_id: Optional[int] = None
    messages: list[dict[str, str]]
    personality: str = "direct"
    # When docked in Learn Mode, the current lesson text is injected here
    lesson_context: Optional[str] = None


# ── Sessions (admin review) ────────────────────────────────────────────────
class SessionRead(BaseModel):
    id: int
    owner_id: int
    curriculum_id: Optional[int]
    session_type: SessionType
    title: str
    message_count: int
    created_at: str
    updated_at: str


class SessionDetail(BaseModel):
    id: int
    owner_id: int
    owner_email: str
    curriculum_id: Optional[int]
    session_type: SessionType
    title: str
    messages: list[dict[str, Any]]
    notes: str
    created_at: str
    updated_at: str


# ── Assessment (MCQ) ─────────────────────────────────────────────────────────
class TestGenerateRequest(BaseModel):
    curriculum_id: Optional[int] = None
    topic: str
    bloom_level: str = "understand"
    num_questions: int = 5
    kind: AssessmentKind = AssessmentKind.mcq


class TestRead(BaseModel):
    id: int
    title: str
    kind: AssessmentKind
    topic: str
    bloom_level: str
    items: list[dict[str, Any]]
    completed: bool
    score: Optional[float] = None
    suppressed: bool = False
    responses: dict[str, Any] = {}
    performance_vector: dict[str, Any] = {}
    parent_id: Optional[int] = None
    action_origin: Optional[str] = None
    generation_params: Optional[dict[str, Any]] = None


class TestSubmit(BaseModel):
    # item index (as string) -> chosen choice index (MCQ) or text answer (SA/essay)
    responses: dict[str, int | str]


class TestResult(BaseModel):
    id: int
    score: float
    correct: int
    total: int
    detail: list[dict[str, Any]]
    performance_vector: dict[str, Any]
    # Set when a model graded free text and may be too small to trust (see tests.py).
    grading_note: str | None = None


class TestGenerateFromSourceRequest(BaseModel):
    source_id: int
    topic: str = ""  # optional focus; empty = whole document
    bloom_level: str = "understand"
    num_questions: int = 10
    num_choices: int = 4
    kind: AssessmentKind = AssessmentKind.mcq


# ── Sources (Phase 0 knowledge ingestion) ───────────────────────────────────
class SourceURLIngest(BaseModel):
    url: str
    curriculum_id: Optional[int] = None


class SourceRead(BaseModel):
    id: int
    owner_id: int
    curriculum_id: Optional[int]
    origin: SourceOrigin
    kind: SourceKind
    title: str
    url: Optional[str]
    bytes: int
    status: SourceStatus
    error: Optional[str]
    extracted_text_length: int
    credibility: Optional[dict[str, Any]] = None  # Phase 5: score + rationale for web sources
    created_at: str
    updated_at: str


# ── Web research (Phase 4) ───────────────────────────────────────────────────
class ResearchRequest(BaseModel):
    query: str
    curriculum_id: Optional[int] = None
    n: int = 6  # number of search results to fetch + score

    @field_validator("query")
    @classmethod
    def _nonempty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Query must not be empty")
        return v

    @field_validator("n")
    @classmethod
    def _clamp_n(cls, v: int) -> int:
        return max(1, min(v, 12))


class ResearchCandidate(BaseModel):
    url: str
    title: str
    score: float
    rationale: str
    accepted: bool
    signals: dict[str, Any] = {}
    fetch_error: Optional[str] = None
    source_id: Optional[int] = None  # set when an accepted result was ingested
    status: Optional[SourceStatus] = None


class ResearchResult(BaseModel):
    query: str
    threshold: float
    accepted: list[ResearchCandidate]
    rejected: list[ResearchCandidate]


# ── Learn Mode (Phase 2) ───────────────────────────────────────────────────
class LessonRead(BaseModel):
    id: int
    curriculum_id: int
    module_idx: int
    lesson_idx: int
    title: str
    body: str
    citations: list[dict[str, Any]]
    model: str
    version: int
    status: LessonStatus
    completed: bool
    edited: bool = False
    last_viewed_at: Optional[str] = None


class LessonBodyUpdate(BaseModel):
    """Manual edit of a lesson's markdown body."""

    body: str


class LessonSummary(BaseModel):
    """Lightweight lesson info for the nav tree (no body)."""

    module_idx: int
    lesson_idx: int
    title: str
    status: LessonStatus
    completed: bool


class ModuleNav(BaseModel):
    title: str
    module_idx: int
    lessons: list[LessonSummary]


class CurriculumNav(BaseModel):
    curriculum_id: int
    title: str
    modules: list[ModuleNav]


class CompileLessonResult(BaseModel):
    module_idx: int
    lesson_idx: int
    title: str
    status: LessonStatus
    skipped: bool  # True if lesson was already ready


class CompileResult(BaseModel):
    curriculum_id: int
    lessons: list[CompileLessonResult]


class LessonProgress(BaseModel):
    completed: bool


class CompileRequest(BaseModel):
    """Options for async curriculum compilation."""

    gap_fill: bool = False  # opt-in: research thin topics before generating
    guidance: str | None = None  # optional learner steering for lesson regeneration
    # Build narrated presentations as part of this run, so the learner can set
    # the whole thing going once and walk away (docs/history/LESSON_MEDIA_PLAN Phase 6).
    build_slides: bool = False
    voice: str | None = None  # a deck_voice_choices() value; None = Settings


class RegenerateResult(BaseModel):
    """Result of regenerating a single lesson."""

    module_idx: int
    lesson_idx: int
    title: str
    status: LessonStatus


class CompileStatus(BaseModel):
    """Live compile progress for polling."""

    curriculum_id: int
    running: bool
    total: int
    compiled: int
    skipped: int
    failed: int
    current_lesson: str | None = None
    current_stage: str | None = None
    elapsed_s: int | None = None
    started_at: float | None = None
    lessons: list[CompileLessonResult]


# ── Lesson media (docs/history/LESSON_MEDIA_PLAN Phase 3) ─────────────────────────────────
class LessonAssetRead(BaseModel):
    id: int
    lesson_id: int
    curriculum_id: int
    module_idx: int
    lesson_idx: int
    title: str = ""  # lesson title, so the UI needn't say "M1·L2"
    kind: str
    status: str
    url: Optional[str] = None  # /media/... entry point, None until ready
    slide_count: int = 0
    duration_s: float = 0.0
    bytes: int = 0
    voice: str = ""
    model: str = ""
    provider: str = ""
    stale: bool = False
    theme: str = ""  # palette this deck was rendered with
    coverage_ratio: Optional[float] = None
    warnings: list[str] = []
    error: Optional[str] = None
    # Which detail level actually built this deck (empty for pre-toggle decks).
    detail_level: str = ""
    updated_at: Optional[str] = None


class MediaBuildRequest(BaseModel):
    """Options for a curriculum-wide media build."""

    kinds: list[str] = ["slides"]
    only_missing: bool = True
    rebuild_stale: bool = False
    voice: Optional[str] = None  # a deck_voice_choices() value; None = Settings
    # Narration playback-rate multiplier, applied uniformly across engines via
    # ffmpeg atempo — the only lever XTTS/Polly expose, so Piper's native
    # length_scale rate is left alone and this stacks on top of it. None ->
    # engine's natural pace. Bounds match ffmpeg atempo's single-filter range.
    speed: Optional[float] = Field(default=None, ge=0.5, le=2.0)
    theme: Optional[str] = None  # palette id; unknown ids fall back to the default
    # Per-key colour tweaks on top of the palette. Validated in deck_themes —
    # anything that isn't a tunable key holding a hex colour is dropped.
    theme_overrides: Optional[dict[str, str]] = None
    # Restrict the build to these lessons — "rebuild these three", rather than
    # sweeping the whole curriculum. Ids outside this curriculum are ignored,
    # not an error: the worker already scopes its lesson query by curriculum.
    lesson_ids: Optional[list[int]] = None
    # None -> settings.deck_detail_level (the server-configured default).
    # "overview": unchanged pre-toggle behaviour. "curriculum_coverage": also
    # gap-fills and hard-gates on the lesson's stated objectives. See
    # docs/history/LESSON_MEDIA_PLAN.md §6.1.
    detail_level: Optional[Literal["overview", "curriculum_coverage"]] = None


class DeckThemeRead(BaseModel):
    """One palette, plus what the picker needs to draw it."""

    id: str
    name: str
    description: str
    mode: str = "dark"  # measured from the background, for grouping
    colors: dict[str, str]
    swatch: list[str]


class DeckThemeCatalog(BaseModel):
    themes: list[DeckThemeRead]
    default: str
    # [key, label, group] per tunable colour — the UI builds its pickers from
    # this rather than hardcoding a list that drifts from the validator.
    tunable: list[list[str]]


class MediaLessonResultRead(BaseModel):
    module_idx: int
    lesson_idx: int
    title: str
    status: str
    skipped: bool = False
    error: Optional[str] = None


class MediaBuildStatus(BaseModel):
    """Live media-build progress for polling. Mirrors CompileStatus."""

    curriculum_id: int
    running: bool
    total: int
    built: int
    skipped: int
    failed: int
    current_lesson: Optional[str] = None
    current_stage: Optional[str] = None
    elapsed_s: Optional[int] = None
    lessons: list[MediaLessonResultRead] = []
    # Live storage figures, so the UI can keep the quota line current mid-build
    # without a second request. Only the polled status endpoint fills this in.
    quota: dict[str, Any] = {}


class MediaPrefs(BaseModel):
    """Per-account presentation-picker defaults. Empty/None fields mean 'never
    set' — the frontend picker falls back to its own hardcoded defaults."""

    voice: str = ""
    speed: Optional[float] = None
    theme: str = ""
    theme_overrides: dict[str, str] = {}
    detail_level: str = ""


class MediaPrefsUpdate(BaseModel):
    """Partial update — only fields the user actually touched are sent."""

    voice: Optional[str] = None
    speed: Optional[float] = Field(default=None, ge=0.5, le=2.0)
    detail_level: Optional[Literal["overview", "curriculum_coverage"]] = None
    theme: Optional[str] = None
    theme_overrides: Optional[dict[str, str]] = None


class MediaManifest(BaseModel):
    """What exists for a curriculum — drives the Learn nav chips."""

    curriculum_id: int
    assets: list[LessonAssetRead]
    tts: dict[str, Any] = {}
    quota: dict[str, Any] = {}
    prefs: MediaPrefs = MediaPrefs()
    # The presentation Voice list: [{value, label, group}], Settings default first.
    voices: list[dict[str, str]] = []


class VideoExportStatus(BaseModel):
    """Progress for the ephemeral course-video export (docs/history/LESSON_MEDIA_PLAN Phase 5).

    Never backed by a LessonAsset row — see video_export.py. `eta_s` is a
    running average (elapsed / lessons done so far) times lessons remaining,
    so it firms up after the first lesson and is None before that.
    """

    curriculum_id: int
    running: bool
    ready: bool
    total: int = 0
    done: int = 0
    current_lesson: Optional[str] = None
    current_stage: Optional[str] = None
    elapsed_s: float = 0.0
    eta_s: Optional[float] = None
    bytes: int = 0
    error: Optional[str] = None


class VideoExportRequest(BaseModel):
    """Restrict a course video export to these lessons — mirrors
    MediaBuildRequest.lesson_ids. None/empty -> every built lesson."""

    lesson_ids: Optional[list[int]] = None
