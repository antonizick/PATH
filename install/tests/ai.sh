#!/usr/bin/env bash
# Tests for the installer's `ai` step (Phase 07). Nothing is installed, pulled or
# sent anywhere: curl, ollama and systemctl are stand-ins on PATH, and the
# backend helper is a recording stand-in (the helper itself is tested by
# backend/tests/test_installer_ai.py).
#   1. tier selection from the hardware, including the RAM downgrade
#   2. local: reuse a running Ollama / pull / --skip-models / loopback pin
#   3. hosted: the key never reaches a command line, picks, failures map to FAILURES.md
# shellcheck disable=SC2034  # RC is read by the checks
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
failures=0; count=0
fail() { echo "  FAIL  $*"; failures=$((failures + 1)); }
check() { count=$((count + 1)); local d="$1"; shift; if "$@"; then echo "  ok    $d"; else fail "$d"; [[ -z "${OUT:-}" ]] || printf '%s\n' "$OUT" | tail -12 | sed 's/^/        /'; fi; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
BIN="$WORK/bin"; mkdir -p "$BIN"

cat > "$BIN/curl" <<'F'
#!/usr/bin/env bash
[[ -e "$WORK/ollama-down" ]] && exit 7
exit 0
F
cat > "$BIN/ollama" <<'F'
#!/usr/bin/env bash
echo "ollama $*" >> "$WORK/ollama.log"
case "$1" in
  list) printf 'NAME ID SIZE MODIFIED\n'; [[ -f "$WORK/have" ]] && sed 's/$/ abc 1GB now/' "$WORK/have" || true ;;
  pull) echo "pulling $2" ;;
esac
F
cat > "$BIN/systemctl" <<'F'
#!/usr/bin/env bash
exit 1
F
cat > "$WORK/helper.sh" <<'F'
#!/usr/bin/env bash
echo "helper $*" >> "$WORK/helper.log"
[[ -n "${FAKE_FAIL_ON:-}" && "$1" == "$FAKE_FAIL_ON" ]] && { echo "FAIL ${FAKE_FAIL:-provider-auth|The provider rejected the key (HTTP 401)}"; exit 1; }
case "$1" in
  validate-compat) echo "OK fine" ;;
  models)
    printf 'PICK\tbest-value\tvendor/cheap\tprovisional\nPICK\tbest-quality\tvendor/fancy\tprovisional\nSUGGESTED\tvendor/cheap\n'
    printf 'MODEL\tvendor/cheap\t0.25\t1.25\t200000\tBest value\tper lesson written ~$0.004\n'
    printf 'MODEL\tvendor/fancy\t3\t15\t200000\tBest quality\t-\nMODEL\tother/mid\t1\t2\t64000\t-\t-\n' ;;
  embed-check) echo "OK 384 dimensions" ;;
  write) cat > "$WORK/written.json"; echo "AIVU_AI_KEY_SET=${AIVU_AI_KEY:+yes}" >> "$WORK/helper.log"; echo "ENV x"; echo "DB deferred (test)" ;;
  cross-check) echo "OK every lane resolves to a present model" ;;
  iam-policy) echo '{"polly:SynthesizeSpeech": 1}' ;;
  aws-credentials) echo "AWS_* environment variables" ;;
  bedrock-defaults) printf 'professor\tus.anthropic.p\nfast\tus.anthropic.f\nembed\tamazon.titan\n' ;;
  validate-bedrock) echo "CREDENTIALS env"; echo "OK converse"; echo "OK embedding" ;;
