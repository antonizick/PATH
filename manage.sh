#!/usr/bin/env bash
# PATH service manager — interactive menu
# Run with:  ./manage.sh
#            ./manage.sh exposure [--exposure=domain:HOST|ip|local] [--yes]
#                 change how people reach PATH (installer question 1 again):
#                 Caddy, the origin settings and the cookie flags change together
#            ./manage.sh health [--only=N,…] [--json]   the verification suite (./verify.sh);
#                 exit code = number of failed checks
#            ./manage.sh user …  /  ./manage.sh invite …   (account recovery, invites)
#                 user change-email OLD NEW: correct a login's address (signs them out)
#            ./manage.sh demo install|remove|status [--email E]   the demo course
#            ./manage.sh backup [list | schedule show|apply|off|daily|weekly|set 'Sun 03:00']
#                 a bundle of the database, media, uploads and vector store (docs/guides/BACKUP.md)
#            ./manage.sh restore <bundle.tar> [--confirm=DELETE]   put a bundle back (asks before replacing data)
#            ./manage.sh update [--ref=TAG|BRANCH] [--yes] [--dry-run]   backup, pull, migrate, restart, verify
#            ./manage.sh uninstall [--yes] [--confirm=DELETE]   remove PATH; data only if you type DELETE
# ──────────────────────────────────────────────────────────────────────────────
# Thin menu wrapper around deploy.sh, which stays the single source of truth
# for how services actually start/stop/recover. This script only adds a
# ChessLoop-style status dashboard + menu on top.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEPLOY="$SCRIPT_DIR/deploy.sh"

# After the installer moved PATH (Phase 16g), this old folder hands over to the new one.
for _moved in "$SCRIPT_DIR"/MOVED-TO-*.txt; do
  [[ -f "$_moved" ]] || continue
  _to="$(sed -n 's/^Now in: //p' "$_moved" | head -1)"
  if [[ -n "$_to" && -x "$_to/manage.sh" ]]; then
    echo "PATH moved to $_to (see the MOVED-TO note here); running $_to/manage.sh." >&2
    exec "$_to/manage.sh" "$@"
  fi
done
if [[ -f "$SCRIPT_DIR/.env" ]]; then set -a; source "$SCRIPT_DIR/.env"; set +a; fi
BACKEND_PORT="${BACKEND_PORT:-8110}"
FRONTEND_PORT="${FRONTEND_PORT:-8111}"
DB_PORT="${DB_PORT:-5433}"
DB_CONTAINER="${DB_CONTAINER:-path-db}"

# ── Colours ───────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; DIM='\033[2m'; BOLD='\033[1m'; RESET='\033[0m'

# ── Helpers ───────────────────────────────────────────────────────────────────

# lsof can't see root-owned docker-proxy listeners when run unprivileged, so we
# also fall back to an actual TCP connect via bash /dev/tcp (mirrors deploy.sh).
port_listening() {
  lsof -iTCP:"$1" -sTCP:LISTEN -t >/dev/null 2>&1 && return 0
  (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && { exec 3>&- 3<&-; return 0; } || return 1
}

container_running() {
  docker ps --filter "name=$1" --format "{{.Status}}" 2>/dev/null | grep -q "Up"
}

# A listening port is not a working backend — see deploy.sh's backend_responding.
# A hung --reload parent keeps :8110 bound with no worker behind it, which this
# dashboard used to paint green while every request hung.
backend_responding() {
  curl -sf --max-time 3 "http://localhost:$BACKEND_PORT/api/ping" >/dev/null 2>&1
}

status_line() {
  local name="$1" up="$2" extra="$3"
  case "$up" in
    true) echo -e "  ${GREEN}●${RESET} ${BOLD}$name${RESET}  ${DIM}$extra${RESET}" ;;
    warn) echo -e "  ${YELLOW}●${RESET} ${BOLD}$name${RESET}  ${YELLOW}$extra${RESET}" ;;
    *)    echo -e "  ${RED}●${RESET} ${BOLD}$name${RESET}  ${DIM}stopped${RESET}" ;;
  esac
}

# ── Status ────────────────────────────────────────────────────────────────────

