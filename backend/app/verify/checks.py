"""The 20 checks of spec §8. Each returns what it saw, or raises Fail / Skip.

Every check reuses the app's own code (router, embedder, Piper, deck renderer,
vector store, SSRF guard, schema compare), so a pass means the path a learner
uses works, not a copy of it.
"""

from __future__ import annotations

import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

from . import APP_DIR, Check, Context, Fail, Skip

PROMPT = [{"role": "user", "content": "Reply with the single word OK."}]
VERIFY_SOURCE_ID = -900_001  # reserved for check 12; real ids are positive
THROUGHPUT_FLOOR = 0.5  # of the tier catalogue's measured Professor tok/s
MIN_FREE_GB = 2.0
KNOWN_DIMS = {
    "nomic-embed-text": 768,
    "BAAI/bge-small-en-v1.5": 384,
    "all-minilm": 384,
    "mxbai-embed-large": 1024,
}
HEALTH_KEYS = {"status", "version", "registration_open", "ollama", "bedrock"}


# ── helpers ────────────────────────────────────────────────────────────────────
def _settings():
    from ..config import settings

    return settings


def _env_value(key: str, default: str) -> str:
    """A .env value that is not an app setting (FRONTEND_PORT); verify.sh exports .env."""
    if os.environ.get(key):
        return os.environ[key]
    try:
        for line in (APP_DIR / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return default


def backend_url() -> str:
    return f"http://127.0.0.1:{_settings().backend_port}"


def frontend_url() -> str:
    return f"http://127.0.0.1:{_env_value('FRONTEND_PORT', '8111')}"


def origin() -> str:
    return _settings().frontend_origin.rstrip("/")


def origin_request(method: str, path: str, **kw: Any) -> httpx.Response:
    """A request to the served origin, made on this machine.

    The origin's name may not resolve here (a domain behind NAT), so connect to
    127.0.0.1 and send the origin's Host and TLS server name. The certificate is
    not judged here: an IP install's comes from Caddy's own authority.
    """
    parts = urlsplit(origin())
    host = parts.hostname or "localhost"
    port = parts.port or (443 if parts.scheme == "https" else 80)
    host_hdr = parts.netloc
    ext = {"sni_hostname": host} if parts.scheme == "https" else {}
    url = f"{parts.scheme}://127.0.0.1:{port}{path}"
    headers = {"Host": host_hdr, **kw.pop("headers", {})}
    with httpx.Client(verify=False, timeout=kw.pop("timeout", 10)) as c:
        return c.request(method, url, headers=headers, extensions=ext, **kw)


def _get(url: str, **kw: Any) -> httpx.Response:
    with httpx.Client(timeout=kw.pop("timeout", 5)) as c:
        return c.get(url, **kw)


def _db_port() -> str:
    return str(urlsplit(_settings().database_url).port or 5432)


def _admin(ctx: Context):
    """The admin account this install was set up with (or the first active one)."""
    from sqlmodel import Session, select

    from ..database import engine
    from ..models import Role, User

    want = os.environ.get("AIVU_VERIFY_ADMIN_EMAIL") or ctx.answers.get("admin_email", "")
    with Session(engine) as s:
        if want:
            u = s.exec(select(User).where(User.email == want.lower())).first()
            if u is not None and u.is_active:
                return u
        return s.exec(
            select(User).where(User.role == Role.admin, User.is_active == True)  # noqa: E712
        ).first()


def _ai_pending(ctx: Context) -> None:
    """Skip an AI check while no provider is set up yet (installer answer "Decide later")."""
    if ctx.answers.get("ai") != "none":
        return
    from ..ollama_client import ModelRole
    from ..providers import router

    lanes = {
        router.resolve_provider_model(r)[0]
        for r in (ModelRole.professor, ModelRole.fast, ModelRole.embed)
    }
    if lanes == {"ollama"} and not router.ollama_health().get("reachable"):
        raise Skip("no AI provider set up yet (you chose Decide later): Admin → Model Router")


def _fix_provider(provider: str, model: str, error: str) -> str:
    if provider == "ollama":
        try:
            tags = _get(_settings().ollama_base_url.rstrip("/") + "/api/tags").json()
            names = {m["name"] for m in tags.get("models", [])}
        except (httpx.HTTPError, ValueError):
            names = None
        if names is not None and model not in names and f"{model}:latest" not in names:
            return f"ollama pull {model}   (or pick an installed model in Admin → Model Router)"
        if names is not None:
            return "Ollama answers and has the model: read its log (journalctl -u ollama -e)"
        return (
            "Start Ollama (systemctl start ollama, or your desktop's Ollama service) and check "
            f"OLLAMA_BASE_URL in .env (now {_settings().ollama_base_url})"
        )
    if provider == "openai_compat":
        return (
            "Admin → Model Router → OpenAI-compatible: check the key and the model; or set "
            "OPENROUTER_API_KEY in .env and restart. A 401/403 means the key or its credit."
        )
    if provider == "bedrock":
        return (
            "Check the AWS credentials and that the account may call this model "
            "(Admin → Model Router → Bedrock prints the IAM policy)"
        )
    return "Admin → Model Router: choose a working provider for this lane"


# ── 1-5: the install is up ────────────────────────────────────────────────────
def c01_postgres(ctx: Context) -> str:
    import sqlalchemy as sa

    from ..database import engine

    try:
        with engine.connect() as conn:
            version = conn.execute(sa.text("SHOW server_version")).scalar()
    except Exception as exc:  # noqa: BLE001
        text, port = str(exc), _db_port()
        if "password authentication failed" in text:
            raise Fail(
                "Postgres refused the password in .env",
                "The database volume keeps the password it was created with: put that one back "
                "in .env (POSTGRES_PASSWORD and DATABASE_URL), e.g. from a backup of .env",
            ) from None
        if "does not exist" in text:
            raise Fail(f"Postgres answers but {text.strip().splitlines()[0][:120]}",
                       f"Restart PATH so the database container is recreated: {ctx.restart_cmd()}") from None  # fmt: skip
        if "refused" in text or "could not connect" in text.lower():
            raise Fail(f"nothing accepts connections on 127.0.0.1:{port}",
                       f"Start the database: {'sudo systemctl start aivu-db' if ctx.server else ctx.start_cmd()}; "
                       f"if it will not start, see docker logs {_env_value('DB_CONTAINER', 'path-db')}") from None  # fmt: skip
        raise Fail(f"port {port} answers, but not as PATH's Postgres ({text.splitlines()[0][:100]})",
                   f"Another program holds port {port} (ss -ltnp 'sport = :{port}'): stop it, or "
                   "reinstall on other ports with bash install.sh --port-base=N") from None  # fmt: skip
    return f"Postgres {version} on 127.0.0.1:{_db_port()}"


def c02_schema(ctx: Context) -> str:
    from ..database import engine
    from ..schema_check import compare

    with engine.connect() as conn:
        report = compare(conn)
    if report.problems:
        more = f" (+{len(report.problems) - 3} more)" if len(report.problems) > 3 else ""
        raise Fail("; ".join(report.problems[:3]) + more,
                   f"Restart the backend so it migrates at start ({ctx.restart_cmd()}); if a "
                   "problem stays, see TROUBLESHOOTING.md (schema)")  # fmt: skip
    return f"every table and column present, at the Alembic head ({len(report.notes)} notes)"


def c03_backend(ctx: Context) -> str:
    url = backend_url() + "/api/ping"
    try:
        r = _get(url)
    except httpx.ReadTimeout:
        raise Fail(f"{url} accepts the connection but does not answer (hung)",
                   f"Restart it: {ctx.restart_cmd()}") from None  # fmt: skip
    except httpx.HTTPError:
        raise Fail(f"nothing answers on {url}",
                   f"Start PATH: {ctx.start_cmd()}; if it stops again, read {ctx.logs_cmd()}") from None  # fmt: skip
    if r.status_code != 200 or r.json() != {"ok": True}:
        raise Fail(
            f"{url} answered HTTP {r.status_code}", f"Read the backend log: {ctx.logs_cmd()}"
        )
    return f"{url} → 200"


def c04_frontend(ctx: Context) -> str:
    url = frontend_url() + "/"
    try:
        r = _get(url, timeout=10)
    except httpx.ReadTimeout:
        raise Fail(f"{url} accepts the connection but does not answer (hung)",
                   f"Restart it: {ctx.restart_cmd()}") from None  # fmt: skip
    except httpx.HTTPError as exc:
        raise Fail(f"nothing answers on {url} ({type(exc).__name__})",
                   f"Start PATH: {ctx.start_cmd()}; if the frontend stops again, read {ctx.logs_cmd('frontend')}") from None  # fmt: skip
    ctype = r.headers.get("content-type", "")
    if r.status_code != 200 or "html" not in ctype or "<html" not in r.text.lower():
        raise Fail(f"{url} answered HTTP {r.status_code} ({ctype or 'no content type'})")
    return f"{url} → HTML ({len(r.content)} bytes)"


def c05_admin_login(ctx: Context) -> str:
    from ..security import create_access_token

    admin = _admin(ctx)
    if admin is None:
        raise Fail("there is no active admin account",
                   "Create one: ./manage.sh user create-admin you@example.com (asks for a password)")  # fmt: skip
    if ctx.admin_password:
        r = origin_request("POST", "/api/auth/login",
                           data={"username": admin.email, "password": ctx.admin_password})  # fmt: skip
        body = r.json() if "json" in r.headers.get("content-type", "") else {}
        if r.status_code != 200 or not ({"access_token", "mfa_required"} & set(body)):
            raise Fail(f"signing in as {admin.email} through {origin()} gave HTTP {r.status_code}",
                       f"Reset the password: ./manage.sh user reset-password {admin.email}") from None  # fmt: skip
        return f"{admin.email} signed in through {origin()}"
    # No password at hand (./manage.sh health): a token signed with this install's secret
    # must open the admin's own profile through the served origin.
    token = create_access_token(admin.email, admin.role.value)
    r = origin_request("GET", "/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    if r.status_code != 200 or r.json().get("role") != "admin":
        raise Fail(f"the backend refused a token for {admin.email} (HTTP {r.status_code})",
                   "The running backend uses another JWT_SECRET than .env: restart it "
                   f"({ctx.restart_cmd()})")  # fmt: skip
    return f"{admin.email} is an active admin; a session for it works through {origin()}"


# ── 6-8: AI and voice ─────────────────────────────────────────────────────────
def c06_router(ctx: Context) -> str:
    _ai_pending(ctx)
    from ..ollama_client import ModelRole, chat_with_meta
    from ..providers.router import invalidate_model_cache, resolve_provider_model

    invalidate_model_cache()
    seen = []
    for role in (ModelRole.fast, ModelRole.professor):
        provider, model = resolve_provider_model(role)
        try:
            r = chat_with_meta(PROMPT, role)
        except Exception as exc:  # noqa: BLE001
            err = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
            raise Fail(f"{role.value} lane ({provider} {model}): {err}",
                       _fix_provider(provider, model, err)) from None  # fmt: skip
        if not r.content.strip():
            raise Fail(f"{role.value} lane ({provider} {model}) answered with nothing",
                       _fix_provider(provider, model, "empty"))  # fmt: skip
        seen.append(f"{role.value} {provider} {model} → {r.content.strip()[:12]!r}")
    return "; ".join(seen)


def _store_dim(provider: str, model: str) -> Optional[int]:
    from .. import vectorstore as vs

    name = vs._find_table(vs._get_db(), provider, model)
    if name is None:
        return None
    return vs.LEGACY_DIM if name == vs.LEGACY_TABLE else int(name.rsplit("__", 1)[1])


def c07_embed(ctx: Context) -> str:
    _ai_pending(ctx)
    from ..embeddings import batch_embed
    from ..providers.router import configured_embed

    provider, model = configured_embed()
    try:
        vecs = batch_embed(["PATH checks its embedder.", "Rivers carry sediment to the sea."])
    except Exception as exc:  # noqa: BLE001
        err = str(exc).splitlines()[0][:160]
        raise Fail(f"{provider} {model}: {err}", _fix_provider(provider, model, err)) from None
    dims = {len(v) for v in vecs}
    if len(dims) != 1 or not all(v and all(math.isfinite(x) for x in v) for v in vecs):
        raise Fail(f"{provider} {model} returned malformed vectors (lengths {sorted(dims)})")
    if all(abs(x) < 1e-9 for x in vecs[0]):
        raise Fail(f"{provider} {model} returned an all-zero vector")
    dim = dims.pop()
    want, source = _store_dim(provider, model), "the vector store"
    if want is None:
        want, source = KNOWN_DIMS.get(model), "the model's published size"
    if want is not None and dim != want:
        raise Fail(f"{provider} {model} returns {dim} dimensions, {source} expects {want}",
                   "The embed lane points at a different model than the one the store was built "
                   "with: pick it again in Admin → Model Router (sources migrate on first use)")  # fmt: skip
    return f"{provider} {model} → {dim} dimensions" + (f" (matches {source})" if want else "")


def _ffmpeg_ok() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def c08_narration(ctx: Context) -> str:
    from .. import piper_voices, tts
    from ..providers.router import _model_config, resolve_speech
    from .deck import SILENCE_DB, mean_volume_db

    if not _ffmpeg_ok():
        raise Skip("needs ffmpeg and ffprobe (check 9)")
    engine, _ = resolve_speech()
    voice = _model_config()["speech_voice_piper"] or _settings().piper_voice
    problem = piper_voices.verify(tts.piper_voices_dir(), voice)
    if problem:
        raise Fail(f"Piper voice {voice}: {problem} (in {tts.piper_voices_dir()})",
                   "Download and check it: cd backend && .venv/bin/python -m app.narration_setup voice "
                   f"{voice}   (needs internet once; servers: run as the aivu user)")  # fmt: skip
    text = ("PATH reads every lesson aloud. This sentence checks that the voice is installed, "
            "that it speaks, and that what it says can be heard.")  # fmt: skip
    with tempfile.TemporaryDirectory() as td:
        m = tts.synthesize([{"id": "v", "text": text}], td, engine="piper", voice=f"piper:{voice}")
        seconds = m["total_duration_s"]
        db = mean_volume_db(Path(td) / m["segments"][0]["path"])
    if seconds < 2.0:
        raise Fail(f"Piper {voice} produced only {seconds:.1f} s of audio")
    if db <= SILENCE_DB:
        raise Fail(f"Piper {voice} produced silence ({db:.0f} dB mean)")
    out = f"Piper {voice}: {seconds:.1f} s at {db:.0f} dB"
    premium = tts._premium_health(engine)
    if premium.get("on"):
        if not premium.get("ready"):
            raise Fail(f"{out}; the premium voice ({engine}) is selected but has no key, model "
                       "or voice, so every deck falls back to Piper",
                       f"Admin → Narration: add the {engine} key (OpenRouter's key is the AI "
                       "provider's, preset openrouter), or switch the voice back to Piper")  # fmt: skip
        spent, cap = premium.get("spent_today_usd"), premium.get("cap_usd")
        out += f"; premium {engine} ready, US${spent} of US${cap} spent today"
        if spent is not None and cap is not None and spent >= cap:
            out += " (cap reached: Piper speaks until tomorrow)"
    return out


# ── 9-12: the media and knowledge pipelines ───────────────────────────────────
def c09_ffmpeg(ctx: Context) -> str:
    versions = []
    for exe in ("ffmpeg", "ffprobe"):
        path = shutil.which(exe)
        if not path:
            raise Fail(f"{exe} is not installed (narration and video export need it)",
                       "Install it: sudo apt install ffmpeg / sudo dnf install ffmpeg-free / "
                       "sudo pacman -S ffmpeg (or bash deps.sh)")  # fmt: skip
        out = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=10)
        if out.returncode != 0:
            raise Fail(f"{path} -version exited {out.returncode}: {out.stderr.strip()[:120]}")
        versions.append(" ".join(out.stdout.split()[:3]))
    return "; ".join(versions)


def c10_disk(ctx: Context) -> str:
    seen: dict[int, tuple[str, float]] = {}
    for p in (APP_DIR, APP_DIR / "backend" / "media", Path(tempfile.gettempdir())):
        if p.exists():
            seen.setdefault(p.stat().st_dev, (str(p), shutil.disk_usage(p).free / 2**30))
    low = [(p, gb) for p, gb in seen.values() if gb < MIN_FREE_GB]
    if low:
        p, gb = low[0]
        raise Fail(f"only {gb:.1f} GB free for {p} (builds need {MIN_FREE_GB:.0f} GB)",
                   f"Free space on that disk (df -h {p}): old exports in backend/media/exports, "
                   "unused Ollama models (ollama rm NAME), docker system prune")  # fmt: skip
    return ", ".join(f"{gb:.0f} GB free for {p}" for p, gb in seen.values())


def c11_deck(ctx: Context) -> str:
    from ..providers.router import _model_config
    from .deck import SILENCE_DB, SPEC, NoChromium, build_deck, mean_volume_db, play

    voice = _model_config()["speech_voice_piper"] or _settings().piper_voice
    with tempfile.TemporaryDirectory() as td:
        dest = Path(td) / "deck"
        manifest = build_deck(dest, voice)
        for seg in manifest["segments"]:
            db = mean_volume_db(dest / "audio" / seg["path"])
            if seg["duration_s"] < 2.0 or db <= SILENCE_DB:
                raise Fail(f"slide audio {seg['path']} is {seg['duration_s']} s at {db:.0f} dB")
        try:
            result = play(dest / "index.html")
        except NoChromium:
            raise Fail("Chromium is missing for the venv's Playwright, so decks cannot be checked "
                       "or exported to video",
                       "PLAYWRIGHT_BROWSERS_PATH=0 backend/.venv/bin/playwright install chromium "
                       "(or bash deps.sh)") from None  # fmt: skip
    slides, audio, failed = result["slides"], result["audio"], result["failed"]
    if slides != len(SPEC["slides"]) + 1:
        raise Fail(f"the deck rendered {slides} slides, expected {len(SPEC['slides']) + 1}")
    if not audio or audio["paused"] or audio["time"] <= 0.5:
        raise Fail(f"the narration did not play in the browser ({audio})")
    outside = [u for u in result["requested"] if not u.startswith("file://")]
    if failed or outside:
        raise Fail(f"{len(failed)} failed request(s), {len(outside)} off the machine: "
                   f"{(failed + outside)[:2]}")  # fmt: skip
    return (f"{slides} slides, {len(manifest['segments'])} narrated ({manifest['total_duration_s']:.0f} s), "
            "played offline with zero failed requests")  # fmt: skip


def c12_ingest(ctx: Context) -> str:
    _ai_pending(ctx)
    from .. import vectorstore as vs
    from ..chunking import chunk_text
    from ..embeddings import batch_embed
    from ..extract import extract_text
    from ..models import SourceKind

    doc = (
        "# Verification notes\n\n"
        "The lighthouse keeper polished the brass lamp every evening before sunset.\n\n"
        + "Filler paragraph about nothing in particular. " * 80
        + "\n\nPhotosynthesis turns sunlight, water and carbon dioxide into sugar and oxygen.\n"
    )
    store, where = vs._DB_DIR, "the vector store"
    scratch = None
    if store.exists() and not os.access(store, os.W_OK):
        # A server's store belongs to the service user; this run is the installing user.
        # Prove the pipeline in a scratch store and check the real one's owner instead.
        owner = store.owner()
        if not ctx.server or owner != "aivu":
            raise Fail(f"{store} belongs to {owner}, not the service user aivu" if ctx.server
                       else f"{store} is not writable by {os.environ.get('USER', 'this user')}",
                       f"sudo chown -R aivu: {store}" if ctx.server
                       else f"chmod -R u+w {store} (and sudo chown -R $USER: {store} if another user owns it)")  # fmt: skip
        scratch = tempfile.TemporaryDirectory()
        vs._DB_DIR, where = Path(scratch.name), f"a scratch store ({store} belongs to {owner})"
    try:
        vs.delete_by_source(VERIFY_SOURCE_ID)  # a run that was killed may have left rows
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "notes.md"
            path.write_text(doc, encoding="utf-8")
            text = extract_text(str(path), SourceKind.md)
        chunks = chunk_text(text, chunk_size=800, overlap=0)
        vectors = batch_embed(chunks)
        try:
            vs.add_chunks(VERIFY_SOURCE_ID, VERIFY_SOURCE_ID, chunks, vectors)
        except OSError as exc:
            raise Fail(f"the vector store could not be written: {exc}",
                       f"{store} must be writable by the user PATH runs as "
                       f"({'sudo chown -R aivu: ' + str(store) if ctx.server else 'chown -R $USER ' + str(store)})") from None  # fmt: skip
        q = batch_embed(["How do plants make sugar from light?"])[0]
        hits = vs.search(q, source_id=VERIFY_SOURCE_ID, k=3)
    finally:
        vs.delete_by_source(VERIFY_SOURCE_ID)
        if scratch is not None:
            vs._DB_DIR = store
            scratch.cleanup()
    if not hits:
        raise Fail(f"{len(chunks)} chunks stored in {where}, but a scoped search found none")
    if "Photosynthesis" not in hits[0]["text"]:
        raise Fail(f"retrieval ranked the wrong chunk first: {hits[0]['text'][:60]!r}",
                   "The embed lane gives poor vectors: choose the tier's embed model in "
                   "Admin → Model Router")  # fmt: skip
    return f"a Markdown file → {len(chunks)} chunks in {where} → the right one retrieved first; rows removed"


# ── 13-14: config and speed ───────────────────────────────────────────────────
# (model_config column, Settings attribute, resolved key, default when .env is empty)
PRECEDENCE = [
    ("provider_professor", "bedrock_provider_professor", "provider_professor", "ollama"),
    ("provider_fast", "bedrock_provider_fast", "provider_fast", "ollama"),
    ("provider_embed", "bedrock_provider_embed", "provider_embed", "ollama"),
    ("model_professor", "model_professor", "professor", ""),
    ("model_fast", "model_fast", "fast", ""),
    ("model_embed", "model_embed", "embed", ""),
    ("provider_speech", "speech_provider", "provider_speech", "piper"),
    ("speech_voice_piper", "piper_voice", "speech_voice_piper", ""),
    ("openai_compat_preset", "openai_compat_preset", "openai_compat_preset", "openrouter"),
    ("openai_compat_model_professor", "openai_compat_model_professor",
     "openai_compat_model_professor", ""),
    ("openai_compat_model_fast", "openai_compat_model_fast", "openai_compat_model_fast", ""),
    ("fastembed_model", "fastembed_model", "fastembed_model", ""),
    ("bedrock_model_professor", "bedrock_model_professor", "bedrock_model_professor", ""),
    ("bedrock_model_fast", "bedrock_model_fast", "bedrock_model_fast", ""),
]  # fmt: skip
AI_ANSWER_PROVIDER = {"local": "ollama", "openrouter": "openai_compat", "openai": "openai_compat",
                      "bedrock": "bedrock"}  # fmt: skip
PROBE_MODEL = "aivu-verify-probe"


def c13_config(ctx: Context) -> str:
    from sqlmodel import Session, select

    from .. import database
    from ..models import ModelConfig
    from ..ollama_client import ModelRole
    from ..providers import router

    s = _settings()
    router.invalidate_model_cache()
    cfg = router._model_config()
    with Session(database.engine) as ses:
        row = ses.exec(select(ModelConfig)).first()
    wrong = []
    for col, attr, key, default in PRECEDENCE:
        want = (getattr(row, col, None) if row else None) or getattr(s, attr) or default
        if cfg[key] != want:
            wrong.append(f"{key} resolves to {cfg[key]!r}, expected {want!r}")
    chosen = AI_ANSWER_PROVIDER.get(ctx.answers.get("ai", ""))
    if chosen:
        for role in (ModelRole.professor, ModelRole.fast):
            got = router.resolve_provider_model(role)[0]
            if got != chosen:
                wrong.append(
                    f"you chose {ctx.answers['ai']} in the installer ({chosen}) but the "
                    f"{role.value} lane uses {got}"
                )
    if wrong:
        raise Fail("; ".join(wrong[:3]),
                   "Admin → Model Router shows each lane's source; a set field wins over .env, "
                   "an empty one inherits it (ADR-0023). Set the lane there, or clear it to use .env")  # fmt: skip

    # A model_config write must reach the router at once. Written inside a transaction
    # that is rolled back, so the running install never sees the probe value.
    before = router.resolve_provider_model(ModelRole.fast)
    real = database.engine
    with real.connect() as conn:
        trans = conn.begin()
        try:
            database.engine = conn  # the router opens Session(database.engine)
            with Session(conn) as ses:
                probe = ses.exec(select(ModelConfig)).first() or ModelConfig()
                probe.provider_fast, probe.bedrock_model_fast = "bedrock", PROBE_MODEL
                ses.add(probe)
                ses.flush()
            router.invalidate_model_cache()
            during = router.resolve_provider_model(ModelRole.fast)
        finally:
            database.engine = real
            trans.rollback()
            router.invalidate_model_cache()
    after = router.resolve_provider_model(ModelRole.fast)
    if during != ("bedrock", PROBE_MODEL):
        raise Fail(f"after a model_config write the fast lane still resolves to {during}",
                   "The router serves a stale config: restart the backend, and report this "
                   "(it is a precedence defect)")  # fmt: skip
    if after != before:
        raise Fail(f"the fast lane changed from {before} to {after} after the probe was undone")
    return (f"{len(PRECEDENCE)} fields follow row-over-.env"
            + (f", lanes match the installer's choice ({chosen})" if chosen else "")
            + "; a model_config write is seen at once")  # fmt: skip


def c14_throughput(ctx: Context) -> str:
    _ai_pending(ctx)
    from ..ollama_client import ModelRole
    from ..providers.router import resolve_provider_model
    from ..providers.tiers import catalogue

    provider, model = resolve_provider_model(ModelRole.professor)
    if provider != "ollama":
        raise Skip(f"the Professor runs on {provider}: no local throughput floor")
    tier = next((t for t in catalogue() if t["professor"] == model and t["professor_tok_s"]), None)
    if tier is None:
        raise Skip(f"no measured speed for {model} in install/model-tiers.tsv")
    floor = round(tier["professor_tok_s"] * THROUGHPUT_FLOOR, 1)
    base = _settings().ollama_base_url.rstrip("/")
    with httpx.Client(timeout=180) as c:
        r = c.post(f"{base}/api/generate", json={
            "model": model, "stream": False, "options": {"num_predict": 64},
            "prompt": "Count from one to thirty in words, separated by commas.",
        })  # fmt: skip
        r.raise_for_status()
        body = r.json()
        try:
            ps = {m["name"]: m for m in c.get(f"{base}/api/ps").json().get("models", [])}
        except (httpx.HTTPError, ValueError):
            ps = {}
    n, ns = body.get("eval_count", 0), body.get("eval_duration", 0)
    if n < 8 or ns <= 0:
        raise Skip(f"{model} produced too few tokens to measure ({n})")
    rate = n / (ns / 1e9)
    loaded = ps.get(model) or ps.get(f"{model}:latest") or {}
    gpu = ""
    if loaded.get("size"):
        gpu = f", {100 * loaded.get('size_vram', 0) / loaded['size']:.0f}% in GPU memory"
    seen = f"{model}: {rate:.1f} tok/s{gpu} (floor {floor}, half of the {tier['id']} tier's {tier['professor_tok_s']})"
    if rate < floor:
        raise Fail(seen,
                   "The model is probably running on the CPU: nvidia-smi should list ollama and "
                   "`ollama ps` should say 100% GPU. Install Ollama's GPU build (Arch: ollama-cuda), "
                   "free GPU memory, or choose a smaller tier in Admin → Model Router")  # fmt: skip
    return seen


# ── 15-17: who can reach what ─────────────────────────────────────────────────
def c15_auth(ctx: Context) -> str:
    s, be = _settings(), backend_url()
    health = _get(be + "/api/health", timeout=30).json()  # provider probes can be slow
    if health.get("registration_open") or s.allow_open_registration:
        raise Fail("registration is open: anyone who finds this address can make an account",
                   "Set ALLOW_OPEN_REGISTRATION=false in .env and restart "
                   f"({ctx.restart_cmd()}); invite people with ./manage.sh invite create")  # fmt: skip
    seen = []
    for path, hdr in (("/api/auth/me", {}), ("/api/curricula", {}),
                      ("/api/auth/me", {"Authorization": "Bearer not-a-token"})):  # fmt: skip
        code = _get(be + path, headers=hdr).status_code
        if code != 401:
            raise Fail(f"GET {path} without a valid session answered {code}, not 401",
                       "An auth guard is missing: update PATH (git pull) and report it")  # fmt: skip
        seen.append(path)
    email = "verify-probe@example.invalid"
    probe = {"email": email, "password": secrets.token_urlsafe(16)}  # must be refused anyway
    with httpx.Client(timeout=10) as c:
        for body in (probe, {**probe, "invite_token": "forged"}):
            code = c.post(be + "/api/auth/register", json=body).status_code
            if code == 201:
                _delete_user(email)
                raise Fail(f"registration without a valid invite was accepted ({body.keys()})",
                           "An auth guard is missing: update PATH (git pull) and report it")  # fmt: skip
            if code not in (400, 403, 422):
                raise Fail(f"registration without an invite answered {code}, expected 403")
    out = f"registration closed (no invite and a forged one refused); {len(seen)} protected requests → 401"
    if s.media_auth_required:
        code = _get(be + "/media/decks/aivu-verify/index.html").status_code
        if code != 401:
            raise Fail(f"a deck file without the viewing cookie answered {code}, not 401",
                       "Set MEDIA_AUTH_REQUIRED=true in .env and restart (server installs)")  # fmt: skip
        out += "; decks need sign-in"
    return out


def _any_curriculum_id() -> Optional[int]:
    from sqlmodel import Session, select

    from ..database import engine
    from ..models import Curriculum

    with Session(engine) as s:
        return s.exec(select(Curriculum.id).limit(1)).first()


def _delete_user(email: str) -> None:
    from sqlmodel import Session, select

    from ..database import engine
    from ..models import User

    with Session(engine) as s:
        u = s.exec(select(User).where(User.email == email)).first()
        if u is not None:
            s.delete(u)
            s.commit()


def _ss_listeners() -> list[tuple[str, int]]:
    out = subprocess.run(["ss", "-Hltn"], capture_output=True, text=True, timeout=10).stdout
    found = []
    for line in out.splitlines():
        cols = line.split()
        if len(cols) >= 4:
            addr, _, port = cols[3].rpartition(":")
            found.append((addr, int(port)))
    return found


def _ssh_ports() -> set[int]:
    ports = set()
    for f in [Path("/etc/ssh/sshd_config"), *Path("/etc/ssh/sshd_config.d").glob("*.conf")]:
        try:
            ports |= {int(m) for m in re.findall(r"(?im)^\s*Port\s+(\d+)", f.read_text())}
        except OSError:
            continue
    return ports or {22}


def c16_ports(ctx: Context) -> str:
    allowed = {80, 443} | _ssh_ports()
    loopback = ("127.", "[::1]", "[::ffff:127.")
    public = sorted({p for a, p in _ss_listeners()
                     if not a.startswith(loopback) and "%lo" not in a and p not in allowed})  # fmt: skip
    published, docker_note = [], ""
    if shutil.which("docker"):
        ps = subprocess.run(["docker", "ps", "--format", "{{.Names}} {{.Ports}}"],
                            capture_output=True, text=True, timeout=15)  # fmt: skip
        if ps.returncode != 0:
            docker_note = " (Docker's published ports not read: this user cannot use Docker)"
        for line in ps.stdout.splitlines():
            name, _, ports = line.partition(" ")
            published += [f"{name} {p.strip()}" for p in ports.split(",")
                          if p.strip().startswith(("0.0.0.0:", ":::", "[::]:"))]  # fmt: skip
    if published:
        raise Fail(f"Docker publishes on every address: {', '.join(published)} (Docker bypasses "
                   "ufw, so this is reachable from the internet)",
                   "Publish on loopback only: \"127.0.0.1:PORT:PORT\" in docker-compose.yml (or "
                   "docker run -p 127.0.0.1:PORT:PORT), then recreate the container "
                   "(sudo systemctl restart aivu-db for PATH's database)")  # fmt: skip
    if public:
        raise Fail(f"listening on all addresses besides SSH/80/443: port(s) {public}",
                   "Find the program (sudo ss -ltnp) and bind it to 127.0.0.1; only Caddy "
                   "may listen publicly")  # fmt: skip
    # `ufw enable` loads the rules without starting ufw.service (it starts at boot), so the
    # unit's state says nothing. ENABLED=yes is what survives a reboot; `ufw status` needs
    # root, so it is read through sudo only when that asks for no password.
    try:
        enabled = "ENABLED=yes" in Path("/etc/ufw/ufw.conf").read_text()
    except OSError:
        enabled = False
    live = subprocess.run(["sudo", "-n", "ufw", "status"], capture_output=True, text=True,
                          timeout=10) if shutil.which("sudo") and shutil.which("ufw", path=os.environ.get("PATH", "") + ":/usr/sbin:/sbin") else None  # fmt: skip
    if not enabled or (
        live is not None and live.returncode == 0 and "Status: active" not in live.stdout
    ):
        raise Fail("the ufw firewall is not active",
                   "sudo ufw enable (the installer's exposure step allows SSH, 80 and 443 first)")  # fmt: skip
    return (f"only SSH ({','.join(map(str, sorted(allowed - {80, 443})))}), 80 and 443 listen "
            f"publicly; nothing published by Docker{docker_note}; ufw active. From another machine: "
            "./verify.sh --remote " + origin())  # fmt: skip


def _origin_env_expected(ctx: Context) -> Optional[dict[str, str]]:
    lib = APP_DIR / "install" / "lib" / "services.sh"
    if not ctx.installed or not lib.is_file():
        return None
    exposure = ctx.answers.get("exposure", "local")
    host = {"domain": ctx.answers.get("domain", ""), "ip": ctx.answers.get("ip", "")}.get(
        exposure, "localhost"
    )
    fe = str(int(ctx.answers.get("port_base", "8110")) + 1)
    out = subprocess.run(
        ["bash", "-c", 'declare -A ANSWERS=(); source "$0"; origin_env "$1" "$2" "$3"', str(lib),
         exposure, host, fe], capture_output=True, text=True, timeout=10,
    ).stdout  # fmt: skip
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def c17_origin(ctx: Context) -> str:
    from ..media_auth import mint_open_token

    s = _settings()
    o = origin()
    https = o.startswith("https://")
    want = _origin_env_expected(ctx)
    if want:
        have = {"FRONTEND_ORIGIN": o, "MEDIA_COOKIE_SECURE": str(s.media_cookie_secure).lower(),
                "MEDIA_AUTH_REQUIRED": str(s.media_auth_required).lower(),
                "ENABLE_API_DOCS": str(s.enable_api_docs).lower()}  # fmt: skip
        diff = [
            f"{k}={have[k]} (your answers give {want[k]})"
            for k in have
            if k in want and have[k] != want[k].rstrip("/")
        ]
        if diff:
            raise Fail(
                "; ".join(diff),
                "Re-apply your answer: ./manage.sh exposure (it rewrites these together)",
            )
    if s.media_cookie_secure != https:
        raise Fail(f"MEDIA_COOKIE_SECURE={str(s.media_cookie_secure).lower()} but PATH is served over "
                   f"{'https' if https else 'http'}: decks will not open",
                   f"Set MEDIA_COOKIE_SECURE={str(https).lower()} in .env and restart, or run ./manage.sh exposure")  # fmt: skip
    r = origin_request("GET", "/api/ping")
    if r.status_code != 200:
        raise Fail(f"{o}/api/ping answered {r.status_code}: the API is not on the page's origin",
                   "Servers: Caddy must route /api and /media to the backend (./manage.sh exposure); "
                   "local: API_PROXY_TARGET must be set for the frontend (restart PATH)")  # fmt: skip
    admin = _admin(ctx)
    if admin is None:
        raise Skip("no admin account to test the deck hand-off with (check 5)")
    r = origin_request(
        "GET", f"/api/media/open?t={mint_open_token(admin.id)}&p=decks/aivu-verify/index.html"
    )
    loc, cookie = r.headers.get("location", ""), r.headers.get("set-cookie", "")
    if r.status_code != 302 or not loc.endswith("/media/decks/aivu-verify/index.html"):
        raise Fail(f"the deck hand-off answered {r.status_code} → {loc or 'nowhere'}")
    if loc.startswith("http") and not loc.startswith(o):
        raise Fail(f"the deck hand-off sends the browser to another origin ({loc})")
    if ("secure" in cookie.lower()) != https or "path=/media" not in cookie.lower():
        raise Fail(f"the viewing cookie is {cookie.split(';', 1)[-1].strip() or 'missing'}; "
                   f"it must be Path=/media{' and Secure' if https else ''}")  # fmt: skip
    name_value = cookie.split(";", 1)[0]
    # The media gate admits a cookie only for a deck of an existing curriculum (it refuses
    # unknown ones to everybody), so probe a missing file under a real one: 404 = admitted.
    cid = _any_curriculum_id()
    if cid is None:
        from ..media_auth import _read_session

        if _read_session(name_value.split("=", 1)[1]) != admin.id:
            raise Fail("the viewing cookie set by the hand-off is not valid for this install",
                       f"Restart the backend ({ctx.restart_cmd()}); then ./manage.sh exposure")  # fmt: skip
        checked = "cookie valid (no curriculum yet to open a deck of)"
    else:
        path = f"/media/decks/{cid}/aivu-verify-probe/index.html"
        r = origin_request("GET", path, headers={"Cookie": name_value})
        if r.status_code in (401, 403):
            raise Fail(
                f"a deck file with the fresh viewing cookie answered {r.status_code}",
                "The cookie does not reach /media on this origin: run ./manage.sh exposure",
            )
        checked = "a deck request with the cookie is admitted"
    return (f"API and decks on {o}; cookie Path=/media{', Secure' if https else ''} matches "
            f"{'https' if https else 'http'}; {checked}" + ("; settings match your answers" if want else ""))  # fmt: skip


# ── 18-20: names, outbound fetches, disclosure ────────────────────────────────
def lane_presence() -> tuple[list[str], list[str]]:
    """(lines, missing): every router-resolved model is present where it runs.

    Shared with the installer's cross-check (backend/scripts/installer_ai.py).
    """
    from ..ollama_client import ModelRole
    from ..providers import router

    router.invalidate_model_cache()
    lines, missing = [], []
    for role in (ModelRole.professor, ModelRole.fast, ModelRole.embed):
        provider, model = router.resolve_provider_model(role)
        if provider == "ollama":
            h = router.ollama_health()
            if not h.get("reachable"):
                missing.append(f"{role.value}: Ollama is not answering")
            elif not h["models"].get(role.value, {}).get("present"):
                missing.append(f"{role.value}: {model} is not installed in Ollama")
        elif provider == "fastembed":
            from ..providers.cpu_embed import CpuEmbedProvider

            try:
                CpuEmbedProvider().embed("check", model)
            except Exception as exc:  # noqa: BLE001
                missing.append(
                    f"{role.value}: built-in embedder {model} failed ({type(exc).__name__})"
                )
        elif provider == "openai_compat":
            ids = {
                m["id"]
                for m in router.compat_provider().list_models(embeddings=role.value == "embed")
            }
            if model not in ids:
                missing.append(f"{role.value}: {model} is not offered by the provider")
        elif provider == "bedrock":
            h = router.bedrock_health()
            if not h.get("reachable"):
                missing.append(f"{role.value}: Bedrock says {h.get('error', 'unreachable')}")
        lines.append(f"{role.value}\t{provider}\t{model}")
    return lines, missing


def c18_models(ctx: Context) -> str:
    _ai_pending(ctx)
    lines, missing = lane_presence()
    if missing:
        first = missing[0]
        model = first.split(": ", 1)[1].split(" ", 1)[0]
        if "Ollama is not answering" in first:
            fix = _fix_provider("ollama", model, "unreachable")
        elif "not installed in Ollama" in first:
            fix = f"ollama pull {model}, or choose an installed model in Admin → Model Router"
        else:
            fix = "Admin → Model Router: pick a model from the list the provider offers"
        raise Fail("; ".join(missing), fix)
    return "; ".join(line.replace("\t", " ") for line in lines)


class _Redirector(BaseHTTPRequestHandler):
    target = ""

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", self.target)
            self.end_headers()
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><body><p>internal secret page</p></body></html>")

    def log_message(self, *args: Any) -> None:
        pass


def c19_ssrf(ctx: Context) -> str:
    """The guard refuses each attack, with no request leaving this machine.

    Rebinding and redirects are staged against a server on 127.0.0.1 whose name
    "resolves" to a public address for the guard's first look only.
    """
    from .. import net_fetch

    for url in ("http://169.254.169.254/latest/meta-data/", "http://127.0.0.1:5432/",
                "http://localhost/", "http://[::1]/", "http://10.0.0.5/", "http://192.168.1.10/",
                "http://[fd00::1]/", "file:///etc/passwd", "gopher://127.0.0.1/"):  # fmt: skip
        ok, _ = net_fetch.is_safe_url(url)
        text, err = net_fetch.fetch_and_extract(url)
        if ok or text or not err:
            raise Fail(f"the guard allowed {url}",
                       "backend/app/net_fetch.py was changed: restore it from git (git diff "
                       "backend/app/net_fetch.py) and update PATH")  # fmt: skip

    srv = HTTPServer(("127.0.0.1", 0), _Redirector)
    port = srv.server_address[1]
    _Redirector.target = f"http://127.0.0.1:{port}/secret"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real = socket.getaddrinfo
    calls: dict[str, int] = {}

    def staged(host: Any, *a: Any, **kw: Any):
        if isinstance(host, str) and host.endswith(".verify.invalid"):
            calls[host] = calls.get(host, 0) + 1
            # Only the connection itself (the 2nd lookup) reaches loopback: the guard's
            # own lookups before and after see a public address, as with a 0-TTL record.
            ip = "127.0.0.1" if calls[host] == 2 else "93.184.216.34"
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]
        return real(host, *a, **kw)

    try:
        socket.getaddrinfo = staged
        for host, path, label in (("rebind.verify.invalid", "/", "DNS rebinding"),
                                  ("redirect.verify.invalid", "/redirect", "a redirect to loopback")):  # fmt: skip
            text, err = net_fetch.fetch_and_extract(f"http://{host}:{port}{path}")
            if text or not err or "blocked" not in err:
                raise Fail(f"the guard let {label} through ({err or 'fetched'})",
                           "backend/app/net_fetch.py was changed: restore it from git and update PATH")  # fmt: skip
    finally:
        socket.getaddrinfo = real
        srv.shutdown()
        srv.server_close()
    return "metadata, loopback, private, IPv6, file:// refused; DNS rebinding and redirects caught"


