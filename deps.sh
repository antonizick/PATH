#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH: dependencies. Everything PATH needs on this machine, nothing it does not.
#
#   ./deps.sh            install what is missing (system + app), then verify
#   ./deps.sh plan       show what would be installed; changes nothing
#   ./deps.sh check      exit 0 if everything is already in place; changes nothing
#   ./deps.sh check-system   the same, for the system layer only
#   ./deps.sh system     only the system layer (packages, Docker, Node, uv)
#   ./deps.sh app        only the app layer (Python 3.12 venv, npm ci, Chromium, voice)
#   ./deps.sh server     Caddy and ufw, for the server profiles (install.sh's
#                        exposure step; Caddy's own repository on apt)
#
# Called by `bash install.sh` (the "deps" step) and by ./setup (app layer).
# Idempotent: a second run on a finished machine prints "already in place" and
# changes nothing. Every command that changes the machine is printed first (S8).
#
#   System layer (needs sudo, apt / dnf / pacman)
#     curl git lsof ffmpeg(+ffprobe) · Docker Engine + Compose · Node >= 22 · uv
#   App layer (no sudo, stays inside the app folder)
#     backend/.venv (Python 3.12 via uv, from the hashed requirements.lock)
#     frontend/node_modules (npm ci) · Playwright Chromium (inside the venv)
#     the default Piper voice, checked against install/voices.sha256
#
# Not installed, on purpose: nvidia-container-toolkit (no GPU container is used;
# see docs/guides/INSTALL.md for the manual step if you enable XTTS later).
#
# Environment:
#   AIVU_APP_DIR        the PATH folder to set up (default: this folder)
#   AIVU_DEPS_RESULT    file the installer reads: "FAIL key|detail", "VERSION name|value"
# Test hooks (never set on a real machine):
#   AIVU_OS_RELEASE=FILE        read this instead of /etc/os-release
#   AIVU_DEPS_ASSUME_MISSING=1  `have` reports every tool missing (for `plan`)
#
# Exit codes: 0 ok · 1 unexpected · 10 network · 11 permission · 12 package
#   · 13 docker-group · 14 disk · 15 verify   (keys from install/FAILURES.md)
# ════════════════════════════════════════════════════════════════════════════
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="${AIVU_APP_DIR:-$ROOT}"
RESULT="${AIVU_DEPS_RESULT:-}"
OS_RELEASE="${AIVU_OS_RELEASE:-/etc/os-release}"

# ---- pins ---------------------------------------------------------------------
UV_VERSION="0.14.0"
UV_SHA256_x86_64="5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9"
UV_SHA256_aarch64="8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef"
UV_MIN="0.5"                  # an existing uv at least this new is kept as it is
PY_VERSION="3.12"
NODE_MIN=22
# Repository signing keys: the fingerprint is checked before apt may trust them.
DOCKER_KEY_FPR="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"
NODESOURCE_KEY_FPR="6F71F525282841EEDAF851B42F59B5F99B1BE0B4"
CADDY_KEY_FPR="65760C51EDEA2017CEA2CA15155B6D79CA56EA34"

# shellcheck source=install/lib/docker.sh
source "$ROOT/install/lib/docker.sh"

export PATH="$HOME/.local/bin:$PATH"
if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then C_B=$'\e[1m'; C_D=$'\e[2m'; C_R=$'\e[0m'; else C_B=""; C_D=""; C_R=""; fi

# ---- output, failure reporting --------------------------------------------------
say()  { printf '%s\n' "$*"; }
head_() { printf '\n%s%s%s\n' "$C_B" "$*" "$C_R"; }
dim() { printf '  %s%s%s\n' "$C_D" "$*" "$C_R"; }
run()  { printf '  %s+ %s%s\n' "$C_D" "$*" "$C_R"; "$@"; }
record() { [[ -n "$RESULT" ]] && printf '%s %s|%s\n' "$1" "$2" "$3" >> "$RESULT"; return 0; }
version() { record VERSION "$1" "$2"; dim "$1: $2"; }

die() {  # key code detail
  record FAIL "$1" "$3"
  printf '\n✗ %s (%s)\n' "$3" "$1" >&2
  exit "$2"
}
declare -A CODE=([network]=10 [permission]=11 [package]=12 [docker-group]=13 [disk]=14 [verify]=15)
fail() { die "$1" "${CODE[$1]:-1}" "$2"; }

