#!/usr/bin/env python3
"""Guards the two facts docs/history/DEPLOYMENT_PLAN.md §6.3.1 rests on.

The plan takes Phase 2 in full — including binding the frontend to 127.0.0.1 —
on the strength of a measurement: the Windows Tailscale funnel proxies to
Windows `localhost:8111`, and WSL2's localhost relay reaches loopback-bound
listeners inside WSL. If either stops being true, "loopback binding is
transparent to alpha access" becomes false and Phase 2b would take remote alpha
testing offline.

This check fails if that happens, instead of letting §6.3.1 quietly go stale.

Run:  python3 backend/tests/checks/test_alpha_topology.py
Skips cleanly (exit 0) off the alpha box — there is nothing to guard elsewhere.
"""

import http.server
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

FUNNEL_PORT = 8443
FRONTEND_PORT = 8111
PS = "powershell.exe"


def _on_alpha_box() -> bool:
    """WSL2 with a reachable Windows host — the only place this applies."""
    try:
        if "microsoft" not in Path("/proc/version").read_text().lower():
            return False
        subprocess.run(
            [PS, "-NoProfile", "-Command", "exit 0"], capture_output=True, timeout=25, check=True
        )
        return True
    except Exception:
        return False


def _powershell(script: str, timeout: int = 40) -> str:
    r = subprocess.run(
        [PS, "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=timeout
    )
    return r.stdout.strip()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def fact_1_funnel_targets_windows_loopback() -> None:
    """The funnel proxies :8443 to Windows localhost:8111, not the WSL VM IP.

    A WSL-IP target would break on every DHCP change AND would make loopback
    binding fatal; a Windows-loopback target is what makes Phase 2b safe.
    """
    out = _powershell(
        "try { & 'C:\\Program Files\\Tailscale\\tailscale.exe' serve status } "
        "catch { 'TAILSCALE_NOT_FOUND' }"
    )
    if "TAILSCALE_NOT_FOUND" in out or not out.strip():
        print("  SKIP fact 1: tailscale.exe not found on the Windows host")
        return

    block = [ln for ln in out.splitlines() if f":{FUNNEL_PORT}" in ln or "proxy" in ln]
    target = next((ln for ln in block if "proxy" in ln and f":{FRONTEND_PORT}" in ln), None)
    assert target is not None, (
        f"no funnel proxy target on :{FRONTEND_PORT} found in `tailscale serve "
        f"status`. §6.3.1's request path is stale:\n{out}"
    )
    assert "localhost" in target or "127.0.0.1" in target, (
        "funnel target is NOT Windows loopback — §6.3.1 fact 1 is false and "
        f"Phase 2b would sever alpha access. Target line: {target!r}"
    )
    print(f"  OK fact 1: funnel → {target.strip()}")


def fact_2_wsl_relay_reaches_loopback_binds() -> None:
    """Windows localhost forwards into WSL even for a 127.0.0.1-only listener.

    The load-bearing fact. Served content carries a marker so a coincidental
    Windows-side listener on the same port cannot produce a false pass.
    """
    port = _free_port()
    marker = f"alpha-topology-{port}"

    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "marker.txt").write_text(marker)

        handler = lambda *a, **kw: http.server.SimpleHTTPRequestHandler(*a, directory=d, **kw)
        # Bind loopback ONLY — the whole point of the experiment.
        srv = http.server.HTTPServer(("127.0.0.1", port), handler)
        assert srv.server_address[0] == "127.0.0.1"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            body = _powershell(
                f"try {{ (Invoke-WebRequest -Uri 'http://localhost:{port}/marker.txt' "
                f"-TimeoutSec 10 -UseBasicParsing).Content.Trim() }} "
                f"catch {{ 'UNREACHABLE' }}"
            )
        finally:
            srv.shutdown()
            srv.server_close()

    assert body == marker, (
        "Windows localhost could NOT reach a 127.0.0.1-bound listener in WSL "
        f"(got {body!r}, expected {marker!r}). §6.3.1 fact 2 is false: Phase 2b "
        "would take the alpha funnel offline. Re-open the binding decision "
        "before touching vite.config.ts or deploy.sh."
    )
    print(
        f"  OK fact 2: Windows localhost:{port} reached a loopback-only WSL "
        f"listener (marker verified)"
    )


if __name__ == "__main__":
    if not _on_alpha_box():
        print("SKIP: not the WSL2 alpha box (§6.3.1 applies only there)")
        sys.exit(0)

    print("docs/history/DEPLOYMENT_PLAN.md §6.3.1 — alpha topology premises")
    fact_1_funnel_targets_windows_loopback()
    fact_2_wsl_relay_reaches_loopback_binds()
    print("PASS: loopback binding remains transparent to alpha funnel access")
