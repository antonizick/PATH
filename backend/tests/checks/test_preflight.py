#!/usr/bin/env python3
"""Drives preflight.sh over recorded fixtures (docs/history/DEPLOYMENT_PLAN.md §9 Phase 3).

Ten fixtures under backend/fixtures/preflight/:
  - Seven that must pass clean: ubuntu-22.04, ubuntu-24.04, wsl2, gpu-box,
    own-db (a path-db that Compose started from this app dir is adopted),
    gpu-no-driver (GPU hardware present, driver absent — the trap that puts
    Ollama silently on CPU; a warning, not a refusal), and no-python (no
    system Python at all: deps.sh gets Python 3.12 from uv, so the old
    "Python 3.11/3.12 present" gate was removed in Phase 06).
  - Three that must fail, one per hard gate: low-disk, low-ram, stray-db
    (the single-instance guard).

Each fixture directory stands in for a real machine: preflight.sh reads
os-release/meminfo/lspci/etc. from there instead of the real system when
--fixture is passed, which is the only practical way to "run" this script
against five machines this box is not.

Also runs preflight.sh with no --fixture against this box, to prove the
`--done when: ... and against this box` half of the plan's requirement, and
that a real run truly changes nothing (checked via a file-count snapshot of
the repo root before/after).

Run:  python3 backend/tests/checks/test_preflight.py
"""

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "preflight.sh"
FIXTURES = REPO / "backend" / "fixtures" / "preflight"

PASS_FIXTURES = [
    "ubuntu-22.04",
    "ubuntu-24.04",
    "wsl2",
    "gpu-box",
    "gpu-no-driver",
    "no-python",
    "own-db",
]
FAIL_FIXTURES = {
    "low-disk": "disk:",
    "low-ram": "ram:",
    "stray-db": "single-instance:",
}

failures: list[str] = []


def run(fixture: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [str(SCRIPT), f"--fixture={FIXTURES / fixture}", "--json"],
        capture_output=True,
        text=True,
    )
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        failures.append(f"{fixture}: --json output did not parse: {e}\nstdout={proc.stdout!r}")
        return proc.returncode, {}
    return proc.returncode, report


def check_pass_fixtures():
    for fixture in PASS_FIXTURES:
        code, report = run(fixture)
        if code != 0 or not report.get("ok", False) or report.get("failures"):
            failures.append(
                f"{fixture}: expected clean pass, got exit={code} "
                f"failures={report.get('failures')}"
            )
            continue
        print(
            f"  ok    [{fixture}] exit=0 ok=true "
            f"os={report['os']['id']}{report['os']['version_id']} "
            f"wsl={report['is_wsl']} gpu_hw={report['gpu']['hardware']} "
            f"gpu_driver={report['gpu']['driver']}"
        )

    # gpu-no-driver must surface hardware present / driver absent — the trap —
    # without treating it as a hard failure. Assert both halves explicitly.
    _, gnd = run("gpu-no-driver")
    if not gnd.get("gpu", {}).get("hardware"):
        failures.append("gpu-no-driver: fixture should report gpu.hardware=true")
    if gnd.get("gpu", {}).get("driver"):
        failures.append("gpu-no-driver: fixture should report gpu.driver=false")


def check_fail_fixtures():
    for fixture, expect_prefix in FAIL_FIXTURES.items():
        code, report = run(fixture)
        if code == 0:
            failures.append(f"{fixture}: expected non-zero exit, got 0")
            continue
        reasons = report.get("failures", [])
        if not any(r.startswith(expect_prefix) for r in reasons):
            failures.append(
                f"{fixture}: expected a failure starting " f"{expect_prefix!r}, got {reasons}"
            )
            continue
        print(f"  ok    [{fixture}] exit={code} failure={reasons[0]}")


def _dir_snapshot(root: Path) -> set[str]:
    return {str(p) for p in root.rglob("*") if ".git" not in p.parts}


def check_real_box_no_side_effects():
    """Runs with no fixture, against this actual machine. Must change nothing."""
    before = _dir_snapshot(REPO)
    proc = subprocess.run([str(SCRIPT), "--json"], capture_output=True, text=True)
    after = _dir_snapshot(REPO)
    if before != after:
        failures.append(f"real run changed the repo tree: " f"+{after - before} -{before - after}")
        return
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        failures.append(f"real run: --json output did not parse: {e}")
        return
    print(
        f"  ok    [this box] exit={proc.returncode} ok={report.get('ok')} "
        f"os={report.get('os')} wsl={report.get('is_wsl')} "
        f"cpu={report.get('cpu_count')} ram_kb={report.get('ram_kb')} "
        f"gpu={report.get('gpu')} pythons={report.get('pythons')!r} "
        f"install_mode={report.get('install_mode')} "
        f"reserved_conflicts={report.get('reserved_port_conflicts')} "
        f"failures={report.get('failures')}"
    )
    print("  (repo tree unchanged before/after — confirms 'changes nothing')")


def check_human_output_runs():
    """The default (non-JSON) path must also run cleanly end to end."""
    proc = subprocess.run(
        [str(SCRIPT), f"--fixture={FIXTURES / 'ubuntu-22.04'}"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or "PASS" not in proc.stdout:
        failures.append(
            f"human-readable output on ubuntu-22.04 fixture failed: "
            f"exit={proc.returncode} stdout={proc.stdout!r}"
        )
    else:
        print("  ok    [human output] ubuntu-22.04 fixture prints PASS, exit=0")


def main() -> int:
    print(f"preflight fixtures — {FIXTURES}")
    print("-- fixtures expected to pass clean --")
    check_pass_fixtures()
    print("-- fixtures expected to fail, one per hard gate --")
    check_fail_fixtures()
    print("-- human-readable report path --")
    check_human_output_runs()
    print("-- against this box (no fixture) --")
    check_real_box_no_side_effects()

    print()
    if failures:
        print("FAILED")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("PASS — all fixtures behave as the plan specifies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
