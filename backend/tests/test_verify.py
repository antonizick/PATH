"""The verification suite's own logic (Phase 10, ADR-0031).

The checks are proved against a live install by the failure drills (Phase Log)
and the Incus runs; these tests pin what can be shown without one: the runner
(dependants skip, failures carry fixes, exit code = failures, --json), the
offline SSRF check, and the checks that need only a database.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from sqlmodel import Session, select

from app import database
from app.migrate import migrate
from app.models import ModelConfig
from app.providers import router
from app.verify import Check, Context, Fail, Skip, checks, main, run


@pytest.fixture
def db(empty_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[sa.Engine]:
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)
    router.invalidate_model_cache()
    yield eng
    router.invalidate_model_cache()
    eng.dispose()


def test_runner_skips_dependants_and_reports_fixes() -> None:
    def ok(_ctx: Context) -> str:
        return "fine"

    def broken(_ctx: Context) -> str:
        raise Fail("it broke", "do this")

    def crashes(_ctx: Context) -> str:
        raise RuntimeError("boom")

    def skips(_ctx: Context) -> str:
        raise Skip("not here")

    suite = [
        Check(1, "one", broken, "default fix"),
        Check(2, "two", ok, "x", needs=(1,)),
        Check(3, "three", crashes, "fallback fix"),
        Check(4, "four", skips, "x"),
        Check(5, "five", ok, "x", servers_only=True),
        Check(6, "six", ok, "x"),
    ]
    results = {r.id: r for r in run(suite, Context(answers={"profile": "local"}), set(), set())}
    assert (results[1].status, results[1].fix) == ("fail", "do this")
    assert results[2].status == "skip" and "needs check 1" in results[2].detail
    assert (results[3].status, results[3].fix) == ("fail", "fallback fix")
    assert "RuntimeError: boom" in results[3].detail
    assert results[4].detail == "not here"
    assert results[5].status == "skip" and "server" in results[5].detail
    assert results[6].status == "pass"


def test_every_check_is_numbered_once_and_has_a_fix() -> None:
    assert [c.id for c in checks.CHECKS] == list(range(1, 21))
    assert all(c.fix and c.name for c in checks.CHECKS)


def test_ssrf_check_passes_and_needs_no_network() -> None:
    assert "rebinding" in checks.c19_ssrf(Context())


def test_ssrf_check_catches_a_guard_without_the_peer_check(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import net_fetch

    monkeypatch.setattr(net_fetch, "_peer_ip", lambda _resp: None)  # the rebinding defence gone
    with pytest.raises(Fail, match="DNS rebinding"):
        checks.c19_ssrf(Context())


def test_json_output_and_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    try:
        assert main(["--json", "--only", "19"]) == 0
    finally:
        logging.disable(logging.NOTSET)  # main() quiets library logs for its own output
    doc = json.loads(capsys.readouterr().out)
    assert doc["failed"] == 0 and doc["passed"] == 1
    assert [c["status"] for c in doc["checks"] if c["id"] == 19] == ["pass"]


def test_schema_check_names_the_drift_and_the_restart(db: sa.Engine) -> None:
    ctx = Context(answers={"profile": "server-ip"}, installed=True)
    assert "Alembic head" in checks.c02_schema(ctx)
    with db.begin() as conn:
        conn.execute(sa.text("ALTER TABLE model_config DROP COLUMN piper_length_scale"))
    with pytest.raises(Fail) as e:
        checks.c02_schema(ctx)
    assert "missing column model_config.piper_length_scale" in e.value.detail
    assert "sudo systemctl restart aivu-backend" in e.value.fix


def test_config_check_writes_nothing_and_sees_a_write(db: sa.Engine) -> None:
    assert "seen at once" in checks.c13_config(Context())
    with Session(db) as s:
        assert s.exec(select(ModelConfig)).first() is None, "the probe row must be rolled back"


def test_config_check_catches_a_stale_router(
    db: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(router, "invalidate_model_cache", lambda: None)
    with pytest.raises(Fail, match="still resolves"):
        checks.c13_config(Context())


def test_config_check_compares_lanes_with_the_installer_answer(db: sa.Engine) -> None:
    with Session(db) as s:
        s.add(ModelConfig(provider_professor="bedrock", bedrock_model_professor="m"))
        s.commit()
    with pytest.raises(Fail, match="you chose local in the installer"):
        checks.c13_config(Context(answers={"ai": "local"}))


def test_port_check_flags_public_listeners_and_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks, "_ssh_ports", lambda: {22})
    monkeypatch.setattr(checks.shutil, "which", lambda _exe: None)  # no docker
    monkeypatch.setattr(
        checks,
        "_ss_listeners",
        lambda: [("0.0.0.0", 22), ("127.0.0.1", 5433), ("[::]", 443), ("0.0.0.0", 5433)],
    )
    with pytest.raises(Fail, match=r"port\(s\) \[5433\]"):
        checks.c16_ports(Context(answers={"profile": "server-ip"}))


def test_ai_checks_skip_while_no_provider_is_chosen(
    db: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(router, "ollama_health", lambda: {"reachable": False, "models": {}})
    for fn in (checks.c06_router, checks.c07_embed, checks.c12_ingest, checks.c18_models):
        with pytest.raises(Skip, match="Decide later"):
            fn(Context(answers={"ai": "none"}))
