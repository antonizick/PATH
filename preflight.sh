#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH — preflight: know the machine before touching it.
#
#   ./preflight.sh                      # inspect this machine, human report
#   ./preflight.sh --json               # same, machine-readable (for install.sh)
#   ./preflight.sh --app-dir=/opt/aivu  # check a non-default install location
#   ./preflight.sh --fixture=DIR        # read facts from DIR instead of the
#                                        # real system (testing only)
#
# Pure detection. Runs no command that changes state, writes no file, starts
# no service. Exits 0 when every hard gate passes; exits 1 and names the gate
# when one does not, so install.sh never fails 80% of the way through instead.
#
# docs/history/DEPLOYMENT_PLAN.md §9 Phase 3 / §8 (floors) is the spec this implements.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail

# ---- §8 floors --------------------------------------------------------------
DISK_FLOOR_KB=$((4 * 1024 * 1024))   # ~4 GB, Bedrock path
# ~4 GB, Bedrock path. A machine sold as "4 GB" reports less in MemTotal (the kernel
# and firmware keep some: a 4 GiB Ubuntu VM shows about 3.8 GiB), so the floor is 3.5 GiB.
RAM_FLOOR_KB=$((7 * 512 * 1024))
LOCAL_MODEL_DISK_ADVISORY_KB=$((30 * 1024 * 1024))  # ~30 GB, full local-model path
LOCAL_MODEL_VRAM_ADVISORY_GB=24

# PATH's reserved block, not just its own ports (§9 Phase 3):
# backend, frontend, image-gen, xtts, postgres, ollama.
RESERVED_PORTS=(8110 8111 8112 8300 5433 11434)

APP_DIR="/opt/aivu"
JSON_OUT=0
FIXTURE_DIR=""

usage() {
  sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
}

for arg in "$@"; do
  case "$arg" in
    --app-dir=*) APP_DIR="${arg#*=}" ;;
    --fixture=*) FIXTURE_DIR="${arg#*=}" ;;
    --json) JSON_OUT=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

# ---- fixture-aware probes ---------------------------------------------------
# Every fact this script reports comes through one of these. Set
# PREFLIGHT_FIXTURE_DIR (via --fixture) to a directory of recorded fixture
# files and every probe below reads from there instead of the real machine —
# that is the entire testing strategy: no container or VM stands in for
# Ubuntu 22.04/24.04/WSL2/a GPU box, a fixture file does.
probe_file() {  # $1 = fixture filename, $2.. = real command to run instead
  local fname="$1"; shift
  if [[ -n "$FIXTURE_DIR" ]]; then
    [[ -f "$FIXTURE_DIR/$fname" ]] && cat "$FIXTURE_DIR/$fname"
    return 0
  fi
  "$@" 2>/dev/null || true
}

get_nproc() {
  if [[ -n "$FIXTURE_DIR" ]]; then cat "$FIXTURE_DIR/nproc"; else nproc; fi
}

get_disk_avail_kb() {
  if [[ -n "$FIXTURE_DIR" ]]; then cat "$FIXTURE_DIR/disk-kb"; return; fi
  local target="$APP_DIR"
  while [[ ! -d "$target" ]]; do target="$(dirname "$target")"; done
  df -k --output=avail "$target" | tail -1 | tr -d ' '
}

get_gpu_smi_out() {
  if [[ -n "$FIXTURE_DIR" ]]; then
    [[ -f "$FIXTURE_DIR/nvidia-smi" ]] && cat "$FIXTURE_DIR/nvidia-smi"
    return 0
  fi
  command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L 2>/dev/null || true
}

get_vram_mb() {  # total video memory of the first NVIDIA GPU, 0 if unknown
  if [[ -n "$FIXTURE_DIR" ]]; then
    [[ -f "$FIXTURE_DIR/nvidia-vram-mb" ]] && cat "$FIXTURE_DIR/nvidia-vram-mb" || echo 0
    return 0
  fi
  local mb=""
  command -v nvidia-smi >/dev/null 2>&1 \
    && mb="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -dc '0-9')"
  echo "${mb:-0}"
}

get_gpu_runtime() {
  if [[ -n "$FIXTURE_DIR" ]]; then
    [[ -f "$FIXTURE_DIR/docker-nvidia" ]] && cat "$FIXTURE_DIR/docker-nvidia" || echo no
    return 0
  fi
  if command -v docker >/dev/null 2>&1 && docker info 2>/dev/null | grep -qi nvidia; then
    echo yes
  else
    echo no
  fi
}

