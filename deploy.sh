#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH — one-command local setup & launch
#
#   ./deploy.sh            # start PATH (same as `up`)
#   ./deploy.sh up         # start PATH through systemd: the installed unit
#                          # (install.sh), else a transient user unit
#   ./deploy.sh stop       # stop it (Postgres container included)
#   ./deploy.sh restart [--db]   # force recovery: kill stuck processes, start again
#   ./deploy.sh logs       # follow the journal
#   ./deploy.sh health     # check ports + Ollama/XTTS + schema
#   ./deploy.sh serve      # foreground: Postgres + backend + built frontend, no
#                          # reload; SIGTERM stops all three (systemd / OCC entry point)
#   ./deploy.sh serve --dev   # the same with the Vite dev server (hot reload)
#   ./deploy.sh build [--force]   # build the frontend if its sources changed
#   ./deploy.sh sync       # install backend/frontend deps if their lockfiles changed
#                          # (serve does this itself before starting)
#   ./deploy.sh backend    # run backend (native, hot reload), foreground
#   ./deploy.sh frontend   # run frontend dev server, foreground
#   ./deploy.sh setup      # legacy: venv + npm deps + Postgres (prefer ./setup)
#
# Ports come from .env (BACKEND_PORT / FRONTEND_PORT / DB_PORT); defaults are
# the reserved PATH block: backend 8110, frontend 8111, db 5433. Logs go to the
# journal (no PID or log files in /tmp).
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

# Load .env first so every subcommand sees the same ports and settings.
if [[ -f .env ]]; then set -a; source .env; set +a; fi
# The installer's units record where Node was found (mise, nvm, /usr/bin…).
[[ -n "${AIVU_NODE_DIR:-}" ]] && PATH="$AIVU_NODE_DIR:$PATH"
# shellcheck source=install/lib/docker.sh
source "$ROOT/install/lib/docker.sh"
BACKEND_PORT="${BACKEND_PORT:-8110}"
FRONTEND_PORT="${FRONTEND_PORT:-8111}"
DB_PORT="${DB_PORT:-5433}"
export BACKEND_PORT FRONTEND_PORT DB_PORT
OLLAMA_URL="${OLLAMA_BASE_URL:-http://localhost:11434}"
XTTS_PORT=8300

# Hot reload, minus the files that must never trigger one. Test scripts and
# their scratch helpers live in backend/ and get written while the server runs;
# WatchFiles restarts on them, and if a lesson compile or deck build is in
# flight, uvicorn's shutdown blocks forever on "Waiting for background tasks to
# complete" — leaving the reloader holding :8110 with no worker behind it, so
# requests hang instead of failing. That presents as "I can't log in".
# Cost a hung backend on 2026-07-29; do not drop these excludes.
RELOAD_OPTS=(--reload
             --reload-exclude 'test_*.py'
             --reload-exclude 'verify_*.py'
             --reload-exclude '_*.py')

# Seconds uvicorn waits for in-flight background work on stop (cmd_serve); must stay
# well under the units' TimeoutStopSec=60 (install/lib/services.sh).
SHUTDOWN_GRACE_S=30

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; CYAN='\033[0;36m'; NC='\033[0m'
say()  { echo -e "${CYAN}▸${NC} $*"; }
ok()   { echo -e "${GREEN}✓${NC} $*"; }
warn() { echo -e "${YELLOW}!${NC} $*"; }
die()  { echo -e "${RED}✗ $*${NC}" >&2; exit 1; }

