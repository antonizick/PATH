# shellcheck shell=bash
# The installer's steps, in order, per profile. Each later phase replaces its
# stub's do/check with the real work (see install/lib/runner.sh for the
# contract). A stub's do returns 4: the runner records "not built yet" and
# the summary lists it, so an unfinished installer never claims success.
#
#   deps       Phase 06   system packages, Python 3.12 via uv, npm ci, Piper voice
#   ai         Phase 07   the Q2 provider: Ollama + tier models, or a validated key
#   narration  Phase 08   the Q4 voice
#   services   Phase 09   .env, database, built frontend, systemd units
#   exposure   Phase 09   Caddy + TLS + ufw (server profiles only)
#   admin      Phase 09   the first administrator (needs the database up)
#   demo       Phase 11   demo course (only when Q5 = yes)
#   verify     Phase 10   the verification suite (spec §8)

declare -A STEP_TITLE=(
  [deps]="Install system packages and PATH's dependencies"
  [ai]="Set up the AI provider"
  [narration]="Set up the narration voice"
  [services]="Start PATH and make it start at boot"
  [exposure]="Serve PATH over HTTPS and close the firewall"
  [admin]="Create the admin account"
  [demo]="Load the demo course"
  [verify]="Check that everything works, end to end"
)
declare -A STEP_PHASE=(
  [deps]=06 [ai]=07 [narration]=08 [services]=09 [exposure]=09
  [admin]=09 [demo]=11 [verify]=10
)

steps_for_profile() {  # profile demo(yes|no) -> step names in order
  local out="deps ai narration services"
  [[ "$1" == server-* ]] && out+=" exposure"
  out+=" admin"
  [[ "$2" == yes ]] && out+=" demo"
  echo "$out verify"
}

# Steps that change the machine outside the app folder (S8): package
# installs, system units, firewall, Ollama (installed or pinned to loopback).
step_is_global() {
  case "$1" in
    deps) return 0 ;;
    ai) [[ "${ANSWERS[ai]}" == local ]] ;;
    services) [[ "${ANSWERS[profile]}" == server-* ]] ;;
    exposure) return 0 ;;
    *) return 1 ;;
  esac
}

# ---- deps (Phase 06): deps.sh does the work; this maps its result onto the step contract.
# deps.sh writes "FAIL key|detail" and "VERSION name|value" lines to $AIVU_DEPS_RESULT.
# AIVU_DEPS_SCRIPT is a test hook (install/tests/flags.sh) so tests never install anything.
step_deps_check() { AIVU_APP_DIR="$APP_DIR" bash "${AIVU_DEPS_SCRIPT:-$ROOT/deps.sh}" check >/dev/null 2>&1; }
step_deps_do() {
  local res rc=0 kind rest
  res="$(mktemp)"
  # deps.sh never asks anything (sudo asks on the terminal itself), so it gets no
  # stdin: a tool it runs must not eat the user's next answers (seen on Ubuntu, Phase 16g).
  AIVU_APP_DIR="$APP_DIR" AIVU_DEPS_RESULT="$res" bash "${AIVU_DEPS_SCRIPT:-$ROOT/deps.sh}" all </dev/null || rc=$?
  while IFS=' ' read -r kind rest; do
    case "$kind" in
      VERSION) VERSIONS["${rest%%|*}"]="${rest#*|}" ;;
      FAIL) FAIL="${rest%%|*}"; FAIL_DETAIL="${rest#*|}" ;;
    esac
  done < "$res"
  rm -f "$res"
  if (( rc != 0 )); then
    [[ -n "$FAIL" ]] || { FAIL=unknown; FAIL_DETAIL="deps.sh exited with status $rc"; }
    return 1
  fi
  return 0
}

