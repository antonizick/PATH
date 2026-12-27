#!/usr/bin/env bash
# Table-driven flag tests for install.sh (Phase 05).
#   1. every combination of the answer flags parses under --yes;
#   2. bad flags are refused with exit 2;
#   3. whole-installer behaviours: --dry-run writes nothing, --yes never
#      prompts, --steps=deps works without an admin email (Phase 06 uses
#      it), a step reporting "not built" is skipped and retried on resume.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
failures=0; count=0
fail() { echo "  FAIL  $*"; failures=$((failures + 1)); }

# shellcheck source=install/lib/flags.sh
source "$ROOT/install/lib/flags.sh"

WORK="$(mktemp -d)"; chmod 755 "$WORK"  # server answers need a folder the service user could read (ADR-0046)
trap 'rm -rf "$WORK"' EXIT
echo 'Plenty-of-tea-42' > "$WORK/pw"

# ---- 1. every combination parses -------------------------------------------------
for exposure in "" --exposure=local --exposure=ip --exposure=domain:path.example.com; do
  for ai in "" --ai=local --ai=ollama --ai=openrouter --ai=bedrock --ai=openai --ai=openai-compatible --ai=none --ai=later; do
    for narration in "" --narration=piper --narration=openrouter --narration=elevenlabs; do
      for demo in "" --with-demo --no-demo; do
        for extra in "" --skip-models "--port-base=8210 --admin-email=a@example.com --admin-password-file=$WORK/pw"; do
          # shellcheck disable=SC2086  # word splitting of the optional flags is the point
          set -- --yes $exposure $ai $narration $demo $extra
          count=$((count + 1))
          if ! parse_flags "$@" 2>"$WORK/err"; then
            fail "rejected: $* ($(head -1 "$WORK/err"))"
            continue
          fi
          (( OPT_YES == 1 )) || fail "--yes not set for: $*"
          case "$ai" in
            --ai=ollama) [[ "$OPT_AI" == local ]] || fail "$ai → '$OPT_AI'" ;;
            --ai=openai-compatible) [[ "$OPT_AI" == openai ]] || fail "$ai → '$OPT_AI'" ;;
            --ai=later) [[ "$OPT_AI" == none ]] || fail "$ai → '$OPT_AI'" ;;
          esac
          [[ "$exposure" != *domain* || "$OPT_DOMAIN" == path.example.com ]] || fail "domain not parsed: $*"
        done
      done
    done
  done
done
echo "  ok    $count flag combinations parse under --yes"

# ---- 2. refused flags --------------------------------------------------------------
bad_cases=(
  "--exposure=public"
  "--exposure=domain:"
  "--exposure=domain:not_a_domain"
  "--ai=gpt"
  "--narration=xtts"
  "--admin-email=nobody"
  "--admin-password-file=$WORK/does-not-exist"
  "--with-demo --no-demo"
  "--port-base=80"
  "--port-base=abc"
  "--steps=deps,coffee"
  "--steps="
  "--app-dir="
  "--frobnicate"
)
for c in "${bad_cases[@]}"; do
  count=$((count + 1))
  # shellcheck disable=SC2086
  if parse_flags $c 2>/dev/null; then fail "accepted bad flags: $c"; fi
done
echo "  ok    ${#bad_cases[@]} bad flag sets refused"

# ---- 3. whole installer ----------------------------------------------------------
# The deps step is real (Phase 06); tests must never install anything, so it
# runs a stand-in for deps.sh. FAKE_DEPS_FAIL=key|detail makes the stand-in fail.
cat > "$WORK/fake-deps.sh" <<'FAKE'
#!/usr/bin/env bash
case "$1" in
  check) [[ -e "$AIVU_APP_DIR/.fake-deps" ]]; exit ;;
  all)
    echo "(fake deps.sh: nothing installed)"
    if [[ -n "${FAKE_DEPS_FAIL:-}" ]]; then
      echo "FAIL $FAKE_DEPS_FAIL" >> "$AIVU_DEPS_RESULT"; exit 12
    fi
    mkdir -p "$AIVU_APP_DIR"; touch "$AIVU_APP_DIR/.fake-deps"
    echo "VERSION python|3.12.0" >> "$AIVU_DEPS_RESULT"
    echo "VERSION node|v22.0.0" >> "$AIVU_DEPS_RESULT" ;;