# lsof can't see root-owned docker-proxy listeners when run unprivileged, so we
# also fall back to an actual TCP connect via bash /dev/tcp.
port_in_use() {
  lsof -iTCP:"$1" -sTCP:LISTEN -t >/dev/null 2>&1 && return 0
  (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && { exec 3>&- 3<&-; return 0; } || return 1
}

# A listening port is NOT a working backend. Under --reload the parent holds
# :8110 while a worker sits in graceful shutdown waiting on an in-flight deck
# build, so requests are accepted and never answered — every port check reads
# green while login hangs forever. Ask the app, not the kernel.
# Cost a login outage on 2026-07-29; never downgrade this to a port check.
backend_responding() {
  curl -sf --max-time 3 "http://localhost:$BACKEND_PORT/api/ping" >/dev/null 2>&1
}

require() { command -v "$1" >/dev/null 2>&1 || die "missing dependency: $1"; }

# Support both Compose v2 plugin ("docker compose") and legacy v1 ("docker-compose").
# We probe an actual project command, not just `version`, because some legacy
# docker-compose builds (v1.29 against newer docker-py) error only on real use.
DC=""
if docker compose version >/dev/null 2>&1; then
  DC="docker compose"
elif command -v docker-compose >/dev/null 2>&1 && docker-compose ps >/dev/null 2>&1; then
  DC="docker-compose"
fi

DB_CONTAINER="${DB_CONTAINER:-path-db}"
DB_VOLUME="${DB_VOLUME:-path_pgdata}"

# Bring up Postgres. Prefer Compose; fall back to a plain `docker run` when no
# working Compose is available (keeps "one command" true on any box).
start_db() {
  if [[ "$DC" == "docker compose" ]]; then
    aivu_docker compose up -d db && return 0
  elif [[ -n "$DC" ]]; then
    $DC up -d db && return 0
  fi
  warn "no working docker-compose — starting Postgres via 'docker run'"
  if aivu_docker ps -a --format '{{.Names}}' | grep -qx "$DB_CONTAINER"; then
    aivu_docker start "$DB_CONTAINER" >/dev/null
  else
    # Loopback only (see docker-compose.yml's standing rule) and the same
    # literal "path_pgdata" volume name Compose now pins, so this fallback
    # path and `docker compose up -d db` never diverge onto two volumes.
    aivu_docker run -d --name "$DB_CONTAINER" \
      -e POSTGRES_USER="${POSTGRES_USER:-path}" \
      -e POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-path}" \
      -e POSTGRES_DB="${POSTGRES_DB:-path}" \
      -p "127.0.0.1:${DB_PORT}:5432" -v "$DB_VOLUME":/var/lib/postgresql/data \
      postgres:16-alpine >/dev/null
  fi
}

stop_db() {
  if [[ "$DC" == "docker compose" ]]; then aivu_docker compose stop db 2>/dev/null && return 0
  elif [[ -n "$DC" ]]; then $DC stop db 2>/dev/null && return 0; fi
  aivu_docker stop "$DB_CONTAINER" 2>/dev/null || true
}

db_ready() { aivu_docker exec "$DB_CONTAINER" pg_isready -U "${POSTGRES_USER:-path}" >/dev/null 2>&1; }

check_port_free() {
  local port="$1" who="$2"
  if port_in_use "$port"; then
    warn "port $port ($who) is already in use:"
    lsof -iTCP:"$port" -sTCP:LISTEN | tail -n +1 | sed 's/^/    /'
    warn "PATH expects $port for $who. Free it or update .env / ports ledger."
    return 1
  fi
  ok "port $port free for $who"
}

ensure_env() {
  if [[ ! -f .env ]]; then
    cp .env.example .env
    ok "created .env from .env.example (edit secrets before any non-local use)"
  fi
}