def _walk(obj: Any, path: str = "") -> list[tuple[str, Any]]:
    if isinstance(obj, dict):
        return [x for k, v in obj.items() for x in _walk(v, f"{path}.{k}" if path else k)]
    return [(path, obj)]


def c20_disclosure(ctx: Context) -> str:
    body = _get(backend_url() + "/api/health", timeout=30).json()
    leaks = [f"{k}={v!r}" for k, v in _walk(body)
             if k.endswith(("error", "url", "region", "profile", "local_mode"))
             or (isinstance(v, str) and re.search(r"arn:aws|https?://|\d{12}", v))]  # fmt: skip
    extra = set(body) - HEALTH_KEYS
    if leaks or extra:
        raise Fail(f"anonymous /api/health shows {', '.join(leaks + sorted(extra))[:200]}",
                   "Update PATH (git pull): the anonymous health answer must carry reachability only")  # fmt: skip
    out = "anonymous /api/health shows reachability only"
    if not ctx.server:
        return out + f"; API docs on ({ctx.profile} profile)"
    for path in ("/docs", "/redoc", "/openapi.json"):
        codes = {_get(backend_url() + path).status_code, origin_request("GET", path).status_code}
        if codes - {404}:
            raise Fail(
                f"{path} answers on a server install ({sorted(codes)})",
                f"Set ENABLE_API_DOCS=false in .env and restart ({ctx.restart_cmd()})",
            )
    return out + "; /docs, /redoc and /openapi.json absent"


