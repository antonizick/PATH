# shellcheck shell=bash
# shellcheck disable=SC2034  # FAIL and FAIL_DETAIL are read by the runner (install/lib/runner.sh)
# The `ai` step (Phase 07): turn the Q2 answer into a box whose model router
# resolves to models that are present and answer. Bash asks and installs; the
# backend's own provider code validates (backend/scripts/installer_ai.py), so
# no HTTP is re-implemented here.
#
#   local       Ollama (reuse, or install), tier models for this hardware, pulled
#   openrouter  key checked with a real chat; Best value / Best quality / pick
#   openai      the same, for any OpenAI-compatible address
#   bedrock     region + credentials checked with a real converse and embedding
#   none        nothing configured; the app tells the admin where to choose
#
# Where the choice is written: .env always (the router's seed, ADR-0023) and
# the model_config row once a database is configured in .env. Keys are asked
# here, passed to the helper through the environment, and never put in
# install.state.json or on a command line (S3).
#
# Test hooks (never set in a real install): AIVU_AI_HELPER (replaces the
# helper command), AIVU_TIERS_FILE, AIVU_OLLAMA_DROPIN_DIR, AIVU_OLLAMA_URL.

AI_PROF=""; AI_FAST=""; AI_EMBED=""
OLLAMA_URL="${AIVU_OLLAMA_URL:-http://127.0.0.1:11434}"

# ---- the backend helper -------------------------------------------------------
ai_py() {  # helper args...  (stdout is the helper's record lines)
  if [[ -n "${AIVU_AI_HELPER:-}" ]]; then "$AIVU_AI_HELPER" "$@"; return; fi
  ( cd "$APP_DIR/backend" && AIVU_ENV_FILE="$APP_DIR/.env" .venv/bin/python -m scripts.installer_ai "$@" )
}

# ai_run_helper args...: run it, keep its output in AI_OUT; set FAIL from a "FAIL key|detail" line.
AI_OUT=""
ai_run_helper() {
  local rc=0 line
  AI_OUT="$(ai_py "$@" 2>&1)" || rc=$?
  line="$(printf '%s\n' "$AI_OUT" | grep -m1 '^FAIL ' || true)"
  if [[ -n "$line" ]]; then
    line="${line#FAIL }"; FAIL="${line%%|*}"; FAIL_DETAIL="${line#*|}"
    return 1
  fi
  if (( rc != 0 )); then
    FAIL=unknown; FAIL_DETAIL="the AI helper stopped with status $rc: $(printf '%s' "$AI_OUT" | tail -1)"
    return 1
  fi
  return 0
}

# ---- tiers (Phase 04's catalogue; Phase 07 picks one and sizes it) -------------
# Row fields as install/model-tiers.tsv: id min label dl professor fast embed ...
tier_row() {  # id -> the TSV row, empty if unknown
  awk -F'\t' -v id="$1" '$1 !~ /^#/ && $1 == id' "${AIVU_TIERS_FILE:-$TIERS_FILE}"
}
tier_models() {  # id -> sets AI_PROF AI_FAST AI_EMBED TIER_DOWNLOAD_GB
  local row id min label
  row="$(tier_row "$1")"
  IFS=$'\t' read -r id _ _ TIER_DOWNLOAD_GB AI_PROF AI_FAST AI_EMBED _ <<<"$row"
  [[ -n "$id" ]]
}
tier_below() {  # id -> the next tier down (empty for the bottom one)
  awk -F'\t' -v id="$1" '$1 !~ /^#/ && NF>3 { if ($1==id) { print prev; exit } prev=$1 }' "${AIVU_TIERS_FILE:-$TIERS_FILE}"
}
# Step down while the machine cannot hold the tier, and say so (spec §10.2 R1).
# GPU tiers keep the models in video memory (the tier was chosen by that), so
# they need 8 GB of system memory; the CPU tier runs from system memory, so it
# needs 1.5x its download.
AI_TIER_NOTE=""
tier_fit() {  # sets TIER_ID to a tier this machine can hold
  local need_kb lower
  AI_TIER_NOTE=""
  while true; do
    tier_models "$TIER_ID" || return 1
    if [[ "$TIER_ID" == cpu ]]; then
      need_kb="$(awk -v g="$TIER_DOWNLOAD_GB" 'BEGIN { printf "%d", g * 1.5 * 1024 * 1024 }')"
    else
      need_kb=$(( 8 * 1024 * 1024 ))
    fi
    (( ${M_RAM_KB:-0} == 0 || M_RAM_KB >= need_kb )) && return 0
    lower="$(tier_below "$TIER_ID")"
    if [[ -z "$lower" ]]; then
      AI_TIER_NOTE+="This machine has $(( M_RAM_KB / 1048576 )) GB of memory; the smallest model set may run very slowly or fail to load. "
      return 0
    fi
    AI_TIER_NOTE+="This machine has $(( M_RAM_KB / 1048576 )) GB of memory, too little for the ${TIER_ID} model set; using ${lower} instead. "
    TIER_ID="$lower"
  done
}