net_ok() { curl -fsS -m 8 -o /dev/null https://github.com 2>/dev/null; }
# A command failed: the cause is the network when the network is down.
fail_cmd() {  # default-key detail
  if net_ok; then fail "$1" "$2"; else fail network "$2 (and this machine cannot reach the internet)"; fi
}
on_err() { fail unknown "deps.sh stopped unexpectedly at line $1: $2"; }
trap 'on_err "$LINENO" "$BASH_COMMAND"' ERR

have() {
  [[ -n "${AIVU_DEPS_ASSUME_MISSING:-}" ]] && return 1
  command -v "$1" >/dev/null 2>&1
}

# ---- which system is this -------------------------------------------------------
FAMILY=""; OS_ID=""; OS_LIKE=""; OS_CODENAME=""
detect_os() {
  [[ -r "$OS_RELEASE" ]] || fail package "cannot read $OS_RELEASE: not a Linux system PATH knows how to set up"
  local out
  # shellcheck disable=SC1090  # os-release is shell syntax by definition
  out="$(. "$OS_RELEASE"; printf '%s\n%s\n%s\n' "${ID:-}" "${ID_LIKE:-}" "${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}")"
  { read -r OS_ID || true; read -r OS_LIKE || true; read -r OS_CODENAME || true; } <<<"$out"
  case " $OS_ID $OS_LIKE " in
    *" ubuntu "*|*" debian "*) FAMILY=apt ;;
    *" fedora "*|*" rhel "*)   FAMILY=dnf ;;
    *" arch "*)                FAMILY=pacman ;;
    *) fail package "unsupported system '$OS_ID': PATH sets up Ubuntu/Debian, Fedora and Arch. Install curl, git, lsof, ffmpeg, Docker with Compose and Node $NODE_MIN yourself, then run ./setup." ;;
  esac
}

# ---- privilege ---------------------------------------------------------------------
SUDO=""; ROOT_READY=0
need_root() {
  (( ROOT_READY )) && return 0
  if (( EUID != 0 )); then
    have sudo || fail permission "this step installs system packages and needs root, but sudo is not installed (run the installer as root)"
    SUDO="sudo"
    run sudo -v || fail permission "sudo did not accept the password, or needs a terminal (run the installer from a terminal, or as root)"
  fi
  ROOT_READY=1
}
as_root() { need_root; run $SUDO "$@"; }

# ---- package manager ------------------------------------------------------------------
APT_UPDATED=0
pkg_install() {
  (( $# )) || return 0
  case "$FAMILY" in
    apt)
      if (( ! APT_UPDATED )); then as_root env DEBIAN_FRONTEND=noninteractive apt-get update -qq || fail_cmd package "apt-get update failed"; APT_UPDATED=1; fi
      as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "$@" || fail_cmd package "apt-get could not install: $*" ;;
    dnf) as_root dnf install -y -q "$@" || fail_cmd package "dnf could not install: $*" ;;
    pacman) as_root pacman -S --needed --noconfirm "$@" || fail_cmd package "pacman could not install: $* (if its package database is out of date, run 'sudo pacman -Syu' first)" ;;
  esac
}

download() {  # url dest
  run curl -fsSL --retry 3 --retry-delay 2 -o "$2" "$1" || fail_cmd network "could not download $1"
}
sha_check() {  # sha file
  [[ "$(sha256sum "$2" | cut -d' ' -f1)" == "$1" ]]
}