# ---- narration (Phase 08): Piper voice present, checksum-verified and spoken once; a premium
# choice is proved with one real request when a key is at hand, never required. The settings are
# merged by key into <app>/.env (0600) next to what the ai step wrote; the services step keeps them.
# AIVU_NARRATION_PY is a test hook so tests never download or call a provider.
narration_py() { echo "${AIVU_NARRATION_PY:-$APP_DIR/backend/.venv/bin/python}"; }
narration_run() {  # args... ; output in NARRATION_OUT; a FAIL line sets FAIL/FAIL_DETAIL (not run in a subshell)
  local rc=0 line
  NARRATION_OUT="$(cd "$APP_DIR/backend" 2>/dev/null || true; "$(narration_py)" -W ignore -m app.narration_setup "$@" 2>&1)" || rc=$?
  while IFS= read -r line; do
    [[ "$line" == "FAIL "* ]] && { line="${line#FAIL }"; FAIL="${line%%|*}"; FAIL_DETAIL="${line#*|}"; }
  done <<< "$NARRATION_OUT"
  if (( rc != 0 )) && [[ -z "$FAIL" ]]; then FAIL=unknown; FAIL_DETAIL="the narration helper exited with status $rc"; fi
  return "$rc"
}
narration_env_get() { sed -n "s/^$1=//p" "$APP_DIR/.env" 2>/dev/null | tail -1; }
step_narration_check() {
  [[ -s "$APP_DIR/.env" ]] || return 1
  local want="${ANSWERS[narration]:-piper}"
  [[ -n "$(narration_env_get PIPER_VOICE)" ]] || return 1
  [[ "$want" == piper || "$(narration_env_get SPEECH_PROVIDER)" == "$want" ]] || return 1
  narration_run voice >/dev/null 2>&1
}
step_narration_do() {
  local choice="${ANSWERS[narration]:-piper}" voice key="" env_name="" provider=piper model="" pvoice="" json
  if [[ ! -x "$(narration_py)" ]]; then
    FAIL=package; FAIL_DETAIL="the Python environment is missing; the deps step has to finish first"; return 1
  fi
  narration_run voice || { say "$NARRATION_OUT"; return 1; }
  say "  ✓ $(grep '^OK piper' <<< "$NARRATION_OUT")"
  voice="$(awk '/^OK piper/ {print $3}' <<< "$NARRATION_OUT")"
  case "$choice" in
    openrouter) env_name=OPENROUTER_API_KEY ;;
    elevenlabs) env_name=ELEVENLABS_API_KEY ;;
  esac
  if [[ -n "$env_name" ]]; then
    key="${AIVU_NARRATION_KEY:-${!env_name:-}}"
    if [[ -z "$key" ]]; then
      warn "No $env_name was given, so the premium voice stays off and Piper speaks."
      say "    Add the key later in Admin → Speech; nothing else is needed."
    else
      AIVU_NARRATION_KEY="$key" narration_run premium "$choice" || { say "${NARRATION_OUT//"$key"/***}"; return 1; }
      read -r _ _ model pvoice <<< "$(grep '^PICK ' <<< "$NARRATION_OUT")"
      provider="$choice"
      say "  ✓ the premium voice answered ($model, voice $pvoice)"
    fi
  fi
  json="{\"PIPER_VOICE\": \"$voice\", \"SPEECH_PROVIDER\": \"$provider\""
  [[ "${ANSWERS[profile]:-local}" == server-* ]] && json+=', "PIPER_AUTO_DOWNLOAD": "false"' || json+=', "PIPER_AUTO_DOWNLOAD": "true"'
  case "$provider" in
    openrouter) json+=", \"SPEECH_MODEL_OPENROUTER\": \"$model\", \"SPEECH_VOICE_OPENROUTER\": \"$pvoice\", \"OPENROUTER_API_KEY\": \"@env:AIVU_NARRATION_KEY\"" ;;
    elevenlabs) json+=", \"SPEECH_MODEL_ELEVENLABS\": \"$model\", \"SPEECH_VOICE_ELEVENLABS\": \"$pvoice\", \"ELEVENLABS_API_KEY\": \"@env:AIVU_NARRATION_KEY\"" ;;
  esac
  json+="}"
  # shellcheck disable=SC2034  # NARRATION_OUT is read by the caller on failure
  printf '%s' "$json" | AIVU_NARRATION_KEY="$key" narration_run write --env-file "$APP_DIR/.env" || { say "$NARRATION_OUT"; return 1; }
  say "  ✓ narration settings merged into $APP_DIR/.env"
  return 0
}

# ---- ai (Phase 07): install/lib/ai.sh
# shellcheck source=install/lib/ai.sh
source "$ROOT/install/lib/ai.sh"

