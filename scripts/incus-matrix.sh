#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH: fresh-install matrix in throwaway Incus VMs (ADR-0007).
#
#   scripts/incus-matrix.sh                       all five distros, steps=deps
#   scripts/incus-matrix.sh --distro=debian-12    only these (comma-separated)
#   scripts/incus-matrix.sh --keep                do not delete the VMs afterwards
#   scripts/incus-matrix.sh --with-ai             also run the ai step (Phase 07): Ollama installed
#                                                 from scratch, pinned to loopback (server-ip profile),
#                                                 a tiny model pulled, the router cross-checked
#   scripts/incus-matrix.sh --all                 THE PRE-RELEASE GATE (Phase 16): all five distros, the
#                                                 full install (every step, demo course, the 20-check
#                                                 verify suite) as a normal user, on top of the deps checks
#   scripts/incus-matrix.sh --full --distro=X     the same on the distros you name
#   scripts/incus-matrix.sh --all --services      also the Ubuntu 24.04 server scenarios (ip with the
#                                                 failure drills, domain, local; incus-services.sh)
#   scripts/incus-matrix.sh --list                show the distros and images
#
# For each distro: launch aivu-test-<distro> (a VM, so Docker works as it does
# on a real machine), make a normal user with sudo, copy this working tree
# (tracked + untracked files that are not git-ignored), run
#   bash install.sh --yes --exposure=local --ai=none --steps=deps
# twice (the second run must change nothing), then check the app layer from
# inside the VM: the backend imports, `npm run build` succeeds, ffprobe runs, the
# narration voice matches install/voices.sha256, Docker runs a container, and a
# narrated deck built with Piper plays in Chromium with no network (Phase 08).
# Logs and the summary go to build/incus/ (git-ignored); the VMs are deleted.
#
# Nothing on this machine changes except the instances this script creates
# (all named aivu-test-*) and build/incus/. Host networking is not touched: the
# VMs use the default Incus profile (a managed bridge with NAT).
# --full adds, per distro, scripts/ci-install.sh none (the very script the install CI job
# runs): the install finishes (services as a user unit, admin, demo, verify) and ./verify.sh
# --json must report no failed check; its output is pulled to build/incus/<distro>/ci/.
# The VM user's PATH is a normal user's (no /usr/sbin on Debian), as a stranger's is.
# Server scenarios (system units, Caddy, ufw, Pebble, drills, reboot) are Ubuntu-only by
# design (spec §6) and live in scripts/incus-services.sh; --services runs them from here.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/build/incus"

# distro -> image (the /cloud variants carry the Incus agent and cloud-init)
declare -A IMAGE=(
  [ubuntu-2204]="images:ubuntu/jammy/cloud"
  [ubuntu-2404]="images:ubuntu/noble/cloud"
  [debian-12]="images:debian/12/cloud"
  [fedora]="images:fedora/43/cloud"
  [arch]="images:archlinux/cloud"
)
ORDER=(ubuntu-2204 ubuntu-2404 debian-12 fedora arch)

CPUS="${AIVU_MATRIX_CPUS:-4}"; MEM="${AIVU_MATRIX_MEM:-6GiB}"; DISK="${AIVU_MATRIX_DISK:-30GiB}"
KEEP=0; WITH_AI=0; FULL=0; SERVICES=0; DISTROS=("${ORDER[@]}")
ALL=0; GUEST_UID=0; GUEST_USER=aivu; GUEST_HOME=/home/aivu; GUEST_DIR=/home/aivu/aivu
CREATED=()

say() { printf '%s\n' "$*"; }
die() { printf 'incus-matrix: %s\n' "$*" >&2; exit 2; }

for arg in "$@"; do
  case "$arg" in
    --keep) KEEP=1 ;;
    --with-ai) WITH_AI=1 ;;
    --full) FULL=1 ;;
    --all) FULL=1; ALL=1 ;;
    --services) SERVICES=1 ;;
    --distro=*) IFS=, read -r -a DISTROS <<<"${arg#--distro=}" ;;
    --list) for d in "${ORDER[@]}"; do printf '%-14s %s\n' "$d" "${IMAGE[$d]}"; done; exit 0 ;;
    -h|--help) sed -n '2,34p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument $arg (try --help)" ;;
  esac