# ---- Ollama ----------------------------------------------------------------------
ollama_up() { curl -fsS --max-time 4 "$OLLAMA_URL/api/version" >/dev/null 2>&1; }

ollama_user_unit() {  # prints an active systemd --user unit that serves Ollama, if any
  systemctl --user list-units --type=service --state=active --no-legend 'ollama*' 2>/dev/null \
    | awk '{print $1}' | head -1
}

ollama_install() {  # official method per distro; prints what it does first (S8)
  case "$M_OS_ID" in
    arch|cachyos|endeavouros|manjaro)
      local pkg=ollama
      [[ "$M_GPU_DRIVER" == true ]] && pkg=ollama-cuda
      step_line "Installing Ollama ($pkg, from the Arch repositories)"
      sudo pacman -S --needed --noconfirm "$pkg" || return 1 ;;
    *)
      step_line "Installing Ollama with the official script from https://ollama.com/install.sh"
      note "It installs the program and an 'ollama' system service; it asks for sudo."
      local script
      script="$(mktemp)"
      curl -fsSL --max-time 120 https://ollama.com/install.sh -o "$script" || { rm -f "$script"; FAIL=network; FAIL_DETAIL="could not download the Ollama install script"; return 1; }
      sh "$script" || { rm -f "$script"; return 1; }
      rm -f "$script" ;;
  esac
}

# ADR-0020: on server profiles Ollama listens on loopback only, whatever it was before.
ollama_pin_loopback() {
  local dir="${AIVU_OLLAMA_DROPIN_DIR:-/etc/systemd/system/ollama.service.d}"
  local file="$dir/aivu-loopback.conf" want=$'[Service]\nEnvironment="OLLAMA_HOST=127.0.0.1:11434"'
  if [[ -f "$file" && "$(cat "$file")" == "$want" ]]; then ok "Ollama is already pinned to loopback ($file)"; return 0; fi
  step_line "Pinning Ollama to loopback (127.0.0.1:11434) so nobody else can reach its API"
  note "Writing $file:"; printf '%s\n' "$want" | sed 's/^/    /'
  if [[ -n "${AIVU_OLLAMA_DROPIN_DIR:-}" ]]; then
    mkdir -p "$dir"; printf '%s\n' "$want" > "$file"; return 0
  fi
  sudo mkdir -p "$dir" && printf '%s\n' "$want" | sudo tee "$file" >/dev/null || { FAIL=permission; FAIL_DETAIL="could not write $file"; return 1; }
  sudo systemctl daemon-reload && sudo systemctl restart ollama || { FAIL=unknown; FAIL_DETAIL="could not restart ollama after pinning it to loopback"; return 1; }
}

ollama_have() {  # model -> 0 if already pulled
  ollama list 2>/dev/null | awk -v m="$1" 'NR > 1 && ($1 == m || $1 == m ":latest") { f = 1 } END { exit !f }'
}