# ---- services, exposure, admin (Phase 09): install/lib/services.sh does the work.
# shellcheck source=install/lib/services.sh
source "$ROOT/install/lib/services.sh"
# shellcheck source=install/lib/lifecycle.sh
source "$ROOT/install/lib/lifecycle.sh"

# In place = our unit is installed, PATH answers, and .env matches the answers.
step_services_check() {
  local be fe
  be="${ANSWERS[port_base]:-8110}"; fe=$(( be + 1 ))
  svc_unit_present || return 1
  [[ "$(env_get "$APP_DIR/.env" FRONTEND_ORIGIN)" == "$(origin_env "${ANSWERS[exposure]}" "$(exposure_host)" "$fe" | sed -n 's/^FRONTEND_ORIGIN=//p')" ]] || return 1
  curl -sf -m 3 "http://127.0.0.1:$be/api/ping" >/dev/null 2>&1
}
step_services_do() {
  svc_env || return 1
  say "  Building the frontend (only when its sources changed)…"
  (cd "$APP_DIR" && AIVU_NODE_DIR="$(node_dir)" ./deploy.sh build </dev/null) \
    || { FAIL=unknown; FAIL_DETAIL="the frontend did not build (cd frontend && npm run build)"; return 1; }
  if [[ "${ANSWERS[profile]}" == local ]]; then svc_local_units || return 1
  else svc_system_units || return 1; fi
  svc_wait_healthy || return 1
  svc_apply_ai_db || return 1
  # Phase 12: a weekly backup timer (BACKUP_SCHEDULE in .env; off removes it). Not worth failing the install over.
  lc_timer_apply || warn "Scheduled backups were not set up; fix the line above, then run ./manage.sh backup schedule apply."
  ok "PATH is running on 127.0.0.1 (backend ${ANSWERS[port_base]:-8110}, frontend $(( ${ANSWERS[port_base]:-8110} + 1 )))"
}

step_exposure_check() {
  [[ -f "$(caddyfile_path)" ]] && grep -qF "$SVC_MARK" "$(caddyfile_path)" || return 1
  [[ "$(cat "$(caddyfile_path)")" == "$(caddyfile_text "${ANSWERS[exposure]}" "$(exposure_host)" "${ANSWERS[port_base]:-8110}" $(( ${ANSWERS[port_base]:-8110} + 1 )))" ]] || return 1
  systemctl is-active --quiet caddy.service
}
step_exposure_do() {
  local res rc=0 kind rest
  res="$(mktemp)"
  AIVU_DEPS_RESULT="$res" bash "${AIVU_DEPS_SCRIPT:-$ROOT/deps.sh}" server </dev/null || rc=$?
  while IFS=' ' read -r kind rest; do
    case "$kind" in
      VERSION) VERSIONS["${rest%%|*}"]="${rest#*|}" ;;
      FAIL) FAIL="${rest%%|*}"; FAIL_DETAIL="${rest#*|}" ;;
    esac
  done < "$res"
  rm -f "$res"
  (( rc == 0 )) || { FAIL="${FAIL:-package}"; FAIL_DETAIL="${FAIL_DETAIL:-Caddy or ufw did not install}"; return 1; }
  exposure_apply_caddy || return 1
  exposure_apply_firewall || return 1
  say "  Waiting for the certificate (a domain needs ports 80 and 443 reachable from the internet)…"
  exposure_wait_https || return 1
  [[ "${ANSWERS[exposure]}" == ip ]] && note "  Browsers will warn once that the certificate is not from a public authority: PATH signs its own for an IP address. Accept it, or use a domain name for a trusted certificate."
  ok "PATH answers on https://$(exposure_host)"
}

step_admin_check() { admin_exists; }
step_admin_do() {
  local email="${ANSWERS[admin_email]:-}" out
  [[ -n "$email" ]] || { FAIL=unknown; FAIL_DETAIL="no admin email was given (run bash install.sh --reconfigure)"; return 1; }
  if [[ -z "${ADMIN_PASSWORD:-}" ]]; then
    FAIL=unknown; FAIL_DETAIL="no admin password in this run (run bash install.sh again; it asks for one)"; return 1
  fi
  # The password goes through stdin, never the command line (ps shows arguments).
  out="$(cd "$APP_DIR/backend" && printf '%s\n' "$ADMIN_PASSWORD" \
    | AIVU_ENV_FILE="$APP_DIR/.env" .venv/bin/python scripts/manage_users.py create-admin "$email" 2>&1)" \
    || { FAIL=unknown; FAIL_DETAIL="$(printf '%s' "$out" | tail -1)"; return 1; }
  ok "$(printf '%s' "$out" | tail -1)"
}

