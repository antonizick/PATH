#!/usr/bin/env bash
# Verify step tests (Phase 10): the real step functions with a stand-in verify.sh, so
# no suite runs here. The suite itself is proved by backend/tests/test_verify.py, the
# failure drills (Phase Log) and the Incus runs (scripts/incus-services.sh).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
failures=0; count=0
fail() { echo "  FAIL  $*"; failures=$((failures + 1)); }
ok_if() { count=$((count + 1)); "${@:2}" || fail "$1"; }

say()  { printf '%s\n' "$*"; }
warn() { printf '! %s\n' "$*"; }
declare -A ANSWERS=() VERSIONS=()
# shellcheck source=install/lib/steps.sh
source "$ROOT/install/lib/steps.sh"
APP_DIR="$WORK/app"; mkdir -p "$APP_DIR"

STUB="$WORK/verify-stub.sh"
cat > "$STUB" <<'SH'
#!/usr/bin/env bash
# Records how it was called, then prints what FAKE_RESULT says.
printf 'argv=%s\npw=%s\nemail=%s\n' "$*" "${AIVU_VERIFY_ADMIN_PASSWORD:-}" "${AIVU_VERIFY_ADMIN_EMAIL:-}" > "$CALLS"
echo "PATH verification (local profile, /x)"
if [[ "$FAKE_RESULT" == pass ]]; then
  echo "  ✓  1 Postgres accepts a connection: Postgres 16 on 127.0.0.1:5433"
  echo; echo "19 passed, 0 failed, 1 skipped"; exit 0
fi
echo "  ✗  1 Postgres accepts a connection: nothing accepts connections on 127.0.0.1:5433"
echo "         fix: Start the database: ./deploy.sh up"
echo "  ✗ 15 Registration closed, protected routes 401: registration is open"
echo "         fix: Set ALLOW_OPEN_REGISTRATION=false in .env and restart"
echo; echo "16 passed, 2 failed, 2 skipped"; exit 2
SH
chmod +x "$STUB"
export AIVU_VERIFY_SCRIPT="$STUB" CALLS="$WORK/calls"

# Always runs: a re-run must prove the install again.
count=$((count + 1)); if step_verify_check; then fail "step_verify_check must return 1"; fi

# A green suite: done, summary kept for the closing summary, password via env only.
ANSWERS=([admin_email]=owner@example.com); ADMIN_PASSWORD='Secret-pass-42'
export FAKE_RESULT=pass; FAIL=""; FAIL_DETAIL=""
step_verify_do > "$WORK/out" 2>&1; rc=$?
ok_if "green suite → step done (rc $rc)" test "$rc" = 0
ok_if "summary line kept" test "$VERIFY_SUMMARY" = "19 passed, 0 failed, 1 skipped"
ok_if "the user sees every check line" grep -q '✓  1 Postgres' "$WORK/out"
ok_if "admin password reaches the suite through the environment" grep -qx 'pw=Secret-pass-42' "$CALLS"
ok_if "admin email reaches the suite" grep -qx 'email=owner@example.com' "$CALLS"
ok_if "password never on the command line" grep -qx 'argv=' "$CALLS"

# A red suite: failed with the taxonomy key and the names of the failed checks.
export FAKE_RESULT=fail; FAIL=""; FAIL_DETAIL=""; rc=0
step_verify_do > "$WORK/out" 2>&1 || rc=$?
ok_if "red suite → step failed (rc $rc)" test "$rc" = 1
ok_if "FAIL=verify (install/FAILURES.md)" test "$FAIL" = verify
ok_if "detail names the failed checks ($FAIL_DETAIL)" bash -c '[[ $0 == "1 Postgres accepts a connection; 15 Registration closed, protected routes 401"* ]]' "$FAIL_DETAIL"
ok_if "the fixes were shown" grep -q 'fix: Start the database' "$WORK/out"
ok_if "failure taxonomy has the verify key" grep -q '^| `verify` |' "$ROOT/install/FAILURES.md"

# The step is the last one of every profile.
for p in local server-ip server-domain; do
  ok_if "verify is last for $p" bash -c '[[ $0 == *" verify" ]]' "$(steps_for_profile "$p" no)"
done

echo "verify step: $((count - failures))/$count passed"
(( failures == 0 ))