esac
FAKE
export AIVU_DEPS_SCRIPT="$WORK/fake-deps.sh"
# services, exposure and admin are real too (Phase 09) and start services,
# write units and touch Docker: the tests use the real step library with
# stand-ins for those three, so nothing on this machine changes.
cat > "$WORK/steps-fake.sh" <<FAKE
# shellcheck shell=bash
source "$ROOT/install/lib/steps.sh"
step_services_check() { [[ -e "\$APP_DIR/.fake-services" ]]; }
step_services_do() { echo "(fake services step)"; touch "\$APP_DIR/.fake-services"; }
step_exposure_check() { [[ -e "\$APP_DIR/.fake-exposure" ]]; }
step_exposure_do() { echo "(fake exposure step)"; touch "\$APP_DIR/.fake-exposure"; }
step_admin_check() { [[ -e "\$APP_DIR/.fake-admin" ]]; }
step_admin_do() { [[ -n "\$ADMIN_PASSWORD" ]] && touch "\$APP_DIR/.fake-admin"; }
# The demo step (Phase 11) stands in for "a step not available in this version" once
# (rc 4: skipped, not failed), then succeeds, so resume-and-retry stays covered.
step_demo_check() { [[ -e "\$APP_DIR/.fake-demo" ]]; }
step_demo_do() {
  if [[ -e "\$APP_DIR/.fake-demo-seen" ]]; then echo "(fake demo step)"; touch "\$APP_DIR/.fake-demo"
  else touch "\$APP_DIR/.fake-demo-seen"; return 4; fi
}
FAKE
export AIVU_STEP_LIB="$WORK/steps-fake.sh"
# the narration step's Python helper: say the voice spoke, download and call nothing (Phase 08)
cat > "$WORK/fake-narration-py" <<'NARR'
#!/usr/bin/env bash
# -W ignore -m app.narration_setup <cmd> ...: "write" records a voice line like the real helper would
if [[ "$5" == write ]]; then cat >/dev/null; printf 'PIPER_VOICE=en_GB-cori-medium\nSPEECH_PROVIDER=piper\n' >> "${@: -1}"; echo "OK wrote"; else echo "OK piper en_GB-cori-medium 1.6s"; fi
NARR
chmod +x "$WORK/fake-narration-py"
export AIVU_NARRATION_PY="$WORK/fake-narration-py"
# the verify step runs the whole suite against a live install (Phase 10): a stand-in says it passed
printf '#!/usr/bin/env bash\necho "  ✓  1 Postgres accepts a connection: (stand-in)"\necho "20 passed, 0 failed, 0 skipped"\n' > "$WORK/fake-verify.sh"
export AIVU_VERIFY_SCRIPT="$WORK/fake-verify.sh"
run() {  # app-dir args... ; sets RC and OUT (stdin closed: any prompt would fail)
  local app="$1"; shift
  RC=0
  OUT="$(env -u DISPLAY -u WAYLAND_DISPLAY NO_COLOR=1 \
    AIVU_PREFLIGHT_FIXTURE="$ROOT/backend/fixtures/preflight/ubuntu-24.04" AIVU_FAKE_IP=203.0.113.10 \
    bash "$ROOT/install.sh" --app-dir="$app" "$@" </dev/null 2>&1)" || RC=$?
}
check() {  # description condition...
  local d="$1"; shift
  count=$((count + 1))
  if "$@"; then echo "  ok    $d"; else fail "$d (exit $RC)"; printf '%s\n' "$OUT" | tail -8 | sed 's/^/        /'; fi
}

