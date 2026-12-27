#!/usr/bin/env python3
"""Guards docs/history/DEPLOYMENT_PLAN.md Phase 2a — Postgres loopback binding + config.

Scope is deliberately PATH-only (docs/history/DEPLOYMENT_PLAN.md §4.1): docker-compose.yml,
deploy.sh's `docker run` fallback, and the live Postgres container's bound
address. Postgres is PATH's own container on PATH's own reserved port, so a
live probe of it here is meaningful and safe.

Does NOT cover Ollama or `ufw`, and must not be extended to. Those are
machine-global on a shared development host — they were applied here once
(2026-08-02), broke two unrelated services, and were reverted. They ship in
install.sh and are verified on a disposable target. A sibling check that did
probe Ollama was deleted precisely because it passed all the way through the
outage it should have caught: it only ever asked whether PATH could still
reach Ollama, never what else on the box had just lost it.

Does NOT cover XTTS's live exposure — an XTTS instance started outside this
compose file is a separate process, not this repo's `xtts` service.

Run:  python3 backend/tests/checks/test_phase2a_loopback.py
"""

import re
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DB_PORT = 5433


def fact_1_compose_file_has_no_bare_publish() -> None:
    """db/xtts (internal-only services) are loopback-bound in docker-compose.yml.

    backend (8110) and frontend (8111) are deliberately bare-published — they
    are the app-facing ports alpha testers reach — so only db/xtts are checked.
    """
    text = (ROOT / "docker-compose.yml").read_text()
    assert '"5433:5432"' not in text, (
        "docker-compose.yml publishes Postgres bare (no 127.0.0.1 prefix) — "
        "a regression on the Phase 2a loopback rule."
    )
    assert '"8300:8300"' not in text, (
        "docker-compose.yml publishes XTTS bare (no 127.0.0.1 prefix) — "
        "a regression on the Phase 2a loopback rule."
    )
    assert text.count("127.0.0.1:${DB_PORT:-5433}:5432") == 1, "db port binding missing/changed"
    assert text.count("127.0.0.1:8300:8300") == 1, "xtts port binding missing/changed"
    print("  OK fact 1: db/xtts loopback-bound, no bare publish for either")


def fact_2_deploy_sh_fallback_is_loopback() -> None:
    """deploy.sh's docker-run fallback (no Compose available) also binds loopback."""
    text = (ROOT / "deploy.sh").read_text()
    assert '-p "127.0.0.1:${DB_PORT}:5432"' in text, (
        "deploy.sh's docker run fallback no longer binds Postgres to "
        "127.0.0.1 — the two start paths (Compose vs. fallback) have "
        "diverged again."
    )
    print("  OK fact 2: deploy.sh fallback binds Postgres to 127.0.0.1")


def fact_3_volume_names_pinned_and_agree() -> None:
    """Compose's pinned volume name matches deploy.sh's fallback volume name.

    Since Phase 09 both read DB_VOLUME (so a second copy can run next to an
    install) and must default to the same literal, path_pgdata.
    """
    compose = (ROOT / "docker-compose.yml").read_text()
    deploy = (ROOT / "deploy.sh").read_text()
    m = re.search(r"path_pgdata:\s*\n\s*name:\s*(\S+)", compose)
    assert m and m.group(1) == "${DB_VOLUME:-path_pgdata}", (
        "docker-compose.yml no longer pins the volume to ${DB_VOLUME:-path_pgdata} — "
        "Compose will silently prefix it with the project name again, "
        "diverging from deploy.sh's fallback volume."
    )
    assert (
        'DB_VOLUME="${DB_VOLUME:-path_pgdata}"' in deploy
    ), "deploy.sh's default volume name changed — it must match docker-compose.yml's."
    assert '-v "$DB_VOLUME":/var/lib/postgresql/data' in deploy, (
        "deploy.sh fallback no longer mounts $DB_VOLUME — re-check it still "
        "matches docker-compose.yml's pinned name."
    )
    print("  OK fact 3: pinned volume name agrees between Compose and the fallback")


def fact_4_live_postgres_refuses_non_loopback() -> None:
    """The live container (if up) is unreachable from a non-loopback address
    but still reachable via 127.0.0.1 — the actual S-5 probe, run locally."""
    non_loopback = None
    try:
        out = subprocess.run(
            ["hostname", "-I"], capture_output=True, text=True, timeout=5, check=True
        ).stdout.split()
        non_loopback = next((ip for ip in out if ip != "127.0.0.1"), None)
    except Exception:
        pass
    if non_loopback is None:
        print("  SKIP fact 4: no non-loopback address found on this host")
        return

    def _connect(host: str) -> bool:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(2)
        try:
            s.connect((host, DB_PORT))
            return True
        except OSError:
            return False
        finally:
            s.close()

    if not _connect("127.0.0.1"):
        print(f"  SKIP fact 4: Postgres not up on 127.0.0.1:{DB_PORT} right now")
        return

    assert not _connect(non_loopback), (
        f"Postgres answered on {non_loopback}:{DB_PORT} — it is reachable "
        "from off-host despite the loopback bind. S-5 is live again."
    )
    print(f"  OK fact 4: {non_loopback}:{DB_PORT} refused, 127.0.0.1:{DB_PORT} accepted")


if __name__ == "__main__":
    print("docs/history/DEPLOYMENT_PLAN.md Phase 2a — Postgres loopback binding")
    fact_1_compose_file_has_no_bare_publish()
    fact_2_deploy_sh_fallback_is_loopback()
    fact_3_volume_names_pinned_and_agree()
    fact_4_live_postgres_refuses_non_loopback()
    print("PASS: Phase 2a's Postgres-side changes hold")
    print(
        "NOTE: scope is PATH-only by design (docs/history/DEPLOYMENT_PLAN.md §4.1). "
        "Ollama and ufw are machine-global and are NOT checked here; "
        "an XTTS started outside compose is not checked here."
    )
    sys.exit(0)