show_status() {
  echo ""
  echo -e "${CYAN}${BOLD}  PATH — service status${RESET}"
  echo    "  ──────────────────────────────────────"

  if container_running "$DB_CONTAINER"; then
    status_line "Postgres (db)        " true ":$DB_PORT"
  else
    status_line "Postgres (db)        " false ""
  fi

  if backend_responding; then
    status_line "Backend  (FastAPI)   " true ":$BACKEND_PORT"
  elif port_listening "$BACKEND_PORT"; then
    status_line "Backend  (FastAPI)   " warn \
      ":$BACKEND_PORT listening but NOT responding — hung reloader, use 5) force restart"
  else
    status_line "Backend  (FastAPI)   " false ""
  fi

  if port_listening "$FRONTEND_PORT"; then
    status_line "Frontend (SvelteKit) " true ":$FRONTEND_PORT"
  else
    status_line "Frontend (SvelteKit) " false ""
  fi

  echo -e "  ${DIM}Web UI:   ${FRONTEND_ORIGIN:-http://localhost:$FRONTEND_PORT}${RESET}"
  [[ "${ENABLE_API_DOCS:-true}" == true ]] && echo -e "  ${DIM}API docs: http://localhost:$BACKEND_PORT/docs${RESET}"
  echo ""
}

# ── Actions (delegate to deploy.sh) ──────────────────────────────────────────

do_start() {
  echo ""
  echo -e "${CYAN}${BOLD}  Starting services…${RESET}"
  "$DEPLOY" up
  echo ""
}

do_stop() {
  echo ""
  echo -e "${CYAN}${BOLD}  Stopping services…${RESET}"
  "$DEPLOY" stop
  echo ""
}

do_restart() {
  do_stop
  do_start
}

do_force_restart() {
  local with_db="$1"
  echo ""
  echo -e "${CYAN}${BOLD}  Force recovery restart…${RESET}"
  if [[ "$with_db" == "true" ]]; then
    "$DEPLOY" restart --db
  else
    "$DEPLOY" restart
  fi
  echo ""
}

do_health() {  # the verification suite (spec §8): one line per check, each failure with its fix
  echo ""
  "$SCRIPT_DIR/verify.sh" || true
  echo ""
}

view_logs() {
  echo -e "  ${DIM}PATH logs (journal) — press Ctrl-C to return${RESET}"
  trap 'echo ""' INT
  "$DEPLOY" logs || true
  trap - INT
}

view_db_logs() {
  echo -e "  ${DIM}Database logs — press Ctrl-C to return${RESET}"
  trap 'echo ""' INT
  docker logs -f "$DB_CONTAINER" 2>/dev/null || echo "  ($DB_CONTAINER not running)"
  trap - INT
}

# ── Menu ──────────────────────────────────────────────────────────────────────

draw_menu() {
  clear
  echo ""
  echo -e "  ${CYAN}${BOLD}╔══════════════════════════════════════╗${RESET}"
  echo -e "  ${CYAN}${BOLD}║          PATH  Service Manager        ║${RESET}"
  echo -e "  ${CYAN}${BOLD}╚══════════════════════════════════════╝${RESET}"
  show_status
  echo -e "  ${BOLD}What would you like to do?${RESET}"
  echo ""
  echo -e "     ${BOLD}1)${RESET}  Refresh status"
  echo -e "     ${BOLD}2)${RESET}  Start services   (Postgres + backend + frontend)"
  echo -e "     ${BOLD}3)${RESET}  Stop services"
  echo -e "     ${BOLD}4)${RESET}  Restart services  (stop → start)"
  echo -e "     ${BOLD}5)${RESET}  Force recovery restart  (kills stuck processes)"
  echo -e "     ${BOLD}6)${RESET}  Force recovery restart + recycle Postgres"
  echo -e "     ${BOLD}7)${RESET}  Health check  (the 20-check verification suite)"
  echo -e "     ${BOLD}8)${RESET}  View PATH logs   (backend + frontend, Ctrl-C to return)"
  echo -e "     ${BOLD}9)${RESET}  View database logs"
  echo -e "    ${BOLD}10)${RESET}  Change how people reach PATH  (exposure)"
  echo -e "    ${BOLD}11)${RESET}  Exit"
  echo ""
}

# ── Invites (Phase 1 — closed registration) ──────────────────────────────────
# Thin passthrough to the backend CLI, which is the one place that touches the
# DB — mirrors how deploy.sh is the single source of truth for service control.
cmd_invite() {
  local sub="${1:-}"; shift || true
  local py="$SCRIPT_DIR/backend/.venv/bin/python"
  [[ -x "$py" ]] || py=python3
  case "$sub" in
    create|list)
      ( cd "$SCRIPT_DIR/backend" && set -a && [[ -f .env ]] && source .env; set +a
        "$py" scripts/manage_invites.py "$sub" "$@" )
      ;;
    *)
      echo "usage: ./manage.sh invite [create [--hours N]|list]"
      exit 1
      ;;
  esac
}

