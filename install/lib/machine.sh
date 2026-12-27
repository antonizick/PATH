# shellcheck shell=bash
# What the installer knows about this machine. preflight.sh does the
# detection (pure, read-only); this file reads its --json report and adds
# the few facts the questions need (VRAM, this machine's address, DNS).
#
# Test hooks (never set on a real install):
#   AIVU_PREFLIGHT_FIXTURE=DIR  passed to preflight.sh --fixture
#   AIVU_FAKE_IP=ADDR           this machine's IPv4 address
#   AIVU_FAKE_DNS=ADDR|none     what a domain resolves to
#   AIVU_FAKE_DISK_FILE=FILE    free disk in KB, read from FILE

M_OS_ID=""; M_OS_VERSION=""; M_OS_PRETTY=""; M_CPUS=0; M_RAM_KB=0
M_DISK_KB=0; M_GPU_HW=false; M_GPU_DRIVER=false; M_VRAM_MB=0
M_PORT_CONFLICTS=""; M_DISK_START_KB=0

_json_get() {  # json key -> raw scalar value (strings unquoted)
  local v
  v="$(printf '%s' "$1" | grep -o "\"$2\":[^,}]*" | head -1 | cut -d: -f2-)"
  v="${v#\"}"; printf '%s' "${v%\"}"
}

machine_preflight() {
  local args=(--json "--app-dir=$APP_DIR") json rc=0
  [[ -n "${AIVU_PREFLIGHT_FIXTURE:-}" ]] && args+=("--fixture=$AIVU_PREFLIGHT_FIXTURE")
  json="$("$ROOT/preflight.sh" "${args[@]}" 2>/dev/null)" || rc=$?
  if [[ -z "$json" ]]; then
    bad "Could not inspect this machine (preflight.sh printed nothing, exit $rc)."
    say "  Run ./preflight.sh yourself to see why."
    return 1
  fi

  M_OS_ID="$(_json_get "$json" id)"
  M_OS_VERSION="$(_json_get "$json" version_id)"
  M_OS_PRETTY="$(_json_get "$json" pretty_name)"
  M_CPUS="$(_json_get "$json" cpu_count)"
  M_RAM_KB="$(_json_get "$json" ram_kb)"
  M_DISK_KB="$(_json_get "$json" disk_avail_kb)"
  M_GPU_HW="$(_json_get "$json" hardware)"
  M_GPU_DRIVER="$(_json_get "$json" driver)"
  M_VRAM_MB="$(_json_get "$json" vram_mb)"; M_VRAM_MB="${M_VRAM_MB:-0}"
  M_PORT_CONFLICTS="$(printf '%s' "$json" | grep -o '"reserved_port_conflicts":\[[^]]*\]' | sed 's/.*\[//; s/\]//; s/,/ /g')"
  M_DISK_START_KB="$(disk_avail_kb)"

  say "This machine: ${M_OS_PRETTY:-unknown Linux}, ${M_CPUS} CPU cores, $(kb_human "$M_RAM_KB") memory, $(kb_human "$M_DISK_KB") free disk"
  say "              $(gpu_phrase)"

  if [[ "$(_json_get "$json" ok)" != true ]]; then
    local failures
    failures="$(printf '%s' "$json" | sed -n 's/.*"failures":\[\(.*\)\],"ok".*/\1/p' | sed 's/^"//; s/"$//; s/","/\n/g')"
    say ""
    bad "This machine does not meet PATH's minimum requirements:"
    while IFS= read -r f; do [[ -n "$f" ]] && say "  • ${f//\\\"/\"}"; done <<<"$failures"
    say ""
    say "Nothing was changed. Fix the item(s) above and run bash install.sh again."
    return 1
  fi
  return 0
}

gpu_phrase() {
  if [[ "$M_GPU_HW" != true ]]; then
    printf 'No NVIDIA GPU found'
  elif [[ "$M_GPU_DRIVER" != true ]]; then
    printf 'NVIDIA GPU found, but its driver is not working'
  elif (( M_VRAM_MB > 0 )); then
    printf 'NVIDIA GPU with %s GB of video memory' "$(( (M_VRAM_MB + 512) / 1024 ))"
  else
    printf 'NVIDIA GPU (video memory unknown)'
  fi
}

kb_human() {  # KB -> "31 GB" / "740 MB"
  local kb="${1:-0}"
  if (( kb >= 1048576 )); then
    printf '%s GB' "$(( (kb + 524288) / 1048576 ))"
  else
    printf '%s MB' "$(( (kb + 512) / 1024 ))"
  fi
}

disk_avail_kb() {
  if [[ -n "${AIVU_FAKE_DISK_FILE:-}" ]]; then cat "$AIVU_FAKE_DISK_FILE"; return; fi
  local target="$APP_DIR"
  while [[ ! -d "$target" ]]; do target="$(dirname "$target")"; done
  df -k --output=avail "$target" | tail -1 | tr -d ' '
}

# This machine's main IPv4 address (the one its default route uses; sends nothing).
machine_ip() {
  if [[ -n "${AIVU_FAKE_IP:-}" ]]; then printf '%s' "$AIVU_FAKE_IP"; return; fi
  ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -1
}

machine_ips() {  # every local IPv4 address, one per line
  if [[ -n "${AIVU_FAKE_IP:-}" ]]; then printf '%s\n' "$AIVU_FAKE_IP"; return; fi
  ip -4 -o addr show 2>/dev/null | awk '{sub(/\/.*/, "", $4); print $4}'
}

resolve_domain() {  # IPv4 addresses a name resolves to, space-separated
  if [[ -n "${AIVU_FAKE_DNS:-}" ]]; then
    [[ "$AIVU_FAKE_DNS" == none ]] || printf '%s' "$AIVU_FAKE_DNS"
    return
  fi
  getent ahostsv4 "$1" 2>/dev/null | awk '{print $1}' | sort -u | tr '\n' ' ' | sed 's/ $//'
}

is_desktop() { [[ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]]; }