ai_local() {
  local gpu_warn=0
  tier_lookup
  if [[ "$M_GPU_HW" == true && "$M_GPU_DRIVER" != true ]]; then
    gpu_warn=1
    warn "An NVIDIA GPU is installed but its driver is not working."
    warn "Local models would run on the CPU: answers can take minutes."
    warn "Fix: install the NVIDIA driver and reboot (nvidia-smi should list the GPU), then run this installer again."
    if ! confirm "Continue with CPU-only models anyway?" N; then
      FAIL=gpu-driver; FAIL_DETAIL="NVIDIA GPU present but nvidia-smi cannot talk to a driver"; return 1
    fi
  fi
  tier_fit || { FAIL=unknown; FAIL_DETAIL="tier '$TIER_ID' is not in install/model-tiers.tsv"; return 1; }
  [[ -n "$AI_TIER_NOTE" ]] && warn "$AI_TIER_NOTE"
  (( gpu_warn )) && note "Model set: the CPU one."
  say "Models for this machine ($TIER_ID, about $TIER_DOWNLOAD_GB GB): $AI_PROF (teaching), $AI_FAST (quick tasks), $AI_EMBED (search)."

  # Ollama: reuse what runs, else install.
  local unit=""
  if ollama_up; then
    ok "Ollama is already running at $OLLAMA_URL; using it."
    unit="$(ollama_user_unit)"
  else
    if ! command -v ollama >/dev/null 2>&1; then
      ollama_install || { [[ -n "$FAIL" ]] || { FAIL=package; FAIL_DETAIL="the Ollama install failed"; }; return 1; }
    fi
    if [[ "${ANSWERS[profile]}" == local ]] && systemctl --user cat ollama.service >/dev/null 2>&1; then
      systemctl --user start ollama.service; unit="ollama.service"
    else
      sudo systemctl enable --now ollama >/dev/null 2>&1 || true
    fi
    local i
    for i in 1 2 3 4 5 6 7 8 9 10; do ollama_up && break; sleep 2; done
    ollama_up || { FAIL=unknown; FAIL_DETAIL="Ollama is installed but does not answer at $OLLAMA_URL"; return 1; }
  fi
  [[ "${ANSWERS[profile]}" == server-* ]] && { ollama_pin_loopback || return 1; }

  if [[ "${ANSWERS[skip_models]:-0}" == 1 ]]; then
    warn "Models are not downloaded (--skip-models). PATH will not answer until they are: ollama pull $AI_PROF $AI_FAST $AI_EMBED"
  else
    ai_pull_models || return 1
  fi
  ai_set provider_professor ollama; ai_set provider_fast ollama; ai_set provider_embed ollama
  ai_set model_professor "$AI_PROF"; ai_set model_fast "$AI_FAST"; ai_set model_embed "$AI_EMBED"
  [[ -n "$unit" && "${ANSWERS[profile]}" == local ]] && AI_OLLAMA_UNIT="$unit"
  return 0
}
AI_OLLAMA_UNIT=""

ai_pull_models() {
  local free_kb need_kb m
  free_kb="$(disk_avail_kb)"
  need_kb="$(awk -v g="$TIER_DOWNLOAD_GB" 'BEGIN { printf "%d", (g + 1) * 1024 * 1024 }')"
  if (( free_kb < need_kb )); then
    FAIL=disk; FAIL_DETAIL="the models need about $TIER_DOWNLOAD_GB GB and $(( free_kb / 1048576 )) GB is free"; return 1
  fi
  for m in "$AI_PROF" "$AI_FAST" "$AI_EMBED"; do
    if ollama_have "$m"; then ok "$m is already downloaded"; continue; fi
    step_line "Downloading $m"
    ollama pull "$m" || { FAIL=network; FAIL_DETAIL="ollama pull $m failed"; return 1; }
  done
}

# ---- settings collected for the helper -----------------------------------------
declare -A AI_SET=()
ai_set() { AI_SET["$1"]="$2"; }
ai_json() {  # AI_SET as one JSON object; a value "@env:NAME" passes a secret by name
  local k first=1 v
  printf '{'
  for k in "${!AI_SET[@]}"; do
    v="${AI_SET[$k]}"; v="${v//\\/\\\\}"; v="${v//\"/\\\"}"
    (( first )) || printf ','
    first=0; printf '"%s":"%s"' "$k" "$v"
  done
  printf '}'
}
ai_write() {
  local db=()
  grep -qs '^DATABASE_URL=.' "$APP_DIR/.env" && db=(--db)
  [[ -n "$AI_OLLAMA_UNIT" ]] && ai_env_extra PATH_OLLAMA_UNIT "$AI_OLLAMA_UNIT"
  AI_OUT="$(ai_json | ai_py write --env-file "$APP_DIR/.env" "${db[@]}" 2>&1)" || {
    FAIL=unknown; FAIL_DETAIL="could not write the AI settings: $(printf '%s' "$AI_OUT" | tail -1)"; return 1; }
  ok "AI settings written to $APP_DIR/.env"
  printf '%s\n' "$AI_OUT" | grep -q '^DB written' && ok "…and to the database (Admin → Model Router shows them)"
  printf '%s\n' "$AI_OUT" | grep -q '^DB deferred' && note "The database row is written once the database is up (the services step); .env carries the choice until then."
  return 0
}
ai_env_extra() {  # NAME value: a non-router .env line (PATH_OLLAMA_UNIT)
  local f="$APP_DIR/.env"
  touch "$f"; chmod 600 "$f"
  if grep -q "^$1=" "$f"; then sed -i "s|^$1=.*|$1=$2|" "$f"; else printf '%s=%s\n' "$1" "$2" >> "$f"; fi
}

