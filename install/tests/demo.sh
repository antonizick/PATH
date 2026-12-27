#!/usr/bin/env bash
# Demo step tests (Phase 11): the real step functions with a stand-in demo.py, so no
# database or Piper runs here. The seeding itself is proved by backend/tests/test_demo.py
# and the Incus --with-demo run (scripts/incus-services.sh).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
failures=0; count=0
fail() { echo "  FAIL  $*"; failures=$((failures + 1)); }
ok_if() { count=$((count + 1)); "${@:2}" || fail "$1"; }

say()  { printf '%s\n' "$*"; }
ok()   { printf 'ok %s\n' "$*"; }
warn() { printf '! %s\n' "$*"; }
declare -A ANSWERS=() VERSIONS=()
# shellcheck source=install/lib/steps.sh
source "$ROOT/install/lib/steps.sh"
APP_DIR="$WORK/app"; mkdir -p "$APP_DIR/backend"

STUB="$WORK/demo-stub.sh"
cat > "$STUB" <<'SH'
#!/usr/bin/env bash
# Records how it was called (and where), then behaves as FAKE_DEMO says.
printf 'argv=%s\ncwd=%s\nenv=%s\n' "$*" "$PWD" "${AIVU_ENV_FILE:-}" >> "$CALLS"
case "$1:$FAKE_DEMO" in
  status:none)  echo '{"installed": false, "owner": "owner@example.com"}' ;;
  status:nodeck) echo '{"installed": true, "owner": "owner@example.com", "curriculum_id": 3, "decks_ready": 0, "sources_embedded": 4, "sources": 4}' ;;
  status:ready) echo '{"installed": true, "owner": "owner@example.com", "curriculum_id": 3, "decks_ready": 1, "sources_embedded": 0, "sources": 4}' ;;
  install:ok)   echo 'Demo course added for owner@example.com: "How Memory Works", 3 lessons, 1 narrated deck(s), a short test, 3 new review card(s).' ;;
  install:nospace) echo "OSError: [Errno 28] No space left on device" >&2; echo "Demo course: the demo deck could not be built: No space left on device" >&2; exit 1 ;;
  install:noadmin) echo "Demo course: there is no admin account yet; create one first (./manage.sh user create-admin <email>)" >&2; exit 1 ;;
esac
SH
chmod +x "$STUB"
export AIVU_DEMO_PY="$STUB" CALLS="$WORK/calls"
ANSWERS=([admin_email]=owner@example.com [profile]=local)

# check: only "installed with a playable deck" counts as already in place.
for state in none nodeck; do
  export FAKE_DEMO=$state; count=$((count + 1))
  if step_demo_check; then fail "check must say 'not in place' for $state"; fi
done
export FAKE_DEMO=ready
ok_if "installed with a ready deck → in place" step_demo_check
ok_if "the course goes to this install's admin" grep -qx 'argv=status --json --email owner@example.com' "$CALLS"
ok_if "runs in the backend folder" grep -qx "cwd=$APP_DIR/backend" "$CALLS"
ok_if "with this install's .env" grep -qx "env=$APP_DIR/.env" "$CALLS"

# do: success prints what was added; failures map to install/FAILURES.md keys.
export FAKE_DEMO=ok; FAIL=""; FAIL_DETAIL=""
step_demo_do > "$WORK/out" 2>&1; rc=$?
ok_if "install → done (rc $rc)" test "$rc" = 0
ok_if "the user sees what was added" grep -q '3 lessons, 1 narrated deck' "$WORK/out"
ok_if "and where to find it" grep -q 'Learn screen' "$WORK/out"

export FAKE_DEMO=nospace; FAIL=""; FAIL_DETAIL=""; rc=0
step_demo_do > "$WORK/out" 2>&1 || rc=$?
ok_if "full disk → failed (rc $rc)" test "$rc" = 1
ok_if "FAIL=disk ($FAIL)" test "$FAIL" = disk
ok_if "detail is demo.py's last line" bash -c '[[ $0 == "Demo course: the demo deck could not be built"* ]]' "$FAIL_DETAIL"

export FAKE_DEMO=noadmin; FAIL=""; FAIL_DETAIL=""; rc=0
step_demo_do > "$WORK/out" 2>&1 || rc=$?
ok_if "no admin → failed, unknown, with the fix in the detail" bash -c '[[ $0 == 1 && $1 == unknown && $2 == *create-admin* ]]' "$rc" "$FAIL" "$FAIL_DETAIL"

# Only in the plan when asked for, and before verify (verify does not need it: ADR-0031).
for p in local server-ip server-domain; do
  ok_if "demo then verify for $p --with-demo" bash -c '[[ $0 == *" demo verify" ]]' "$(steps_for_profile "$p" yes)"
  ok_if "no demo for $p --no-demo" bash -c '[[ $0 != *demo* ]]' "$(steps_for_profile "$p" no)"
done
count=$((count + 1)); if step_is_global demo; then fail "demo must not be a machine-wide step"; fi

echo "demo step: $((count - failures))/$count passed"
(( failures == 0 ))