CHECKS = [
    Check(1, "Postgres accepts a connection", c01_postgres, "Start PATH: ./deploy.sh up"),
    Check(
        2,
        "Schema matches the models",
        c02_schema,
        "Restart the backend so it migrates (it does at start); then ./verify.sh again",
        (1,),
    ),
    Check(3, "Backend answers /api/ping", c03_backend, "Start PATH: ./deploy.sh up"),
    Check(
        4,
        "Frontend serves HTML",
        c04_frontend,
        "Rebuild and restart: ./deploy.sh build --force, then restart PATH",
    ),
    Check(5, "Admin login", c05_admin_login, "./manage.sh user reset-password EMAIL", (1, 3)),
    Check(
        6,
        "Model router answers a real prompt",
        c06_router,
        "Admin → Model Router: choose a working provider for each lane",
        (1,),
    ),
    Check(
        7,
        "Embeddings have the expected dimension",
        c07_embed,
        "Admin → Model Router: check the embed lane",
        (1,),
    ),
    Check(
        8,
        "Narration speaks (non-silent audio)",
        c08_narration,
        "cd backend && .venv/bin/python -m app.narration_setup voice",
        (1,),
    ),
    Check(9, "ffmpeg and ffprobe present", c09_ffmpeg, "Install ffmpeg (bash deps.sh)"),
    Check(10, "Disk headroom ≥ 2 GB", c10_disk, "Free disk space (df -h)"),
    Check(
        11,
        "A deck builds and plays offline",
        c11_deck,
        "PLAYWRIGHT_BROWSERS_PATH=0 backend/.venv/bin/playwright install chromium",
        (1, 8, 9),
    ),
    Check(
        12,
        "A document ingests and retrieves",
        c12_ingest,
        "Admin → Model Router: check the embed lane; backend/lancedb must be writable",
        (1, 7),
    ),
    Check(
        13,
        "Resolved config matches the choice",
        c13_config,
        "Admin → Model Router: set or clear each lane (ADR-0023)",
        (1,),
    ),
    Check(
        14,
        "Professor throughput floor",
        c14_throughput,
        "Make Ollama use the GPU (nvidia-smi, ollama ps) or choose a smaller tier",
        (1, 6),
    ),
    Check(
        15,
        "Registration closed, protected routes 401",
        c15_auth,
        "ALLOW_OPEN_REGISTRATION=false in .env, then restart",
        (3,),
    ),
    Check(
        16,
        "Only 22/80/443 reachable from outside",
        c16_ports,
        "Bind every service to 127.0.0.1; sudo ufw enable",
        servers_only=True,
    ),
    Check(
        17,
        "Origin coherence (API, cookie, deck hand-off)",
        c17_origin,
        "./manage.sh exposure",
        (1, 3, 4),
    ),
    Check(
        18,
        "Every router-resolved model is present",
        c18_models,
        "ollama pull MODEL, or pick another in Admin → Model Router",
        (1,),
    ),
    Check(19, "SSRF guard fails closed", c19_ssrf, "Restore backend/app/net_fetch.py from git"),
    Check(
        20,
        "Anonymous health leaks nothing; no /docs on servers",
        c20_disclosure,
        "ENABLE_API_DOCS=false on servers; update PATH",
        (3,),
    ),
]