done
(( ALL )) && DISTROS=("${ORDER[@]}")
for d in "${DISTROS[@]}"; do [[ -n "${IMAGE[$d]:-}" ]] || die "unknown distro '$d' (try --list)"; done
command -v incus >/dev/null || die "incus is not installed"

cleanup() {
  local n
  (( KEEP )) && return 0
  for n in "${CREATED[@]+"${CREATED[@]}"}"; do
    incus delete --force "$n" >/dev/null 2>&1 && say "deleted $n" || true
  done
}
trap cleanup EXIT
trap 'exit 130' INT TERM

in_vm()      { incus exec "$1" -- "${@:2}"; }                                  # as root
# A normal user's PATH, as a login gives it: Debian's has no /usr/sbin or /sbin for non-root.
in_vm_user() { local n="$1"; shift; incus exec "$n" --user "$GUEST_UID" --group "$GUEST_UID" --env "HOME=$GUEST_HOME" --env "PATH=/usr/local/bin:/usr/bin:/bin:/usr/local/games:/usr/games" --cwd "$GUEST_DIR" -- "$@"; }

wait_ready() {  # name: agent up, cloud-init done, DNS and outbound HTTPS work
  local n="$1"
  for _ in $(seq 1 90); do in_vm "$n" true >/dev/null 2>&1 && break; sleep 2; done
  in_vm "$n" true >/dev/null 2>&1 || return 1
  in_vm "$n" cloud-init status --wait >/dev/null 2>&1 || true
  for _ in $(seq 1 60); do
    in_vm "$n" sh -c 'getent hosts github.com >/dev/null 2>&1' && return 0
    sleep 2
  done
  return 1
}

# Everything below runs inside the VM, as the normal user, after the installer.
guest_checks() {
  cat <<'GUEST'
set -u
cd "$HOME/aivu"
fail=0
check() { local out; if out="$("$@" 2>&1)"; then echo "  ok    $DESC"; else echo "  FAIL  $DESC"; printf '%s\n' "$out" | tail -8 | sed 's/^/        /'; fail=1; fi; }
DESC="backend imports (app.main)";            check bash -c 'cd backend && .venv/bin/python -c "import app.main"'
DESC="python is 3.12";                        check bash -c 'backend/.venv/bin/python -c "import sys; assert sys.version_info[:2]==(3,12)"'
DESC="npm run build succeeds";                check bash -c 'cd frontend && npm run build'
DESC="ffprobe -version";                      check ffprobe -version
DESC="voice files match install/voices.sha256"; check bash -c 'cd backend/voices && grep -v "^#" ../../install/voices.sha256 | sha256sum -c --ignore-missing - | grep -q OK'
DESC="docker compose version";                check docker compose version
DESC="a container runs (hello-world)";        check bash -c 'if command -v sg >/dev/null; then sg docker -c "docker run --rm hello-world"; else sudo -n -g docker docker run --rm hello-world; fi'
DESC="chromium starts headless";              check bash -c 'cd backend && PLAYWRIGHT_BROWSERS_PATH=0 .venv/bin/python -c "
from playwright.sync_api import sync_playwright
with sync_playwright() as p: p.chromium.launch().close()"'
# Phase 08: no GPU, no network for the page: a narrated deck is built with Piper and played in Chromium.
DESC="a Piper deck builds and plays with no network (pytest -m browser)"; check bash -c 'PATH="$HOME/.local/bin:$PATH" uv pip install -q -p backend/.venv/bin/python -r backend/requirements-dev.txt && cd backend && PLAYWRIGHT_BROWSERS_PATH=0 .venv/bin/python -m pytest tests/test_deck_browser.py -k "real_narration or no_network_at_all or missing_chromium" -q'
exit $fail
GUEST
}