# ── User recovery (Phase 1 — §6.5 admin recovery CLI) ────────────────────────
# Same thin passthrough as cmd_invite — the point of this CLI is that it works
# by touching the DB directly, so it still saves an owner who is locked out of
# the web UI entirely (lost authenticator, forgotten password, no SMTP in v1).
cmd_user() {
  local sub="${1:-}"; shift || true
  local py="$SCRIPT_DIR/backend/.venv/bin/python"
  [[ -x "$py" ]] || py=python3
  case "$sub" in
    reset-password|clear-mfa|list|disable|delete|create-admin|change-email)
      ( cd "$SCRIPT_DIR/backend" && set -a && [[ -f .env ]] && source .env; set +a
        "$py" scripts/manage_users.py "$sub" "$@" )
      ;;
    *)
      echo "usage: ./manage.sh user [reset-password <email>|clear-mfa <email>|list|disable <email>|delete <email>|create-admin <email> (password on stdin)|change-email <old> <new>]"
      exit 1
      ;;
  esac
}

# ── Demo course (Phase 11) ───────────────────────────────────────────────────
# backend/scripts/demo.py writes deck files and vectors, so on a server install it
# runs as the user that owns PATH's data (the `aivu` service user), never as root.
# That user cannot read .env (systemd reads it as root), so the settings this
# script loaded at the top reach it through the environment, never argv.
cmd_demo() {
  local sub="${1:-}"; shift || true
  case "$sub" in
    install|remove|status) ;;
    *) echo "usage: ./manage.sh demo [install|remove|status] [--email E] [--json]"; exit 1 ;;
  esac
  local py="$SCRIPT_DIR/backend/.venv/bin/python" owner run=() envfile="$SCRIPT_DIR/.env"
  [[ -x "$py" ]] || { echo "The backend is not installed (no backend/.venv); run ./install.sh first." >&2; exit 1; }
  owner="$(stat -c %U "$SCRIPT_DIR/backend/media" 2>/dev/null || id -un)"
  if [[ "$owner" != "$(id -un)" ]]; then
    [[ -r "$SCRIPT_DIR/.env" ]] || { echo "Run this as the user who installed PATH (it needs to read .env), with sudo rights." >&2; exit 1; }
    if (( EUID == 0 )); then run=(runuser -u "$owner" --); else run=(sudo -E -u "$owner"); fi
    run+=(env HOME="$(getent passwd "$owner" | cut -d: -f6)")
    envfile=/dev/null
  fi
  ( cd "$SCRIPT_DIR/backend" && "${run[@]}" env AIVU_ENV_FILE="$envfile" "$py" scripts/demo.py "$sub" "$@" )
}

run_menu() {
  while true; do
    draw_menu
    # End of input (Ctrl-D, or no terminal) leaves instead of redrawing forever.
    read -rp "  Enter choice [1-11]: " choice || { echo ""; exit 0; }
    echo ""
    case "$choice" in
      1)  : ;; # just redraw
      2)  do_start;               echo ""; read -rp "  Press Enter to continue…" ;;
      3)  do_stop;                echo ""; read -rp "  Press Enter to continue…" ;;
      4)  do_restart;             echo ""; read -rp "  Press Enter to continue…" ;;
      5)  do_force_restart false; echo ""; read -rp "  Press Enter to continue…" ;;
      6)  do_force_restart true;  echo ""; read -rp "  Press Enter to continue…" ;;
      7)  do_health;              read -rp "  Press Enter to continue…" ;;
      8)  view_logs ;;
      9)  view_db_logs ;;
      10) ( cmd_exposure ); echo ""; read -rp "  Press Enter to continue…" ;;
      11|q|Q)
        echo -e "  ${DIM}Goodbye.${RESET}"
        echo ""
        exit 0
        ;;
      *)
        echo -e "  ${RED}Invalid choice '$choice' — enter 1-11${RESET}"
        sleep 1
        ;;
    esac
  done
}