# ── Health ───────────────────────────────────────────────────────────────────
cmd_health() {
  say "Port + dependency health"
  if backend_responding; then
    ok "backend  :$BACKEND_PORT  responding"
  elif port_in_use "$BACKEND_PORT"; then
    warn "backend  :$BACKEND_PORT  LISTENING BUT NOT RESPONDING — hung reloader."
    warn "         Requests will hang, not fail. Fix: ./deploy.sh restart"
  else
    warn "backend  :$BACKEND_PORT  down"
  fi
  if curl -sf --max-time 3 -o /dev/null "http://127.0.0.1:$FRONTEND_PORT/"; then ok "frontend :$FRONTEND_PORT responding"
  elif port_in_use "$FRONTEND_PORT"; then warn "frontend :$FRONTEND_PORT listening but not responding"
  else warn "frontend :$FRONTEND_PORT down"; fi
  port_in_use "$DB_PORT"       && ok "postgres :$DB_PORT       listening"  || warn "postgres :$DB_PORT       down"
  # Schema vs models and Alembic revision (app/schema_check.py; verify check 2).
  if port_in_use "$DB_PORT" && [[ -x backend/.venv/bin/python ]]; then
    if schema_out="$(cd backend && .venv/bin/python -m app.schema_check 2>&1)"; then
      ok "schema   matches the models, at the Alembic head"
    else
      warn "schema   $(echo "$schema_out" | grep -c '^PROBLEM') problem(s):"
      echo "$schema_out" | grep '^PROBLEM' | sed 's/^/           /'
    fi
  fi
  if curl -sf "$OLLAMA_URL/api/tags" >/dev/null 2>&1; then
    ok "ollama   $OLLAMA_URL reachable"
    # Read the live router config from the backend (authoritative: DB + .env),
    # so this check never drifts from the actually-configured models.
    health_json="$(curl -s --max-time 5 "http://localhost:$BACKEND_PORT/api/health" 2>/dev/null || true)"
    if [[ -n "$health_json" ]] && echo "$health_json" | grep -q '"models"'; then
      while IFS=$'\t' read -r role name present; do
        if [[ "$present" == "True" ]]; then ok "  model $name ($role) present"
        else warn "  model $name ($role) MISSING (ollama pull $name)"; fi
      done < <(echo "$health_json" | python3 -c '
import sys, json
d = json.load(sys.stdin)
for role, m in d.get("ollama", {}).get("models", {}).items():
    print("%s\t%s\t%s" % (role, m.get("name", "?"), m.get("present")))')
    else
      warn "  backend :$BACKEND_PORT not up — cannot read live model config (start it, then re-check)"
    fi
  else
    warn "ollama   $OLLAMA_URL unreachable — Professor/Designer/Tests will fail"
  fi
  port_in_use "$XTTS_PORT" && ok "xtts     :$XTTS_PORT  listening (Phase 1+)" || warn "xtts     :$XTTS_PORT  down (optional until Phase 1)"
}

# ── Setup ────────────────────────────────────────────────────────────────────
cmd_setup() {
  require docker; require python3; require curl
  ensure_env
  set -a; source .env; set +a

  say "Starting Postgres on :$DB_PORT"
  check_port_free "$DB_PORT" "postgres" || warn "continuing — assuming existing Postgres is PATH's"
  start_db
  say "Waiting for Postgres to accept connections..."
  for _ in $(seq 1 30); do
    if db_ready; then ok "Postgres ready"; break; fi
    sleep 1
  done

  say "Setting up backend virtualenv"
  if [[ ! -d backend/.venv ]]; then python3 -m venv backend/.venv; fi
  backend/.venv/bin/pip install -q --upgrade pip
  backend/.venv/bin/pip install -q -r backend/requirements.txt
  ok "backend deps installed"

  if command -v npm >/dev/null 2>&1; then
    say "Installing frontend deps"
    (cd frontend && npm install --silent)
    ok "frontend deps installed"
  else
    warn "npm not found — skipping frontend install"
  fi
  ok "setup complete"
}

cmd_backend() {
  ensure_env; set -a; source .env; set +a
  check_port_free "$BACKEND_PORT" "backend" || die "backend port busy"
  say "Starting backend on :$BACKEND_PORT (Ctrl-C to stop)"
  # Loopback by default: /media serves narrated course material from unguessable
  # but unauthenticated URLs, so binding the LAN is opt-in rather than assumed.
  # Set BIND_HOST=0.0.0.0 in .env to expose it deliberately.
  local bind="${BIND_HOST:-127.0.0.1}"
  [[ "$bind" != "127.0.0.1" ]] && warn "backend bound to $bind — reachable beyond this machine"
  cd backend && exec .venv/bin/uvicorn app.main:app --host "$bind" --port "$BACKEND_PORT" \
       "${RELOAD_OPTS[@]}"
}

cmd_frontend() {
  check_port_free "$FRONTEND_PORT" "frontend" || die "frontend port busy"
  say "Starting frontend on :$FRONTEND_PORT (Ctrl-C to stop)"
  if [[ "${BIND_HOST:-127.0.0.1}" == "127.0.0.1" ]]; then
    cd frontend && exec npm run dev -- --port "$FRONTEND_PORT"
  else
    cd frontend && exec npm run dev -- --port "$FRONTEND_PORT" --host
  fi
}

# ── Service control: systemd, never PID files ───────────────────────────────
# Which systemd unit runs PATH from this folder: the installer's system units
# (server profiles), its user unit (local profile), or a transient user unit
# that `up` creates when nothing is installed. Matching on the folder keeps a
# second checkout (a worktree, a test copy) from driving another one's unit.
UNIT_MODE=""
unit_mode() {
  [[ -n "$UNIT_MODE" ]] && { echo "$UNIT_MODE"; return; }
  if grep -qsx "WorkingDirectory=$ROOT/backend" /etc/systemd/system/aivu-backend.service; then UNIT_MODE=system
  elif grep -qsx "WorkingDirectory=$ROOT" "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/aivu.service"; then UNIT_MODE=user
  else UNIT_MODE=adhoc; fi
  echo "$UNIT_MODE"
}
ADHOC_UNIT="aivu-dev-$BACKEND_PORT"
SYSTEM_UNITS=(aivu-db.service aivu-backend.service aivu-frontend.service)
sctl_system() { if (( EUID == 0 )); then systemctl "$@"; else sudo systemctl "$@"; fi; }

unit_journal() {  # journalctl args for this install's unit(s)
  case "$(unit_mode)" in
    system) echo "-u aivu-backend -u aivu-frontend -u aivu-db" ;;
    user)   echo "--user -u aivu" ;;
    adhoc)  echo "--user -u $ADHOC_UNIT" ;;
  esac
}