# ---- hosted: OpenRouter and OpenAI-compatible ---------------------------------
AI_PRESET=""; AI_BASE_URL=""
ai_get_key() {  # sets AIVU_AI_KEY (exported), from the environment or a prompt
  if [[ -n "${AIVU_AI_KEY:-}" ]]; then say "Using the key from \$AIVU_AI_KEY."; export AIVU_AI_KEY; return 0; fi
  if [[ "$AI_PRESET" == openrouter && -n "${OPENROUTER_API_KEY:-}" ]]; then
    AIVU_AI_KEY="$OPENROUTER_API_KEY"; export AIVU_AI_KEY; say "Using the key from \$OPENROUTER_API_KEY."; return 0
  fi
  if (( ${OPT_YES:-0} )); then
    if [[ "$AI_PRESET" == custom ]]; then AIVU_AI_KEY=""; export AIVU_AI_KEY; return 0; fi
    FAIL=provider-auth; FAIL_DETAIL="--yes cannot ask for a key; set AIVU_AI_KEY (or OPENROUTER_API_KEY) in the environment"; return 1
  fi
  case "$AI_PRESET" in
    openrouter) say "Create a key at https://openrouter.ai/keys (set a spending limit on it)." ;;
    openai) say "Create a key at https://platform.openai.com/api-keys." ;;
    custom) say "A key is optional for a server on this machine (LM Studio, vLLM, llama.cpp); press Enter to leave it empty." ;;
  esac
  printf 'API key (typing is hidden): '; read_secret AIVU_AI_KEY
  export AIVU_AI_KEY
  if [[ -z "$AIVU_AI_KEY" && "$AI_PRESET" != custom ]]; then FAIL=provider-auth; FAIL_DETAIL="no key was entered"; return 1; fi
}

# price per 1M tokens, "-" = the provider does not say
ai_price_text() { [[ "$1" == "-" ]] && echo "price not listed" || echo "\$$1 in / \$$2 out per 1M tokens"; }