# Phase 07: the ai step on a fresh machine. A tiny tier file keeps the download under 1 GB
# (qwen3:0.6b is about 0.5 GB, all-minilm about 46 MB); the 8 GB tier is proven by unit tests.
guest_ai_checks() {
  cat <<'GUEST'
set -u
cd "$HOME/aivu"
fail=0
check() { local out; if out="$("$@" 2>&1)"; then echo "  ok    $DESC"; else echo "  FAIL  $DESC"; printf '%s\n' "$out" | tail -8 | sed 's/^/        /'; fail=1; fi; }
printf 'cpu\t0\ttiny (test)\t0.6\tqwen3:0.6b\tqwen3:0.6b\tall-minilm\t-\t-\ttest tier\n' > "$HOME/tiny-tiers.tsv"
rm -f install.state.json
echo "run 1: install.sh --ai=local --steps=ai (server-ip, tiny tier)"
AIVU_TIERS_FILE="$HOME/tiny-tiers.tsv" bash install.sh --yes --exposure=ip --ai=local --steps=ai --admin-email=t@example.com > "$HOME/ai-run1.log" 2>&1; rc=$?
tail -25 "$HOME/ai-run1.log"
DESC="the ai step exits 0 (got $rc)";                         check test "$rc" = 0
DESC="ollama list shows the three lanes' models";             check bash -c 'ollama list | grep -q qwen3:0.6b && ollama list | grep -q all-minilm'
DESC="loopback drop-in written (S-4)";                         check grep -q 'OLLAMA_HOST=127.0.0.1:11434' /etc/systemd/system/ollama.service.d/aivu-loopback.conf
DESC="11434 listens on 127.0.0.1 only";                        check bash -c 'ss -ltn | grep -q "127.0.0.1:11434" && ! ss -ltn | grep -E "(0.0.0.0|\[::\]|\*):11434"'
DESC=".env carries the lanes";                                 check bash -c 'grep -q "^BEDROCK_PROVIDER_PROFESSOR=ollama" .env && grep -q "^MODEL_PROFESSOR=qwen3:0.6b" .env'
DESC="the router cross-check passes";                          check bash -c 'cd backend && AIVU_ENV_FILE=../.env .venv/bin/python -m scripts.installer_ai cross-check'
echo "run 2 (must change nothing)"
AIVU_TIERS_FILE="$HOME/tiny-tiers.tsv" bash install.sh --yes --exposure=ip --ai=local --steps=ai --admin-email=t@example.com > "$HOME/ai-run2.log" 2>&1
DESC="second run does not download or reinstall";              check bash -c '! grep -E "Downloading|Installing Ollama" "$HOME/ai-run2.log"'
exit $fail
GUEST
}

