# shellcheck shell=bash
# The step runner. Every step is check / do / verify:
#   step_NAME_check   0 = already in place (nothing to do)
#   step_NAME_do      0 = done; 1 = failed (set FAIL and FAIL_DETAIL);
#                     4 = not built yet in this version (recorded as skipped)
#   step_NAME_verify  0 = it worked (defaults to step_NAME_check)
# On failure the user gets one line of cause and one of fix from the failure
# taxonomy (install/FAILURES.md) and chooses retry, skip or abort. Progress is
# saved after every step, so a re-run resumes where this one stopped.

FAILURES_FILE="$ROOT/install/FAILURES.md"
STEPS=()
CURRENT_STEP=""
FAIL=""; FAIL_DETAIL=""

step_selected() {  # name: picked by --steps (or no --steps)
  [[ -z "$OPT_STEPS" ]] && return 0
  [[ ",$OPT_STEPS," == *",$1,"* ]]
}

build_step_list() {
  local s
  STEPS=()
  for s in $(steps_for_profile "${ANSWERS[profile]}" "${ANSWERS[demo]}"); do
    step_selected "$s" && STEPS+=("$s")
  done
  if [[ -n "$OPT_STEPS" ]] && (( ${#STEPS[@]} == 0 )); then
    warn "None of --steps=$OPT_STEPS applies to a ${ANSWERS[profile]} install; nothing to do."
  fi
}

# ---- failure taxonomy ----------------------------------------------------------
failure_field() {  # key column (2 = cause, 3 = fix, 4 = retry yes|no)
  local row
  row="$(grep -m1 "^| \`$1\` |" "$FAILURES_FILE" 2>/dev/null || true)"
  [[ -z "$row" ]] && row="$(grep -m1 '^| `unknown` |' "$FAILURES_FILE")"
  printf '%s' "$row" | awk -F' \\| ' -v c="$2" '{print $c}' | sed 's/ *|$//'
}

retry_helps() { [[ "$(failure_field "$1" 4)" != no ]]; }

# ---- resume ----------------------------------------------------------------------
describe_resume() {
  local s n_done=0 n_skip=0
  for s in "${ALL_STEPS[@]}"; do
    case "${STEP_STATUS[$s]:-}" in
      done) n_done=$((n_done + 1)) ;;
      skipped) n_skip=$((n_skip + 1)) ;;
    esac
  done
  say ""
  if [[ -n "${AIVU_MOVED_FROM:-}" ]]; then
    say "PATH moved here from $AIVU_MOVED_FROM; your answers came along."
  else
    say "Found an install that is not finished yet (started ${STATE_STARTED:-earlier})."
    say "Picking up where it stopped; your answers are kept."
  fi
  if [[ -z "${AIVU_MOVED_FROM:-}" ]] || (( n_done + n_skip )); then
    say "  Finished steps: $n_done$( (( n_skip )) && echo ", skipped: $n_skip (tried again now)")"
  fi
  [[ -n "$STATE_LAST_STEP" ]] && say "  Stopped during: ${STEP_TITLE[$STATE_LAST_STEP]:-$STATE_LAST_STEP}"
  say "  (To change your answers instead, run bash install.sh --reconfigure.)"
}

# ---- plan (S8: machine-wide changes are printed before they happen) -------------
print_plan() {
  local s n=0 mark any_global=0
  heading "Your answers"
  say "  Reach PATH:    $(exposure_label "${ANSWERS[exposure]}")"
  say "  AI:            $(ai_label "${ANSWERS[ai]}")$([[ ${ANSWERS[skip_models]} == 1 && ${ANSWERS[ai]} == local ]] && echo ', models not downloaded (--skip-models)')"
  say "  Admin:         ${ANSWERS[admin_email]:-(not set)}"
  say "  Narration:     $(narration_label "${ANSWERS[narration]}")"
  say "  Demo course:   ${ANSWERS[demo]}"
  say "  Install type:  ${ANSWERS[profile]}, in $APP_DIR"
  if [[ "${ANSWERS[profile]}" == server-* && "$M_OS_ID" != ubuntu ]]; then
    warn "Server installs are supported on Ubuntu 22.04 and 24.04; on ${M_OS_PRETTY:-this system} it is best-effort."
  fi
  if [[ -n "$M_PORT_CONFLICTS" && "${ANSWERS[profile]}" == server-* ]] \
     && systemctl --user is-active --quiet aivu.service 2>/dev/null; then
    # PATH's own "Only this computer" copy (./manage.sh exposure, or a move): step 4 stops it.
    note "  Port(s) $M_PORT_CONFLICTS are used by PATH itself (\"Only this computer\", aivu.service); step 4 stops it before starting the server."
  elif [[ -n "$M_PORT_CONFLICTS" ]]; then
    warn "Already in use on this machine: port(s) $M_PORT_CONFLICTS. The steps that need them will say what to do."
  fi
  heading "What happens next"
  for s in "${STEPS[@]}"; do
    n=$((n + 1)); mark=""
    if [[ "${STEP_STATUS[$s]:-}" == "done" ]]; then
      mark="  (done earlier)"
    elif step_is_global "$s"; then
      mark="  * changes system settings"; any_global=1
    fi
    say "  $n. ${STEP_TITLE[$s]}$mark"
  done
  if (( any_global )); then
    say ""
    say "  * These steps install packages or change system-wide settings, so they may"
    say "    ask for your sudo password. Everything else stays inside $APP_DIR."
  fi
}

# ---- running -------------------------------------------------------------------
on_interrupt() {
  trap - INT TERM
  say ""
  if [[ -n "$CURRENT_STEP" ]]; then
    STATE_LAST_STEP="$CURRENT_STEP"
    state_save
    warn "Interrupted during: ${STEP_TITLE[$CURRENT_STEP]}."
  else
    warn "Interrupted."
  fi
  say "Your answers and finished steps are saved. Run bash install.sh again to continue from here."
  exit 130
}

run_all_steps() {
  local s
  trap on_interrupt INT TERM
  VERSIONS[path]="$(git -C "$ROOT" describe --tags --always --dirty 2>/dev/null || echo unknown)"
  VERSIONS[installer_state]="$STATE_FORMAT"
  for s in "${STEPS[@]}"; do run_step "$s"; done
  CURRENT_STEP=""
  STATE_LAST_STEP=""
  state_save
  trap - INT TERM
}

run_step() {
  local s="$1" rc answer verify_fn
  local title="${STEP_TITLE[$s]}"
  CURRENT_STEP="$s"
  say ""
  if [[ "${STEP_STATUS[$s]:-}" == "done" ]]; then
    ok "$title (done earlier)"
    return 0
  fi
  if "step_${s}_check"; then
    ok "$title (already in place)"
    state_mark "$s" "done"
    return 0
  fi
  verify_fn="step_${s}_verify"
  declare -F "$verify_fn" >/dev/null || verify_fn="step_${s}_check"
  while true; do
    FAIL=""; FAIL_DETAIL=""
    step_line "$title"
    STATE_LAST_STEP="$s"
    rc=0; "step_${s}_do" || rc=$?
    if (( rc == 4 )); then
      note "  Not built yet in this version (arrives in phase ${STEP_PHASE[$s]:-?}); skipped."
      state_mark "$s" skipped "not built yet in this version"
      return 0
    fi
    if (( rc == 0 )); then
      if "$verify_fn"; then
        ok "$title"
        state_mark "$s" "done"
        return 0
      fi
      FAIL="${FAIL:-verify}"
      FAIL_DETAIL="${FAIL_DETAIL:-it finished, but the check afterwards still fails}"
    fi
    FAIL="${FAIL:-unknown}"
    bad "$title failed: ${FAIL_DETAIL:-no details}"
    say "  Why:  $(failure_field "$FAIL" 2)"
    say "  Fix:  $(failure_field "$FAIL" 3)"
    if (( OPT_YES )); then
      answer=a
      say "Stopping (--yes never skips a failed step)."
    elif ! retry_helps "$FAIL"; then
      say "  Trying again cannot help here: the same thing would fail the same way."
      while true; do
        printf '[s]kip this step, or [a]bort? [a]: '
        read_line answer
        answer="${answer,,}"; answer="${answer:-a}"
        [[ "$answer" == s || "$answer" == a ]] && break
        say "Please type s or a."
      done
    else
      while true; do
        printf '[r]etry, [s]kip this step, or [a]bort? [r]: '
        read_line answer
        answer="${answer,,}"; answer="${answer:-r}"
        [[ "$answer" == r || "$answer" == s || "$answer" == a ]] && break
        say "Please type r, s or a."
      done
    fi
    case "$answer" in
      r) say ""; continue ;;
      s)
        warn "Skipped. It will be listed at the end, and the next run tries it again."
        state_mark "$s" skipped "$(failure_field "$FAIL" 2) ($FAIL_DETAIL)"
        return 0 ;;
      a)
        state_mark "$s" failed "$FAIL_DETAIL"
        say ""
        say "Stopped. Nothing finished so far is lost: fix the problem above, then run"
        say "bash install.sh again and it continues with this step."
        exit 3 ;;
    esac
  done
}

# ---- summary ---------------------------------------------------------------------
access_url() {
  local fe=$(( ${ANSWERS[port_base]:-8110} + 1 ))
  case "${ANSWERS[exposure]}" in
    domain) echo "https://${ANSWERS[domain]}" ;;
    ip) echo "https://${ANSWERS[ip]}" ;;
    *) echo "http://localhost:$fe" ;;
  esac
}

ai_cost_line() {
  case "${ANSWERS[ai]}" in
    local) echo "free; runs on this machine" ;;
    none) echo "none until you choose a provider in Admin → Model Router" ;;
    *) echo "pay per use; each user has a weekly budget (Admin → Budget Defaults)" ;;
  esac
}

print_summary() {
  local s skipped=() used_kb
  for s in "${STEPS[@]}"; do
    [[ "${STEP_STATUS[$s]:-}" == "done" ]] || skipped+=("$s")
  done
  used_kb=$(( M_DISK_START_KB - $(disk_avail_kb) ))
  (( used_kb < 0 )) && used_kb=0
  if (( ${#skipped[@]} == 0 )) && [[ -n "$OPT_STEPS" ]]; then
    banner "Done: $(IFS=,; echo "${STEPS[*]}")"
  elif (( ${#skipped[@]} == 0 )); then
    banner "PATH is installed"
  elif (( ${#skipped[@]} == ${#STEPS[@]} )); then
    banner "Nothing is installed yet"
  else
    banner "PATH is partly installed: ${#skipped[@]} step(s) still to do"
  fi
  local url
  url="$(access_url)"
  if [[ " ${STEPS[*]} " == *" services "* && "${STEP_STATUS[services]:-}" != "done" ]]; then
    url+="  (not running yet)"
  fi
  say "  Open:          $url"
  if [[ -n "${ANSWERS[admin_email]:-}" ]]; then
    if [[ " ${STEPS[*]} " == *" admin "* && "${STEP_STATUS[admin]:-}" != "done" ]]; then
      say "  Sign in:       ${ANSWERS[admin_email]} (account not created yet)"
    elif (( ADMIN_PASSWORD_GENERATED )); then
      say "  Sign in:       ${ANSWERS[admin_email]}, password $ADMIN_PASSWORD"
      say "                 (generated; shown only now, so store it somewhere safe)"
    else
      say "  Sign in:       ${ANSWERS[admin_email]} with the password you chose"
    fi
  fi
  say "  AI:            $(ai_label "${ANSWERS[ai]}"), $(ai_cost_line)"
  say "  Narration:     $(narration_label "${ANSWERS[narration]}")"
  say "  Demo course:   ${ANSWERS[demo]}"
  say "  Disk used:     $(kb_human "$used_kb")"
  [[ -n "${VERIFY_SUMMARY:-}" ]] && say "  Checks:        $VERIFY_SUMMARY (./manage.sh health runs them again)"
  if (( ${#skipped[@]} > 0 )); then
    say ""
    say "Still to do:"
    for s in "${skipped[@]}"; do
      say "  • ${STEP_TITLE[$s]}: ${STEP_NOTE[$s]:-skipped}"
    done
    say "  Run bash install.sh again to retry them (or --steps=$(IFS=,; echo "${skipped[*]}") for just these)."
  fi
  say ""
  if [[ -n "${AIVU_MOVED_FROM:-}" ]]; then
    say "PATH lives in $APP_DIR now (moved from $AIVU_MOVED_FROM). Run its commands there:"
    say "  cd $APP_DIR"
  else
    say "Commands worth knowing:"
  fi
  say "  ./manage.sh                                 start, stop, restart, health check, logs"
  say "  ./manage.sh user reset-password EMAIL       if the admin password is lost"
  say "  bash install.sh --reconfigure               change your answers later"
}
