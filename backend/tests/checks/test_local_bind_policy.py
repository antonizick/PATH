#!/usr/bin/env python3
"""Guards the bind policy since Phase 09 (ADR-0030), which supersedes
docs/history/DEPLOYMENT_PLAN.md's 2026-08-09 "wildcard on this box" decision.

History: binding the Vite dev server to 127.0.0.1 was tried twice on the WSL
alpha box and 502'd its Tailscale funnel both times, because Windows
`netsh portproxy` connects to the WSL VM's NIC address and cannot reach a
loopback-only listener. The old check therefore pinned `server.host: true`.

Since Phase 09 the bind is a setting, not a hard-coded value: installs are
loopback-only (CLAUDE.md invariant) and that box keeps its funnel with
`BIND_HOST=0.0.0.0` and `ALLOWED_HOSTS=.ts.net` in its `.env`
(docs/guides/UPGRADING.md). What must not come back is either hard-coded
extreme: a fixed wildcard (exposes every install) or a fixed loopback / fixed
`.ts.net` allow-list (breaks the funnel box with no way to configure it).

Layers, each of which fails on its own:
  1. frontend/vite.config.ts takes `server.host` from BIND_HOST (default
     127.0.0.1) and `allowedHosts` from ALLOWED_HOSTS, with no literal `.ts.net`
  2. deploy.sh serve passes "$bind" (from BIND_HOST) to the backend, the built
     frontend (HOST=) and the dev server (--host)

Run:  python3 backend/tests/checks/test_local_bind_policy.py
      python3 backend/tests/checks/test_local_bind_policy.py --root /path/to/tree  # sabotage
"""

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def _fail(layer: str, msg: str) -> str:
    return f"FAIL [{layer}] {msg}"


def check_vite(root: Path) -> list[str]:
    cfg = root / "frontend" / "vite.config.ts"
    if not cfg.exists():
        return [_fail("vite", f"{cfg} is missing")]
    text = cfg.read_text()
    out = []
    m = re.search(r"\bhost\s*:\s*([A-Za-z_][\w.]*)\s*,", text)
    src = m.group(1) if m else ""
    # host: HOST with `const HOST = process.env.BIND_HOST ?? '127.0.0.1'`, or inline.
    ok = re.fullmatch(r"process\.env\.BIND_HOST", src) or (
        src
        and re.search(
            rf"const\s+{re.escape(src)}\s*=\s*process\.env\.BIND_HOST\s*\?\?\s*['\"]127\.0\.0\.1['\"]",
            text,
        )
    )
    if not ok:
        out.append(_fail("vite", "server.host no longer comes from BIND_HOST (default 127.0.0.1)"))
    if "ALLOWED_HOSTS" not in text:
        out.append(_fail("vite", "allowedHosts no longer read from ALLOWED_HOSTS"))
    if "ts.net" in text:
        out.append(_fail("vite", "a literal .ts.net allow-list is back; use ALLOWED_HOSTS"))
    return out


def check_deploy(root: Path) -> list[str]:
    sh = root / "deploy.sh"
    if not sh.exists():
        return [_fail("deploy", f"{sh} is missing")]
    text = sh.read_text()
    out = []
    if not re.search(r'local bind="\$\{BIND_HOST:-127\.0\.0\.1\}"', text):
        out.append(_fail("deploy", "serve no longer derives its bind from BIND_HOST"))
    if not re.search(r'uvicorn app\.main:app --host "\$bind"', text):
        out.append(_fail("deploy", 'the backend no longer binds "$bind"'))
    if not re.search(r'HOST="\$bind"', text):
        out.append(_fail("deploy", 'the built frontend no longer binds "$bind" (HOST=)'))
    if not re.search(r'npm run dev\b[^\n]*--host "\$bind"', text):
        out.append(_fail("deploy", 'the dev server no longer binds "$bind" (--host)'))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=REPO, help="tree to check")
    args = ap.parse_args()
    print(f"bind policy — root={args.root}")
    failures = check_vite(args.root) + check_deploy(args.root)
    for f in failures:
        print(f"  {f}")
    if not failures:
        print("  ok    [vite]   host from BIND_HOST, allowedHosts from ALLOWED_HOSTS")
        print("  ok    [deploy] backend, built frontend and dev server bind BIND_HOST")
    print("FAILED" if failures else "PASS — binds are loopback by default and configurable")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
