#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH installer: answer five questions, get a working PATH.
#
#   bash install.sh                       interactive install (or resume one)
#   bash install.sh --yes --admin-email=you@example.com
#                                         no questions; flags or defaults
#
# Flags:
#   --exposure=domain:HOST|ip|local   how people reach PATH (Q1)
#   --ai=local|openrouter|bedrock|openai|none
#                                     AI provider (Q2); ollama = local,
#                                     openai-compatible = openai, later = none
#   --admin-email=EMAIL               first administrator (Q3)
#   --admin-password-file=FILE        read the admin password from FILE
#   --narration=piper|openrouter|elevenlabs   narration voice (Q4)
#   --with-demo | --no-demo           demo course (Q5)
#   --skip-models                     do not download local AI models
#   --start-at-login | --no-start-at-login
#                                     "Only this computer": start PATH when you
#                                     log in (default: no; you start it yourself)
#   --port-base=N                     backend on N, frontend on N+1 (default 8110)
#   --app-dir=DIR                     where PATH lives (default: this folder)
#   --move-to=DIR                     move PATH to DIR first (answers, .env and data
#                                     come along; this folder is kept), then go on
#                                     there. Server answers from a folder the
#                                     service user cannot read offer /opt/aivu.
#   --reconfigure                     ask the questions again and redo the setup
#   --uninstall                       remove PATH; the data is deleted only if you type DELETE
#   --confirm=DELETE                  with --uninstall --yes: delete the data too (a script's typed answer)
#   --yes, -y                         never ask: use flags, else the defaults
#   --dry-run                         ask, show the plan, change nothing
#   --steps=a,b                       run only these steps (deps ai narration
#                                     services exposure admin demo verify)
#   -h, --help                        this text
#
# Defaults with --yes: exposure local, ai none (set it later in Admin), Piper,
# demo course yes, a generated admin password printed once at the end.
# --yes needs --admin-email when the admin step runs.
#
# On an install that is already finished, running this again updates it
# (backup first, git pull, migrate, restart, verify): same as ./manage.sh update.
#
# Exit codes: 0 done · 1 this machine fails a hard requirement · 2 bad flags
# · 3 stopped at your request · 130 interrupted (run again to resume).
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail
# shellcheck source-path=SCRIPTDIR

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# shellcheck source=install/lib/ui.sh
source "$ROOT/install/lib/ui.sh"
# shellcheck source=install/lib/flags.sh
source "$ROOT/install/lib/flags.sh"
# shellcheck source=install/lib/state.sh
source "$ROOT/install/lib/state.sh"
# shellcheck source=install/lib/machine.sh
source "$ROOT/install/lib/machine.sh"
# shellcheck source=install/lib/questions.sh
source "$ROOT/install/lib/questions.sh"
# shellcheck source=install/lib/runner.sh
source "$ROOT/install/lib/runner.sh"
# shellcheck source=install/lib/docker.sh
source "$ROOT/install/lib/docker.sh"
# The step library is swappable so the tests can run the whole flow with
# mocked steps (install/tests/). Real installs always use install/lib/steps.sh.
# shellcheck source=install/lib/steps.sh
source "${AIVU_STEP_LIB:-$ROOT/install/lib/steps.sh}"
# shellcheck source=install/lib/services.sh
source "$ROOT/install/lib/services.sh"
# shellcheck source=install/lib/lifecycle.sh
source "$ROOT/install/lib/lifecycle.sh"
# shellcheck source=install/lib/location.sh
source "$ROOT/install/lib/location.sh"

usage() { sed -n '2,42p' "$ROOT/install.sh" | sed 's/^# \{0,1\}//'; }

main() {
  ORIG_ARGS=("$@")
  parse_flags "$@" || { echo "Run 'bash install.sh --help' for the flags." >&2; exit 2; }
  local moved
  if [[ -z "$OPT_APP_DIR" ]] && moved="$(loc_moved_to "$ROOT")"; then
    say "PATH moved to $moved (see the MOVED-TO note here); running the installer there."
    cd "$moved" && exec bash "$moved/install.sh" "$@"
  fi
  if (( OPT_HELP )); then usage; exit 0; fi
  if (( OPT_UNINSTALL )); then
    local uargs=(uninstall); (( OPT_YES )) && uargs+=(--yes); [[ -n "$OPT_CONFIRM" ]] && uargs+=(--confirm=DELETE)
    exec "${OPT_APP_DIR:-$ROOT}/manage.sh" "${uargs[@]}"
  fi

  APP_DIR="${OPT_APP_DIR:-$ROOT}"
  STATE_FILE="$APP_DIR/install.state.json"
  ui_keep_answers

  banner "PATH installer"
  machine_preflight || exit 1

  local resuming=0
  if state_load; then
    if (( OPT_RECONFIGURE )); then
      state_reset_for_reconfigure
      say "Asking the questions again (--reconfigure). Installed packages are kept."
    elif [[ -z "$OPT_STEPS" ]] && install_is_finished; then
      say ""
      say "PATH is already installed here (version ${VERSIONS[path]:-unknown}); every step is done."
      say "Updating it: a backup first, then the new version, then the checks. (--reconfigure asks the questions again.)"
      local uargs=(update); (( OPT_YES )) && uargs+=(--yes)
      ui_release_answers
      exec "$APP_DIR/manage.sh" "${uargs[@]}"
    else
      resuming=1
      describe_resume
    fi
  fi

  check_admin_flags || exit 2
  ask_questions
  derive_profile
  # Before any step and before the plan names a folder that cannot work (ADR-0046).
  location_check install

  print_plan
  if (( OPT_DRY_RUN )); then
    say ""
    say "Dry run: nothing was changed and no answers were saved."
    exit 0
  fi
  if (( ! resuming )) || (( OPT_RECONFIGURE )); then
    confirm "Start the install?" Y || { say "Stopped before changing anything."; exit 3; }
  else
    confirm "Continue?" Y || { say "Stopped. Run bash install.sh again whenever you are ready."; exit 3; }
  fi

  state_save
  run_all_steps
  print_summary
}

main "$@"
