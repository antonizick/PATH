# shellcheck shell=bash
# Flag parsing. Sets OPT_* variables; prints one line per problem to stderr and
# returns 1 if the flags are wrong. Spec §5 flags plus --narration (Q4),
# --dry-run and --steps (tests). install/tests/flags.sh drives it table-wise.

ALL_STEPS=(deps ai narration services exposure admin demo verify)

flags_reset() {
  OPT_EXPOSURE=""; OPT_DOMAIN=""; OPT_AI=""; OPT_NARRATION=""
  OPT_ADMIN_EMAIL=""; OPT_ADMIN_PASSWORD_FILE=""; OPT_DEMO=""
  OPT_SKIP_MODELS=0; OPT_PORT_BASE=""; OPT_APP_DIR=""; OPT_MOVE_TO=""; OPT_RECONFIGURE=0
  OPT_UNINSTALL=0; OPT_YES=0; OPT_DRY_RUN=0; OPT_STEPS=""; OPT_HELP=0
  OPT_START_AT_LOGIN=""; OPT_CONFIRM=""
}

parse_flags() {
  flags_reset
  local arg val errors=0
  for arg in "$@"; do
    val="${arg#*=}"
    case "$arg" in
      --exposure=domain:*)
        OPT_EXPOSURE=domain; OPT_DOMAIN="${val#domain:}"
        if ! valid_hostname "$OPT_DOMAIN"; then
          echo "--exposure=domain:HOST needs a domain name like path.example.com (got '$OPT_DOMAIN')" >&2; errors=1
        fi ;;
      --exposure=ip|--exposure=local) OPT_EXPOSURE="$val" ;;
      --exposure=*)
        echo "--exposure must be domain:HOST, ip or local (got '$val')" >&2; errors=1 ;;
      --ai=*)
        case "$val" in
          local|ollama) OPT_AI=local ;;
          openrouter|bedrock) OPT_AI="$val" ;;
          openai|openai-compatible) OPT_AI=openai ;;
          none|later) OPT_AI=none ;;
          *) echo "--ai must be local, openrouter, bedrock, openai or none (got '$val')" >&2; errors=1 ;;
        esac ;;
      --narration=*)
        case "$val" in
          piper|openrouter|elevenlabs) OPT_NARRATION="$val" ;;
          *) echo "--narration must be piper, openrouter or elevenlabs (got '$val')" >&2; errors=1 ;;
        esac ;;
      --admin-email=*)
        OPT_ADMIN_EMAIL="$val"
        if ! valid_email "$val"; then
          echo "--admin-email does not look like an email address: '$val'" >&2; errors=1
        fi ;;
      --admin-password-file=*)
        OPT_ADMIN_PASSWORD_FILE="$val"
        if [[ ! -r "$val" ]]; then
          echo "--admin-password-file: cannot read '$val'" >&2; errors=1
        fi ;;
      --with-demo)
        [[ "$OPT_DEMO" == no ]] && { echo "--with-demo and --no-demo contradict each other" >&2; errors=1; }
        OPT_DEMO=yes ;;
      --no-demo)
        [[ "$OPT_DEMO" == yes ]] && { echo "--with-demo and --no-demo contradict each other" >&2; errors=1; }
        OPT_DEMO=no ;;
      --skip-models) OPT_SKIP_MODELS=1 ;;
      --start-at-login) OPT_START_AT_LOGIN=yes ;;
      --no-start-at-login) OPT_START_AT_LOGIN=no ;;
      --port-base=*)
        OPT_PORT_BASE="$val"
        if ! [[ "$val" =~ ^[0-9]+$ ]] || (( val < 1024 || val > 65000 )); then
          echo "--port-base must be a number from 1024 to 65000 (got '$val')" >&2; errors=1
        fi ;;
      --app-dir=*)
        OPT_APP_DIR="$val"
        [[ -z "$val" ]] && { echo "--app-dir needs a directory" >&2; errors=1; } ;;
      --move-to=*)
        OPT_MOVE_TO="$val"
        [[ "$val" == /* && "$val" != / ]] || { echo "--move-to needs an absolute folder such as /opt/aivu (got '$val')" >&2; errors=1; } ;;
      --confirm=DELETE) OPT_CONFIRM=DELETE ;;   # --uninstall: the typed word, for scripts
      --confirm=*) echo "--confirm only takes the exact word DELETE" >&2; errors=1 ;;
      --reconfigure) OPT_RECONFIGURE=1 ;;
      --uninstall) OPT_UNINSTALL=1 ;;
      --yes|-y) OPT_YES=1 ;;
      --dry-run) OPT_DRY_RUN=1 ;;
      --steps=*)
        OPT_STEPS="$val"
        local s
        for s in ${val//,/ }; do
          if ! printf '%s\n' "${ALL_STEPS[@]}" | grep -qx -- "$s"; then
            echo "--steps: unknown step '$s' (steps: ${ALL_STEPS[*]})" >&2; errors=1
          fi
        done
        [[ -z "${val//,/}" ]] && { echo "--steps needs at least one step" >&2; errors=1; } ;;
      -h|--help) OPT_HELP=1 ;;
      *) echo "unknown flag: $arg" >&2; errors=1 ;;
    esac
  done
  return "$errors"
}

valid_hostname() {
  [[ "$1" =~ ^([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$ ]]
}

valid_email() {
  [[ "$1" =~ ^[^@[:space:]\"\\]+@[^@[:space:]\"\\]+\.[^@[:space:]\"\\]+$ ]]
}
