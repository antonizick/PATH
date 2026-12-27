"""Runnable check: /api/health must not leak cloud identity to anonymous callers.

S-2. The endpoint is unauthenticated by design — uptime monitors and
`deploy.sh status` hit it without a token — but it embeds provider health
probes whose `error` fields carry AWS account ids, role ARNs, and the internal
Ollama URL. Anonymous callers get reachability only; admins get everything.

Runs in-process against the ASGI app. Needs no database and no network: the
provider probes are stubbed, and the anonymous path never opens a session.

Run: cd backend && .venv/bin/python tests/checks/test_health_disclosure.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Role, User  # noqa: E402
from app.security import optional_admin  # noqa: E402

# A realistic leak: this is the shape botocore actually returns on a denied
# Bedrock call, account id and instance-role ARN included.
SECRET_ARN = "arn:aws:sts::123456789012:assumed-role/path-bedrock-role/i-0abc123def456"
BEDROCK = {
    "reachable": False,
    "region": "us-east-1",
    "error": f"Access denied (AccessDeniedException: User: {SECRET_ARN} is not authorized "
    f"to perform: bedrock:ListFoundationModels)",
}
OLLAMA = {
    "reachable": False,
    "error": "All connection attempts failed to http://10.20.30.40:11434/api/tags",
    "models": {"professor": {"name": "qwen3.6:27b", "present": False}},
    "installed": ["qwen3.6:27b", "nomic-embed-text:latest"],
}

main.bedrock_health = lambda: BEDROCK
main.ollama_health = lambda: OLLAMA

client = TestClient(app)

# ── Anonymous ────────────────────────────────────────────────────────────────
r = client.get("/api/health")
assert r.status_code == 200, f"health must stay publicly reachable, got {r.status_code}"
body = r.json()
blob = json.dumps(body)

assert SECRET_ARN not in blob, f"account id / role ARN leaked to anonymous caller:\n{blob}"
assert "123456789012" not in blob, f"AWS account id leaked:\n{blob}"
assert "10.20.30.40" not in blob, f"internal Ollama URL leaked:\n{blob}"
assert "error" not in body["bedrock"], "bedrock error string must be redacted"
assert "error" not in body["ollama"], "ollama error string must be redacted"
assert "region" not in body["bedrock"], "AWS region must be redacted"
assert "installed" not in body["ollama"], "full installed-model list must be redacted"
assert "local_mode" not in body, "deployment config must not be public"

# Still useful: liveness plus what deploy.sh reads.
assert body["status"] == "ok"
assert body["bedrock"]["reachable"] is False
assert (
    body["ollama"]["models"]["professor"]["present"] is False
), "deploy.sh status parses ollama.models — redaction must not break it"

# ── Authenticated admin ──────────────────────────────────────────────────────
app.dependency_overrides[optional_admin] = lambda: User(
    email="admin@example.com", hashed_password="x", display_name="A", role=Role.admin
)
try:
    admin_body = client.get("/api/health").json()
finally:
    app.dependency_overrides.clear()

assert SECRET_ARN in json.dumps(admin_body), "admins must still get the real error to debug with"
assert admin_body["ollama"]["installed"] == OLLAMA["installed"]
assert admin_body["local_mode"] is not None

# A non-admin token must be treated as anonymous, not as an admin.
app.dependency_overrides[optional_admin] = lambda: None
try:
    assert SECRET_ARN not in json.dumps(client.get("/api/health").json())
finally:
    app.dependency_overrides.clear()

# ── Real dependency, forged/absent credentials ───────────────────────────────
# These exercise optional_admin itself. All bail before touching the database,
# so they run without Postgres — and each must degrade to anonymous, never 401.
for header in (
    "",
    "Bearer",
    "Basic YWRtaW46YWRtaW4=",
    "Bearer not-a-jwt",
    "Bearer " + "a.b.c",
    "bearer " + "x" * 200,
):
    resp = client.get("/api/health", headers={"Authorization": header} if header else {})
    assert resp.status_code == 200, f"{header!r} must not 401 a public probe"
    assert SECRET_ARN not in json.dumps(resp.json()), f"{header!r} was treated as admin"

print("health disclosure checks passed")