get_pythons() {
  if [[ -n "$FIXTURE_DIR" ]]; then
    [[ -f "$FIXTURE_DIR/pythons" ]] && cat "$FIXTURE_DIR/pythons"
    return 0
  fi
  local bin
  for bin in python3 python3.12 python3.11; do
    if command -v "$bin" >/dev/null 2>&1; then
      echo "$bin $("$bin" --version 2>&1 | awk '{print $2}')"
    fi
  done
}

get_app_dir_state() {  # "existing" (update mode) or "fresh"
  if [[ -n "$FIXTURE_DIR" ]]; then
    [[ -f "$FIXTURE_DIR/app-dir-state" ]] && cat "$FIXTURE_DIR/app-dir-state" || echo fresh
    return 0
  fi
  [[ -f "$APP_DIR/install.state.json" ]] && echo existing || echo fresh
}

# ---- gather facts ------------------------------------------------------------
os_release="$(probe_file os-release cat /etc/os-release)"
proc_version="$(probe_file proc-version cat /proc/version)"
meminfo="$(probe_file meminfo cat /proc/meminfo)"
lspci_out="$(probe_file lspci lspci)"
docker_ps_out="$(probe_file docker-ps docker ps -a --format '{{.Names}}')"
ss_out="$(probe_file ss ss -tln)"
smi_out="$(get_gpu_smi_out)"
gpu_runtime="$(get_gpu_runtime)"
vram_mb="$(get_vram_mb)"
pythons_out="$(get_pythons | paste -sd, - | sed 's/,/, /g')"
app_dir_state="$(get_app_dir_state)"
nproc_count="$(get_nproc)"
disk_avail_kb="$(get_disk_avail_kb)"
arch="$(uname -m)"

os_id="$(printf '%s\n' "$os_release" | awk -F= '$1=="ID"{gsub(/"/,"",$2); print $2}')"
os_version="$(printf '%s\n' "$os_release" | awk -F= '$1=="VERSION_ID"{gsub(/"/,"",$2); print $2}')"
os_pretty="$(printf '%s\n' "$os_release" | awk -F= '$1=="PRETTY_NAME"{gsub(/"/,"",$2); print $2}')"

is_wsl=no
[[ "$proc_version" == *[Mm]icrosoft* ]] && is_wsl=yes

ram_kb="$(printf '%s\n' "$meminfo" | awk '/^MemTotal:/{print $2}')"
ram_kb="${ram_kb:-0}"

gpu_hw=no
printf '%s\n' "$lspci_out" | grep -qi nvidia && gpu_hw=yes

gpu_driver=no
[[ -n "$smi_out" && "$smi_out" != *ABSENT* ]] && gpu_driver=yes
[[ "$gpu_driver" == yes ]] || vram_mb=0

# ---- listening sockets -------------------------------------------------------
declare -a occupied_ports=()
while IFS= read -r line; do
  [[ -z "$line" || "$line" == State* ]] && continue
  local_addr="$(awk '{print $4}' <<<"$line")"
  [[ -z "$local_addr" ]] && continue
  occupied_ports+=("${local_addr##*:}")
done <<<"$ss_out"

declare -a reserved_conflicts=()
for p in "${RESERVED_PORTS[@]}"; do
  for op in "${occupied_ports[@]+"${occupied_ports[@]}"}"; do
    [[ "$op" == "$p" ]] && { reserved_conflicts+=("$p"); break; }
  done
done

# ---- hard gates ---------------------------------------------------------------
declare -a failures=()

# No Python gate: deps.sh gets Python 3.12 from uv on every platform (ADR-0011),
# so the system Python is only reported (it may be 3.14, or absent).

if (( disk_avail_kb < DISK_FLOOR_KB )); then
  failures+=("disk: ${disk_avail_kb} KB free at $APP_DIR, need at least ${DISK_FLOOR_KB} KB (~4 GB) for the Bedrock path")
fi

if (( ram_kb < RAM_FLOOR_KB )); then
  failures+=("ram: ${ram_kb} KB total, need at least ${RAM_FLOOR_KB} KB (~4 GB) for the Bedrock path")
fi

if [[ "$app_dir_state" == "fresh" ]]; then
  for name in $docker_ps_out; do
    if [[ "$name" == "path-db" ]]; then
      # A database Compose started from this very folder is this install's own,
      # made before the installer existed (or by ./deploy.sh): adopt it, do not
      # call it a stray (Phase 09; the reference laptop and the WSL alpha).
      owner="$(probe_file docker-workdir-path-db docker inspect path-db \
        --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}')"
      if [[ -n "$owner" && "$(realpath -m "$owner")" == "$(realpath -m "$APP_DIR")" ]]; then
        break
      fi
      failures+=("single-instance: a 'path-db' container already exists but no PATH install is recorded at $APP_DIR — a second instance would silently attach to the old database. Point --app-dir at the existing install, or remove the stray container first.")
      break
    fi
  done
