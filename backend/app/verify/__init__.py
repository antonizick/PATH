"""The verification suite: spec §8, the definition of "working" (Phase 10, ADR-0031).

Run through ``./verify.sh`` (or ``./manage.sh health``); from backend/:
``.venv/bin/python -m app.verify [--json] [--only 1,3] [--skip 11,14]``.

Each check either passes (one line saying what was seen), fails (what was seen
plus a concrete fix, always a command or a setting to change), or is skipped
with the reason. A check whose prerequisite failed is skipped, so one cause
prints one fix. The exit code is the number of failed checks.

Nothing here changes the install's data: the ingest check uses a reserved
source id and deletes its rows, the config check writes inside a transaction
that is rolled back, and no hosted model is called except the 5-token prompt
of check 6.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

APP_DIR = Path(__file__).resolve().parents[3]


class Fail(Exception):
    def __init__(self, detail: str, fix: str = "") -> None:
        super().__init__(detail)
        self.detail, self.fix = detail, fix


class Skip(Exception):
    pass


@dataclass
class Check:
    id: int
    name: str
    fn: Callable[[Context], str]
    fix: str  # the default fix; a check may raise a more specific one
    needs: tuple[int, ...] = ()
    servers_only: bool = False


@dataclass
class Result:
    id: int
    name: str
    status: str  # pass | fail | skip
    detail: str
    fix: str = ""
    seconds: float = 0.0


@dataclass
class Context:
    """What the checks need to know about this install."""

    answers: dict[str, str] = field(default_factory=dict)
    admin_password: str = ""
    installed: bool = False  # install.sh ran here (install.state.json exists)

    @property
    def profile(self) -> str:
        if self.answers.get("profile"):
            return self.answers["profile"]
        from ..config import settings

        return "local" if settings.frontend_origin.startswith("http://") else "server"

    @property
    def server(self) -> bool:
        return self.profile.startswith("server")

    def start_cmd(self) -> str:
        if self.server:
            return "sudo systemctl start aivu-db aivu-backend aivu-frontend"
        return "systemctl --user start aivu" if self.installed else "./deploy.sh up"

    def logs_cmd(self, unit: str = "backend") -> str:
        if self.server:
            return f"sudo journalctl -u aivu-{unit} -e"
        return "journalctl --user -u aivu -e" if self.installed else "./deploy.sh logs"

    def restart_cmd(self) -> str:
        if self.server:
            return "sudo systemctl restart aivu-backend aivu-frontend"
        return "systemctl --user restart aivu" if self.installed else "./deploy.sh restart"


def load_context() -> Context:
    ctx = Context(admin_password=os.environ.get("AIVU_VERIFY_ADMIN_PASSWORD", ""))
    state = APP_DIR / "install.state.json"
    try:
        ctx.answers = json.loads(state.read_text(encoding="utf-8")).get("answers", {})
        ctx.installed = True
    except (OSError, ValueError):
        pass
    return ctx


def run(checks: list[Check], ctx: Context, only: set[int], skip: set[int]) -> list[Result]:
    results: dict[int, Result] = {}
    for c in checks:
        t0 = time.monotonic()
        if (only and c.id not in only) or c.id in skip:
            r = Result(c.id, c.name, "skip", "not selected")
        elif c.servers_only and not ctx.server:
            r = Result(c.id, c.name, "skip", f"{ctx.profile} profile: applies to server installs")
        elif bad := [n for n in c.needs if n in results and results[n].status == "fail"]:
            r = Result(c.id, c.name, "skip", f"needs check {', '.join(map(str, bad))} to pass")
        else:
            try:
                r = Result(c.id, c.name, "pass", c.fn(ctx))
            except Fail as f:
                r = Result(c.id, c.name, "fail", f.detail, f.fix or c.fix)
            except Skip as s:
                r = Result(c.id, c.name, "skip", str(s))
            except Exception as exc:  # noqa: BLE001 - a broken check is a failed check
                detail = (
                    f"{type(exc).__name__}: {str(exc).splitlines()[0][:200] if str(exc) else ''}"
                )
                r = Result(c.id, c.name, "fail", detail, c.fix)
        r.seconds = round(time.monotonic() - t0, 1)
        results[c.id] = r
        yield_line(r)
    return list(results.values())


_OUT: dict[str, Any] = {"json": False, "color": False}


def yield_line(r: Result) -> None:
    if _OUT["json"] or r.detail == "not selected":
        return
    c = _OUT["color"]
    mark = {"pass": "✓", "fail": "✗", "skip": "–"}[r.status]
    col = {"pass": "\033[0;32m", "fail": "\033[0;31m", "skip": "\033[2m"}[r.status] if c else ""
    end = "\033[0m" if c else ""
    took = f"  ({r.seconds:.0f} s)" if r.seconds >= 2 else ""
    print(f"  {col}{mark} {r.id:2d} {r.name}{end}: {r.detail}{took}", flush=True)
    if r.status == "fail" and r.fix:
        print(f"         fix: {r.fix}", flush=True)


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    import logging
    import warnings

    from .checks import CHECKS

    ap = argparse.ArgumentParser(prog="verify", description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="print one JSON document (for CI)")
    ap.add_argument("--only", default="", help="comma-separated check numbers to run")
    ap.add_argument("--skip", default="", help="comma-separated check numbers to leave out")
    ap.add_argument("--list", action="store_true", help="list the checks and their fixes")
    args = ap.parse_args(argv)

    if args.list:
        for c in CHECKS:
            print(f"{c.id:2d}  {c.name}\n    fix: {c.fix}")
        return 0

    def nums(s: str) -> set[int]:
        return {int(x) for x in s.split(",") if x.strip()}

    # Checks print their own lines; library chatter (lancedb, piper, httpx) would bury them.
    logging.disable(logging.WARNING)
    warnings.filterwarnings("ignore")
    _OUT["json"] = args.json
    _OUT["color"] = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    ctx = load_context()
    if not args.json:
        print(f"PATH verification ({ctx.profile} profile, {APP_DIR})", flush=True)
    results = run(CHECKS, ctx, nums(args.only), nums(args.skip))
    failed = [r for r in results if r.status == "fail"]
    passed = sum(r.status == "pass" for r in results)
    skipped = sum(r.status == "skip" and r.detail != "not selected" for r in results)
    if args.json:
        print(json.dumps({"profile": ctx.profile, "failed": len(failed), "passed": passed,
                          "skipped": skipped, "checks": [asdict(r) for r in results]}, indent=2))  # fmt: skip
    else:
        print(f"\n{passed} passed, {len(failed)} failed, {skipped} skipped", flush=True)
        if failed:
            print("Each ✗ line has its fix; docs/guides/TROUBLESHOOTING.md explains more.")
    return min(len(failed), 125)
