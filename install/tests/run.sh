#!/usr/bin/env bash
# Golden-transcript tests for install.sh (Phase 05). Runs the whole installer
# against a recorded machine (preflight fixture) with the mocked step library
# and compares what a person would see with install/tests/golden/*.txt.
#
#   install/tests/run.sh            compare (part of `make check`)
#   install/tests/run.sh --update   rewrite the golden files after a deliberate change
#
# Scenarios: success, retried step, resumed after an interruption, aborted.
# Besides the transcript, each checks exit codes and install.state.json.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
GOLDEN="$HERE/golden"
UPDATE=0
[[ "${1:-}" == --update ]] && UPDATE=1

failures=0
fail() { echo "  FAIL  $*"; failures=$((failures + 1)); }

WORK="$(mktemp -d)"; chmod 755 "$WORK"  # server answers need a folder the service user could read (ADR-0046)
trap 'rm -rf "$WORK"' EXIT

# new_scenario NAME: fresh scratch dirs; sets APP, TMPD, TRANSCRIPT
new_scenario() {
  TMPD="$WORK/$1"; APP="$TMPD/app"; TRANSCRIPT="$TMPD/transcript.txt"
  mkdir -p "$TMPD/mock" "$APP"
  echo 41943040 > "$TMPD/disk-kb"
  : > "$TRANSCRIPT"
  {
    echo "# install.sh transcript: $1"
    echo "# Recorded with the mocked step library (install/tests/mock-steps.sh):"
    echo "# every question and message is real; steps only say \"(mock)\" what they will do."
  } >> "$TRANSCRIPT"
}

# run_installer "INPUT" FIXTURE "SHOWN ARGS" ARGS... ; appends to TRANSCRIPT, sets RC
run_installer() {
  local input="$1" fixture="$2" shown="$3"; shift 3
  printf '\n$ bash install.sh%s\n' "${shown:+ $shown}" >> "$TRANSCRIPT"
  RC=0
  printf '%b' "$input" | env -u DISPLAY -u WAYLAND_DISPLAY NO_COLOR=1 TERM=dumb \
    AIVU_STEP_LIB="$HERE/mock-steps.sh" AIVU_MOCK_DIR="$TMPD/mock" \
    AIVU_PREFLIGHT_FIXTURE="$fixture" AIVU_FAKE_IP=203.0.113.10 \
    AIVU_FAKE_DISK_FILE="$TMPD/disk-kb" \
    bash "$ROOT/install.sh" --app-dir="$APP" "$@" >> "$TRANSCRIPT" 2>&1 || RC=$?
  printf '[exit %s]\n' "$RC" >> "$TRANSCRIPT"
}