# ai_pick_model LANE: sets AI_PICKED (default: Best value)
AI_PICKED=""
ai_pick_model() {
  local lane="$1" listing line kind badge model note suggested="" best_q="" cho
  local -a ids=()
  listing="$(ai_py models "$lane" --provider openai_compat --preset "$AI_PRESET" --base-url "$AI_BASE_URL" 2>&1)" || {
    line="$(printf '%s' "$listing" | grep -m1 '^FAIL ' || true)"
    FAIL="$(printf '%s' "${line#FAIL }" | cut -d'|' -f1)"; FAIL="${FAIL:-network}"
    FAIL_DETAIL="could not list ${lane} models: ${line#*|}"; return 1; }
  declare -A price_in=() price_out=() ctx=() est=() prov=()
  while IFS=$'\t' read -r kind badge model note _; do
    case "$kind" in
      PICK) [[ "$badge" == best-quality ]] && best_q="$model"; prov["$model"]="$note" ;;
      SUGGESTED) suggested="$badge" ;;
    esac
  done <<<"$listing"
  while IFS=$'\t' read -r kind model p_in p_out context _ estimate; do
    [[ "$kind" == MODEL ]] || continue
    ids+=("$model"); price_in["$model"]="$p_in"; price_out["$model"]="$p_out"; ctx["$model"]="$context"; est["$model"]="$estimate"
  done <<<"$listing"
  if (( ${#ids[@]} == 0 )); then
    FAIL=verify; FAIL_DETAIL="the provider lists no ${lane}-capable models"; return 1
  fi
  [[ -z "$suggested" ]] && suggested="${ids[0]}"
  describe() {  # model
    local m="$1" tag=""
    [[ "${prov[$m]:-}" == provisional ]] && tag=" (provisional pick)"
    printf '%s%s: %s; %s tokens of context%s' "$m" "$tag" "$(ai_price_text "${price_in[$m]:-"-"}" "${price_out[$m]:-"-"}")" "${ctx[$m]:--}" \
      "$([[ -n "${est[$m]:-}" && "${est[$m]}" != "-" ]] && echo "; about ${est[$m]}")"
  }
  say ""
  say "${lane^} lane: $(lane_purpose "$lane")"
  say "  1) Best value   $(describe "$suggested")"
  [[ -n "$best_q" && "$best_q" != "$suggested" ]] && say "  2) Best quality $(describe "$best_q")"
  say "  3) Choose another from the ${#ids[@]} capable models"
  if (( ${OPT_YES:-0} )); then AI_PICKED="$suggested"; say "→ $suggested (Best value, --yes)"; return 0; fi
  choose cho "Your choice" 1 3
  case "$cho" in
    1) AI_PICKED="$suggested" ;;
    2) if [[ -n "$best_q" && "$best_q" != "$suggested" ]]; then AI_PICKED="$best_q"; else AI_PICKED="$suggested"; fi ;;
    3) ai_search_models "${ids[@]}" ;;
  esac
}
lane_purpose() {
  case "$1" in
    professor) echo "the model that teaches, grades essays and writes lessons (quality matters most)." ;;
    fast) echo "the quick model for curriculum chat and test questions." ;;
  esac
}
# A numbered, searchable list: type words to filter, a number to choose.
ai_search_models() {
  local filter="" n i ans
  local -a shown=()
  while true; do
    shown=()
    for i in "$@"; do
      [[ -z "$filter" || "${i,,}" == *"${filter,,}"* ]] && shown+=("$i")
    done
    n=${#shown[@]}
    if (( n == 0 )); then say "Nothing matches '$filter'."; filter=""; continue; fi
    for (( i = 0; i < n && i < 20; i++ )); do printf '  %2d) %s\n' $((i + 1)) "${shown[$i]}"; done
    (( n > 20 )) && say "  … and $((n - 20)) more; type a word to narrow the list."
    printf 'Number to choose, or words to search [%s]: ' "${filter:-all}"
    read_line ans
    if [[ "$ans" =~ ^[0-9]+$ ]] && (( ans >= 1 && ans <= n && ans <= 20 )); then AI_PICKED="${shown[$((ans - 1))]}"; return 0; fi
    filter="$ans"
  done
}

ai_hosted() {
  local url
  case "${ANSWERS[ai]}" in
    openrouter) AI_PRESET=openrouter; AI_BASE_URL="" ;;
    openai)
      if (( ${OPT_YES:-0} )); then url="${AIVU_AI_BASE_URL:-https://api.openai.com/v1}"
      else ask url "Server address" "${AIVU_AI_BASE_URL:-https://api.openai.com/v1}"; fi
      url="${url%/}"
      if [[ "$url" == "https://api.openai.com/v1" ]]; then AI_PRESET=openai; AI_BASE_URL=""; else AI_PRESET=custom; AI_BASE_URL="$url"; fi ;;
  esac
  ai_get_key || return 1
  step_line "Checking the key with the provider"
  ai_run_helper validate-compat --preset "$AI_PRESET" --base-url "$AI_BASE_URL" || return 1
  ok "$(tail -1 <<<"$AI_OUT")"

  ai_pick_model professor || return 1; local prof="$AI_PICKED"
  ai_pick_model fast || return 1; local fast="$AI_PICKED"
  step_line "Asking $prof and $fast one short question each"
  ai_run_helper validate-compat --preset "$AI_PRESET" --base-url "$AI_BASE_URL" --model "$prof" || return 1; ok "$(tail -1 <<<"$AI_OUT")"
  ai_run_helper validate-compat --preset "$AI_PRESET" --base-url "$AI_BASE_URL" --model "$fast" || return 1; ok "$(tail -1 <<<"$AI_OUT")"

  # ADR-0009: hosted installs embed on the CPU, in-process; the model downloads once (about 65 MB).
  step_line "Preparing the built-in search embedder (about 65 MB, runs on this machine's CPU)"
  ai_run_helper embed-check --provider fastembed || return 1
  ok "Embeddings work: $(tail -1 <<<"$AI_OUT")"

  ai_set provider_professor openai_compat; ai_set provider_fast openai_compat; ai_set provider_embed fastembed
  ai_set openai_compat_preset "$AI_PRESET"; ai_set openai_compat_base_url "$AI_BASE_URL"
  ai_set openai_compat_model_professor "$prof"; ai_set openai_compat_model_fast "$fast"
  [[ -n "${AIVU_AI_KEY:-}" ]] && ai_set openai_compat_api_key "@env:AIVU_AI_KEY"
  return 0
}