fi

# ---- report -------------------------------------------------------------------
if (( JSON_OUT )); then
  esc() { local s="$1"; s="${s//\\/\\\\}"; s="${s//\"/\\\"}"; printf '%s' "$s"; }
  ports_json="$(printf '%s,' "${occupied_ports[@]+"${occupied_ports[@]}"}" | sed 's/,$//')"
  conflicts_json="$(printf '%s,' "${reserved_conflicts[@]+"${reserved_conflicts[@]}"}" | sed 's/,$//')"
  fail_json=""
  for f in "${failures[@]+"${failures[@]}"}"; do
    fail_json+="\"$(esc "$f")\","
  done
  fail_json="${fail_json%,}"
  ok=true; (( ${#failures[@]} > 0 )) && ok=false
  printf '{'
  printf '"os":{"id":"%s","version_id":"%s","pretty_name":"%s"},' \
    "$(esc "$os_id")" "$(esc "$os_version")" "$(esc "$os_pretty")"
  printf '"arch":"%s","is_wsl":%s,' "$(esc "$arch")" "$([[ $is_wsl == yes ]] && echo true || echo false)"
  printf '"cpu_count":%s,"ram_kb":%s,"ram_floor_kb":%s,' "$nproc_count" "$ram_kb" "$RAM_FLOOR_KB"
  printf '"disk_avail_kb":%s,"disk_floor_kb":%s,' "$disk_avail_kb" "$DISK_FLOOR_KB"
  printf '"gpu":{"hardware":%s,"driver":%s,"container_runtime":%s,"vram_mb":%s},' \
    "$([[ $gpu_hw == yes ]] && echo true || echo false)" \
    "$([[ $gpu_driver == yes ]] && echo true || echo false)" \
    "$([[ $gpu_runtime == yes ]] && echo true || echo false)" "$vram_mb"
  printf '"pythons":"%s",' "$(esc "$pythons_out")"
  printf '"app_dir":"%s","install_mode":"%s",' "$(esc "$APP_DIR")" \
    "$([[ $app_dir_state == existing ]] && echo update || echo fresh-install)"
  printf '"listening_ports":[%s],"reserved_port_conflicts":[%s],' "$ports_json" "$conflicts_json"
  printf '"failures":[%s],"ok":%s' "$fail_json" "$ok"
  printf '}\n'
else
  echo "preflight — $([[ -n "$FIXTURE_DIR" ]] && echo "fixture: $FIXTURE_DIR" || echo "$(hostname 2>/dev/null || echo unknown-host)")"
  echo "  os              ${os_pretty:-unknown} (id=$os_id version=$os_version) arch=$arch wsl=$is_wsl"
  echo "  cpu             ${nproc_count} cores"
  echo "  ram             ${ram_kb} KB (floor ${RAM_FLOOR_KB} KB)"
  echo "  disk (app-dir)  ${disk_avail_kb} KB free at $APP_DIR (floor ${DISK_FLOOR_KB} KB)"
  echo "  gpu             hardware=$gpu_hw driver=$gpu_driver container_runtime=$gpu_runtime vram=${vram_mb} MB"
  if [[ "$gpu_hw" == yes && "$gpu_driver" == no ]]; then
    echo "                  WARNING: NVIDIA hardware present with no working driver — local models would silently run on CPU"
  fi
  if [[ "$gpu_hw" == yes ]]; then
    echo "                  full local-model path advisory: ~${LOCAL_MODEL_DISK_ADVISORY_KB} KB disk, ${LOCAL_MODEL_VRAM_ADVISORY_GB} GB VRAM"
  fi
  echo "  python          ${pythons_out:-none found}"
  echo "  install         mode=$([[ $app_dir_state == existing ]] && echo update || echo fresh-install) app_dir=$APP_DIR"
  echo "  listening       ${#occupied_ports[@]} sockets total"
  if (( ${#reserved_conflicts[@]} > 0 )); then
    echo "                  reserved-port conflicts: ${reserved_conflicts[*]}"
  else
    echo "                  no conflicts on PATH's reserved block (${RESERVED_PORTS[*]})"
  fi
  echo
  if (( ${#failures[@]} > 0 )); then
    echo "FAILED — refusing to proceed:"
    for f in "${failures[@]}"; do echo "  - $f"; done
  else
    echo "PASS — no hard gate failed"
  fi
fi

(( ${#failures[@]} > 0 )) && exit 1
exit 0