state_value() {  # section key
  awk -v s="\"$1\": {" -v k="\"$2\":" '
    index($0, s) { in_s = 1; next }
    in_s && /^  }/ { in_s = 0 }
    in_s && index($0, k) { sub(/.*": "/, ""); sub(/".*/, ""); print; exit }
  ' "$APP/install.state.json"
}

expect_state() {  # section key value
  local got
  got="$(state_value "$1" "$2")"
  [[ "$got" == "$3" ]] || fail "$NAME: state $1.$2 = '$got', expected '$3'"
}

finish_scenario() {
  local name="$1" normalized="$TMPD/normalized.txt"
  sed -e "s#$APP#~/aivu#g" -e "s#$TMPD#~#g" \
      -e 's/(started [0-9-]* [0-9:]* [A-Z+0-9-]*)/(started <time>)/' \
      "$TRANSCRIPT" > "$normalized"
  if [[ -f "$APP/install.state.json" ]]; then
    local mode
    mode="$(stat -c %a "$APP/install.state.json")"
    [[ "$mode" == 600 ]] || fail "$name: install.state.json has mode $mode, expected 600"
    if grep -qi 'password\|Plenty-of-tea' "$APP/install.state.json"; then
      fail "$name: a password reached install.state.json"
    fi
  fi
  if (( UPDATE )); then
    cp "$normalized" "$GOLDEN/$name.txt"
    echo "  wrote golden/$name.txt"
  elif ! diff -u "$GOLDEN/$name.txt" "$normalized" > "$TMPD/diff"; then
    fail "$name: transcript differs from golden/$name.txt"
    sed 's/^/        /' "$TMPD/diff" | head -40
  else
    echo "  ok    $name"
  fi
}

FIX_CPU="$ROOT/backend/fixtures/preflight/ubuntu-24.04"
FIX_GPU="$HERE/fixtures/ubuntu-24.04-gpu24"

# ---- 1. success: a stranger on a laptop answers everything -------------------
NAME=success
new_scenario "$NAME"
run_installer '3\n2\nsam@example.com\nchangeme123!\nPlenty-of-tea-42\nPlenty-of-tea-42\n1\n1\n\n' "$FIX_CPU" ""
[[ "$RC" == 0 ]] || fail "$NAME: exit $RC, expected 0"
for s in deps ai narration services admin demo verify; do expect_state steps "$s" "done"; done
expect_state answers profile local
expect_state answers ai openrouter
finish_scenario "$NAME"

# ---- 2. retried: a server install where one step fails once ------------------
NAME=retried
new_scenario "$NAME"
echo 'Plenty-of-tea-42' > "$TMPD/admin-password.txt"
MOCK_FAIL_ONCE="exposure:port:port 443 is already in use by nginx (pid 812)" \
AIVU_FAKE_DNS=203.0.113.10 \
run_installer 'y\nr\n' "$FIX_GPU" \
  "--exposure=domain:path.example.com --ai=local --admin-email=sam@example.com --admin-password-file=~/admin-password.txt --narration=piper --with-demo" \
  --exposure=domain:path.example.com --ai=local --admin-email=sam@example.com \
  --admin-password-file="$TMPD/admin-password.txt" --narration=piper --with-demo
[[ "$RC" == 0 ]] || fail "$NAME: exit $RC, expected 0"
[[ "$(grep -c '^exposure$' "$TMPD/mock/ran.log")" == 2 ]] || fail "$NAME: exposure should have run twice"
expect_state steps exposure "done"
expect_state answers profile server-domain
finish_scenario "$NAME"

# ---- 3. resumed: Ctrl-C during a step, then run again -------------------------
NAME=resumed
new_scenario "$NAME"
MOCK_INTERRUPT_AT=narration \
run_installer '3\n5\nsam@example.com\nPlenty-of-tea-42\nPlenty-of-tea-42\n1\n2\ny\n' "$FIX_CPU" ""
[[ "$RC" == 130 ]] || fail "$NAME: first run exit $RC, expected 130"
expect_state steps deps "done"
expect_state steps ai "done"
[[ -z "$(state_value steps narration)" ]] || fail "$NAME: narration must not be marked after the interruption"
grep -q '"last_step": "narration"' "$APP/install.state.json" || fail "$NAME: last_step should be narration"
MOCK_INTERRUPT_AT=narration \
run_installer 'Plenty-of-tea-42\nPlenty-of-tea-42\n\n' "$FIX_CPU" ""
[[ "$RC" == 0 ]] || fail "$NAME: second run exit $RC, expected 0"
[[ "$(grep -c '^deps$' "$TMPD/mock/ran.log")" == 1 ]] || fail "$NAME: deps ran again after resume"
[[ "$(grep -c '^ai$' "$TMPD/mock/ran.log")" == 1 ]] || fail "$NAME: ai ran again after resume"
[[ "$(grep -c '^narration$' "$TMPD/mock/ran.log")" == 2 ]] || fail "$NAME: narration should run once per run"
for s in deps ai narration services admin verify; do expect_state steps "$s" "done"; done
[[ -z "$(state_value steps demo)" ]] || fail "$NAME: demo was declined but has a status"
finish_scenario "$NAME"

# ---- 4. aborted: a step keeps failing and the user stops ----------------------
NAME=aborted
new_scenario "$NAME"
echo 'Plenty-of-tea-42' > "$TMPD/admin-password.txt"
MOCK_FAIL_ALWAYS="deps:network:could not reach download.docker.com (timed out after 30 s)" \
run_installer '\nr\na\n' "$FIX_CPU" \
  "--exposure=local --ai=openrouter --admin-email=sam@example.com --admin-password-file=~/admin-password.txt --narration=piper --no-demo" \
  --exposure=local --ai=openrouter --admin-email=sam@example.com \
  --admin-password-file="$TMPD/admin-password.txt" --narration=piper --no-demo
[[ "$RC" == 3 ]] || fail "$NAME: exit $RC, expected 3"
expect_state steps deps failed
[[ -z "$(state_value steps ai)" ]] || fail "$NAME: ai must not run after an abort"
finish_scenario "$NAME"

echo
if (( failures )); then
  echo "installer transcripts: $failures failure(s)"
  exit 1
fi
echo "installer transcripts: all passed"
