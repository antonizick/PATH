#!/usr/bin/env bash
# install/lib/services.sh without root, Docker or systemd changes (Phase 09):
#   - origin_env: one function decides origin, cookie flag, media auth, /docs;
#   - svc_env: merges into an existing .env (keys the ai step wrote survive),
#     generates the default secrets, strips inline comments for systemd;
#   - the database password is changed only when the volume still accepts the
#     shipped default (never another install's database);
#   - Caddyfile and unit texts (validated by caddy / systemd-analyze if present).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
failures=0; count=0
check() {
  local d="$1"; shift; count=$((count + 1))
  if "$@"; then echo "  ok    $d"; else echo "  FAIL  $d"; failures=$((failures + 1)); fi
}

export NO_COLOR=1
# shellcheck source=install/lib/ui.sh
source "$ROOT/install/lib/ui.sh"
# shellcheck source=install/lib/services.sh
source "$ROOT/install/lib/services.sh"
declare -A ANSWERS=()
OPT_YES=1; OPT_START_AT_LOGIN=""
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT

# ---- origin_env -----------------------------------------------------------------
o="$(origin_env domain path.example.com 8111)"
check "domain: https origin, Secure cookie, media auth on, /docs off, LOCAL_MODE off" \
  bash -c '[[ $0 == *"FRONTEND_ORIGIN=https://path.example.com"* && $0 == *"MEDIA_COOKIE_SECURE=true"* && $0 == *"MEDIA_AUTH_REQUIRED=true"* && $0 == *"ENABLE_API_DOCS=false"* && $0 == *"LOCAL_MODE=false"* && $0 == *"PUBLIC_API_BASE="* ]]' "$o"
o="$(origin_env ip 203.0.113.7 8111)"
check "ip: https://IP origin, same server flags" bash -c '[[ $0 == *"FRONTEND_ORIGIN=https://203.0.113.7"* && $0 == *"MEDIA_COOKIE_SECURE=true"* ]]' "$o"
o="$(origin_env ip 2001:db8::7 8111)"
check "ip (IPv6): bracketed in the origin" bash -c '[[ $0 == *"FRONTEND_ORIGIN=https://[2001:db8::7]"* ]]' "$o"
o="$(origin_env local x 8131)"
check "local: http://localhost:<frontend port>, plain cookie, /docs on" \
  bash -c '[[ $0 == *"FRONTEND_ORIGIN=http://localhost:8131"* && $0 == *"MEDIA_COOKIE_SECURE=false"* && $0 == *"ENABLE_API_DOCS=true"* && $0 == *"BIND_HOST=127.0.0.1"* ]]' "$o"

# ---- svc_env ----------------------------------------------------------------------
APP_DIR="$WORK/app"; mkdir -p "$APP_DIR/backend/.venv/bin"
cp "$ROOT/.env.example" "$ROOT/docker-compose.yml" "$APP_DIR/"
printf '#!/bin/sh\n' > "$APP_DIR/backend/.venv/bin/python"; chmod +x "$APP_DIR/backend/.venv/bin/python"
# What the ai step (Phase 07) may leave: a partial .env with a key and a comment.
printf '%s\n' 'OPENROUTER_API_KEY=sk-test-not-real' 'BEDROCK_PROVIDER_FAST=openai_compat   # set by ai step' 'PATH_OLLAMA_UNIT=my-ollama.service' > "$APP_DIR/.env"
DOCKER_LOG="$WORK/docker.log"; : > "$DOCKER_LOG"
VOLUME_EXISTS=0; DEFAULT_PW_WORKS=0
aivu_docker() {  # stand-in: records calls, never runs Docker
  echo "$*" >> "$DOCKER_LOG"
  case "$1 $2" in
    "volume inspect") (( VOLUME_EXISTS )) ;;
    "compose --env-file") return 0 ;;
    "exec -e") (( DEFAULT_PW_WORKS )) ;;
    "exec -i") cat >/dev/null; return 0 ;;
    *) return 0 ;;
  esac
}
ANSWERS=([exposure]=ip [ip]=203.0.113.7 [port_base]=8130 [admin_email]=owner@example.com [profile]=server-ip)
svc_env >/dev/null
E="$APP_DIR/.env"
check "keys another step wrote survive (provider key, Ollama unit)" \
  bash -c 'grep -qx "OPENROUTER_API_KEY=sk-test-not-real" "$0" && grep -qx "PATH_OLLAMA_UNIT=my-ollama.service" "$0"' "$E"
