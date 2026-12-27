"""The installer's AI helper (Phase 07): validation outcomes, config merge, IAM policy.

No network: the OpenAI-compatible server is a fake transport.
"""

from __future__ import annotations

import io
import json
import stat

import httpx
import pytest

from app.providers.openai_compat import OpenAICompatProvider
from scripts import installer_ai as ai

KEY = "sk-or-v1-0123456789abcdefSECRET"


def fake_server(status: int, body: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body)

    return OpenAICompatProvider(
        "https://example.test/v1", KEY, "custom", transport=httpx.MockTransport(handler)
    )


def run(monkeypatch, capsys, provider, *argv):
    monkeypatch.setattr(ai, "_provider", lambda _args: provider)
    rc = ai.main(list(argv))
    return rc, capsys.readouterr().out


CHAT_OK = {
    "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
    "model": "m",
    "data": [{"id": "m"}],
}


def test_validate_ok(monkeypatch, capsys):
    rc, out = run(monkeypatch, capsys, fake_server(200, CHAT_OK), "validate-compat", "--model", "m")
    assert rc == 0 and out.startswith("OK")


@pytest.mark.parametrize(
    "status, key",
    [(401, "provider-auth"), (402, "provider-auth"), (404, "verify"), (429, "verify")],
)
def test_validate_failures_map_to_taxonomy(monkeypatch, capsys, status, key):
    rc, out = run(
        monkeypatch, capsys, fake_server(status, {"data": [{"id": "m"}], "error": {}}),
        "validate-compat", "--model", "m",
    )  # fmt: skip
    # the model list answers the same status first, so auth/credit show up as a health failure
    assert rc == 1 and out.startswith("FAIL ")
    assert KEY not in out
    if status in (401, 402):
        assert out.startswith(f"FAIL {key}|")


def test_merge_env_keeps_other_lines_and_is_private(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# keep me\nJWT_SECRET=abc\nFASTEMBED_MODEL=old\n")
    ai.merge_env(env, {"FASTEMBED_MODEL": "new", "OPENAI_COMPAT_PRESET": "openrouter"})
    text = env.read_text()
    assert "# keep me" in text and "JWT_SECRET=abc" in text
    assert "FASTEMBED_MODEL=new" in text and "old" not in text
    assert "OPENAI_COMPAT_PRESET=openrouter" in text
    assert stat.S_IMODE(env.stat().st_mode) == 0o600


def test_write_takes_secret_from_environment_not_argv(monkeypatch, capsys, tmp_path):
    env = tmp_path / ".env"
    monkeypatch.setenv("AIVU_AI_KEY", KEY)
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(json.dumps({"provider_professor": "openai_compat", "openai_compat_api_key": "@env:AIVU_AI_KEY"})),
    )  # fmt: skip
    rc = ai.main(["write", "--env-file", str(env)])
    out = capsys.readouterr().out
    assert rc == 0 and KEY not in out
    assert f"OPENAI_COMPAT_API_KEY={KEY}" in env.read_text()


def test_write_refuses_unknown_setting_and_provider(monkeypatch, capsys, tmp_path):
    for payload in ({"nonsense": "x"}, {"provider_fast": "skynet"}):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        assert ai.main(["write", "--env-file", str(tmp_path / ".env")]) == 1
        assert capsys.readouterr().out.startswith("FAIL unknown|")
    assert not (tmp_path / ".env").exists()


def test_iam_policy_names_every_action_path_uses(capsys):
    assert ai.main(["iam-policy"]) == 0
    policy = json.loads(capsys.readouterr().out)
    actions = {
        a
        for s in policy["Statement"]
        for a in ([s["Action"]] if isinstance(s["Action"], str) else s["Action"])
    }
    assert {"bedrock:Converse", "bedrock:InvokeModel", "polly:SynthesizeSpeech"} <= actions