# ── Exposure (Phase 09) — installer question 1 again ─────────────────────────
# Re-asks "How will people reach this PATH?" and re-runs the installer's
# services and exposure steps with the new answer, so Caddy, FRONTEND_ORIGIN,
# MEDIA_COOKIE_SECURE (and the rest of install/lib/services.sh origin_env)
# change together. Deck links are relative (/media/...), so they keep working.
cmd_exposure() {
  set -euo pipefail
  # shellcheck disable=SC2034  # ROOT is read by the sourced installer libraries
  ROOT="$SCRIPT_DIR"
  local lib
  for lib in ui flags state machine questions runner docker; do
    # shellcheck source=/dev/null
    source "$SCRIPT_DIR/install/lib/$lib.sh"
  done
  # shellcheck source=install/lib/steps.sh
  source "${AIVU_STEP_LIB:-$SCRIPT_DIR/install/lib/steps.sh}"
  # shellcheck source=install/lib/location.sh
  source "$SCRIPT_DIR/install/lib/location.sh"
  ORIG_ARGS=("$@"); LOC_RERUN="./manage.sh exposure"
  parse_flags "$@" || { echo "usage: ./manage.sh exposure [--exposure=domain:HOST|ip|local] [--move-to=DIR] [--yes]" >&2; exit 2; }
  ui_keep_answers
  APP_DIR="$SCRIPT_DIR"
  STATE_FILE="$APP_DIR/install.state.json"
  if ! state_load; then
    bad "This PATH was not set up by install.sh ($STATE_FILE is missing)."
    say "Run bash install.sh first; it asks this question and sets everything up."
    exit 1
  fi
  local before
  # (an `if`, not `&& echo`: a false test as the last command would end the run under set -e)
  before="$(exposure_label "${ANSWERS[exposure]:-local}")"
  if [[ -n "${ANSWERS[domain]:-}${ANSWERS[ip]:-}" && "${ANSWERS[exposure]:-local}" != local ]]; then before+=" ($(exposure_host))"; fi
  banner "How people reach PATH"
  say "Now: $before"
  unset 'ANSWERS[exposure]' 'ANSWERS[domain]' 'ANSWERS[ip]'
  ask_q1
  # shellcheck disable=SC2034  # read by build_step_list (install/lib/runner.sh)
  OPT_STEPS="services,exposure"
  derive_profile
  # A server answer from a folder the service user cannot read: offer the move (ADR-0046).
  location_check exposure
  say ""
  if [[ "${ANSWERS[exposure]}" != local ]]; then say "Changing to: $(exposure_label "${ANSWERS[exposure]}") ($(exposure_host))"
  else say "Changing to: $(exposure_label local)"; fi
  print_plan
  confirm "Apply this change?" Y || { say "Nothing was changed."; exit 3; }
  unset 'STEP_STATUS[services]' 'STEP_NOTE[services]' 'STEP_STATUS[exposure]' 'STEP_NOTE[exposure]'
  state_save
  run_all_steps
  say ""
  ok "PATH is now reached at $(access_url)"
}

# ── Lifecycle (Phase 12): backup, restore, update, uninstall ─────────────────
# One library does the work (install/lib/lifecycle.sh); it is shared with install.sh.
cmd_lifecycle() {
  local lcmd="$1"; shift
  local lib
  # shellcheck disable=SC2034  # ROOT is read by the sourced installer libraries
  ROOT="$SCRIPT_DIR"; APP_DIR="$SCRIPT_DIR"; STATE_FILE="$APP_DIR/install.state.json"
  for lib in ui flags state machine questions runner docker; do
    # shellcheck source=/dev/null
    source "$SCRIPT_DIR/install/lib/$lib.sh"
  done
  # shellcheck source=install/lib/steps.sh
  source "${AIVU_STEP_LIB:-$SCRIPT_DIR/install/lib/steps.sh}"
  # shellcheck source=install/lib/lifecycle.sh
  source "$SCRIPT_DIR/install/lib/lifecycle.sh"
  lc_flags "$@"
  OPT_YES="$LC_YES"
  case "$lcmd" in
    backup)
      case "${LC_ARGS[0]:-}" in
        list) lc_need_install && lc_list ;;
        schedule) lc_schedule "${LC_ARGS[@]:1}" ;;
        ""|--scheduled|--label=*) lc_backup "${LC_ARGS[@]}" ;;
        *) echo "usage: ./manage.sh backup [--label=TEXT] | list | schedule [show|apply|off|daily|weekly|set 'Sun 03:00']"; return 2 ;;
      esac ;;
    restore) lc_restore "${LC_ARGS[@]}" ;;
    update)
      if [[ "${LC_ARGS[0]:-}" == --continue ]]; then lc_need_install && lc_update_finish
      else lc_update "${LC_ARGS[@]}"; fi ;;
    uninstall) lc_uninstall ;;
  esac
}

case "${1:-}" in
  backup|restore|update|uninstall) lcmd="$1"; shift; cmd_lifecycle "$lcmd" "$@"; exit $? ;;
  help|-h|--help) sed -n '3,16s/^# \{0,1\}//p' "$0"; exit 0 ;;
  "") ;;
  exposure|health|invite|demo|user) ;;
  *) echo "unknown command '$1'; ./manage.sh help lists the commands" >&2; exit 2 ;;
esac

if [[ "${1:-}" == "exposure" ]]; then
  shift
  cmd_exposure "$@"
  exit $?
fi

if [[ "${1:-}" == "health" ]]; then
  shift
  exec "$SCRIPT_DIR/verify.sh" "$@"
fi

if [[ "${1:-}" == "invite" ]]; then
  shift
  cmd_invite "$@"
  exit $?
fi

if [[ "${1:-}" == "demo" ]]; then
  shift
  cmd_demo "$@"
  exit $?
fi

if [[ "${1:-}" == "user" ]]; then
  shift
  cmd_user "$@"
  exit $?
fi

run_menu
