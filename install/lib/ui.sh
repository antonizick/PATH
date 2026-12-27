# shellcheck shell=bash
# Output and input for the installer. Everything the user sees goes through
# here so the tone stays the same and the tests can read it as plain text.
#
# Input comes from stdin. When stdin is not a terminal (tests, CI, a pipe)
# the answer is echoed after the prompt so a transcript reads like the
# conversation it was.

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  C_BOLD=$'\e[1m'; C_DIM=$'\e[2m'; C_RED=$'\e[31m'; C_GREEN=$'\e[32m'
  C_YELLOW=$'\e[33m'; C_CYAN=$'\e[36m'; C_RESET=$'\e[0m'
else
  C_BOLD=""; C_DIM=""; C_RED=""; C_GREEN=""; C_YELLOW=""; C_CYAN=""; C_RESET=""
fi

say()  { printf '%s\n' "$*"; }
note() { printf '%s%s%s\n' "$C_DIM" "$*" "$C_RESET"; }
warn() { printf '%s! %s%s\n' "$C_YELLOW" "$*" "$C_RESET"; }
ok()   { printf '%s✓%s %s\n' "$C_GREEN" "$C_RESET" "$*"; }
bad()  { printf '%s✗%s %s\n' "$C_RED" "$C_RESET" "$*"; }
step_line() { printf '%s▸%s %s\n' "$C_CYAN" "$C_RESET" "$*"; }

banner() {
  printf '\n%s══ %s ══%s\n\n' "$C_BOLD" "$1" "$C_RESET"
}

heading() {
  printf '\n%s%s%s\n' "$C_BOLD" "$1" "$C_RESET"
}

# Answers come from AIVU_IN. ui_keep_answers moves them to fd 3 and gives every
# program the installer runs /dev/null as stdin, so none of them can swallow an
# answer or a key typed ahead (one did on Ubuntu, Phase 16g; sudo asks on the
# terminal itself). ui_release_answers puts stdin back before an exec.
AIVU_IN=0
ui_keep_answers() { exec 3<&0 0</dev/null; AIVU_IN=3; }
ui_release_answers() { if (( AIVU_IN == 3 )); then exec 0<&3 3<&-; AIVU_IN=0; fi; }

# read_line VAR: one line of input; stdin closing means the user is gone.
read_line() {
  local __var="$1" __line
  if ! IFS= read -r -u "$AIVU_IN" __line; then
    printf '\n'
    say "No more input; stopping. Progress so far is saved: run bash install.sh again to continue."
    exit 3
  fi
  [[ -t "$AIVU_IN" ]] || printf '%s\n' "$__line"
  printf -v "$__var" '%s' "$__line"
}

# read_secret VAR: like read_line, but nothing is shown.
read_secret() {
  local __var="$1" __line
  if [[ -t "$AIVU_IN" ]]; then
    IFS= read -rs -u "$AIVU_IN" __line || { printf '\n'; exit 3; }
    printf '\n'
  else
    if ! IFS= read -r -u "$AIVU_IN" __line; then
      printf '\n'
      say "No more input; stopping. Progress so far is saved: run bash install.sh again to continue."
      exit 3
    fi
    printf '********\n'
  fi
  printf -v "$__var" '%s' "$__line"
}

# ask VAR "Prompt" DEFAULT: free text; Enter takes the default.
ask() {
  local __var="$1" __prompt="$2" __default="${3:-}" __ans
  if [[ -n "$__default" ]]; then
    printf '%s [%s]: ' "$__prompt" "$__default"
  else
    printf '%s: ' "$__prompt"
  fi
  read_line __ans
  [[ -z "$__ans" ]] && __ans="$__default"
  printf -v "$__var" '%s' "$__ans"
}

# choose VAR "Prompt" DEFAULT MAX: a number from 1 to MAX.
choose() {
  local __var="$1" __prompt="$2" __default="$3" __max="$4" __ans
  while true; do
    printf '%s [%s]: ' "$__prompt" "$__default"
    read_line __ans
    [[ -z "$__ans" ]] && __ans="$__default"
    if [[ "$__ans" =~ ^[0-9]+$ ]] && (( __ans >= 1 && __ans <= __max )); then
      printf -v "$__var" '%s' "$__ans"
      return 0
    fi
    say "Please type a number from 1 to $__max."
  done
}

# confirm "Question?" Y|N: yes/no; --yes answers yes.
confirm() {
  local __prompt="$1" __default="${2:-Y}" __ans __hint="Y/n"
  [[ "$__default" == N ]] && __hint="y/N"
  if (( ${OPT_YES:-0} )); then
    printf '%s [%s]: yes (--yes)\n' "$__prompt" "$__hint"
    return 0
  fi
  while true; do
    printf '%s [%s]: ' "$__prompt" "$__hint"
    read_line __ans
    [[ -z "$__ans" ]] && __ans="$__default"
    case "${__ans,,}" in
      y|yes) return 0 ;;
      n|no)  return 1 ;;
      *) say "Please answer y or n." ;;
    esac
  done
}