cmd_up() {
  ensure_env
  [[ -x backend/.venv/bin/python && -d frontend/node_modules ]] || die "dependencies missing: run ./setup first"
  case "$(unit_mode)" in
    system) say "Starting PATH (system units)"; sctl_system start "${SYSTEM_UNITS[@]}" ;;
    user)   say "Starting PATH (systemctl --user start aivu)"; systemctl --user start aivu.service ;;
    adhoc)
      systemctl --user show-environment >/dev/null 2>&1 \
        || die "no systemd user session here: run ./deploy.sh serve in a terminal instead"
      if systemctl --user is-active --quiet "$ADHOC_UNIT"; then ok "already running ($ADHOC_UNIT)"
      else
        say "Starting PATH as transient unit $ADHOC_UNIT (install.sh makes a permanent one)"
        systemctl --user reset-failed "$ADHOC_UNIT" 2>/dev/null || true
        systemd-run --user --quiet --collect --unit="$ADHOC_UNIT" --working-directory="$ROOT" \
          --setenv=AIVU_NODE_DIR="$(dirname "$(command -v node)")" \
          --property=KillMode=mixed --property=TimeoutStopSec=60 "$ROOT/deploy.sh" serve
      fi ;;
  esac
  wait_for_ping "http://127.0.0.1:$BACKEND_PORT/api/ping" "backend" 120
  cmd_health
  echo
  ok "PATH up →  http://localhost:$FRONTEND_PORT"
  say "Logs: journalctl $(unit_journal) -f   (or ./deploy.sh logs)"
}

cmd_stop() {
  case "$(unit_mode)" in
    system) sctl_system stop aivu-frontend.service aivu-backend.service aivu-db.service && ok "stopped" ;;
    user)   systemctl --user stop aivu.service && ok "stopped" ;;
    adhoc)
      if systemctl --user is-active --quiet "$ADHOC_UNIT" 2>/dev/null; then
        systemctl --user stop "$ADHOC_UNIT" && ok "stopped $ADHOC_UNIT"
      fi
      # A PATH started by an older deploy.sh (background processes, no unit).
      pkill -f "uvicorn app.main:app --host .* --port $BACKEND_PORT( |$)" 2>/dev/null && say "stopped a stray backend" || true
      stop_db; ok "stopped" ;;
  esac
}

cmd_logs() {
  # shellcheck disable=SC2046  # word splitting of the unit arguments is intended
  exec journalctl $(unit_journal) -f -n 100
}

# kill_port — force-kill whatever process is holding a port (handles hung/zombie processes)
kill_port() {
  local port="$1" label="$2"
  local pids
  pids=$(lsof -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null || true)
  if [[ -z "$pids" ]]; then
    ok "$label :$port already free"
    return
  fi
  say "Killing $label processes on :$port (PIDs: $pids)"
  # SIGTERM first, then SIGKILL if still alive after 3s
  echo "$pids" | xargs kill -TERM 2>/dev/null || true
  local waited=0
  while lsof -iTCP:"$port" -sTCP:LISTEN -t >/dev/null 2>&1; do
    sleep 1; (( waited++ ))
    if (( waited >= 3 )); then
      echo "$pids" | xargs kill -KILL 2>/dev/null || true
      break
    fi
  done
  ok "$label :$port freed"
}

