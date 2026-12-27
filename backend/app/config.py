"""Application configuration.

All runtime config flows through here: environment variables first, then the
repo-root `.env`, then the defaults below. The `.env` path is absolute (found
from this file, or `AIVU_ENV_FILE`), so uvicorn started by hand, by systemd or
by deploy.sh reads the same values whatever its working directory (spec §10.2
R4). The LOCAL_MODE flag splits local vs. server behaviour.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


def env_file() -> str:
    """The .env to read: $AIVU_ENV_FILE if set, else <repo>/.env (missing is fine)."""
    return os.environ.get("AIVU_ENV_FILE") or str(REPO_ROOT / ".env")


class Settings(BaseSettings):
    # Environment variables take precedence over the file (pydantic-settings).
    model_config = SettingsConfigDict(
        env_file=env_file(), env_file_encoding="utf-8", extra="ignore"
    )

    # ── Deployment ───────────────────────────────────────────────────────────
    local_mode: bool = True
    app_name: str = "PATH"
    backend_port: int = 8110
    # Interactive API docs (/docs, /redoc, /openapi.json). The installer turns
    # them off on server profiles (old S-2's /docs half); on for development.
    enable_api_docs: bool = True
    frontend_origin: str = "http://localhost:8111"
    # Comma-separated list; frontend_origin is always included.
    extra_cors_origins: str = ""

    # Sent on every outbound fetch (research + deck imagery). Wikimedia and
    # other CDNs enforce a User-Agent policy and refuse a UA with no contact
    # handle — measured 2026-07-30: 403 without, 200 with. Blank uses
    # net_fetch.DEFAULT_USER_AGENT (a project URL, never a personal address).
    # Set this to identify your own deployment.
    http_user_agent: str = ""

    # ── Database ─────────────────────────────────────────────────────────────
    database_url: str = "postgresql://path:path@localhost:5433/path"

    # ── Backups (Phase 12; ./manage.sh backup, the aivu-backup timer) ─────────
    # Read by manage.sh from .env; the backend only shows them in Admin → Backups.
    backup_dir: str = ""  # empty = <install folder>/backups
    backup_keep: int = 8  # newest bundles kept; older ones are deleted after a backup
    backup_schedule: str = "weekly"  # systemd OnCalendar value (daily, weekly, ...) or off

    # ── Auth ─────────────────────────────────────────────────────────────────
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    # lucent: 48h, not 7d. There is no refresh-token mechanism anywhere in this
    # app and no server-side revocation/blacklist — this expiry is the ONLY
    # session-length control, and the only way to bound a leaked token's
    # exposure window. An admin cannot invalidate a token in flight; shortening
    # the lifetime narrows how long that gap matters without forcing a
    # re-login on every session. 48h covers a normal working day plus slack
    # without being the multi-day window 7d gave an attacker. Upgrade path:
    # add a refresh-token flow + revocation list, then this can grow again.
    access_token_expire_minutes: int = 60 * 48  # 48 hours

    # Bootstrap admin: created on first boot when the database has no users.
    # Blank password = no bootstrap (the installer leaves it blank and creates
    # the admin itself: `manage_users.py create-admin`). The shipped
    # "changeme" is accepted only with LOCAL_MODE=true (development), S2.
    admin_email: str = "admin@path.local"
    admin_password: str = "changeme"

    # Registration (docs/history/DEPLOYMENT_PLAN Phase 1 — closed by default). False means
    # /api/auth/register requires a valid single-use invite token minted by an
    # admin (POST /api/admin/invites). True reopens self-serve signup, e.g. for
    # local dev.
    allow_open_registration: bool = False
    # How long a minted invite stays redeemable. 7 days: long enough for the
    # link to reach and be opened by whoever it's for, short enough that a
    # stale, forgotten invite isn't a standing door.
    invite_token_expire_hours: int = 24 * 7

    # ── Ollama model router ──────────────────────────────────────────────────
    ollama_base_url: str = "http://localhost:11434"
    model_professor: str = "qwen3.6:27b"
    # Was "qwen3-30b-a3b", which is not an Ollama library name (Phase 04 found it
    # while verifying the tier catalogue against the registry).
    model_fast: str = "qwen3:30b-a3b"
    model_embed: str = "nomic-embed-text"
    # Pin a single model to avoid 27b<->30b swap latency. Empty = route per role.
    model_pin: str = ""
    ollama_timeout_seconds: float = 7200.0

    # ── AWS Bedrock provider (optional; per-role selectable in Admin UI) ──────
    # Env fallbacks for the DB-persisted ModelConfig. Keys are optional: if
    # blank, boto3's default chain (env vars → IAM instance role on EC2) applies.
    bedrock_region: str = "us-east-1"
    bedrock_access_key: str = ""
    bedrock_secret_key: str = ""
    bedrock_provider_professor: str = "ollama"  # "ollama" | "bedrock" | "openai_compat"
    bedrock_provider_fast: str = "ollama"
    bedrock_provider_embed: str = "ollama"
    # Cross-region inference-profile IDs for on-demand Claude on Bedrock.
    bedrock_model_professor: str = "us.anthropic.claude-sonnet-5"
    bedrock_model_fast: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0"  # full inference-profile id (short alias is invalid on Converse)
    bedrock_model_embed: str = "amazon.titan-embed-text-v2:0"  # Phase C
    # ── OpenAI-compatible provider (ADR-0004, ADR-0025) ─────────────────────
    # One server per install, selectable per lane like Bedrock. preset picks the
    # base URL (openrouter | openai | custom); a set base URL wins. The key is
    # OPENAI_COMPAT_API_KEY, or OPENROUTER_API_KEY when the preset is openrouter.
    # Models left blank use the measured Best value pick for that preset
    # (providers/model_recommendations.toml).
    openai_compat_preset: str = "openrouter"
    openai_compat_base_url: str = ""
    openai_compat_api_key: str = ""
    openrouter_api_key: str = ""
    openai_compat_model_professor: str = ""
    openai_compat_model_fast: str = ""
    openai_compat_model_embed: str = ""
    # OpenRouter app attribution headers (HTTP-Referer, X-OpenRouter-Title). They
    # name the project, never the user or the install; blank sends none.
    openrouter_app_url: str = "https://github.com/antonizick/aivu"
    openrouter_app_title: str = "PATH"

    # ── Built-in CPU embedder (ADR-0009) ─────────────────────────────────────
    # provider_embed = "fastembed": embeddings in-process on the CPU, no Ollama,
    # no key, nothing leaves the machine. The model downloads once on first use.
    fastembed_model: str = "BAAI/bge-small-en-v1.5"
    fastembed_cache_dir: str = ""  # blank -> <backend>/models/fastembed

    # Embed serving descriptor fallback (what the vector store is populated with;
    # DB row is source of truth — these apply only before the row exists).
    embed_serving_provider: str = "ollama"
    embed_serving_model: str = "nomic-embed-text"

    # ── Lesson decks (docs/history/LESSON_MEDIA_PLAN) ─────────────────────────────────────
    # Coverage-gate thresholds. Tunable without a code change because the right
    # values depend on the model in the professor lane — a local 30B needs more
    # slack than Bedrock Sonnet. See docs/history/LESSON_MEDIA_PLAN.md §6.
    deck_min_depth_ratio: float = 0.35  # narration words / section words
    deck_max_echo_ratio: float = 0.60  # narration bigrams shared with own bullets
    deck_narration_min_words: int = 120
    deck_min_section_words: int = 40  # below this, a section is a transition
    deck_max_slides_per_section: int = 3
    deck_max_slides: int = 24  # budgeted per section, never truncated
    # Jaccard on heading content words. 0.5 because the real local-model case
    # ("The Shadowed Rule Trap" / "The Shadowed Rule Problem") scores exactly
    # 0.5 — a stricter value misses the duplication this exists to catch. The
    # cost of a false positive is one extra repair call that gets discarded if
    # it comes back worse, so erring loose is the cheap direction.
    deck_max_heading_overlap: float = 0.5

    # Detail level: what the coverage gate measures the finished deck against.
    # "overview" (default, unchanged behaviour): §6's original gate — every
    # lesson SECTION must reach a slide, narrated deep enough. No extra model
    # calls beyond the per-section loop.
    # "curriculum_coverage": additionally measures the deck against the
    # lesson's stated OBJECTIVES (curriculum.structure[...]['objectives']), not
    # just the compiled section text — a section can be taught in full and a
    # stated objective can still slip through if it wasn't that section's main
    # thread. One compact gap-fill slide is generated per objective the deck
    # doesn't already touch; still-uncovered after that fails the build the
    # same way an uncovered section does. See docs/history/LESSON_MEDIA_PLAN.md §6.1.
    deck_detail_level: Literal["overview", "curriculum_coverage"] = "overview"
    # Share of an objective's content words that must appear somewhere in the
    # deck's combined slide+narration text to count as covered. Deterministic
    # Jaccard-style check — same reasoning as deck_max_heading_overlap: grading
    # the deck's own coverage with another model call would be circular.
    deck_objective_min_overlap: float = 0.6

    # ── Lesson deck imagery (Wikimedia Commons, Openverse; ADR-0043/0044) ────
    # ON by default: a deck of text slides is the failure mode this exists to
    # fix, and every failure path here is non-fatal — no network, blocked
    # egress, or a source outage degrades to the text layouts the deck had
    # before imagery existed. Set false to disable entirely (one switch, and
    # the only one a locked-down tenant needs).
    #
    # NOTE this is the one place PATH fetches at *build* time rather than
    # install time, knowingly breaking docs/history/DEPLOYMENT_PLAN §8 rule 2. It cannot be
    # prefetched: the query depends on the lesson. The carve-out is documented
    # in §8 and is safe only because failure is non-fatal — see the plan.
    lesson_images_enabled: bool = True
    openverse_api_url: str = "https://api.openverse.org/v1/images/"
    # Optional Openverse API credentials (free registration, see the Openverse
    # API docs). Anonymous Openverse allows 10 searches a day, so without them
    # Commons is searched first and Openverse is the fallback. Both must be
    # set; the token is fetched and refreshed itself, never logged.
    openverse_client_id: str = ""
    openverse_client_secret: str = ""
    # Wikimedia Commons, the second image source (MediaWiki API, no key).
    commons_api_url: str = "https://commons.wikimedia.org/w/api.php"
    # Seconds between two search calls to the same host (Wikimedia asks for
    # serial requests). Retry-After is honoured, a long one is remembered across
    # builds (Openverse's daily quota), and a host that keeps refusing is left
    # alone for the rest of the build.
    lesson_image_min_interval_s: float = 1.5
    # Search answers (never image files or tokens) are cached on disk under the
    # media directory for this many days, so rebuilding a lesson makes almost
    # no API calls.
    lesson_image_cache_days: int = 7
    # Fast-lane relevance pick: the model reads each candidate's title, tags and
    # description beside the slide's text and picks one or none (ADR-0043).
    lesson_image_pick: bool = True
    # Openverse is Flickr-dominated and Flickr's linked file caps at 1024px.
    # These two sources carry presentation-resolution originals (median
    # 2288-4000px, measured 2026-07-30). Empty string = all sources.
    lesson_image_sources: str = "wikimedia,rawpixel"
    lesson_image_license_type: str = "commercial,modification"
    lesson_image_min_width: int = 1200
    lesson_image_max_width: int = 1800  # deck images are backdrops, not prints
    lesson_image_candidates: int = 8  # fetched per slide before giving up
    # Target share of teaching slides carrying an image (about a third, Nick's
    # figure, ADR-0043). Paired with the run cap: a deck can hit a ratio and
    # still have a dead stretch in the middle.
    lesson_image_share: float = 0.33
    lesson_image_max_run: int = 4  # consecutive image-less slides allowed
    # Plan this multiple of the target so normal resolution failures (niche
    # scene, CDN 403, outage) still land the deck near the share above. The
    # images actually applied are capped at round(share x teaching slides).
    lesson_image_overplan: float = 1.5
    # Vision vetting runs ONLY when the professor lane is Ollama — the shared
    # provider Protocol is text-only, and extending it (plus Bedrock Converse
    # image blocks) is new surface in the critical path. Hosted lanes fall back
    # to the fast-lane relevance pick and the deterministic filters.
    lesson_image_vet: bool = True
    lesson_image_vet_timeout: float = 90.0

    # Narration. XTTS is the better voice; Piper is the per-segment fallback and
    # runs as a local subprocess (never a shared desktop speech service, which
    # speaks aloud and shares mutable global voice state). Voice models are a host asset like
    # ffmpeg — read-only, not vendored into PATH.
    # Env fallbacks only — the DB ModelConfig row is the source of truth once
    # the admin has touched the Speech lane.
    speech_provider: str = "piper"  # piper | openrouter | elevenlabs | xtts | polly
    xtts_base_url: str = "http://localhost:8300"
    xtts_reference: str = ""  # blank -> first available reference clip
    tts_timeout_seconds: float = 180.0
    # Piper ships with PATH (pip package + voices downloaded by ./setup), so it
    # has no host dependency and works on any platform, GPU or not.
    piper_voices_dir: str = ""  # blank -> <backend>/voices
    # A CC BY 4.0 voice, so a commercial operator may use it (ADR-0029); the previous
    # default, en_GB-alan-medium, is not licensed for commercial use.
    piper_voice: str = "en_GB-cori-medium"
    # <1 is faster. 0.8 because default-rate Piper reads noticeably slower than
    # a person explaining something, and lesson narration runs 9+ minutes where
    # that drags. 0.8 keeps student-facing
    # narration brisk without clipping intelligibility.
    piper_length_scale: float = 0.8
    # Cadence. Piper yields one audio chunk per sentence, so silence is inserted
    # between them rather than relying on the model to breathe — without this,
    # long narration runs together and sounds robotic.
    piper_sentence_pause_s: float = 0.28  # ordinary sentence break
    piper_beat_pause_s: float = 0.55  # after a question / before a pivot
    # Fetch a missing voice on first use (checksum-verified against the catalogue).
    # The installer writes false for server profiles: a server fetches nothing at run time.
    piper_auto_download: bool = True
    # Premium voice (ADR-0029). It is off until the owner picks the OpenRouter or
    # ElevenLabs engine in Admin -> Speech; these are the .env fallbacks for what that
    # page stores. Every voice is a cloud call that sends the narration text away.
    speech_model_openrouter: str = ""  # e.g. elevenlabs/eleven-flash-v2.5
    speech_voice_openrouter: str = ""
    speech_model_elevenlabs: str = "eleven_flash_v2_5"
    speech_voice_elevenlabs: str = ""
    elevenlabs_api_key: str = ""
    # Dollars per day the premium voice may spend, separate from the AI budgets;
    # at the cap every further segment is spoken by Piper.
    premium_voice_daily_cap_usd: float = 2.0
    # ElevenLabs publishes no per-character price by API, so the cap counts this
    # (USD per 1,000 characters). Set it to your plan's rate; a deck is about 10,000 characters.
    elevenlabs_usd_per_1k_chars: float = 0.10
    # Seconds to wait for one segment of cloud audio before Piper takes over.
    premium_voice_timeout_s: float = 45.0
    polly_voice: str = "Joanna"
    polly_engine: str = "neural"  # standard | neural | generative | long-form
    deck_audio_bitrate: str = "96k"

    # ── Media access control (docs/history/LESSON_MEDIA_PLAN §9) ──────────────────────────
    # Off by default: a single-user local install gains nothing and the deck
    # URLs are already 64-bit capabilities. Turn on for multi-user or any host
    # reachable beyond localhost — the deployment `server` profile sets it.
    media_auth_required: bool = False
    # Only set Secure on the cookie behind HTTPS; on plain-http localhost a
    # Secure cookie is silently dropped and every deck would 401.
    media_cookie_secure: bool = False

    @property
    def piper_voices_path(self) -> str:
        """Bundled voices dir. Defaults inside the backend so PATH owns it."""
        from pathlib import Path

        if self.piper_voices_dir:
            return self.piper_voices_dir
        return str(Path(__file__).resolve().parent.parent / "voices")

    @property
    def fastembed_cache_path(self) -> str:
        """Model cache for the CPU embedder. fastembed's own default is /tmp,
        which a reboot empties (Phase 04 measurement)."""
        from pathlib import Path

        if self.fastembed_cache_dir:
            return self.fastembed_cache_dir
        return str(Path(__file__).resolve().parent.parent / "models" / "fastembed")

    @property
    def cors_origins(self) -> list[str]:
        origins = {self.frontend_origin}
        for o in self.extra_cors_origins.split(","):
            o = o.strip()
            if o:
                origins.add(o)
        return sorted(origins)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
