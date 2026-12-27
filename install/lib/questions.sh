# shellcheck shell=bash
# The five questions. Text lives in install/questions.txt; this file fills in
# the blanks, validates answers and records them in ANSWERS (install.state.json).
# Order of precedence for every answer: flag, then a saved answer (resume),
# then the user's choice, or the default under --yes.

QUESTIONS_FILE="$ROOT/install/questions.txt"
TIERS_FILE="$ROOT/install/model-tiers.tsv"
ADMIN_PASSWORD=""
ADMIN_PASSWORD_GENERATED=0

# render BLOCK: print a block of questions.txt with {{NAME}} replaced by $QV_NAME.
render() {
  local block="$1" line name var in=0 had
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == "@@ "* ]]; then
      [[ "${line#@@ }" == "$block" ]] && in=1 || in=0
      continue
    fi
    (( in )) || continue
    [[ "$line" == "#"* ]] && continue
    had=0
    while [[ "$line" =~ \{\{([A-Z_0-9]+)\}\} ]]; do
      name="${BASH_REMATCH[1]}"; var="QV_$name"; had=1
      line="${line//"{{$name}}"/"${!var-}"}"
    done
    # a line that was only a placeholder, now empty, is left out
    if (( had )) && [[ -z "${line//[[:space:]]/}" ]]; then continue; fi
    printf '%s\n' "$line"
  done < "$QUESTIONS_FILE" | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}'
}

from_flag() {  # "Question" "answer" "--flag"
  say "$1 → $2 (from $3)"
}

from_default() {
  say "$1 → $2 (default, --yes)"
}

# ---- local model tier (Phase 04 owns the catalogue) ---------------------------
TIER_ID=""; TIER_LABEL=""; TIER_DOWNLOAD_GB=""
tier_lookup() {
  local vram=0 id min label dl
  [[ "$M_GPU_DRIVER" == true ]] && vram="${M_VRAM_MB:-0}"
  TIER_ID=cpu; TIER_LABEL="CPU only"; TIER_DOWNLOAD_GB="-"
  while IFS=$'\t' read -r id min label dl _; do  # later columns: model names, tok/s
    [[ -z "$id" || "$id" == "#"* ]] && continue
    if (( vram >= min )); then TIER_ID="$id"; TIER_LABEL="$label"; TIER_DOWNLOAD_GB="$dl"; fi
  done < "$TIERS_FILE"
}

# ADR-0016: OpenRouter (Best value) is recommended, Local on a 24 GB+ GPU.
local_recommended() { [[ "$TIER_ID" == 24gb ]]; }

ai_label() {
  case "$1" in
    local) echo "Local models ($TIER_LABEL)" ;;
    openrouter) echo "OpenRouter" ;;
    bedrock) echo "AWS Bedrock" ;;
    openai) echo "Other OpenAI-compatible server" ;;
    none) echo "Decide later" ;;
  esac
}
narration_label() {
  case "$1" in
    piper) echo "Piper" ;;
    openrouter) echo "Premium voice through OpenRouter" ;;
    elevenlabs) echo "ElevenLabs (your own key)" ;;
  esac
}
exposure_label() {
  case "$1" in
    domain) echo "A domain name: ${ANSWERS[domain]}" ;;
    ip) echo "This machine's IP address: ${ANSWERS[ip]}" ;;
    local) echo "Only this computer" ;;
  esac
}

# ---- Q1 -----------------------------------------------------------------------
dns_check() {  # domain -> 0 if fine or the user accepts the risk
  local domain="$1" resolved ips r match=0
  resolved="$(resolve_domain "$domain")"
  ips="$(machine_ips | tr '\n' ' ' | sed 's/ $//')"
  QV_DOMAIN="$domain"; QV_RESOLVED="$resolved"; QV_LOCAL_IPS="${ips:-unknown}"
  if [[ -z "$resolved" ]]; then
    say ""; render q1_domain_unresolved
  else
    for r in $resolved; do
      printf '%s\n' $ips | grep -qx -- "$r" && match=1
    done
    if (( match )); then
      ok "$domain points to this machine ($resolved)."
      return 0
    fi
    say ""; render q1_domain_mismatch
  fi
  if (( OPT_YES )); then
    warn "Continuing with $domain anyway (--yes)."
    return 0
  fi
  confirm "Use $domain anyway?" N
}