wait_for_ping() {
  local url="$1" label="$2" deadline=$(( $(date +%s) + ${3:-30} ))
  say "Waiting for $label to come online…"
  while (( $(date +%s) < deadline )); do
    if curl -sf --max-time 2 "$url" >/dev/null 2>&1; then
      ok "$label is up"
      return 0
    fi
    sleep 1
  done
  # Show the reason here: the actual error (port busy, traceback) is in the
  # journal, not on the operator's screen.
  warn "$label did not respond within ${3:-30}s — last 20 journal lines:"
  # shellcheck disable=SC2046  # word splitting of the unit arguments is intended
  journalctl $(unit_journal) -n 20 --no-pager 2>/dev/null | sed 's/^/    /'
  die "$label failed to start (see above)"
}

cmd_restart() {
  # Usage: ./deploy.sh restart [--db]
  #   --db  also restart the Postgres container (use when DB is unresponsive)
  local restart_db=false
  [[ "${2:-}" == "--db" ]] && restart_db=true
  ensure_env; set -a; source .env; set +a

  echo
  say "PATH — force recovery restart$([[ "$restart_db" == true ]] && echo ' (including Postgres)')"
  cmd_stop || true
  # Whatever still holds the ports after the unit stopped is stuck: kill it.
  kill_port "$BACKEND_PORT"  "backend"
  kill_port "$FRONTEND_PORT" "frontend"
  if [[ "$restart_db" == true ]]; then
    say "Restarting Postgres container ($DB_CONTAINER)"
    aivu_docker restart "$DB_CONTAINER" >/dev/null 2>&1 || warn "could not restart $DB_CONTAINER — is Docker running?"
  fi
  cmd_up
}

# Foreground supervisor for systemd / OCC: no --reload (a reloader can wedge,
# see RELOAD_OPTS above), logs to stdout (the journal), and SIGTERM brings
# down backend, frontend and the Postgres container together so a stopped
# PATH costs nothing.
frontend_stale() {
  [[ -f frontend/build/index.js && -f frontend/build/.aivu-built ]] || return 0
  [[ -n "$(find frontend/src frontend/static frontend/package-lock.json frontend/svelte.config.js \
             frontend/vite.config.ts -newer frontend/build/.aivu-built -print -quit 2>/dev/null)" ]]
}

cmd_build() {
  if [[ "${2:-}" != --force ]] && ! frontend_stale; then ok "frontend build is current"; return 0; fi
  require npm
  [[ -d frontend/node_modules ]] || die "frontend deps missing — run ./setup first"
  say "Building the frontend (npm run build)"
  local stamp; stamp="$(mktemp)"   # taken before the build, so edits made meanwhile count
  (cd frontend && npm run build --silent) || { rm -f "$stamp"; die "frontend build failed"; }
  mv -f "$stamp" frontend/build/.aivu-built
  ok "frontend built"
}

# Dependencies that changed since the last install (a `git pull`, a merged phase)
# are installed before anything imports them; without this a new requirement
# crashed the backend at import while `serve` only checked the venv existed.
# Same lockfiles and stamps as deps.sh, so the two agree. No sudo: Chromium's
# system libraries, the voice and a wrong Python version stay with ./deps.sh.
lock_stamp() { sha256sum "$1" | cut -d' ' -f1; }
sync_deps() {
  local s
  s="$(lock_stamp backend/requirements.lock)"
  if [[ "$(cat backend/.venv/.aivu-lock.sha256 2>/dev/null)" != "$s" ]]; then
    require uv
    say "Backend dependencies changed; syncing backend/.venv from requirements.lock"
    uv pip install -q --python backend/.venv/bin/python --require-hashes -r backend/requirements.lock \
      || die "could not sync the backend dependencies — run ./deps.sh app"
    printf '%s\n' "$s" > backend/.venv/.aivu-lock.sha256
    ok "backend deps synced"
  fi
  s="$(lock_stamp frontend/package-lock.json)"
  if [[ "$(cat frontend/node_modules/.aivu-lock.sha256 2>/dev/null)" != "$s" ]]; then
    require npm
    say "Frontend dependencies changed; npm ci"
    (cd frontend && npm ci --silent --no-audit --no-fund) \
      || die "could not sync the frontend dependencies — run ./deps.sh app"
    printf '%s\n' "$s" > frontend/node_modules/.aivu-lock.sha256
    ok "frontend deps synced"
  fi
}