check "inline comments are stripped (systemd EnvironmentFile reads them as the value)" grep -qx 'BEDROCK_PROVIDER_FAST=openai_compat' "$E"
check "missing keys come from .env.example" grep -q '^MODEL_EMBED=' "$E"
check "ports from --port-base (backend N, frontend N+1)" bash -c 'grep -qx BACKEND_PORT=8130 "$0" && grep -qx FRONTEND_PORT=8131 "$0"' "$E"
check "origin settings written" bash -c 'grep -qx FRONTEND_ORIGIN=https://203.0.113.7 "$0" && grep -qx MEDIA_COOKIE_SECURE=true "$0" && grep -qx ENABLE_API_DOCS=false "$0"' "$E"
check "JWT secret generated (64 hex)" grep -qE '^JWT_SECRET=[0-9a-f]{64}$' "$E"
check "default admin password cleared, email set" bash -c 'grep -qx "ADMIN_PASSWORD=" "$0" && grep -qx ADMIN_EMAIL=owner@example.com "$0"' "$E"
pw="$(env_get "$E" POSTGRES_PASSWORD)"
check "Postgres password generated and DATABASE_URL follows it" \
  bash -c '[[ $0 =~ ^[0-9a-f]{48}$ ]] && grep -qx "DATABASE_URL=postgresql://path:$0@localhost:5433/path" "$1"' "$pw" "$E"
check ".env is mode 600" bash -c '[[ $(stat -c %a "$0") == 600 ]]' "$E"
check "no volume: Docker never asked to change a password" bash -c '! grep -q "exec -i" "$0"' "$DOCKER_LOG"
before="$(sha256sum < "$E")"
svc_env >/dev/null
check "a second run changes nothing (secrets kept)" bash -c '[[ $0 == "$(sha256sum < "$1")" ]]' "$before" "$E"
check "env_get matches what bash reads" bash -c 'set -a; source "$0"; [[ $FRONTEND_ORIGIN == "$1" && $JWT_SECRET == "$2" ]]' "$E" "$(env_get "$E" FRONTEND_ORIGIN)" "$(env_get "$E" JWT_SECRET)"

# The password rotation on an existing volume.
env_set "$E" POSTGRES_PASSWORD path; : > "$DOCKER_LOG"; VOLUME_EXISTS=1; DEFAULT_PW_WORKS=0; FAIL=""
rc=0; svc_env >/dev/null || rc=$?
check "volume that refuses the default password: step fails, nothing altered" \
  bash -c '[[ $0 == 1 && $1 == *"does not accept the password"* ]] && ! grep -q "exec -i" "$2" && grep -qx POSTGRES_PASSWORD=path "$3"' "$rc" "$FAIL_DETAIL" "$DOCKER_LOG" "$E"
: > "$DOCKER_LOG"; DEFAULT_PW_WORKS=1
svc_env >/dev/null
check "volume that still has the default password: role password changed, .env updated" \
  bash -c 'grep -q "exec -i" "$0" && ! grep -qx POSTGRES_PASSWORD=path "$1"' "$DOCKER_LOG" "$E"

# ---- Caddyfile ------------------------------------------------------------------------
c="$(caddyfile_text domain path.example.com 8110 8111)"
check "domain Caddyfile: the site, /api and /media to the backend, the rest to the frontend" \
  bash -c '[[ $0 == *$'"'"'\npath.example.com {'"'"'* && $0 == *"handle /api/*"* && $0 == *"handle /media/*"* && $0 == *"reverse_proxy 127.0.0.1:8110"* && $0 == *"reverse_proxy 127.0.0.1:8111"* && $0 != *"tls internal"* ]]' "$c"
c="$(AIVU_ACME_CA=https://pebble:14000/dir AIVU_ACME_CA_ROOT=/p.pem caddyfile_text domain path.test 8110 8111)"
check "test ACME CA goes into the global options" bash -c '[[ $0 == *"acme_ca https://pebble:14000/dir"* && $0 == *"acme_ca_root /p.pem"* ]]' "$c"
c="$(caddyfile_text ip 203.0.113.7 8110 8111)"
check "IP Caddyfile: internal CA, default_sni, never the system trust store" \
  bash -c '[[ $0 == *"https://203.0.113.7 {"* && $0 == *"tls internal"* && $0 == *"default_sni 203.0.113.7"* && $0 == *"skip_install_trust"* ]]' "$c"
if command -v caddy >/dev/null 2>&1; then
  for e in domain ip; do
    caddyfile_text "$e" "$([[ $e == ip ]] && echo 203.0.113.7 || echo path.example.com)" 8110 8111 > "$WORK/Caddyfile.$e"
    check "caddy validate accepts the $e Caddyfile" caddy validate --adapter caddyfile --config "$WORK/Caddyfile.$e"
  done
