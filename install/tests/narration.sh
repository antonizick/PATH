#!/usr/bin/env bash
# Narration step tests (Phase 08): the real step functions with a fake Python helper,
# so nothing is downloaded and no provider is called. The real helper is proved in
# backend/tests/test_narration.py and the Incus matrix.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
failures=0; count=0
fail() { echo "  FAIL  $*"; failures=$((failures + 1)); }

# shellcheck source=install/lib/ui.sh
source "$ROOT/install/lib/ui.sh" 2>/dev/null || true
say()  { printf '%s\n' "$*"; }
warn() { printf '! %s\n' "$*"; }
declare -A ANSWERS=() VERSIONS=()
# shellcheck source=install/lib/steps.sh
source "$ROOT/install/lib/steps.sh"

APP_DIR="$WORK/app"; mkdir -p "$APP_DIR/backend/.venv/bin" "$APP_DIR/backend/app"
FAKE="$WORK/fake-python"
cat > "$FAKE" <<'PY'
#!/usr/bin/env bash
# args: -W ignore -m app.narration_setup <cmd> [engine|--env-file F]   ($5 = cmd)
cmd="$5"
case "$cmd" in
  voice) [[ "${FAKE_VOICE_FAIL:-}" ]] && { echo "FAIL ${FAKE_VOICE_FAIL}"; exit 1; }; echo "OK piper en_GB-cori-medium 1.6s" ;;
  write) cd "$REAL_BACKEND" && exec "$REAL_BACKEND/.venv/bin/python" -W ignore -m app.narration_setup "${@:5}" ;;
  premium) [[ "${AIVU_NARRATION_KEY:-}" == bad ]] && { echo "FAIL provider-auth|the key was refused (HTTP 401)"; exit 1; }
           [[ "$6" == openrouter ]] && echo "PICK openrouter hexgrad/kokoro-82m af_heart" || echo "PICK elevenlabs eleven_flash_v2_5 abc123"
           echo "OK $6" ;;
esac
PY
chmod +x "$FAKE"; export AIVU_NARRATION_PY="$FAKE" REAL_BACKEND="$ROOT/backend"
ENVF="$APP_DIR/.env"
run_step() { FAIL=""; FAIL_DETAIL=""; rm -f "$ENVF"; step_narration_do >"$WORK/out" 2>&1; }  # a fresh .env each time
expect() { count=$((count + 1)); grep -q -- "$1" "$ENVF" || fail "$2 (wanted '$1' in $(basename "$ENVF"))"; }
refuse() { count=$((count + 1)); ! grep -q -- "$1" "$ENVF" || fail "$2 (found '$1')"; }

# Piper on a desktop: voice set, downloads allowed, premium off
ANSWERS=([narration]=piper [profile]=local); unset AIVU_NARRATION_KEY OPENROUTER_API_KEY ELEVENLABS_API_KEY
run_step || fail "piper step should succeed"
expect "^PIPER_VOICE=en_GB-cori-medium" "voice recorded"; expect "^PIPER_AUTO_DOWNLOAD=true" "local profile may fetch on first use"
expect "^SPEECH_PROVIDER=piper" "provider piper"
count=$((count + 1)); [[ "$(stat -c %a "$ENVF")" == 600 ]] || fail ".env must be 0600"
count=$((count + 1)); step_narration_check || fail "check passes right after a successful step"

# a server fetches nothing at run time
ANSWERS=([narration]=piper [profile]=server-domain); run_step || fail "server piper"
expect "^PIPER_AUTO_DOWNLOAD=false" "server profiles turn auto-download off"

# premium chosen but no key: still succeeds, premium stays off, says so
ANSWERS=([narration]=openrouter [profile]=local); run_step || fail "premium without a key must still succeed"
expect "^SPEECH_PROVIDER=piper" "premium stays off without a key"; refuse "_API_KEY" "no key line"
count=$((count + 1)); grep -q 'stays off' "$WORK/out" || fail "says that the premium voice stays off"
count=$((count + 1)); step_narration_check && fail "premium was asked for but is off: the step is retried when a key is at hand"
ANSWERS=([narration]=piper [profile]=local); count=$((count + 1)); step_narration_check || fail "Piper is satisfied by what is in .env"

# premium with a proved key: provider, pick and key recorded (key 0600 only, never printed)
ANSWERS=([narration]=openrouter [profile]=local); export AIVU_NARRATION_KEY="sk-or-v1-fakefakefakefake"
run_step || fail "openrouter with a key"
expect "^SPEECH_PROVIDER=openrouter" "premium on"; expect "^SPEECH_MODEL_OPENROUTER=hexgrad/kokoro-82m" "model pick"
expect "^SPEECH_VOICE_OPENROUTER=af_heart" "voice pick"; expect "^OPENROUTER_API_KEY=$AIVU_NARRATION_KEY" "key for .env"
count=$((count + 1)); ! grep -q "$AIVU_NARRATION_KEY" "$WORK/out" || fail "the key must never be printed"
ANSWERS=([narration]=elevenlabs [profile]=local); run_step || fail "elevenlabs with a key"
expect "^SPEECH_PROVIDER=elevenlabs" "elevenlabs on"; expect "^ELEVENLABS_API_KEY=" "key recorded"

# the ai step's lines in .env are kept, and a re-run changes only the narration keys
printf 'OPENAI_COMPAT_PRESET=openrouter\nMODEL_PROFESSOR=x/y\n' > "$ENVF"; ANSWERS=([narration]=piper [profile]=local); step_narration_do >/dev/null 2>&1
count=$((count + 1)); grep -q '^MODEL_PROFESSOR=x/y' "$ENVF" && grep -q '^PIPER_VOICE=' "$ENVF" || fail ".env is merged, not replaced"
count=$((count + 1)); step_narration_do >/dev/null 2>&1; [[ "$(grep -c '^PIPER_VOICE=' "$ENVF")" == 1 ]] || fail "a re-run must not repeat lines"

# a refused key fails the step with the provider-auth key and no settings written
ANSWERS=([narration]=elevenlabs [profile]=local); export AIVU_NARRATION_KEY=bad; run_step && fail "a refused key must fail the step"
count=$((count + 1)); [[ "$FAIL" == provider-auth ]] || fail "failure key should be provider-auth (got '$FAIL')"
count=$((count + 1)); [[ ! -e "$ENVF" ]] || fail "nothing written after a failed step"

# a voice that cannot be fetched or verified fails with the helper's key and detail
unset AIVU_NARRATION_KEY; ANSWERS=([narration]=piper [profile]=local)
FAKE_VOICE_FAIL="network|could not download" run_step && fail "voice failure must fail the step"
count=$((count + 1)); [[ "$FAIL" == network && "$FAIL_DETAIL" == "could not download" ]] || fail "FAIL/FAIL_DETAIL from the helper (got '$FAIL' '$FAIL_DETAIL')"

# every key the helper can raise is in the installer's failure table
count=$((count + 1))
for key in $(grep -oE '_fail\("[a-z-]+"' "$ROOT/backend/app/narration_setup.py" | sed 's/_fail("//; s/"//' | sort -u) provider-auth; do
  grep -q "^| \`$key\` |" "$ROOT/install/FAILURES.md" || fail "failure key '$key' is not in install/FAILURES.md"
done

echo
if (( failures )); then echo "narration step: $failures failure(s) of $count"; exit 1; fi
echo "narration step: all $count checks passed"