run_distro() {  # distro -> 0 pass, 1 fail; writes build/incus/<distro>/
  local d="$1" name="aivu-test-$1" dir="$OUT/$1" t0 rc=0 tarball
  mkdir -p "$dir"; : > "$dir/result.txt"
  t0=$SECONDS
  say ""; say "══ $d: ${IMAGE[$d]} ══"
  if incus info "$name" >/dev/null 2>&1; then say "$name already exists; delete it first (incus delete --force $name)"; return 1; fi

  incus launch "${IMAGE[$d]}" "$name" --vm -c limits.cpu="$CPUS" -c limits.memory="$MEM" \
    -c security.secureboot=false -d root,size="$DISK" </dev/null >"$dir/launch.log" 2>&1 || { say "launch failed (see $dir/launch.log)"; return 1; }
  CREATED+=("$name")
  wait_ready "$name" || { say "VM never got a working network"; return 1; }

  # A normal user with sudo and no password prompt (the installer needs sudo, and
  # nobody is there to type a password); a synced package database on Arch,
  # which a real Arch user always has.
  in_vm "$name" bash -eu -c "
    id $GUEST_USER >/dev/null 2>&1 || useradd -m -s /bin/bash $GUEST_USER
    echo '$GUEST_USER ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-$GUEST_USER; chmod 0440 /etc/sudoers.d/90-$GUEST_USER
    command -v sudo >/dev/null
    if command -v pacman >/dev/null; then pacman -Syu --noconfirm >/dev/null 2>&1; fi
  " >"$dir/prep.log" 2>&1 || { say "VM preparation failed (see $dir/prep.log)"; return 1; }

  GUEST_UID="$(in_vm "$name" id -u "$GUEST_USER")"
  tarball="$(mktemp)"
  (cd "$ROOT" && git ls-files -co --exclude-standard -z | tar --null -T - -czf "$tarball")
  incus file push "$tarball" "$name/tmp/aivu.tgz" >/dev/null
  rm -f "$tarball"
  in_vm "$name" bash -eu -c "mkdir -p $GUEST_DIR && tar -xzf /tmp/aivu.tgz -C $GUEST_DIR && chown -R $GUEST_USER:$GUEST_USER $GUEST_HOME" || { say "could not copy the tree into the VM"; return 1; }
  in_vm "$name" cat /etc/os-release > "$dir/os-release"

  say "run 1: bash install.sh --yes --exposure=local --ai=none --steps=deps"
  in_vm_user "$name" bash install.sh --yes --exposure=local --ai=none --steps=deps >"$dir/run1.log" 2>&1 || rc=$?
  say "  exit $rc ($(( SECONDS - t0 )) s so far; log: ${dir#"$ROOT"/}/run1.log)"
  (( rc == 0 )) || { tail -25 "$dir/run1.log"; echo "run1 exit $rc" >> "$dir/result.txt"; return 1; }

  say "run 2 (must change nothing): install.sh, then deps.sh itself"
  in_vm_user "$name" bash install.sh --yes --exposure=local --ai=none --steps=deps >"$dir/run2-install.log" 2>&1 || rc=$?
  in_vm_user "$name" ./deps.sh >"$dir/run2-deps.log" 2>&1 || rc=$?
  if (( rc != 0 )) || grep -qE '^ +\+ ' "$dir/run2-install.log" "$dir/run2-deps.log"; then
    say "  FAIL  the second run did something (see run2-*.log)"; echo "run2 not a no-op" >> "$dir/result.txt"; return 1
  fi
  say "  ok    second run is a no-op"

  say "app-layer checks inside the VM:"
  guest_checks | in_vm_user "$name" bash -s 2>&1 | tee "$dir/checks.log"
  [[ "${PIPESTATUS[1]}" == 0 ]] || rc=1
  in_vm_user "$name" cat install.state.json > "$dir/install.state.json" 2>/dev/null || true
  if (( FULL )); then
    say "full install (scripts/ci-install.sh none): every step, the demo course, then verify.sh --json:"
    in_vm_user "$name" bash scripts/ci-install.sh none --out="$GUEST_HOME/ci" 2>&1 | tee "$dir/full.log" | tail -45
    [[ "${PIPESTATUS[0]}" == 0 ]] || { say "  FAIL  the full install or the verification suite (see $dir/full.log)"; rc=1; }
    incus file pull -r "$name$GUEST_HOME/ci" "$dir/" >/dev/null 2>&1 || true
  fi
  if (( WITH_AI )); then
    say "ai step (Phase 07) inside the VM:"
    guest_ai_checks | in_vm_user "$name" bash -s 2>&1 | tee "$dir/ai-checks.log"
    [[ "${PIPESTATUS[1]}" == 0 ]] || rc=1
  fi
  (( rc == 0 )) || { echo "checks failed" >> "$dir/result.txt"; return 1; }
  echo "pass in $(( SECONDS - t0 )) s" >> "$dir/result.txt"
  return 0
}

mkdir -p "$OUT"
declare -A RESULT=()
for d in "${DISTROS[@]}"; do
  s0=$SECONDS
  if run_distro "$d"; then RESULT[$d]="PASS"; else RESULT[$d]="FAIL"; fi
  RESULT[$d]+=" ($(( (SECONDS - s0) / 60 )) min)"
  if (( ! KEEP )); then incus delete --force "aivu-test-$d" >/dev/null 2>&1 && say "deleted aivu-test-$d" || true; fi
done

{
  echo "AIVU Incus matrix: steps=deps$( (( FULL )) && echo ", full install + verify suite"), $(date '+%Y-%m-%d %H:%M %Z'), tree $(git -C "$ROOT" describe --tags --always --dirty 2>/dev/null)"
  for d in "${DISTROS[@]}"; do printf '%-14s %-26s %s\n' "$d" "${IMAGE[$d]}" "${RESULT[$d]}"; done
} | tee "$OUT/summary.txt"
for d in "${DISTROS[@]}"; do [[ "${RESULT[$d]}" == PASS* ]] || exit 1; done
if (( SERVICES )); then
  say ""; say "══ server scenarios (Ubuntu 24.04, scripts/incus-services.sh) ══"
  for sc in "ip --drills --demo" "domain" "local"; do
    # shellcheck disable=SC2086
    if "$ROOT/scripts/incus-services.sh" $sc; then say "PASS  incus-services $sc"; else say "FAIL  incus-services $sc"; exit 1; fi
  done
fi