cmd_serve() {
  local dev=0
  [[ "${2:-}" == --dev ]] && dev=1
  require docker; require curl
  [[ -x backend/.venv/bin/uvicorn ]] || die "backend venv missing — run ./setup first"
  [[ -d frontend/node_modules ]]     || die "frontend deps missing — run ./setup first"
  sync_deps
  (( dev )) || cmd_build
  check_port_free "$BACKEND_PORT" "backend"   || die "backend port busy"
  check_port_free "$FRONTEND_PORT" "frontend" || die "frontend port busy"
  if ! curl -sf --max-time 2 "$OLLAMA_URL/api/version" >/dev/null 2>&1; then
    if [[ -n "${PATH_OLLAMA_UNIT:-}" ]]; then
      say "Ollama down — starting user unit $PATH_OLLAMA_UNIT"
      systemctl --user start "$PATH_OLLAMA_UNIT" || warn "could not start $PATH_OLLAMA_UNIT"
    else
      warn "Ollama unreachable at $OLLAMA_URL — AI features fail until it is up"
    fi
  fi
  say "Starting Postgres on :$DB_PORT"
  start_db
  for _ in $(seq 1 30); do db_ready && break; sleep 1; done
  db_ready || die "Postgres did not become ready (docker logs $DB_CONTAINER)"
  ok "Postgres ready"

  local bind="${BIND_HOST:-127.0.0.1}" pids=()
  shutdown() {
    trap - TERM INT
    say "Stopping PATH"
    kill "${pids[@]}" 2>/dev/null || true
    wait "${pids[@]}" 2>/dev/null || true
    [[ "${PATH_KEEP_DB:-0}" == 1 ]] || stop_db >/dev/null 2>&1 || true
    ok "PATH stopped"
    exit 0
  }
  trap shutdown TERM INT
  # A deck build or compile runs as a background task, and uvicorn's shutdown
  # waits for it with no limit. Past systemd's TimeoutStopSec=60 the unit is
  # SIGKILLed and left "failed", which OCC shows as Distressed and will not
  # start (2026-12-24). 30 s ends the wait well inside that; the unfinished
  # build is lost either way (in-process jobs do not survive a restart).
  ( cd backend && exec .venv/bin/uvicorn app.main:app --host "$bind" --port "$BACKEND_PORT" \
      --timeout-graceful-shutdown "$SHUTDOWN_GRACE_S" ) &
  pids+=($!)
  if (( dev )); then
    ( cd frontend && exec npm run dev -- --port "$FRONTEND_PORT" --strictPort --host "$bind" ) &
  else
    # The built SvelteKit server; it forwards /api and /media to the backend
    # itself (src/hooks.server.ts), so the browser sees one origin.
    ( cd frontend && HOST="$bind" PORT="$FRONTEND_PORT" API_PROXY_TARGET="http://127.0.0.1:$BACKEND_PORT" \
        BODY_SIZE_LIMIT=Infinity NODE_ENV=production exec node build ) &
  fi
  pids+=($!)
  ok "PATH serving → http://localhost:$FRONTEND_PORT  (API :$BACKEND_PORT)"
  # If either child dies, take the whole service down so systemd/OCC sees it.
  wait -n "${pids[@]}" || true
  warn "a PATH process exited — shutting down"
  shutdown
}

case "${1:-up}" in
  up)       cmd_up ;;
  setup)    cmd_setup ;;
  backend)  cmd_backend ;;
  frontend) cmd_frontend ;;
  health)   cmd_health ;;
  stop)     cmd_stop ;;
  restart)  cmd_restart "$@" ;;
  serve)    cmd_serve "$@" ;;
  build)    cmd_build "$@" ;;
  sync)     sync_deps ;;
  logs)     cmd_logs ;;
  *) echo "usage: ./deploy.sh [up|stop|restart [--db]|logs|health|serve [--dev]|build [--force]|sync|backend|frontend|setup]"; exit 1 ;;
esac