# ---- hosted: AWS Bedrock ----------------------------------------------------------
ai_bedrock() {
  local region="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}" prof fast embed
  say "PATH calls Bedrock (chat and embeddings) and, for narration, Polly. The AWS identity needs this policy:"
  ai_py iam-policy | sed 's/^/    /'
  say "(The same policy is in SECURITY.md.)"
  (( ${OPT_YES:-0} )) || ask region "AWS region" "$region"
  export AIVU_AWS_ACCESS_KEY="${AIVU_AWS_ACCESS_KEY:-}" AIVU_AWS_SECRET_KEY="${AIVU_AWS_SECRET_KEY:-}"
  if [[ -z "$AIVU_AWS_ACCESS_KEY" && -z "$(ai_py aws-credentials)" ]]; then
    if (( ${OPT_YES:-0} )); then FAIL=provider-auth; FAIL_DETAIL="no AWS credentials found; set AIVU_AWS_ACCESS_KEY and AIVU_AWS_SECRET_KEY or use an IAM role"; return 1; fi
    say "No AWS credentials found on this machine (no environment variables, ~/.aws or IAM role)."
    ask AIVU_AWS_ACCESS_KEY "AWS access key id"
    printf 'AWS secret access key (typing is hidden): '; read_secret AIVU_AWS_SECRET_KEY
    export AIVU_AWS_ACCESS_KEY AIVU_AWS_SECRET_KEY
  else
    say "Using the AWS credentials already available on this machine."
  fi
  local defaults; defaults="$(ai_py bedrock-defaults --region "$region")"
  prof="$(awk -F'\t' '$1=="professor"{print $2}' <<<"$defaults")"
  fast="$(awk -F'\t' '$1=="fast"{print $2}' <<<"$defaults")"
  embed="$(awk -F'\t' '$1=="embed"{print $2}' <<<"$defaults")"
  say "Models: $prof (teaching), $fast (quick tasks), $embed (search). Change them later in Admin → Model Router."
  step_line "Checking Bedrock with a real question and a real embedding"
  ai_run_helper validate-bedrock --region "$region" --model-fast "$fast" --model-embed "$embed" || return 1
  printf '%s\n' "$AI_OUT" | sed 's/^/  /'
  ai_set provider_professor bedrock; ai_set provider_fast bedrock; ai_set provider_embed bedrock
  ai_set bedrock_region "$region"
  ai_set bedrock_model_professor "$prof"; ai_set bedrock_model_fast "$fast"; ai_set bedrock_model_embed "$embed"
  [[ -n "$AIVU_AWS_ACCESS_KEY" ]] && { ai_set bedrock_access_key "@env:AIVU_AWS_ACCESS_KEY"; ai_set bedrock_secret_key "@env:AIVU_AWS_SECRET_KEY"; }
  return 0
}

# ---- the step ---------------------------------------------------------------------
step_ai_check() {
  [[ "${ANSWERS[ai]}" == none ]] && return 1
  ai_py cross-check >/dev/null 2>&1
}

step_ai_do() {
  AI_SET=(); AI_OLLAMA_UNIT=""
  case "${ANSWERS[ai]}" in
    local) ai_local || return 1 ;;
    openrouter|openai) ai_hosted || return 1 ;;
    bedrock) ai_bedrock || return 1 ;;
    none)
      say "No AI provider chosen. PATH installs without one; the first administrator sees a banner"
      say "pointing to Admin → Model Router, where a provider and models are chosen in a few clicks."
      return 0 ;;
  esac
  ai_write || return 1
  if [[ "${ANSWERS[ai]}" == local && "${ANSWERS[skip_models]:-0}" == 1 ]]; then
    note "Skipping the model check: models were not downloaded (--skip-models)."
    return 0
  fi
  step_line "Checking that every lane's model is there and answers"
  ai_run_helper cross-check || return 1
  printf '%s\n' "$AI_OUT" | sed 's/^/  /'
  return 0
}

step_ai_verify() {
  [[ "${ANSWERS[ai]}" == none ]] && return 0
  [[ "${ANSWERS[ai]}" == local && "${ANSWERS[skip_models]:-0}" == 1 ]] && return 0
  ai_py cross-check >/dev/null 2>&1
}