# ---- verify (Phase 10): the verification suite, spec §8 (verify.sh, backend/app/verify/).
# Always runs (a re-run proves the install again). The admin password of this run, if
# any, goes through the environment, never argv, for a real sign-in (check 5).
# AIVU_VERIFY_SCRIPT is a test hook (install/tests/) so tests never run the real suite.
VERIFY_SUMMARY=""
step_verify_check() { return 1; }
step_verify_verify() { return 0; }  # step_verify_do is the proof
step_verify_do() {
  local out rc=0 failed
  out="$(mktemp)"
  AIVU_VERIFY_ADMIN_PASSWORD="${ADMIN_PASSWORD:-}" AIVU_VERIFY_ADMIN_EMAIL="${ANSWERS[admin_email]:-}" \
    bash "${AIVU_VERIFY_SCRIPT:-$APP_DIR/verify.sh}" 2>&1 | tee "$out" || rc=${PIPESTATUS[0]}
  VERIFY_SUMMARY="$(grep -E '^[0-9]+ passed, [0-9]+ failed' "$out" | tail -1)"
  failed="$(sed -n 's/^  ✗ *\([0-9]*\) \([^:]*\):.*/\1 \2/p' "$out" | paste -sd ';' - | sed 's/;/; /g')"
  rm -f "$out"
  (( rc == 0 )) && return 0
  FAIL=verify
  FAIL_DETAIL="${failed:-the verification suite exited with status $rc} (each ✗ line above has its fix)"
  return 1
}

# ---- demo (Phase 11): the demo course from install/demo/ (backend/app/demo.py).
# Hand-written content plus a Piper deck: no AI provider or budget needed. It goes to
# the admin this install made. On a server it runs as the service user, which owns
# the deck files and vectors it writes but cannot read .env (systemd reads that as
# root): the settings go to it through the environment, read here with env_get, never
# on the command line. AIVU_DEMO_PY is a test hook (install/tests/).
demo_py() {  # demo.py arguments -> its output; status as demo.py's
  local email="${ANSWERS[admin_email]:-}" run=() cmd=(.venv/bin/python scripts/demo.py)
  local envfile="$APP_DIR/.env" home
  [[ -n "${AIVU_DEMO_PY:-}" ]] && cmd=("$AIVU_DEMO_PY")
  if [[ "${ANSWERS[profile]:-local}" == server-* ]]; then
    home="$(getent passwd "$SVC_USER" | cut -d: -f6)"
    if (( EUID == 0 )); then run=(runuser -u "$SVC_USER" --); else run=(sudo -E -u "$SVC_USER"); fi
    run+=(env HOME="${home:-/var/lib/aivu}")
    envfile=/dev/null
  fi
  (
    local k
    [[ "$envfile" == /dev/null ]] && while IFS= read -r k; do
      export "$k=$(env_get "$APP_DIR/.env" "$k")"
    done < <(sed -n 's/^\([A-Z][A-Z0-9_]*\)=.*/\1/p' "$APP_DIR/.env" 2>/dev/null | sort -u)
    cd "$APP_DIR/backend" && "${run[@]}" env AIVU_ENV_FILE="$envfile" "${cmd[@]}" "$@" ${email:+--email "$email"}
  )
}
step_demo_check() {
  local out
  out="$(demo_py status --json 2>/dev/null)" || return 1
  [[ "$out" == *'"installed": true'* && "$out" != *'"decks_ready": 0'* ]]
}
step_demo_do() {
  local out
  say "  Adding the demo course and narrating its slide deck with Piper (about a minute)…"
  if ! out="$(demo_py install 2>&1)"; then
    FAIL=unknown
    case "$out" in
      *"No space left"*) FAIL=disk ;;
      *"Piper voice"*|*"download"*) FAIL=network ;;
    esac
    FAIL_DETAIL="$(printf '%s' "$out" | tail -1)"
    return 1
  fi
  printf '%s\n' "$out" | sed 's/^/  /'
  ok "The demo course is on the Learn screen: open \"How Memory Works\" and press play on lesson 1"
}
