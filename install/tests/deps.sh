#!/usr/bin/env bash
# deps.sh plan tests (Phase 06): no root, no network, nothing installed.
# Fake os-release files + AIVU_DEPS_ASSUME_MISSING=1 make `deps.sh plan` list
# what a bare machine of each family would get; the real installs are proved
# in Incus (scripts/incus-matrix.sh).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
failures=0; count=0
fail() { echo "  FAIL  $*"; failures=$((failures + 1)); }

os() { printf '%b' "$2" > "$WORK/$1"; }
os ubuntu  'ID=ubuntu\nID_LIKE=debian\nVERSION_CODENAME=noble\nUBUNTU_CODENAME=noble\n'
os debian  'ID=debian\nVERSION_CODENAME=bookworm\n'
os fedora  'ID=fedora\nVERSION_ID=43\n'
os arch    'ID=arch\n'
os omarchy 'ID=omarchy\nID_LIKE=arch\n'
os mint    'ID=linuxmint\nID_LIKE="ubuntu debian"\nUBUNTU_CODENAME=noble\n'
os alpine  'ID=alpine\n'

plan() { AIVU_OS_RELEASE="$WORK/$1" AIVU_DEPS_ASSUME_MISSING=1 bash "$ROOT/deps.sh" plan 2>&1; }
expect() {  # distro text-that-must-appear description
  count=$((count + 1))
  [[ "$(plan "$1")" == *"$2"* ]] || fail "$1: $3 (wanted: $2)"
}

for d in ubuntu debian mint; do expect "$d" "(apt, " "uses apt"; expect "$d" "system packages: curl git lsof ffmpeg" "base packages"; done
expect fedora  "(dnf, fedora)" "uses dnf"
expect fedora  "system packages: curl git lsof ffmpeg-free" "Fedora's ffmpeg package"
for d in arch omarchy; do expect "$d" "(pacman, " "uses pacman (Omarchy is Arch-based)"; done
for d in ubuntu fedora arch; do
  expect "$d" "Docker Engine with the Compose plugin" "docker"
  expect "$d" "Node.js 22 or newer" "node"
  expect "$d" "uv 0.14.0" "pinned uv"
  expect "$d" "Python 3.12 virtualenv" "venv from the lock"
  expect "$d" "Piper narration voice" "voice"
done

count=$((count + 1))
out="$(AIVU_OS_RELEASE="$WORK/alpine" bash "$ROOT/deps.sh" plan 2>&1 || true)"
[[ "$out" == *"unsupported system 'alpine'"* ]] || fail "alpine should be refused with a clear message"
count=$((count + 1))
AIVU_OS_RELEASE="$WORK/alpine" bash "$ROOT/deps.sh" plan >/dev/null 2>&1 && fail "unsupported system must exit non-zero"

# A venv outside home folders whose interpreter is inside one is made again (Phase 16g:
# uv's own Python under ~/.local/share/uv on Ubuntu 22.04 cannot be run by the service user).
venv_case() {  # interpreter-dir -> deps.sh plan output for an app in $WORK/app
  local app="$WORK/app"; rm -rf "$app"; mkdir -p "$app/backend/.venv/bin" "$app/frontend"
  cp "$ROOT/backend/requirements.lock" "$app/backend/"; cp "$ROOT/frontend/package-lock.json" "$app/frontend/"
  printf '#!/bin/sh\necho 3.12\n' > "$1/python3.12"; chmod +x "$1/python3.12"
  ln -sf "$1/python3.12" "$app/backend/.venv/bin/python"
  sha256sum "$app/backend/requirements.lock" | cut -d' ' -f1 > "$app/backend/.venv/.aivu-lock.sha256"
  AIVU_APP_DIR="$app" bash "$ROOT/deps.sh" plan 2>&1 || true
}
mkdir -p "$WORK/sys"; HOMEPY="$(mktemp -d -p "$HOME" .aivu-deps-test.XXXXXX)"
count=$((count + 1))
[[ "$(venv_case "$WORK/sys")" != *"Python 3.12 virtualenv"* ]] || fail "a venv on a readable interpreter must be kept"
count=$((count + 1))
[[ "$(venv_case "$HOMEPY")" == *"Python 3.12 virtualenv"* ]] || fail "a venv in /tmp on an interpreter in a home folder must be made again"
rm -rf "$HOMEPY"

# a failure is reported in the file the installer reads, with the taxonomy key
count=$((count + 1))
AIVU_DEPS_RESULT="$WORK/result" AIVU_OS_RELEASE="$WORK/alpine" bash "$ROOT/deps.sh" plan >/dev/null 2>&1 || true
grep -q '^FAIL package|unsupported system' "$WORK/result" || fail "FAIL line not written for the installer"

# every FAIL key deps.sh can raise is in the installer's failure table
count=$((count + 1))
for key in $(grep -oE '\bfail(_cmd)? (network|permission|package|docker-group|disk|verify|unknown)\b' "$ROOT/deps.sh" | awk '{print $2}' | sort -u); do
  grep -q "^| \`$key\` |" "$ROOT/install/FAILURES.md" || fail "failure key '$key' is not in install/FAILURES.md"
done

# the pinned voice checksums are well-formed and name real files
count=$((count + 1))
grep -v '^#' "$ROOT/install/voices.sha256" | grep -qvE '^[0-9a-f]{64}  [A-Za-z0-9_.-]+$' && fail "install/voices.sha256 has a malformed line"

echo
if (( failures )); then echo "deps.sh plan: $failures failure(s) of $count"; exit 1; fi
echo "deps.sh plan: all $count checks passed"
