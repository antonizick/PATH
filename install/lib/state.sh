# shellcheck shell=bash
# install.state.json: the answers, which steps are done or skipped, and
# versions, so a re-run resumes instead of starting over (spec §5). Mode 0600.
#
# No secrets are ever written here: the admin password and provider keys
# live only in memory, .env (0600) or the database (S3).
#
# The installer writes the file and is the only reader, so it is written
# one key per line and read back with plain bash (no jq on fresh machines).
# Values are restricted to printable text without quotes or backslashes.

STATE_FORMAT=1
declare -A ANSWERS=() STEP_STATUS=() STEP_NOTE=() VERSIONS=()
STATE_STARTED=""
STATE_LAST_STEP=""

state_clean() {  # strip what the one-key-per-line format cannot hold
  local v="${1//[$'\n\r\t']/ }"
  v="${v//\"/}"; v="${v//\\/}"
  printf '%s' "$v"
}

_state_section() {  # name assoc-array-name
  local name="$1" arr="$2" k first=1
  local -n ref="$arr"
  printf '  "%s": {' "$name"
  for k in $(printf '%s\n' "${!ref[@]}" | sort); do
    (( first )) && printf '\n' || printf ',\n'
    printf '    "%s": "%s"' "$k" "$(state_clean "${ref[$k]}")"
    first=0
  done
  (( first )) && printf '}' || printf '\n  }'
}

state_save() {
  [[ -z "$STATE_STARTED" ]] && STATE_STARTED="$(date '+%Y-%m-%d %H:%M %Z')"
  mkdir -p "$(dirname "$STATE_FILE")"
  local tmp="$STATE_FILE.tmp.$$"
  (
    umask 077
    {
      printf '{\n'
      printf '  "format": %s,\n' "$STATE_FORMAT"
      printf '  "started": "%s",\n' "$STATE_STARTED"
      printf '  "updated": "%s",\n' "$(date '+%Y-%m-%d %H:%M %Z')"
      printf '  "last_step": "%s",\n' "$(state_clean "$STATE_LAST_STEP")"
      _state_section answers ANSWERS; printf ',\n'
      _state_section steps STEP_STATUS; printf ',\n'
      _state_section step_notes STEP_NOTE; printf ',\n'
      _state_section versions VERSIONS; printf '\n'
      printf '}\n'
    } > "$tmp"
  )
  chmod 600 "$tmp"
  mv -f "$tmp" "$STATE_FILE"
}

# state_load: returns 1 when there is no saved install.
state_load() {
  [[ -f "$STATE_FILE" ]] || return 1
  local line section="" key val
  ANSWERS=(); STEP_STATUS=(); STEP_NOTE=(); VERSIONS=()
  while IFS= read -r line; do
    if [[ "$line" =~ ^\ \ \"([a-z_]+)\":\ \{ ]]; then
      section="${BASH_REMATCH[1]}"; continue
    fi
    if [[ "$line" =~ ^\ \ \} ]]; then section=""; continue; fi
    if [[ "$line" =~ ^\ *\"([A-Za-z0-9_.-]+)\":\ \"([^\"]*)\" ]]; then
      key="${BASH_REMATCH[1]}"; val="${BASH_REMATCH[2]}"
      case "$section" in
        answers) ANSWERS[$key]="$val" ;;
        steps) STEP_STATUS[$key]="$val" ;;
        step_notes) STEP_NOTE[$key]="$val" ;;
        versions) VERSIONS[$key]="$val" ;;
        "")
          case "$key" in
            started) STATE_STARTED="$val" ;;
            last_step) STATE_LAST_STEP="$val" ;;
          esac ;;
      esac
    fi
  done < "$STATE_FILE"
  return 0
}

state_mark() {  # step status [note]
  STEP_STATUS[$1]="$2"
  if [[ -n "${3:-}" ]]; then STEP_NOTE[$1]="$3"; else unset 'STEP_NOTE[$1]'; fi
  STATE_LAST_STEP="$1"
  state_save
}

# --reconfigure: new answers, and every step that depends on them runs again.
# Installed packages (deps) stay done.
state_reset_for_reconfigure() {
  local s
  ANSWERS=()
  for s in "${!STEP_STATUS[@]}"; do
    [[ "$s" == deps ]] && continue
    unset 'STEP_STATUS[$s]' 'STEP_NOTE[$s]'
  done
}
