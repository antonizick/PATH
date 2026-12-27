"""Installer helper for the `ai` step (Phase 07). Runs from backend/:

    AIVU_ENV_FILE=<app>/.env .venv/bin/python -m scripts.installer_ai <command> ...

The installer (bash) asks the questions and installs Ollama; this does the parts
that need the backend's own provider code, so no HTTP is re-implemented in bash.
Keys come in through the environment (AIVU_AI_KEY, AIVU_AWS_SECRET_KEY), never
argv, and are never printed. Machine-readable output goes to stdout, one record
per line; the exit status says whether it worked.

Commands
  validate-compat   real 5-token chat + model list against the chosen server
  models LANE       capable models with price and context, plus the picks
  embed-check       real embedding: provider's own, or the built-in CPU embedder
  validate-bedrock  converse + embedding, credentials source, IAM policy on error
  bedrock-defaults  the model per lane PATH would use on Bedrock
  aws-credentials   where AWS credentials come from here (nothing if none)
  iam-policy        print the exact IAM policy PATH needs
  apply-db          copy the AI settings in .env into model_config (Phase 09, database up)
  write             merge settings into .env (always) and model_config (when reachable)
  cross-check       every lane's resolved model is present (verify check 18)

Failure records are `FAIL <key>|<one line>` with <key> from install/FAILURES.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional

ENV_NAMES = {  # model_config field -> .env name (the router's precedence: row wins, empty inherits)
    "provider_professor": "BEDROCK_PROVIDER_PROFESSOR",
    "provider_fast": "BEDROCK_PROVIDER_FAST",
    "provider_embed": "BEDROCK_PROVIDER_EMBED",
    "model_professor": "MODEL_PROFESSOR",
    "model_fast": "MODEL_FAST",
    "model_embed": "MODEL_EMBED",
    "openai_compat_preset": "OPENAI_COMPAT_PRESET",
    "openai_compat_base_url": "OPENAI_COMPAT_BASE_URL",
    "openai_compat_api_key": "OPENAI_COMPAT_API_KEY",
    "openai_compat_model_professor": "OPENAI_COMPAT_MODEL_PROFESSOR",
    "openai_compat_model_fast": "OPENAI_COMPAT_MODEL_FAST",
    "openai_compat_model_embed": "OPENAI_COMPAT_MODEL_EMBED",
    "fastembed_model": "FASTEMBED_MODEL",
    "bedrock_region": "BEDROCK_REGION",
    "bedrock_access_key": "BEDROCK_ACCESS_KEY",
    "bedrock_secret_key": "BEDROCK_SECRET_KEY",
    "bedrock_model_professor": "BEDROCK_MODEL_PROFESSOR",
    "bedrock_model_fast": "BEDROCK_MODEL_FAST",
    "bedrock_model_embed": "BEDROCK_MODEL_EMBED",
}
SECRET_FIELDS = {"openai_compat_api_key", "bedrock_access_key", "bedrock_secret_key"}
PROVIDERS = {"ollama", "bedrock", "openai_compat", "fastembed"}
_ENV_LINE = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*=")

IAM_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "PathBedrockModels",
            "Effect": "Allow",
            "Action": [
                "bedrock:InvokeModel",
                "bedrock:InvokeModelWithResponseStream",
                "bedrock:Converse",
                "bedrock:ConverseStream",
                "bedrock:ListFoundationModels",
                "bedrock:ListInferenceProfiles",
            ],
            "Resource": "*",
        },
        {
            "Sid": "PathNarrationFallback",
            "Effect": "Allow",
            "Action": "polly:SynthesizeSpeech",
            "Resource": "*",
        },
    ],
}


def fail(key: str, detail: str) -> int:
    print(f"FAIL {key}|{' '.join(detail.split())[:300]}")
    return 1


def compat_fail_key(exc: Exception) -> str:
    status = getattr(exc, "status", None)
    if status in (401, 402, 403):
        return "provider-auth"
    if status is None:
        return "network"
    return "verify"


def _provider(args):
    from app.providers.openai_compat import OpenAICompatProvider

    return OpenAICompatProvider(args.base_url or "", os.environ.get("AIVU_AI_KEY", ""), args.preset)


# ── validate-compat ─────────────────────────────────────────────────────────
def cmd_validate_compat(args) -> int:
    from app.providers.openai_compat import OpenAICompatError

    p = _provider(args)
    h = p.health()
    if not h.get("reachable"):
        err = h.get("error", "no answer")
        if "API key" in err or "out of credit" in err:
            return fail("provider-auth", err)
        return fail("network" if "Cannot reach" in err or "in time" in err else "verify", err)
    if not args.model:
        print(f"OK {h.get('models', 0)} models listed")
        return 0
    try:
        p.chat_with_meta(
            [{"role": "user", "content": "Say OK."}], args.model, options={"num_predict": 5}
        )
    except OpenAICompatError as exc:
        return fail(compat_fail_key(exc), str(exc))
    print(f"OK chat answered from {args.model}")
    return 0


# ── models ──────────────────────────────────────────────────────────────────
def _price(v: Optional[float]) -> str:
    return "-" if v is None else f"{v:g}"


def cmd_models(args) -> int:
    from app.providers import inventory

    inv = inventory.inventory(args.provider, args.lane, refresh=True)
    if inv.get("error"):
        return fail("network", inv["error"])
    for pick in inv["picks"]:
        print(
            f"PICK\t{pick['badge']}\t{pick['model']}\t{'provisional' if pick.get('provisional') else 'measured'}"
        )
    print(f"SUGGESTED\t{inv.get('suggested') or ''}")
    for m in inv["models"]:
        if not m["capable"]:
            continue
        print(
            "MODEL\t"
            + "\t".join(
                [
                    m["id"],
                    _price(m.get("price_in")),
                    _price(m.get("price_out")),
                    str(m.get("context") or "-"),
                    ",".join(m["badges"]) or "-",
                    "; ".join(
                        f"{e['label']} ~${e['usd']:.3f}"
                        for e in m["estimates"]
                        if e["usd"] is not None
                    )
                    or "-",
                ]
            )
        )
    return 0


# ── embeddings ──────────────────────────────────────────────────────────────
def cmd_embed_check(args) -> int:
    try:
        if args.provider == "fastembed":
            from app.config import settings
            from app.providers.cpu_embed import CpuEmbedProvider

            os.makedirs(settings.fastembed_cache_path, exist_ok=True)
            vec = CpuEmbedProvider().embed("warm up", args.model or settings.fastembed_model)
        elif args.provider == "openai_compat":
            vec = _provider(args).embed("warm up", args.model)
        else:
            return fail("unknown", f"cannot check embeddings for {args.provider}")
    except Exception as exc:  # noqa: BLE001 — one clear line for the installer
        key = compat_fail_key(exc) if hasattr(exc, "status") else "network"
        return fail(key, f"embedding failed: {type(exc).__name__}: {exc}")
    if not vec:
        return fail("verify", "the embedding came back empty")
    print(f"OK {len(vec)} dimensions")
    return 0


# ── bedrock ─────────────────────────────────────────────────────────────────
def cmd_iam_policy(_args) -> int:
    print(json.dumps(IAM_POLICY, indent=2))
    return 0


def _aws_credentials_source(access: str, secret: str) -> str:
    if access and secret:
        return "keys you typed"
    try:
        import boto3

        creds = boto3.Session().get_credentials()
    except Exception:  # noqa: BLE001
        creds = None
    if creds is None:
        return ""
    return {
        "env": "AWS_* environment variables",
        "iam-role": "an IAM role on this machine",
        "container-role": "an IAM role on this machine",
        "assume-role": "an assumed IAM role",
        "shared-credentials-file": "~/.aws/credentials",
        "sso": "AWS SSO",
    }.get(getattr(creds, "method", ""), "the AWS default credential chain")


def cmd_bedrock_defaults(args) -> int:
    """One line per lane: the measured Best value pick, else the code default, in the
    id form Converse accepts (the account's inference-profile id, e.g. us.anthropic...)."""
    from app.config import settings
    from app.providers import recommendations as rec
    from app.providers.bedrock import BedrockProvider

    listed: dict[str, list[dict]] = {"text": [], "embedding": []}
    try:
        got = BedrockProvider(
            args.region,
            os.environ.get("AIVU_AWS_ACCESS_KEY", ""),
            os.environ.get("AIVU_AWS_SECRET_KEY", ""),
        ).list_models()
        listed = {"text": got.get("text", []), "embedding": got.get("embedding", [])}
    except Exception:  # noqa: BLE001 — fall back to the pick as written; validation will say why
        pass
    for lane, fallback in (
        ("professor", settings.bedrock_model_professor),
        ("fast", settings.bedrock_model_fast),
        ("embed", settings.bedrock_model_embed),
    ):
        pick = rec.default_model("bedrock", lane) or fallback
        pool = listed["embedding" if lane == "embed" else "text"]
        match = next(
            (m["id"] for m in pool if rec.base_id("bedrock", m["id"]) == pick.lower()), pick
        )
        print(f"{lane}\t{match}")
    return 0


def cmd_aws_credentials(_args) -> int:
    """Where AWS credentials come from on this machine; prints nothing when there are none."""
    source = _aws_credentials_source("", "")
    if source:
        print(source)
    return 0


def cmd_validate_bedrock(args) -> int:
    from app.providers.bedrock import BedrockProvider, explain_bedrock_error

    access = os.environ.get("AIVU_AWS_ACCESS_KEY", "")
    secret = os.environ.get("AIVU_AWS_SECRET_KEY", "")
    source = _aws_credentials_source(access, secret)
    if not source:
        return fail(
            "provider-auth",
            "no AWS credentials found: type an access key or run on a machine with an IAM role",
        )
    print(f"CREDENTIALS {source}")
    try:
        p = BedrockProvider(args.region, access, secret)
        p.chat_with_meta(
            [{"role": "user", "content": "Say OK."}], args.model_fast, options={"num_predict": 5}
        )
        print(f"OK converse answered from {args.model_fast}")
        vec = p.embed("warm up", args.model_embed)
    except Exception as exc:  # noqa: BLE001
        text = explain_bedrock_error(exc)
        print("# The identity needs this IAM policy (also in SECURITY.md):", file=sys.stderr)
        print(json.dumps(IAM_POLICY, indent=2), file=sys.stderr)
        denied = (
            "denied" in text.lower() or "credential" in text.lower() or "access" in text.lower()
        )
        return fail("provider-auth" if denied else "network", text)
    print(f"OK embedding gave {len(vec)} dimensions from {args.model_embed}")
    return 0


# ── write ───────────────────────────────────────────────────────────────────
def merge_env(path: Path, values: dict[str, str]) -> None:
    """Set KEY=value lines in place (other lines and comments kept); file mode 0600 (S3)."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    todo = dict(values)
    out = []
    for line in lines:
        m = _ENV_LINE.match(line)
        if m and m.group(1) in todo:
            out.append(f"{m.group(1)}={todo.pop(m.group(1))}")
        else:
            out.append(line)
    out += [f"{k}={v}" for k, v in todo.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    os.chmod(path, 0o600)


def _env_has_database(env_path: Path) -> bool:
    """Only write a database the installer itself configured: the code default
    (port 5433) is a developer database that must never be touched (CLAUDE.md)."""
    text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    return bool(re.search(r"^\s*DATABASE_URL\s*=\s*\S", text, re.MULTILINE))


def write_db(values: dict[str, str], env_path: Path) -> str:
    """Write the model_config row. Returns "written", or why it could not be."""
    if not _env_has_database(env_path):
        return "deferred (no DATABASE_URL in .env yet; run apply-db after the services step)"
    try:
        from sqlmodel import Session, select

        from app.database import engine
        from app.models import ModelConfig

        with Session(engine) as s:
            row = s.exec(select(ModelConfig)).first() or ModelConfig()
            for field, value in values.items():
                if field in ENV_NAMES and hasattr(row, field):
                    setattr(row, field, value)
            s.add(row)
            s.commit()
        return "written"
    except Exception as exc:  # noqa: BLE001 — .env still carries the choice (ADR-0023)
        return f"deferred ({type(exc).__name__})"


def cmd_write(args) -> int:
    values: dict[str, str] = json.loads(sys.stdin.read() or "{}")
    for field, value in values.items():  # "@env:NAME" = a secret passed by environment
        if isinstance(value, str) and value.startswith("@env:"):
            values[field] = os.environ.get(value[5:], "")
    bad = [k for k in values if k not in ENV_NAMES]
    if bad:
        return fail("unknown", f"unknown setting(s): {', '.join(bad)}")
    for lane in ("professor", "fast", "embed"):
        prov = values.get(f"provider_{lane}")
        if prov and prov not in PROVIDERS:
            return fail("unknown", f"unknown provider {prov} for {lane}")
    env_path = Path(args.env_file)
    merge_env(env_path, {ENV_NAMES[k]: v for k, v in values.items()})
    print(f"ENV {env_path}")
    if args.db:
        print(f"DB {write_db(values, env_path)}")
    return 0


def cmd_apply_db(args) -> int:
    """Copy the AI settings already in .env into the model_config row (Phase 09 runs this
    once the database is up), so the choice is durable in the database (ADR-0023)."""
    env_path = Path(args.env_file)
    text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    by_env = {v: k for k, v in ENV_NAMES.items()}
    values = {}
    for line in text.splitlines():
        m = _ENV_LINE.match(line)
        if m and m.group(1) in by_env:
            value = line.split("=", 1)[1].strip()
            if value:
                values[by_env[m.group(1)]] = value
    result = write_db(values, env_path)
    print(f"DB {result}")
    return 0 if result == "written" else 1


# ── cross-check ─────────────────────────────────────────────────────────────
def cmd_cross_check(_args) -> int:
    """Every model the router resolves is present (verify check 18, app/verify/checks.py)."""
    from app.verify.checks import lane_presence

    lines, missing = lane_presence()
    for line in lines:
        print(f"LANE {line}")
    if missing:
        return fail("verify", "; ".join(missing))
    print("OK every lane resolves to a present model")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="installer_ai")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **flags):
        sp = sub.add_parser(name)
        for flag, kw in flags.items():
            sp.add_argument("--" + flag.replace("_", "-"), **kw)
        sp.set_defaults(fn=fn)
        return sp

    add(
        "validate-compat",
        cmd_validate_compat,
        preset={"default": "openrouter"},
        base_url={"default": ""},
        model={"default": ""},
    )
    sp = add(
        "models",
        cmd_models,
        provider={"default": "openai_compat"},
        preset={"default": "openrouter"},
        base_url={"default": ""},
    )
    sp.add_argument("lane", choices=["professor", "fast", "embed"])
    add(
        "embed-check",
        cmd_embed_check,
        provider={"default": "fastembed"},
        preset={"default": "openrouter"},
        base_url={"default": ""},
        model={"default": ""},
    )
    add("iam-policy", cmd_iam_policy)
    add("aws-credentials", cmd_aws_credentials)
    add("bedrock-defaults", cmd_bedrock_defaults, region={"default": "us-east-1"})
    add(
        "validate-bedrock",
        cmd_validate_bedrock,
        region={"default": "us-east-1"},
        model_fast={"required": True},
        model_embed={"required": True},
    )
    sp = add("write", cmd_write, env_file={"required": True})
    sp.add_argument(
        "--db", action="store_true", help="also write the model_config row if the database answers"
    )
    add("apply-db", cmd_apply_db, env_file={"required": True})
    add("cross-check", cmd_cross_check)
    args = ap.parse_args(argv)
    # The router reads its settings from the environment first: point it at the
    # server being validated, before any app module is imported.
    if hasattr(args, "preset"):
        os.environ["OPENAI_COMPAT_PRESET"] = args.preset
        os.environ["OPENAI_COMPAT_BASE_URL"] = args.base_url
        os.environ["OPENAI_COMPAT_API_KEY"] = os.environ.get("AIVU_AI_KEY", "")
    try:
        return args.fn(args)
    except Exception as exc:  # noqa: BLE001 — never a traceback in the installer
        return fail("unknown", f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