esac
F
chmod +x "$BIN"/* "$WORK/helper.sh"

# scenario NAME INPUT BODY... : runs BODY in a fresh shell with the libs sourced; sets RC and OUT
scenario() {
  local name="$1" input="$2"; shift 2
  local dir="$WORK/$name"; mkdir -p "$dir/app"
  : > "$WORK/helper.log"; : > "$WORK/ollama.log"; rm -f "$WORK/written.json"
  RC=0
  OUT="$(printf '%b' "$input" | env -i PATH="$BIN:$PATH" HOME="$dir" NO_COLOR=1 WORK="$WORK" ROOT="$ROOT" APP="$dir/app" \
    AIVU_AI_HELPER="$WORK/helper.sh" AIVU_OLLAMA_DROPIN_DIR="$dir/dropin" AIVU_FAKE_DISK_FILE="$WORK/disk" \
    ${EXTRA_ENV:-} bash -c '
      set -uo pipefail
      source "$ROOT/install/lib/ui.sh"; source "$ROOT/install/lib/state.sh"; source "$ROOT/install/lib/machine.sh"
      source "$ROOT/install/lib/questions.sh"; source "$ROOT/install/lib/runner.sh"; source "$ROOT/install/lib/ai.sh"
      APP_DIR="$APP"; OPT_YES=${OPT_YES:-0}
      '"$*"'
    ' 2>&1)" || RC=$?
}
echo 41943040 > "$WORK/disk"

# ---- 1. tiers ----------------------------------------------------------------------
tiers='M_GPU_DRIVER=true; M_GPU_HW=true; M_VRAM_MB=8192; M_RAM_KB=32000000; tier_lookup; tier_fit; echo "tier=$TIER_ID prof=$AI_PROF fast=$AI_FAST embed=$AI_EMBED note=[$AI_TIER_NOTE]"'
scenario t1 "" "$tiers"
check "8 GB GPU → the measured set (qwen3:8b / qwen3:4b-instruct / nomic-embed-text)" \
  bash -c '[[ $1 == *"tier=8gb prof=qwen3:8b fast=qwen3:4b-instruct embed=nomic-embed-text note=[]"* ]]' _ "$OUT"
scenario t2 "" "${tiers/M_VRAM_MB=8192/M_VRAM_MB=24576}"
check "24 GB GPU → qwen3.6:27b Professor" bash -c '[[ $1 == *"tier=24gb prof=qwen3.6:27b"* ]]' _ "$OUT"
scenario t3 "" "${tiers/M_GPU_DRIVER=true/M_GPU_DRIVER=false}"
check "GPU without a working driver → CPU tier" bash -c '[[ $1 == *"tier=cpu prof=qwen3:4b-instruct"* ]]' _ "$OUT"
scenario t4 "" "${tiers/M_RAM_KB=32000000/M_RAM_KB=4000000}"
check "too little memory steps down and says so" \
  bash -c '[[ $1 == *"tier=cpu"* && $1 == *"too little for the 8gb model set; using cpu instead"* ]]' _ "$OUT"
scenario t5 "" "${tiers/M_VRAM_MB=8192/M_VRAM_MB=12288}"
check "12 GB GPU → qwen3:14b" bash -c '[[ $1 == *"tier=12gb prof=qwen3:14b"* ]]' _ "$OUT"

# ---- 2. local ----------------------------------------------------------------------
hw='M_GPU_DRIVER=true; M_GPU_HW=true; M_VRAM_MB=8192; M_RAM_KB=32000000; M_OS_ID=ubuntu'
local_run='declare -p ANSWERS >/dev/null; ANSWERS[ai]=local; ANSWERS[skip_models]=${SKIP:-0}; ANSWERS[profile]=${PROFILE:-local}; FAIL=; FAIL_DETAIL=; step_ai_do; rc=$?; echo "rc=$rc  FAIL=$FAIL  DETAIL=$FAIL_DETAIL"'
rm -f "$WORK/ollama-down"
SKIP=0 EXTRA_ENV="SKIP=0" scenario l1 "" "$hw; $local_run"
check "local: a running Ollama is reused, the three tier models are pulled" \
  bash -c '[[ $1 == *"already running"* && $1 == *"rc=0"* ]] && grep -q "pull qwen3:8b$" "$2" && grep -q "pull qwen3:4b-instruct$" "$2" && grep -q "pull nomic-embed-text$" "$2"' _ "$OUT" "$WORK/ollama.log"
check "local: provider and models written for all three lanes" \
  bash -c 'w=$(cat "$1"); [[ $w == *"\"provider_professor\":\"ollama\""* && $w == *"\"model_professor\":\"qwen3:8b\""* && $w == *"\"model_embed\":\"nomic-embed-text\""* ]]' _ "$WORK/written.json"
check "local profile: Ollama's bind is never touched" bash -c '[[ ! -e "$1/dropin" ]]' _ "$WORK/l1"
printf 'qwen3:8b\nqwen3:4b-instruct:latest\nnomic-embed-text\n' > "$WORK/have"
scenario l2 "" "$hw; $local_run"
check "local: models already present are not pulled again" bash -c '! grep -q "^ollama pull" "$1"' _ "$WORK/ollama.log"
rm -f "$WORK/have"
EXTRA_ENV="SKIP=1" scenario l3 "" "$hw; $local_run"
check "--skip-models: nothing is pulled, the config is still written, the message says what to run" \
  bash -c '! grep -q "^ollama pull" "$2" && [[ -s "$3" && $1 == *"not downloaded (--skip-models)"* && $1 == *"ollama pull qwen3:8b"* && $1 == *"rc=0"* ]]' _ "$OUT" "$WORK/ollama.log" "$WORK/written.json"
EXTRA_ENV="SKIP=1 PROFILE=server-domain" scenario l4 "" "$hw; $local_run"
check "server profile: loopback drop-in is printed, then written (S-4)" \
  bash -c '[[ $1 == *"Writing "* && $1 == *"OLLAMA_HOST=127.0.0.1:11434"* ]] && grep -q "OLLAMA_HOST=127.0.0.1:11434" "$2/dropin/aivu-loopback.conf"' _ "$OUT" "$WORK/l4"
echo 100000 > "$WORK/disk"
scenario l5 "" "$hw; $local_run"
check "not enough disk → FAIL=disk with the numbers" bash -c '[[ $1 == *"FAIL=disk"* ]]' _ "$OUT"
echo 41943040 > "$WORK/disk"
scenario l6 "n\n" "M_GPU_HW=true; M_GPU_DRIVER=false; M_VRAM_MB=0; M_RAM_KB=32000000; M_OS_ID=ubuntu; $local_run"
check "GPU without a driver: loud warning, declining stops with FAIL=gpu-driver" \
  bash -c '[[ $1 == *"driver is not working"* && $1 == *"FAIL=gpu-driver"* ]]' _ "$OUT"

# ---- 3. hosted ---------------------------------------------------------------------
hosted='ANSWERS[ai]=openrouter; ANSWERS[skip_models]=0; ANSWERS[profile]=local; FAIL=; FAIL_DETAIL=; step_ai_do; rc=$?; echo "rc=$rc  FAIL=$FAIL  DETAIL=$FAIL_DETAIL"'
EXTRA_ENV="AIVU_AI_KEY=sk-or-v1-TESTKEY123456789 OPT_YES=1" scenario h1 "" "$hosted"
check "openrouter --yes: Best value taken for both lanes, key validated, embedder prepared, config written" \
  bash -c '[[ $1 == *"rc=0"* ]] && w=$(cat "$2") && [[ $w == *"\"openai_compat_model_professor\":\"vendor/cheap\""* && $w == *"\"provider_embed\":\"fastembed\""* && $w == *"\"openai_compat_preset\":\"openrouter\""* ]] && grep -q "embed-check --provider fastembed" "$3"' _ "$OUT" "$WORK/written.json" "$WORK/helper.log"
check "the key travels by environment name, never in a command line or the settings JSON" \
  bash -c '! grep -q "TESTKEY" "$1" "$2" && grep -q "@env:AIVU_AI_KEY" "$2" && grep -q "AIVU_AI_KEY_SET=yes" "$1"' _ "$WORK/helper.log" "$WORK/written.json"
check "provisional picks say so" bash -c '[[ $1 == *"(provisional pick)"* && $1 == *"about per lesson written ~\$0.004"* ]]' _ "$OUT"
EXTRA_ENV="AIVU_AI_KEY=k" scenario h2 "2\n3\nmid\n1\n" "$hosted"
check "interactive: Best quality for Professor, searchable list for the fast lane" \
  bash -c 'w=$(cat "$2"); [[ $w == *"\"openai_compat_model_professor\":\"vendor/fancy\""* && $w == *"\"openai_compat_model_fast\":\"other/mid\""* ]]' _ "$OUT" "$WORK/written.json"
EXTRA_ENV="AIVU_AI_KEY=bad OPT_YES=1 FAKE_FAIL_ON=validate-compat" scenario h3 "" "$hosted"
check "a rejected key → FAIL=provider-auth and no config written" \
  bash -c '[[ $1 == *"FAIL=provider-auth"* && ! -e "$2" ]]' _ "$OUT" "$WORK/written.json"
EXTRA_ENV="OPT_YES=1" scenario h4 "" "$hosted"
check "--yes with no key in the environment → FAIL=provider-auth, says what to set" \
  bash -c '[[ $1 == *"FAIL=provider-auth"* ]] && printf "%s" "$1" | grep -q AIVU_AI_KEY' _ "$OUT"
EXTRA_ENV="OPT_YES=1 AIVU_AI_BASE_URL=http://localhost:1234/v1" scenario h5 "" "${hosted/openrouter/openai}"
check "a custom address (LM Studio, vLLM) → preset custom, key optional" \
  bash -c 'w=$(cat "$2"); [[ $w == *"\"openai_compat_preset\":\"custom\""* && $w == *"\"openai_compat_base_url\":\"http://localhost:1234/v1\""* && $w != *api_key* ]]' _ "$OUT" "$WORK/written.json"
EXTRA_ENV="AIVU_AWS_ACCESS_KEY= OPT_YES=1" scenario b1 "" "${hosted/openrouter/bedrock}"
check "bedrock: policy printed with polly, credentials detected, converse + embedding validated, config written" \
  bash -c 'w=$(cat "$2"); [[ $1 == *"polly:SynthesizeSpeech"* && $1 == *"already available"* && $1 == *"rc=0"* && $w == *"\"provider_professor\":\"bedrock\""* && $w == *"\"bedrock_model_fast\":\"us.anthropic.f\""* ]]' _ "$OUT" "$WORK/written.json"
scenario n1 "" "${hosted/openrouter/none}"
check "decide later: nothing written, points to Admin → Model Router" \
  bash -c '[[ $1 == *"Admin → Model Router"* && $1 == *"rc=0"* && ! -e "$2" ]]' _ "$OUT" "$WORK/written.json"

echo
if (( failures )); then echo "install ai step: $failures failure(s) of $count"; exit 1; fi
echo "install ai step: all $count checks passed"