else
  echo "  skip  caddy validate (caddy not installed; the Incus runs validate it)"
fi

# ---- units ---------------------------------------------------------------------------
ANSWERS[profile]=local
u="$(user_unit_text)"
check "user unit runs deploy.sh serve with the Node dir, never enabled by default" \
  bash -c '[[ $0 == *"ExecStart=$1/deploy.sh serve"* && $0 == *"Environment=AIVU_NODE_DIR="* && $0 == *"KillMode=mixed"* && $0 == *"WantedBy=default.target"* ]]' "$u" "$APP_DIR"
ANSWERS[profile]="server-ip"
t="$(system_unit_texts)"
check "system units: service user, EnvironmentFile, loopback, hardening" \
  bash -c '[[ $0 == *"User=aivu"* && $0 == *"EnvironmentFile=$1/.env"* && $0 == *"--host 127.0.0.1 --port 8130"* && $0 == *"HOST=127.0.0.1 PORT=8131"* && $0 == *"NoNewPrivileges=yes"* && $0 == *"Requires=aivu-db.service"* ]]' "$t" "$APP_DIR"
check "the frontend unit gets no .env (it needs none of the secrets)" \
  bash -c '[[ $(awk "/^=== aivu-frontend/{on=1} on" <<<"$0") != *EnvironmentFile* ]]' "$t"
# A build in flight must not hold a stop open until SIGKILL (unit left failed, OCC Distressed).
grace="$(sed -n 's/^SHUTDOWN_GRACE_S=\([0-9]*\)$/\1/p' "$ROOT/deploy.sh")"
check "uvicorn's shutdown wait ends inside TimeoutStopSec (user and server units)" \
  bash -c '[[ -n $2 && $2 -lt 60 && $0 == *"TimeoutStopSec=60"* && $1 == *"--timeout-graceful-shutdown 30"* && $1 == *"TimeoutStopSec=60"* ]] && grep -q -- "--timeout-graceful-shutdown \"\$SHUTDOWN_GRACE_S\"" "$3/deploy.sh"' "$u" "$t" "$grace" "$ROOT"
check "the backend runs from the venv's python, never uv" bash -c '[[ $0 == *"$1/backend/.venv/bin/python -m uvicorn"* && $0 != *" uv "* ]]' "$t" "$APP_DIR"
if command -v systemd-analyze >/dev/null 2>&1; then
  mkdir -p "$WORK/units"
  for n in aivu-db.service aivu-backend.service aivu-frontend.service; do
    awk -v n="=== $n" '$0 == n {on = 1; next} /^=== / {on = 0} on' <<<"$t" > "$WORK/units/$n"
  done
  user_unit_text > "$WORK/units/aivu.service"
  # Only syntax problems count here: the binaries and user exist on a real target.
  out="$(cd "$WORK/units" && systemd-analyze verify --man=no ./*.service 2>&1 | grep -viE 'not executable|No such file|does not exist|Failed to resolve|aivu-db.service: Command|docker.service|user aivu|Unit .* not found|Failed to prepare' || true)"
  check "systemd-analyze finds no syntax problem in the four units" bash -c '[[ -z $0 ]] || { printf "%s\n" "$0" | sed "s/^/        /"; false; }' "$out"
fi

# ---- ssh_ports: 22 always, plus sshd's configured and listening ports (root reads faked)
fakebin="$(mktemp -d)"; printf '#!/bin/sh\n' > "$fakebin/sshd"; chmod +x "$fakebin/sshd"
_root_read() {
  case "$1" in
    */sshd) printf 'port 2222\nport 22\naddressfamily any\n' ;;
    ss) printf 'LISTEN 0 128 0.0.0.0:2200 0.0.0.0:* users:(("sshd",pid=1,fd=3))\nLISTEN 0 4096 127.0.0.1:8110 0.0.0.0:* users:(("python",pid=2,fd=9))\n' ;;
  esac
}
check "ssh_ports keeps 22 plus sshd's configured and listening ports, nothing else" \
  test "$(PATH="$fakebin:$PATH" ssh_ports)" = "22 2200 2222"
_root_read() { return 1; }
check "ssh_ports falls back to 22 when nothing can be read" test "$(PATH="$fakebin:$PATH" ssh_ports)" = "22"
rm -rf "$fakebin"

echo
if (( failures )); then echo "installer services: $failures failure(s) of $count"; exit 1; fi
echo "installer services: all $count checks passed"