# ---- what is already in place -----------------------------------------------------
ver_ge() { [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -1)" == "$2" ]]; }  # have >= want

uv_ok() { have uv && ver_ge "$(uv --version | awk '{print $2}')" "$UV_MIN"; }
node_ok() {
  have node && have npm || return 1
  (( $(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0) >= NODE_MIN ))
}
ffmpeg_ok() { have ffmpeg && have ffprobe; }
compose_ok() { have docker && docker compose version >/dev/null 2>&1; }
docker_ok() { compose_ok && aivu_docker info >/dev/null 2>&1; }

lock_stamp() { sha256sum "$1" | cut -d' ' -f1; }
venv_python() { printf '%s' "$APP/backend/.venv/bin/python"; }
# A venv outside home folders whose interpreter lives inside one (uv's own Python in
# ~/.local/share/uv on Ubuntu 22.04, which has no system 3.12): the service user of a
# server install cannot run it (Phase 16g). Such a venv is made again.
venv_interp_private() {
  local app real
  app="$(readlink -f "$APP")"; real="$(readlink -f "$(venv_python)" 2>/dev/null)" || return 1
  [[ "$app" != /home/* && "$app" != /root/* && ( "$real" == /home/* || "$real" == /root/* ) ]]
}
venv_ok() {
  local py; py="$(venv_python)"
  [[ -x "$py" ]] || return 1
  venv_interp_private && return 1
  [[ "$("$py" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" == "$PY_VERSION" ]] || return 1
  [[ "$(cat "$APP/backend/.venv/.aivu-lock.sha256" 2>/dev/null)" == "$(lock_stamp "$APP/backend/requirements.lock")" ]]
}
modules_ok() {
  [[ "$(cat "$APP/frontend/node_modules/.aivu-lock.sha256" 2>/dev/null)" == "$(lock_stamp "$APP/frontend/package-lock.json")" ]]
}
chromium_ok() {
  [[ -x "$(venv_python)" ]] || return 1
  PLAYWRIGHT_BROWSERS_PATH=0 "$(venv_python)" -c '
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    p.chromium.launch().close()' >/dev/null 2>&1
}

# the voice settings.piper_voices_path / piper_voice resolve to: "DIR<tab>NAME"
voice_target() {
  (cd "$APP/backend" && "$(venv_python)" -c 'from app.config import settings; print(settings.piper_voices_path, settings.piper_voice, sep=chr(9))' 2>/dev/null)
}
voice_files_ok() {  # dir name -> 0 when every file is there and matches its pinned checksum
  local dir="$1" name="$2" f sum want
  for f in "$name.onnx" "$name.onnx.json"; do
    [[ -s "$dir/$f" ]] || return 1
    want="$(awk -v f="$f" '$2 == f {print $1}' "$ROOT/install/voices.sha256")"
    sum="$(sha256sum "$dir/$f" | cut -d' ' -f1)"
    [[ -z "$want" || "$want" == "$sum" ]] || return 1
  done
}
voice_ok() {
  [[ -x "$(venv_python)" ]] || return 1
  local t; t="$(voice_target)" || return 1
  voice_files_ok "${t%$'\t'*}" "${t##*$'\t'}"
}

# ---- the plan: what is missing ------------------------------------------------------
DOCKER_JUST_INSTALLED=0
PLAN_PKGS=(); NEED_DOCKER=0; NEED_NODE=0; NEED_UV=0; NEED_VENV=0; NEED_MODULES=0; NEED_CHROMIUM=0; NEED_VOICE=0
compute_plan() {
  PLAN_PKGS=(); NEED_DOCKER=0; NEED_NODE=0; NEED_UV=0; NEED_VENV=0; NEED_MODULES=0; NEED_CHROMIUM=0; NEED_VOICE=0
  have curl || PLAN_PKGS+=(curl)
  have git  || PLAN_PKGS+=(git)
  have lsof || PLAN_PKGS+=(lsof)
  ffmpeg_ok || PLAN_PKGS+=("$(ffmpeg_package)")
  compose_ok && aivu_docker info >/dev/null 2>&1 || NEED_DOCKER=1
  node_ok || NEED_NODE=1
  uv_ok   || NEED_UV=1
  venv_ok || NEED_VENV=1
  modules_ok || NEED_MODULES=1
  (( NEED_VENV )) || chromium_ok || NEED_CHROMIUM=1
  (( NEED_VENV )) && NEED_CHROMIUM=1
  (( NEED_VENV )) || voice_ok || NEED_VOICE=1
  (( NEED_VENV )) && NEED_VOICE=1
  return 0
}
ffmpeg_package() { [[ "$FAMILY" == dnf ]] && echo ffmpeg-free || echo ffmpeg; }

system_done() { (( ${#PLAN_PKGS[@]} == 0 && NEED_DOCKER == 0 && NEED_NODE == 0 && NEED_UV == 0 )); }
app_done()    { (( NEED_VENV == 0 && NEED_MODULES == 0 && NEED_CHROMIUM == 0 && NEED_VOICE == 0 )); }

print_plan() {
  head_ "What deps.sh will do on this machine ($FAMILY, $OS_ID)"
  local any=0
  (( ${#PLAN_PKGS[@]} )) && { say "  system packages: ${PLAN_PKGS[*]}"; any=1; }
  (( NEED_DOCKER )) && { say "  Docker Engine with the Compose plugin, started now and at boot"; any=1; }
  (( NEED_NODE )) && { say "  Node.js $NODE_MIN or newer, with npm"; any=1; }
  (( NEED_UV )) && { say "  uv $UV_VERSION into ~/.local/bin (checksum-verified download)"; any=1; }
  (( NEED_VENV )) && { say "  Python $PY_VERSION virtualenv in backend/.venv, from backend/requirements.lock"; any=1; }
  (( NEED_MODULES )) && { say "  frontend/node_modules, with npm ci"; any=1; }
  (( NEED_CHROMIUM )) && { say "  Chromium for video export (inside backend/.venv)"; any=1; }
  (( NEED_VOICE )) && { say "  the Piper narration voice, checked against install/voices.sha256"; any=1; }
  (( any )) || say "  nothing: everything is already in place"
}

# ---- system layer -----------------------------------------------------------------------
install_key() {  # url dest fingerprint (apt: the key must be the one we pin)
  local url="$1" dest="$2" fpr="$3" tmp got
  tmp="$(mktemp)"
  download "$url" "$tmp"
  got="$(gpg --show-keys --with-colons "$tmp" 2>/dev/null | awk -F: '$1 == "fpr" {print $10}' | tr '\n' ' ')"
  if [[ " $got" != *" $fpr "* ]]; then
    rm -f "$tmp"
    fail verify "the signing key from $url has fingerprint ${got:-unknown}, not the expected $fpr; not trusting it"
  fi
  as_root install -d -m 0755 /etc/apt/keyrings
  as_root install -m 0644 "$tmp" "$dest"
  rm -f "$tmp"
}

docker_group() {
  local u="${SUDO_USER:-$(id -un)}"
  [[ "$u" == root ]] && return 0
  id -nG "$u" | tr ' ' '\n' | grep -qx docker && return 0
  as_root usermod -aG docker "$u" || fail docker-group "could not add $u to the docker group"
  say "  $u was added to the docker group; the installer uses 'sg docker' so you do not need to log out."
}

install_docker() {
  head_ "Docker Engine with Compose"
  if ! have docker; then
    case "$FAMILY" in
      apt)
        pkg_install ca-certificates curl gnupg
        local repo=debian; [[ "$OS_ID" == ubuntu ]] && repo=ubuntu
        [[ " $OS_LIKE " == *" ubuntu "* ]] && repo=ubuntu
        install_key "https://download.docker.com/linux/$repo/gpg" /etc/apt/keyrings/docker.asc "$DOCKER_KEY_FPR"
        printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/%s %s stable\n' \
          "$(dpkg --print-architecture)" "$repo" "$OS_CODENAME" | as_root tee /etc/apt/sources.list.d/docker.list >/dev/null
        APT_UPDATED=0
        # iptables is only a Recommends of docker-ce, and Docker's bridge network needs it
        pkg_install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin iptables ;;
      dnf)
        download "https://download.docker.com/linux/fedora/docker-ce.repo" /tmp/aivu-docker-ce.repo
        need_root
        as_root install -m 0644 /tmp/aivu-docker-ce.repo /etc/yum.repos.d/docker-ce.repo
        rm -f /tmp/aivu-docker-ce.repo
        if ! { run $SUDO dnf install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin; }; then
          say "  Docker's repository has no build for this Fedora yet; using Fedora's own packages."
          as_root rm -f /etc/yum.repos.d/docker-ce.repo
          pkg_install moby-engine docker-compose
        fi ;;
      pacman) pkg_install docker docker-compose docker-buildx ;;
    esac
  elif ! compose_ok; then
    case "$FAMILY" in
      apt) pkg_install docker-compose-plugin || pkg_install docker-compose-v2 ;;
      dnf) pkg_install docker-compose-plugin || pkg_install docker-compose ;;
      pacman) pkg_install docker-compose ;;
    esac
  fi
  if [[ -d /run/systemd/system ]]; then
    as_root systemctl enable --now docker || fail package "could not start the Docker service (see: systemctl status docker)"
  fi
  docker_group
  for _ in $(seq 1 30); do aivu_docker info >/dev/null 2>&1 && break; sleep 1; done
  aivu_docker info >/dev/null 2>&1 || fail "${FAIL:-docker-group}" "${FAIL_DETAIL:-Docker is installed but its daemon does not answer (systemctl status docker)}"
  DOCKER_JUST_INSTALLED=1
}

install_node() {
  head_ "Node.js $NODE_MIN or newer"
  case "$FAMILY" in
    apt)
      pkg_install ca-certificates curl gnupg
      install_key "https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key" /etc/apt/keyrings/nodesource.asc "$NODESOURCE_KEY_FPR"
      printf 'deb [signed-by=/etc/apt/keyrings/nodesource.asc] https://deb.nodesource.com/node_%s.x nodistro main\n' "$NODE_MIN" \
        | as_root tee /etc/apt/sources.list.d/nodesource.list >/dev/null
      APT_UPDATED=0
      pkg_install nodejs ;;
    dnf) pkg_install nodejs npm ;;
    pacman) pkg_install nodejs-lts-jod npm || pkg_install nodejs npm ;;
  esac
  node_ok || fail package "Node.js $NODE_MIN or newer is not available from this system's package sources (found: $(node --version 2>/dev/null || echo none)); install it from https://nodejs.org and retry"
}

install_uv() {
  head_ "uv (Python tool installer) $UV_VERSION"
  local arch want tmp dir
  arch="$(uname -m)"
  case "$arch" in
    x86_64) want="$UV_SHA256_x86_64" ;;
    aarch64|arm64) arch=aarch64; want="$UV_SHA256_aarch64" ;;
    *) fail package "no uv build is pinned for $arch; install uv yourself (https://docs.astral.sh/uv/) and retry" ;;
  esac
  tmp="$(mktemp -d)"
  download "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$arch-unknown-linux-gnu.tar.gz" "$tmp/uv.tar.gz"
  sha_check "$want" "$tmp/uv.tar.gz" || { rm -rf "$tmp"; fail verify "the uv download does not match its pinned checksum; not installing it"; }
  run tar -xzf "$tmp/uv.tar.gz" -C "$tmp"
  dir="$HOME/.local/bin"
  run install -d "$dir"
  run install -m 0755 "$tmp/uv-$arch-unknown-linux-gnu/uv" "$tmp/uv-$arch-unknown-linux-gnu/uvx" "$dir/"
  rm -rf "$tmp"
  uv_ok || fail package "uv was installed to $dir but does not run"
}

system_layer() {
  system_done && { say "System packages: already in place."; return 0; }
  head_ "System layer"
  (( ${#PLAN_PKGS[@]} )) && pkg_install "${PLAN_PKGS[@]}"
  ffmpeg_ok || fail package "ffmpeg and ffprobe are still missing after installing $(ffmpeg_package); install ffmpeg yourself and retry"
  (( NEED_DOCKER )) && install_docker
  (( NEED_NODE )) && install_node
  (( NEED_UV )) && install_uv
  return 0
}

# ---- app layer ----------------------------------------------------------------------------
# Libraries Chromium needs that a minimal install lacks. Debian/Ubuntu use
# Playwright's own list (it knows each release); Fedora and Arch have none.
chromium_system_libs() {
  case "$FAMILY" in
    apt) as_root "$APP/backend/.venv/bin/playwright" install-deps chromium || fail_cmd package "playwright could not install Chromium's system libraries" ;;
    dnf) pkg_install nss nspr atk at-spi2-atk cups-libs libdrm libxkbcommon libXcomposite libXdamage libXfixes libXrandr mesa-libgbm pango cairo alsa-lib libX11 libxcb libXext expat dbus-libs fontconfig freetype ;;
    pacman) pkg_install nss nspr atk at-spi2-core cups libdrm libxkbcommon libxcomposite libxdamage libxfixes libxrandr mesa pango cairo alsa-lib libx11 libxcb libxext expat dbus fontconfig freetype2 ;;
  esac
}

app_layer() {
  app_done && { say "App layer: already in place."; return 0; }
  head_ "App layer in $APP"
  have uv || fail package "uv is not installed (run ./deps.sh system first)"
  have npm || fail package "npm is not installed (run ./deps.sh system first)"
  [[ -f "$APP/backend/requirements.lock" && -f "$APP/frontend/package-lock.json" ]] \
    || fail unknown "$APP does not look like a PATH folder (backend/requirements.lock or frontend/package-lock.json is missing)"

  if (( NEED_VENV )); then
    local py; py="$(venv_python)"
    if [[ -x "$py" ]] && [[ "$("$py" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" != "$PY_VERSION" ]]; then
      say "  backend/.venv is not Python $PY_VERSION; making it again."
      run rm -rf "$APP/backend/.venv"
    elif [[ -x "$py" ]] && venv_interp_private; then
      say "  backend/.venv runs a Python inside a home folder; making it again with one inside PATH's folder."
      run rm -rf "$APP/backend/.venv"
    fi
    # When the system has no Python $PY_VERSION, uv downloads one: into PATH's own folder,
    # so the venv works for whoever runs PATH (the service user on servers).
    [[ -x "$py" ]] || run env UV_PYTHON_INSTALL_DIR="$APP/backend/.python" uv venv --python "$PY_VERSION" "$APP/backend/.venv" \
      || fail_cmd network "uv could not create a Python $PY_VERSION environment"
    run uv pip install --python "$py" --require-hashes -r "$APP/backend/requirements.lock" || fail_cmd network "uv could not install the Python packages from backend/requirements.lock"
    lock_stamp "$APP/backend/requirements.lock" > "$APP/backend/.venv/.aivu-lock.sha256"
  fi

  if (( NEED_MODULES )); then
    (cd "$APP/frontend" && run npm ci --no-audit --no-fund) || fail_cmd network "npm ci failed in frontend/"
    lock_stamp "$APP/frontend/package-lock.json" > "$APP/frontend/node_modules/.aivu-lock.sha256"
  fi

  if (( NEED_CHROMIUM )); then
    head_ "Chromium for video export"
    chromium_system_libs
    PLAYWRIGHT_BROWSERS_PATH=0 run "$APP/backend/.venv/bin/playwright" install chromium || fail_cmd network "playwright could not download Chromium"
    chromium_ok || fail package "Chromium was downloaded but does not start; its system libraries are probably missing (run: ldd on the chrome binary under backend/.venv/lib/python*/site-packages/playwright/driver/package/.local-browsers)"
  fi

  if (( NEED_VOICE )); then
    head_ "Narration voice"
    local t dir name f want
    t="$(voice_target)" || fail unknown "could not read the voice settings from backend/app/config.py"
    dir="${t%$'\t'*}"; name="${t##*$'\t'}"
    run install -d "$dir"
    # shellcheck disable=SC2016  # the python is single-quoted on purpose
    (cd "$APP/backend" && run .venv/bin/python -c '
import sys
from pathlib import Path
from piper.download_voices import download_voice
download_voice(sys.argv[1], Path(sys.argv[2]))' "$name" "$dir") || fail_cmd network "could not download the narration voice $name"
    for f in "$name.onnx" "$name.onnx.json"; do
      want="$(awk -v f="$f" '$2 == f {print $1}' "$ROOT/install/voices.sha256")"
      if [[ -z "$want" ]]; then
        dim "no pinned checksum for $f (a voice other than the default); only its presence is checked"
        [[ -s "$dir/$f" ]] || fail verify "$f was not downloaded"
      elif ! sha_check "$want" "$dir/$f"; then
        rm -f "$dir/$f"
        fail verify "$f does not match its pinned checksum (damaged or changed download); removed it"
      fi
    done
  fi
  return 0
}

# ---- verify and record versions -------------------------------------------------------------
verify_all() {
  head_ "Checking the result"
  (cd "$APP/backend" && .venv/bin/python -c 'import app.main' >/dev/null 2>&1) \
    || fail verify "the backend does not import (backend/.venv/bin/python -c 'import app.main' fails)"
  say "  ✓ backend imports (Python $("$(venv_python)" -c 'import platform; print(platform.python_version())'))"
  ffprobe -version >/dev/null 2>&1 || fail verify "ffprobe does not run"
  say "  ✓ ffprobe runs"
  voice_ok || fail verify "the narration voice is missing or does not match its checksum"
  say "  ✓ narration voice present and checksum-verified"
  chromium_ok || fail verify "Chromium does not start"
  say "  ✓ Chromium starts"
  modules_ok || fail verify "frontend/node_modules is missing or does not match package-lock.json"
  say "  ✓ frontend packages match package-lock.json"
  aivu_docker info >/dev/null 2>&1 || fail "${FAIL:-docker-group}" "${FAIL_DETAIL:-Docker does not answer}"
  say "  ✓ Docker answers"
  if (( DOCKER_JUST_INSTALLED )); then
    # a fresh engine: prove it can start a container (needs its bridge network), not just answer
    aivu_docker run --rm hello-world >/dev/null 2>&1 \
      || { if net_ok; then fail verify "Docker answers but cannot start a container (try: docker run --rm hello-world; check iptables and systemctl status docker)"; else fail network "Docker could not pull its test image and this machine cannot reach the internet"; fi; }
    say "  ✓ Docker starts a container"
  fi
}

record_versions() {
  version os "$OS_ID ($FAMILY)"
  version python "$("$(venv_python)" -c 'import platform; print(platform.python_version())')"
  version uv "$(uv --version | awk '{print $2}')"
  version node "$(node --version)"
  version docker "$(aivu_docker version --format '{{.Server.Version}}' 2>/dev/null || echo unknown)"
  version compose "$(docker compose version --short 2>/dev/null || echo unknown)"
  version ffmpeg "$(ffmpeg -version 2>/dev/null | awk 'NR==1 {print $3}')"
  version piper_voice "$(voice_target | cut -f2)"
  if have nvidia-smi && nvidia-smi >/dev/null 2>&1; then
    version nvidia_driver "$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1)"
  else
    version nvidia_driver "none"
  fi
}

# ---- server profiles: Caddy (the one public listener) and ufw ---------------------------------
# Caddy comes from its own repository on apt (Ubuntu 22.04 has no caddy package),
# from the distribution elsewhere. ufw is distribution-packaged everywhere.
server_layer() {
  head_ "Caddy and ufw (server profiles)"
  if have caddy; then
    say "  Caddy $(caddy version | awk '{print $1}') already installed."
  else
    case "$FAMILY" in
      apt)
        pkg_install ca-certificates curl gnupg debian-keyring debian-archive-keyring apt-transport-https
        local key tmp
        key=/usr/share/keyrings/caddy-stable-archive-keyring.gpg
        tmp="$(mktemp)"
        download "https://dl.cloudsmith.io/public/caddy/stable/gpg.key" "$tmp"
        if [[ " $(gpg --show-keys --with-colons "$tmp" 2>/dev/null | awk -F: '$1 == "fpr" {print $10}' | tr '\n' ' ')" != *" $CADDY_KEY_FPR "* ]]; then
          rm -f "$tmp"; fail verify "Caddy's signing key does not have the expected fingerprint $CADDY_KEY_FPR; not trusting it"
        fi
        gpg --dearmor < "$tmp" > "$tmp.gpg"
        as_root install -m 0644 "$tmp.gpg" "$key"
        rm -f "$tmp" "$tmp.gpg"
        printf 'deb [signed-by=%s] https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version main\n' "$key" \
          | as_root tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
        APT_UPDATED=0
        pkg_install caddy ;;
      dnf) pkg_install caddy ;;
      pacman) pkg_install caddy ;;
    esac
  fi
  have ufw || pkg_install ufw
  have caddy || fail package "Caddy did not install"
  version caddy "$(caddy version | awk '{print $1}')"
  have ufw && version ufw "$(ufw version 2>/dev/null | awk 'NR==1 {print $2}')"
  return 0
}

# ---- main ---------------------------------------------------------------------------------------
main() {
  local cmd="${1:-all}"
  case "$cmd" in
    -h|--help) sed -n '2,32p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; return 0 ;;
    all|plan|check|check-system|system|app|server) ;;
    *) printf 'deps.sh: unknown command %s (try --help)\n' "$cmd" >&2; exit 2 ;;
  esac
  detect_os
  if [[ "$cmd" == server ]]; then server_layer; return 0; fi
  compute_plan
  case "$cmd" in
    plan) print_plan; return 0 ;;
    check-system) if system_done; then exit 0; else exit 1; fi ;;
    check) if system_done && app_done; then exit 0; else exit 1; fi ;;
  esac
  print_plan
  if [[ "$cmd" == all || "$cmd" == system ]]; then system_layer; fi
  if [[ "$cmd" == all || "$cmd" == app ]]; then
    compute_plan
    app_layer
  fi
  if [[ "$cmd" == all ]]; then
    verify_all
    record_versions
    head_ "Dependencies are in place."
  fi
}

main "$@"