ask_q1() {
  local port_base="${OPT_PORT_BASE:-${ANSWERS[port_base]:-8110}}" choice domain
  ANSWERS[port_base]="$port_base"
  [[ -n "${ANSWERS[exposure]:-}" && -z "$OPT_EXPOSURE" ]] && return 0
  if [[ -n "$OPT_EXPOSURE" ]]; then
    ANSWERS[exposure]="$OPT_EXPOSURE"
    if [[ "$OPT_EXPOSURE" == domain ]]; then
      ANSWERS[domain]="$OPT_DOMAIN"
      dns_check "$OPT_DOMAIN" || { say "Stopped. Point the domain at this machine, then run again."; exit 3; }
    fi
    [[ "$OPT_EXPOSURE" == ip ]] && ANSWERS[ip]="$(machine_ip)"
    from_flag "How will people reach this PATH?" "$(exposure_label "$OPT_EXPOSURE")" --exposure
    return 0
  fi
  if (( OPT_YES )); then
    ANSWERS[exposure]=local
    from_default "How will people reach this PATH?" "Only this computer"
    return 0
  fi
  local default=1
  QV_REC_DOMAIN="  [recommended]"; QV_REC_LOCAL=""
  if is_desktop; then default=3; QV_REC_DOMAIN=""; QV_REC_LOCAL="  [recommended]"; fi
  QV_IP="$(machine_ip)"; QV_IP="${QV_IP:-unknown}"
  QV_FRONTEND_PORT=$(( port_base + 1 ))
  while true; do
    heading "Question 1 of 5"
    render q1
    say ""
    choose choice "Your choice" "$default" 3
    case "$choice" in
      1)
        while true; do
          ask domain "Domain name (e.g. path.example.com)"
          valid_hostname "$domain" && break
          say "That does not look like a domain name. Use something like path.example.com."
        done
        if dns_check "$domain"; then
          ANSWERS[exposure]=domain; ANSWERS[domain]="$domain"; break
        fi ;;
      2) ANSWERS[exposure]=ip; ANSWERS[ip]="$QV_IP"; break ;;
      3) ANSWERS[exposure]=local; break ;;
    esac
  done
}

# ---- Q2 -----------------------------------------------------------------------
ask_q2() {
  local choice
  tier_lookup
  [[ -n "${ANSWERS[ai]:-}" && -z "$OPT_AI" ]] && return 0
  if [[ -n "$OPT_AI" ]]; then
    ANSWERS[ai]="$OPT_AI"
    from_flag "How should PATH think?" "$(ai_label "$OPT_AI")" --ai
    return 0
  fi
  if (( OPT_YES )); then
    ANSWERS[ai]=none
    from_default "How should PATH think?" "Decide later (choose in Admin → Model Router)"
    return 0
  fi
  local default=2
  QV_REC_LOCAL=""; QV_REC_OPENROUTER="  [recommended]"
  if local_recommended; then default=1; QV_REC_LOCAL="  [recommended]"; QV_REC_OPENROUTER=""; fi
  local size=""
  [[ "$TIER_DOWNLOAD_GB" != "-" ]] && size=", about $TIER_DOWNLOAD_GB GB to download"
  case "$TIER_ID" in
    cpu)
      if [[ "$M_GPU_HW" == true ]]; then
        QV_LOCAL_DETAIL="→ the GPU driver is not working, so models would run on the CPU (slow)"
      else
        QV_LOCAL_DETAIL="→ no supported GPU, so models run on the CPU (slow)$size"
      fi
      QV_LOCAL_NOTE="answers can take minutes; fine for trying PATH out" ;;
    24gb) QV_LOCAL_DETAIL="→ models sized for your ${TIER_LABEL}$size"; QV_LOCAL_NOTE="" ;;
    *)
      QV_LOCAL_DETAIL="→ models sized for your ${TIER_LABEL}$size"
      QV_LOCAL_NOTE="smaller models grade open-ended answers less reliably" ;;
  esac
  heading "Question 2 of 5"
  render q2
  say ""
  choose choice "Your choice" "$default" 5
  case "$choice" in
    1) ANSWERS[ai]=local ;; 2) ANSWERS[ai]=openrouter ;; 3) ANSWERS[ai]=bedrock ;;
    4) ANSWERS[ai]=openai ;; 5) ANSWERS[ai]=none ;;
  esac
}