run "$WORK/a" --frobnicate
check "unknown flag exits 2" test "$RC" = 2
run "$WORK/a" --help
check "--help exits 0 and shows the flags" bash -c '[[ $0 == 0 && $1 == *--port-base* ]]' "$RC" "$OUT"
# --uninstall hands over to ./manage.sh uninstall in the app folder (Phase 12); a stand-in records the call.
mkdir -p "$WORK/u"; printf '#!/bin/sh\necho "manage.sh $*"\n' > "$WORK/u/manage.sh"; chmod +x "$WORK/u/manage.sh"
run "$WORK/u" --uninstall
check "--uninstall runs manage.sh uninstall (no --yes, no --confirm: it will ask)" bash -c '[[ $0 == 0 && $1 == *"manage.sh uninstall"* && $1 != *--yes* && $1 != *--confirm* ]]' "$RC" "$OUT"
run "$WORK/u" --uninstall --yes --confirm=DELETE
check "--uninstall --yes --confirm=DELETE passes both on" bash -c '[[ $1 == *"manage.sh uninstall --yes --confirm=DELETE"* ]]' "$RC" "$OUT"
run "$WORK/u" --uninstall --confirm=delete
check "--confirm takes only the exact word DELETE" bash -c '[[ $0 == 2 && $1 == *"DELETE"* ]]' "$RC" "$OUT"
run "$WORK/a" --yes
check "--yes without --admin-email is refused (exit 2) before anything runs" \
  bash -c '[[ $0 == 2 && $1 == *"--admin-email"* && ! -e $2 ]]' "$RC" "$OUT" "$WORK/a/install.state.json"
run "$WORK/b" --yes --dry-run --admin-email=a@example.com
check "--dry-run --yes exits 0 and writes no state" bash -c '[[ $0 == 0 && ! -e $1 ]]' "$RC" "$WORK/b/install.state.json"
run "$WORK/c" --yes --exposure=local --ai=none --steps=deps
check "--steps=deps --yes needs no admin email and runs only deps" \
  bash -c '[[ $0 == 0 && $1 == *"1. Install system packages"* && $1 != *"2. "* ]]' "$RC" "$OUT"
run "$WORK/d" --yes --admin-email=a@example.com
check "deps, ai, services and admin run; a step reporting 'not built' (demo stand-in) is skipped, not failed" \
  bash -c '[[ $0 == 0 && $1 == *"not built yet in this version"* && $1 == *"Install system packages and PATH"* ]]' "$RC" "$OUT"
check "the deps step records the tool versions deps.sh reports in the state file" \
  bash -c 'grep -q "\"python\": \"3.12.0\"" "$0" && grep -q "\"node\": \"v22.0.0\"" "$0"' "$WORK/d/install.state.json"
check "no password is ever saved; the generated one is shown once" \
  bash -c '[[ $0 == *"(generated; shown only now"* ]] && ! grep -qi password "$1"' "$OUT" "$WORK/d/install.state.json"
check "state file is mode 600" bash -c '[[ $(stat -c %a "$0") == 600 ]]' "$WORK/d/install.state.json"
run "$WORK/d" --yes --admin-email=a@example.com
check "re-run resumes and retries the skipped step (demo stand-in), which now runs" \
  bash -c '[[ $0 == 0 && $1 == *"Found an install that is not finished yet"* && $1 == *"skipped: 1 (tried again now)"* && $1 == *"(fake demo step)"* ]]' "$RC" "$OUT"
run "$WORK/d" --yes --reconfigure --exposure=ip --admin-email=a@example.com
check "--reconfigure takes new answers (ip → server-ip profile with the exposure step)" \
  bash -c '[[ $0 == 0 && $1 == *"server-ip"* && $1 == *"Serve PATH over HTTPS"* ]]' "$RC" "$OUT"

FAKE_DEPS_FAIL="package|apt-get could not install: ffmpeg" run "$WORK/e" --yes --exposure=local --ai=none --steps=deps
check "a failing deps.sh shows its detail and the taxonomy's Why and Fix, then stops without input" \
  bash -c '[[ $0 == 3 && $1 == *"apt-get could not install: ffmpeg"* && $1 == *"Install the package named above"* ]]' "$RC" "$OUT"
unset FAKE_DEPS_FAIL

echo
if (( failures )); then echo "installer flags: $failures failure(s) of $count"; exit 1; fi
echo "installer flags: all $count checks passed"
