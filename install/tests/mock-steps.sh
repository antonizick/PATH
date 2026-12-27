# shellcheck shell=bash
# Mocked step library for the installer tests (AIVU_STEP_LIB). Same steps,
# titles and order as install/lib/steps.sh; each step only prints what the
# real one will do. Nothing is installed.
#
#   AIVU_MOCK_DIR=DIR                 scratch dir (markers, ran.log)
#   MOCK_FAIL_ONCE=step:key:detail    that step fails the first time only
#   MOCK_FAIL_ALWAYS=step:key:detail  that step fails every time
#   MOCK_INTERRUPT_AT=step            Ctrl-C in the middle of that step, once
#   MOCK_EAT_STDIN=step               that step runs a program that reads all of stdin
#   AIVU_FAKE_DISK_FILE=FILE          free KB; steps "use" disk by lowering it

# shellcheck source=install/lib/steps.sh
source "$ROOT/install/lib/steps.sh"

declare -A MOCK_SAYS=(
  [deps]="Docker, ffmpeg, Node 22, uv and Python 3.12 present; app packages and the Piper voice installed"
  [ai]="provider set up as answered (local: models pulled for the detected tier; hosted: key checked with a real request)"
  [narration]="voice set up as answered and a two-second sample synthesised"
  [services]=".env written (0600), database started, frontend built, PATH set to start at boot"
  [exposure]="Caddy serving HTTPS on 443, firewall allowing only 22, 80 and 443"
  [admin]="administrator account created; registration stays closed"
  [demo]="demo course and its narrated slide deck loaded"
  [verify]="verification suite passed"
)
declare -A MOCK_DISK_KB=([deps]=1887436 [ai]=838861 [narration]=62915 [services]=419430 [demo]=31457)

_mock_spec_matches() {  # spec step -> 0 if spec targets step
  [[ -n "$1" && "${1%%:*}" == "$2" ]]
}

_mock_do() {
  local s="$1" spec marker
  echo "$s" >> "$AIVU_MOCK_DIR/ran.log"
  [[ "${MOCK_EAT_STDIN:-}" == "$s" ]] && cat > "$AIVU_MOCK_DIR/eaten.txt"
  if [[ "${MOCK_INTERRUPT_AT:-}" == "$s" && ! -e "$AIVU_MOCK_DIR/interrupted" ]]; then
    : > "$AIVU_MOCK_DIR/interrupted"
    say "  (mock) working… then Ctrl-C is pressed"
    kill -INT $$
  fi
  for spec in "${MOCK_FAIL_ALWAYS:-}" "${MOCK_FAIL_ONCE:-}"; do
    _mock_spec_matches "$spec" "$s" || continue
    marker="$AIVU_MOCK_DIR/failed-$s"
    if [[ "$spec" == "${MOCK_FAIL_ALWAYS:-}" || ! -e "$marker" ]]; then
      : > "$marker"
      spec="${spec#*:}"
      FAIL="${spec%%:*}"; FAIL_DETAIL="${spec#*:}"
      return 1
    fi
  done
  say "  (mock) ${MOCK_SAYS[$s]}"
  if [[ -n "${AIVU_FAKE_DISK_FILE:-}" && -n "${MOCK_DISK_KB[$s]:-}" ]]; then
    echo $(( $(cat "$AIVU_FAKE_DISK_FILE") - MOCK_DISK_KB[$s] )) > "$AIVU_FAKE_DISK_FILE"
  fi
  return 0
}

step_deps_do()      { _mock_do deps; }
step_ai_do()        { _mock_do ai; }
step_narration_do() { _mock_do narration; }
step_services_do()  { _mock_do services; }
step_exposure_do()  { _mock_do exposure; }
step_admin_do()     { _mock_do admin; }
step_demo_do()      { _mock_do demo; }
step_verify_do()    { _mock_do verify; }
# fresh machine: nothing is in place before its step runs (the real checks
# would look at this machine); afterwards it is
step_deps_check()      { return 1; }; step_ai_check()       { return 1; }
step_narration_check() { return 1; }; step_services_check() { return 1; }
step_exposure_check()  { return 1; }; step_admin_check()    { return 1; }
step_demo_check()      { return 1; }; step_verify_check()   { return 1; }
step_deps_verify()      { return 0; }; step_ai_verify()    { return 0; }
step_narration_verify() { return 0; }; step_services_verify() { return 0; }
step_exposure_verify()  { return 0; }; step_admin_verify() { return 0; }
step_demo_verify()      { return 0; }; step_verify_verify() { return 0; }