# ---- Q3 -----------------------------------------------------------------------
# S2: no weak or default password ever reaches a running install.
password_problem() {  # password email -> prints why it is refused, or nothing
  local pw="$1" email="$2" low core localpart distinct
  low="${pw,,}"
  core="${low//[^a-z]/}"
  localpart="${email%%@*}"; localpart="${localpart,,}"
  if (( ${#pw} < 12 )); then echo "it is shorter than 12 characters"; return; fi
  case "$core" in
    changeme|password|passwd|admin|administrator|aivu|path|letmein|qwerty|welcome|secret|devsecretchangeme|root|test|default|login)
      echo "it is a common or default password"; return ;;
  esac
  if (( ${#localpart} >= 4 )) && [[ "$low" == *"$localpart"* ]]; then
    echo "it contains your email name"; return
  fi
  distinct="$(printf '%s' "$pw" | fold -w1 | sort -u | wc -l)"
  if (( distinct < 6 )); then echo "it repeats too few different characters"; return; fi
}

generate_password() {
  od -An -N15 -tx1 /dev/urandom | tr -d ' \n'
}

admin_step_pending() {
  step_selected admin && [[ "${STEP_STATUS[admin]:-}" != "done" ]]
}

ask_admin_password() {
  local pw pw2 why
  if [[ -n "$OPT_ADMIN_PASSWORD_FILE" ]]; then
    IFS= read -r pw < "$OPT_ADMIN_PASSWORD_FILE" || true
    why="$(password_problem "$pw" "${ANSWERS[admin_email]}")"
    if [[ -n "$why" ]]; then
      bad "The password in $OPT_ADMIN_PASSWORD_FILE is refused: $why."
      exit 2
    fi
    ADMIN_PASSWORD="$pw"
    say "Admin password → read from $OPT_ADMIN_PASSWORD_FILE"
    return 0
  fi
  if [[ -n "${AIVU_CARRIED_ADMIN_PASSWORD:-}" ]]; then  # chosen before a move (install/lib/location.sh)
    ADMIN_PASSWORD="$AIVU_CARRIED_ADMIN_PASSWORD"
    ADMIN_PASSWORD_GENERATED="${AIVU_CARRIED_ADMIN_PASSWORD_GENERATED:-0}"
    unset AIVU_CARRIED_ADMIN_PASSWORD AIVU_CARRIED_ADMIN_PASSWORD_GENERATED
    say "Admin password → the one given before the move"
    return 0
  fi
  if (( OPT_YES )); then
    ADMIN_PASSWORD="$(generate_password)"; ADMIN_PASSWORD_GENERATED=1
    say "Admin password → generated; shown once at the end (--yes)"
    return 0
  fi
  render q3_password_rules
  while true; do
    printf 'Password: '; read_secret pw
    why="$(password_problem "$pw" "${ANSWERS[admin_email]}")"
    if [[ -n "$why" ]]; then say "That password is refused: $why. Try another."; continue; fi
    printf 'Same password again: '; read_secret pw2
    [[ "$pw" == "$pw2" ]] && break
    say "The two passwords differ. Let's try again."
  done
  ADMIN_PASSWORD="$pw"
}

ask_q3() {
  local email asked=0
  if [[ -n "$OPT_ADMIN_EMAIL" ]]; then
    ANSWERS[admin_email]="$OPT_ADMIN_EMAIL"
    from_flag "Admin email" "$OPT_ADMIN_EMAIL" --admin-email
  elif [[ -z "${ANSWERS[admin_email]:-}" ]] && (( ! OPT_YES )); then
    heading "Question 3 of 5"; render q3; say ""; asked=1
    while true; do
      ask email "Admin email"
      valid_email "$email" && break
      say "That does not look like an email address."
    done
    ANSWERS[admin_email]="$email"
  fi
  if admin_step_pending && [[ -z "$ADMIN_PASSWORD" && -n "${ANSWERS[admin_email]:-}" ]]; then
    if (( ! asked )) && (( ! OPT_YES )) && [[ -z "$OPT_ADMIN_PASSWORD_FILE${AIVU_CARRIED_ADMIN_PASSWORD:-}" ]]; then
      say ""
      say "The admin account for ${ANSWERS[admin_email]} is not created yet, and the installer"
      say "never saves passwords, so please enter it again."
    fi
    ask_admin_password
  fi
}

# ---- Q4, Q5 -------------------------------------------------------------------
ask_q4() {
  local choice
  [[ -n "${ANSWERS[narration]:-}" && -z "$OPT_NARRATION" ]] && return 0
  if [[ -n "$OPT_NARRATION" ]]; then
    ANSWERS[narration]="$OPT_NARRATION"
    from_flag "Narration voice" "$(narration_label "$OPT_NARRATION")" --narration
    return 0
  fi
  if (( OPT_YES )); then
    ANSWERS[narration]=piper; from_default "Narration voice" "Piper"; return 0
  fi
  heading "Question 4 of 5"; render q4; say ""
  choose choice "Your choice" 1 3
  case "$choice" in 1) ANSWERS[narration]=piper ;; 2) ANSWERS[narration]=openrouter ;; 3) ANSWERS[narration]=elevenlabs ;; esac
}

ask_q5() {
  local choice
  [[ -n "${ANSWERS[demo]:-}" && -z "$OPT_DEMO" ]] && return 0
  if [[ -n "$OPT_DEMO" ]]; then
    ANSWERS[demo]="$OPT_DEMO"
    from_flag "Demo course" "$OPT_DEMO" "$([[ $OPT_DEMO == yes ]] && echo --with-demo || echo --no-demo)"
    return 0
  fi
  if (( OPT_YES )); then ANSWERS[demo]=yes; from_default "Demo course" "yes"; return 0; fi
  heading "Question 5 of 5"; render q5; say ""
  choose choice "Your choice" 1 2
  [[ "$choice" == 1 ]] && ANSWERS[demo]=yes || ANSWERS[demo]=no
}

ask_questions() {
  ask_q1; ask_q2; ask_q3; ask_q4; ask_q5
  if (( OPT_SKIP_MODELS )) || [[ -z "${ANSWERS[skip_models]:-}" ]]; then
    ANSWERS[skip_models]="$OPT_SKIP_MODELS"
  fi
}

# Profile from Q1 (spec §5): both server profiles are one path, differing in certificate.
derive_profile() {
  case "${ANSWERS[exposure]}" in
    domain) ANSWERS[profile]=server-domain ;;
    ip) ANSWERS[profile]=server-ip ;;
    *) ANSWERS[profile]=local ;;
  esac
  build_step_list
}

# Under --yes nobody can be asked, so the admin email must come from a flag
# (or an earlier run) whenever the admin account still has to be created.
check_admin_flags() {
  (( OPT_YES )) || return 0
  if admin_step_pending && [[ -z "${OPT_ADMIN_EMAIL}${ANSWERS[admin_email]:-}" ]]; then
    echo "--yes needs --admin-email=EMAIL to create the admin account (or leave the admin step out with --steps=)." >&2
    return 1
  fi
}
