# shellcheck shell=bash
# Services, exposure and the admin account (Phase 09; ADR-0012, ADR-0020, ADR-0030).
#
# Sourced by install/lib/steps.sh (the services / exposure / admin steps) and by
# manage.sh (`./manage.sh exposure`). Everything that depends on how people
# reach PATH comes from one function, origin_env, so Caddy, the backend's CORS
# origin and the media cookie's Secure flag can never disagree.
#
#   local          ~/.config/systemd/user/aivu.service runs `deploy.sh serve`
#                  (Postgres container + backend + built frontend, loopback only)
#   server-domain  system units aivu-db / aivu-backend / aivu-frontend under the
#   server-ip      service user `aivu`, behind Caddy (Let's Encrypt, or Caddy's
#                  internal CA for an IP), ufw default-deny + 22/80/443
#
# Test hooks (never set on a real machine): AIVU_SYSTEMD_USER_DIR,
# AIVU_SYSTEMD_SYSTEM_DIR, AIVU_CADDYFILE write the files somewhere else;
# AIVU_ACME_CA / AIVU_ACME_CA_ROOT point Caddy at a test ACME CA (Pebble).

SVC_MARK="# Managed by PATH's installer (install.sh); rewritten on every run."
SVC_USER=aivu
SVC_DATA_DIRS=(backend/media backend/uploads backend/lancedb backend/voices backend/models)
SYSTEM_UNITS=(aivu-db.service aivu-backend.service aivu-frontend.service)

user_unit_dir()   { printf '%s' "${AIVU_SYSTEMD_USER_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user}"; }
system_unit_dir() { printf '%s' "${AIVU_SYSTEMD_SYSTEM_DIR:-/etc/systemd/system}"; }
caddyfile_path()  { printf '%s' "${AIVU_CADDYFILE:-/etc/caddy/Caddyfile}"; }

# Print, then run as root (S8: every machine-wide change is shown before it happens).
svc_root() {
  printf '  %s+ %s%s\n' "$C_DIM" "$*" "$C_RESET"
  if (( EUID == 0 )); then "$@"; else sudo "$@"; fi
}
svc_run() { printf '  %s+ %s%s\n' "$C_DIM" "$*" "$C_RESET"; "$@"; }
as_svc_user() {  # run a read-only check as the service user
  if (( EUID == 0 )); then runuser -u "$SVC_USER" -- "$@"; else sudo -u "$SVC_USER" "$@"; fi
}

# ---- .env ----------------------------------------------------------------------
env_get() {  # file key -> value of the last KEY= line (unquoted, inline comment dropped)
  [[ -f "$1" ]] || return 0
  awk -v k="$2" 'index($0, k "=") == 1 { v = substr($0, length(k) + 2) } END {
    if (v ~ /^".*"$/ || v ~ /^\047.*\047$/) v = substr(v, 2, length(v) - 2)
    else sub(/[ \t]+#.*$/, "", v)
    print v }' "$1"
}

env_set() {  # file key value: replace the KEY= line, or append it; keeps mode 0600
  local f="$1" tmp
  tmp="$(mktemp "$f.XXXXXX")"
  K="$2" V="$3" awk 'BEGIN { k = ENVIRON["K"]; v = ENVIRON["V"] }
    index($0, k "=") == 1 { if (!done) print k "=" v; done = 1; next }
    { print } END { if (!done) print k "=" v }' "$f" > "$tmp"
  chmod 600 "$tmp"
  mv -f "$tmp" "$f"
}

# systemd's EnvironmentFile= keeps an inline "# comment" as part of the value,
# where bash and the backend drop it: strip it from unquoted values so all
# three read the same thing.
env_strip_inline_comments() {
  local f="$1" tmp
  grep -qE '^[A-Za-z_][A-Za-z0-9_]*=[^"'"'"']*[[:space:]]#' "$f" || return 0
  tmp="$(mktemp "$f.XXXXXX")"
  awk '/^[A-Za-z_][A-Za-z0-9_]*=/ && $0 !~ /^[^=]*=["\047]/ { sub(/[ \t]+#.*$/, "") } { print }' "$f" > "$tmp"
  chmod 600 "$tmp"
  mv -f "$tmp" "$f"
}

random_hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }

# The one place that turns "how people reach PATH" into settings (Task 3).
# exposure host frontend_port -> KEY=VALUE lines for .env
origin_env() {
  local exposure="$1" host="$2" fe_port="$3" origin server=false
  case "$exposure" in
    domain) origin="https://$host"; server=true ;;
    ip) [[ "$host" == *:* ]] && host="[$host]"; origin="https://$host"; server=true ;;
    *) origin="http://localhost:$fe_port" ;;
  esac
  printf '%s\n' \
    "FRONTEND_ORIGIN=$origin" \
    "PUBLIC_API_BASE=" \
    "MEDIA_COOKIE_SECURE=$server" \
    "MEDIA_AUTH_REQUIRED=$server" \
    "ENABLE_API_DOCS=$([[ $server == true ]] && echo false || echo true)" \
    "LOCAL_MODE=$([[ $server == true ]] && echo false || echo true)" \
    "BIND_HOST=127.0.0.1"
}

exposure_host() {  # the host part of the URL people use
  case "${ANSWERS[exposure]}" in
    domain) printf '%s' "${ANSWERS[domain]}" ;;
    ip) printf '%s' "${ANSWERS[ip]}" ;;
    *) printf 'localhost' ;;
  esac
}

# Write the settings that follow from the answers into .env, keeping every
# other key (the ai step may have written provider keys already). Generates
# the secrets that are still at their shipped defaults (S2).
svc_env() {
  local f="$APP_DIR/.env" k line be fe db_port db_user db_pw db_name url changed=()
  if [[ ! -f "$APP_DIR/.env.example" || ! -f "$APP_DIR/docker-compose.yml" || ! -x "$APP_DIR/backend/.venv/bin/python" ]]; then
    FAIL=unknown; FAIL_DETAIL="$APP_DIR is not a PATH folder with its dependencies (run the deps step first)"; return 1
  fi
  be="${ANSWERS[port_base]:-8110}"; fe=$(( be + 1 ))
  if [[ ! -f "$f" ]]; then
    (umask 077; cp "$APP_DIR/.env.example" "$f")
    changed+=("created .env from .env.example")
  fi
  chmod 600 "$f"
  # Keys the example has and this file lacks (e.g. a .env the ai step started).
  while IFS= read -r line; do
    k="${line%%=*}"
    grep -q "^$k=" "$f" || { printf '%s\n' "$line" >> "$f"; }
  done < <(grep -E '^[A-Za-z_][A-Za-z0-9_]*=' "$APP_DIR/.env.example")
  env_strip_inline_comments "$f"

  env_set "$f" BACKEND_PORT "$be"
  env_set "$f" FRONTEND_PORT "$fe"
  while IFS= read -r line; do env_set "$f" "${line%%=*}" "${line#*=}"; done \
    < <(origin_env "${ANSWERS[exposure]}" "$(exposure_host)" "$fe")

  if [[ "$(env_get "$f" JWT_SECRET)" =~ ^(|dev-secret-change-me)$ ]]; then
    env_set "$f" JWT_SECRET "$(random_hex 32)"; changed+=("generated JWT_SECRET")
  fi
  # The installer creates the admin itself (admin step): no password in .env.
  if [[ "$(env_get "$f" ADMIN_PASSWORD)" == changeme ]]; then
    env_set "$f" ADMIN_PASSWORD ""; changed+=("cleared the default ADMIN_PASSWORD")
  fi
  [[ -n "${ANSWERS[admin_email]:-}" ]] && env_set "$f" ADMIN_EMAIL "${ANSWERS[admin_email]}"

  db_port="$(env_get "$f" DB_PORT)"; db_port="${db_port:-5433}"
  db_user="$(env_get "$f" POSTGRES_USER)"; db_name="$(env_get "$f" POSTGRES_DB)"
  db_pw="$(env_get "$f" POSTGRES_PASSWORD)"
  if [[ "$db_pw" =~ ^(|path)$ ]]; then
    db_pw="$(random_hex 24)"
    svc_rotate_db_password "$db_user" "$db_pw" || return 1
    env_set "$f" POSTGRES_PASSWORD "$db_pw"; changed+=("generated POSTGRES_PASSWORD")
  fi
  # DATABASE_URL follows the Postgres settings when it points at PATH's own container.
  url="$(env_get "$f" DATABASE_URL)"
  if [[ -z "$url" || "$url" =~ @(localhost|127\.0\.0\.1): ]]; then
    env_set "$f" DATABASE_URL "postgresql://$db_user:$db_pw@localhost:$db_port/$db_name"
  fi
  ok ".env: ports $be/$fe (database $db_port), origin $(env_get "$f" FRONTEND_ORIGIN)"
  (( ${#changed[@]} )) && note "  $(IFS=';'; echo "${changed[*]}" | sed 's/;/; /g')"
  return 0
}

# A volume that already holds a database keeps its old password until the role
# is changed; POSTGRES_PASSWORD only seeds an empty volume. Change it only when
# that database really still accepts the shipped default password (checked
# over TCP, where Postgres asks for it): never touch a database whose password
# this .env does not know, such as another PATH's on the same machine.
svc_rotate_db_password() {  # user new-password
  local vol cont db
  vol="$(env_get "$APP_DIR/.env" DB_VOLUME)"; vol="${vol:-path_pgdata}"
  cont="$(env_get "$APP_DIR/.env" DB_CONTAINER)"; cont="${cont:-path-db}"
  db="$(env_get "$APP_DIR/.env" POSTGRES_DB)"
  aivu_docker volume inspect "$vol" >/dev/null 2>&1 || return 0
  svc_db_up || return 1
  if ! aivu_docker exec -e PGPASSWORD=path "$cont" psql -h 127.0.0.1 -U "$1" -d "$db" -tAc 'select 1' >/dev/null 2>&1; then
    FAIL=unknown
    FAIL_DETAIL="the database volume $vol exists but does not accept the password in .env; put its password in POSTGRES_PASSWORD (or use DB_VOLUME/DB_CONTAINER for a separate copy)"
    return 1
  fi
  note "  The database volume $vol still has the default password: changing it."
  printf "ALTER ROLE \"%s\" WITH PASSWORD '%s';\n" "$1" "$2" \
    | aivu_docker exec -i "$cont" psql -q -U "$1" -d "$db" >/dev/null \
    || { FAIL=unknown; FAIL_DETAIL="could not change the database password in container $cont"; return 1; }
}

svc_db_up() {
  (cd "$APP_DIR" && aivu_docker compose --env-file "$APP_DIR/.env" up -d --wait db >/dev/null 2>&1) \
    || { FAIL="${FAIL:-unknown}"; FAIL_DETAIL="${FAIL_DETAIL:-the Postgres container did not start (docker compose up -d db)}"; return 1; }
}

# ---- units ---------------------------------------------------------------------
node_dir() { dirname "$(command -v node)"; }

user_unit_text() {
  cat <<EOF
$SVC_MARK
# PATH on this computer: Postgres (Docker), backend and the built frontend,
# all on 127.0.0.1. Start: systemctl --user start aivu · logs: journalctl --user -u aivu
[Unit]
Description=PATH (AIVU), AI tutor, on this computer
Documentation=file://$APP_DIR/docs/guides/INSTALL.md

[Service]
Type=simple
WorkingDirectory=$APP_DIR
# Node as found at install time; deploy.sh puts it first on PATH.
Environment=AIVU_NODE_DIR=$(node_dir)
ExecStart=$APP_DIR/deploy.sh serve
# SIGTERM reaches deploy.sh only; it stops the backend, the frontend and the
# Postgres container itself, then systemd cleans up anything left.
KillMode=mixed
TimeoutStopSec=60
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF
}

system_unit_texts() {  # prints three units separated by lines "=== name"
  local docker node be fe origin protect_home=yes
  docker="$(command -v docker)"; node="$(command -v node)"
  be="${ANSWERS[port_base]:-8110}"; fe=$(( be + 1 ))
  origin="$(env_get "$APP_DIR/.env" FRONTEND_ORIGIN)"
  [[ "$APP_DIR" == /home/* || "$APP_DIR" == /root/* ]] && protect_home=read-only
  cat <<EOF
=== aivu-db.service
$SVC_MARK
[Unit]
Description=PATH database (Postgres in Docker, 127.0.0.1 only)
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=$APP_DIR
ExecStart=$docker compose --env-file $APP_DIR/.env up -d --wait db
ExecStop=$docker compose --env-file $APP_DIR/.env stop db
TimeoutStartSec=300

[Install]
WantedBy=multi-user.target
=== aivu-backend.service
$SVC_MARK
[Unit]
Description=PATH backend (FastAPI, 127.0.0.1:$be)
Requires=aivu-db.service
After=aivu-db.service network-online.target
Wants=network-online.target

[Service]
User=$SVC_USER
Group=$SVC_USER
WorkingDirectory=$APP_DIR/backend
# systemd reads .env (mode 0600) as root; the service user never needs to.
EnvironmentFile=$APP_DIR/.env
Environment=AIVU_ENV_FILE=/dev/null
# A build in flight would hold shutdown open until SIGKILL (unit left failed); 30 s
# stays inside TimeoutStopSec, and the unfinished build is lost either way.
ExecStart=$APP_DIR/backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port $be --timeout-graceful-shutdown 30
TimeoutStopSec=60
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=full
ProtectHome=$protect_home

[Install]
WantedBy=multi-user.target
=== aivu-frontend.service
$SVC_MARK
[Unit]
Description=PATH frontend (SvelteKit, 127.0.0.1:$fe)
After=network-online.target aivu-backend.service
Wants=network-online.target

[Service]
User=$SVC_USER
Group=$SVC_USER
WorkingDirectory=$APP_DIR/frontend
# No .env here on purpose: the frontend needs none of its secrets. Caddy sends
# /api and /media to the backend directly; API_PROXY_TARGET covers direct use.
Environment=NODE_ENV=production HOST=127.0.0.1 PORT=$fe ORIGIN=$origin
Environment=API_PROXY_TARGET=http://127.0.0.1:$be BODY_SIZE_LIMIT=Infinity
ExecStart=$node build
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=full
ProtectHome=$protect_home

[Install]
WantedBy=multi-user.target
EOF
}

# Write a unit file only when its text changed; returns 0 if it changed.
write_if_changed() {  # dest text root(0|1)
  local dest="$1" text="$2" as_root="$3" tmp
  [[ -f "$dest" ]] && [[ "$(cat "$dest")" == "$text" ]] && return 1
  tmp="$(mktemp)"; printf '%s\n' "$text" > "$tmp"
  if (( as_root )) && [[ -z "${AIVU_SYSTEMD_SYSTEM_DIR:-}" ]]; then
    svc_root install -m 0644 "$tmp" "$dest"
  else
    mkdir -p "$(dirname "$dest")"; install -m 0644 "$tmp" "$dest"
  fi
  rm -f "$tmp"
  return 0
}

svc_local_units() {
  local dir unit autostart
  dir="$(user_unit_dir)"; unit="$dir/aivu.service"
  command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1 \
    || { FAIL=unknown; FAIL_DETAIL="no systemd user session (systemctl --user does not answer); start PATH with ./deploy.sh serve"; return 1; }
  svc_disable_system_units || return 1
  write_if_changed "$unit" "$(user_unit_text)" 0 && say "  wrote $unit"
  svc_run systemctl --user daemon-reload
  autostart="${OPT_START_AT_LOGIN:-${ANSWERS[start_at_login]:-}}"
  if [[ -z "$autostart" ]]; then
    if (( OPT_YES )); then autostart=no
    elif confirm "Start PATH automatically when you log in?" N; then autostart=yes; else autostart=no; fi
  fi
  ANSWERS[start_at_login]="$autostart"
  if [[ "$autostart" == yes ]]; then
    svc_run systemctl --user enable aivu.service
  else
    systemctl --user disable aivu.service >/dev/null 2>&1 || true
    note "  Not started at login (start it with ./manage.sh, or: systemctl --user start aivu)."
  fi
  svc_free_ports_or_fail aivu.service user || return 1
  svc_run systemctl --user restart aivu.service \
    || { FAIL=unknown; FAIL_DETAIL="aivu.service did not start (journalctl --user -u aivu)"; return 1; }
}

# A port PATH needs, held by something that is not PATH, is a failure with a name.
svc_free_ports_or_fail() {  # unit scope(user|system)
  local p be fe who
  be="${ANSWERS[port_base]:-8110}"; fe=$(( be + 1 ))
  if [[ "$2" == user ]]; then systemctl --user stop "$1" >/dev/null 2>&1 || true
  elif systemctl is-active --quiet aivu-backend.service aivu-frontend.service 2>/dev/null; then
    svc_root systemctl stop aivu-frontend.service aivu-backend.service || true
  fi
  for p in "$be" "$fe"; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null; then
      who="$(ss -Htlnp "sport = :$p" 2>/dev/null | sed -n 's/.*users:((\("[^"]*"\).*/\1/p' | head -1)"
      FAIL=port; FAIL_DETAIL="port $p is already in use${who:+ by $who}"
      return 1
    fi
  done
}

svc_service_user() {
  local nologin
  if ! id "$SVC_USER" >/dev/null 2>&1; then
    nologin="$(command -v nologin || echo /usr/sbin/nologin)"
    svc_root useradd --system --home-dir /var/lib/aivu --create-home --shell "$nologin" "$SVC_USER" \
      || { FAIL=permission; FAIL_DETAIL="could not create the service user $SVC_USER"; return 1; }
  fi
  # The service user reads the code, the venv (with Chromium) and the build.
  # Tested before anything is handed to it, so a folder that cannot work is
  # left exactly as it was. install/lib/location.sh catches this before any
  # step runs; this is the safety net (ADR-0046).
  if ! as_svc_user test -r "$APP_DIR/backend/app/main.py" -a -x "$APP_DIR/backend/.venv/bin/python" -a -r "$APP_DIR/frontend/build/index.js" 2>/dev/null; then
    FAIL=location
    FAIL_DETAIL="the service user $SVC_USER cannot read $APP_DIR"
    return 1
  fi
  local d
  for d in "${SVC_DATA_DIRS[@]}"; do
    mkdir -p "$APP_DIR/$d" 2>/dev/null || svc_root mkdir -p "$APP_DIR/$d"
    svc_root chown -R "$SVC_USER:$SVC_USER" "$APP_DIR/$d" || { FAIL=permission; FAIL_DETAIL="could not give $SVC_USER $APP_DIR/$d"; return 1; }
  done
}

svc_system_units() {
  local dir text name rewrote=0
  dir="$(system_unit_dir)"
  svc_service_user || return 1
  svc_disable_user_unit
  text="$(system_unit_texts)"
  for name in "${SYSTEM_UNITS[@]}"; do
    write_if_changed "$dir/$name" "$(awk -v n="=== $name" '$0 == n {on = 1; next} /^=== / {on = 0} on' <<<"$text")" 1 && rewrote=1
  done
  (( rewrote )) && say "  wrote ${SYSTEM_UNITS[*]} in $dir"
  svc_root systemctl daemon-reload
  svc_free_ports_or_fail "" system || return 1
  svc_root systemctl enable aivu-db.service aivu-backend.service aivu-frontend.service >/dev/null 2>&1 \
    || { FAIL=unknown; FAIL_DETAIL="systemctl enable failed for the aivu units (systemctl status aivu-backend)"; return 1; }
  svc_root systemctl restart aivu-db.service aivu-backend.service aivu-frontend.service \
    || { FAIL=unknown; FAIL_DETAIL="the aivu units did not start (journalctl -u aivu-backend -u aivu-db)"; return 1; }
}

# Switching profile: only one kind of unit may own the ports.
svc_disable_system_units() {
  [[ -f "$(system_unit_dir)/aivu-backend.service" ]] || return 0
  note "  Stopping the server units (this install now runs as \"Only this computer\")."
  svc_root systemctl disable --now aivu-frontend.service aivu-backend.service aivu-db.service || true
  if [[ -f "$(caddyfile_path)" ]] && grep -qF "$SVC_MARK" "$(caddyfile_path)"; then
    svc_root systemctl disable --now caddy.service || true
  fi
}
svc_disable_user_unit() {
  [[ -f "$(user_unit_dir)/aivu.service" ]] || return 0
  systemctl --user disable --now aivu.service >/dev/null 2>&1 || true
}

svc_wait_healthy() {
  local be fe
  be="${ANSWERS[port_base]:-8110}"; fe=$(( be + 1 ))
  for _ in $(seq 1 120); do
    curl -sf -m 3 "http://127.0.0.1:$be/api/ping" >/dev/null 2>&1 \
      && curl -sf -m 3 -o /dev/null "http://127.0.0.1:$fe/" 2>/dev/null && return 0
    sleep 1
  done
  FAIL=verify
  if [[ "${ANSWERS[profile]}" == local ]]; then FAIL_DETAIL="PATH did not answer on ports $be/$fe within 2 minutes (journalctl --user -u aivu)"
  else FAIL_DETAIL="PATH did not answer on ports $be/$fe within 2 minutes (journalctl -u aivu-backend -u aivu-frontend)"; fi
  return 1
}

# Phase 07 hands the database half of the AI choice to this step.
svc_apply_ai_db() {
  [[ -f "$APP_DIR/backend/scripts/installer_ai.py" ]] || return 0
  [[ "${ANSWERS[ai]:-none}" == none ]] && return 0
  (cd "$APP_DIR/backend" && AIVU_ENV_FILE="$APP_DIR/.env" .venv/bin/python -m scripts.installer_ai apply-db --env-file "$APP_DIR/.env") >/dev/null \
    || { FAIL=unknown; FAIL_DETAIL="could not copy the AI settings into the database (scripts.installer_ai apply-db)"; return 1; }
  ok "AI settings written to the database (Admin → Model Router)"
}

svc_unit_present() {
  if [[ "${ANSWERS[profile]}" == local ]]; then grep -qsF "$SVC_MARK" "$(user_unit_dir)/aivu.service"
  else grep -qsF "$SVC_MARK" "$(system_unit_dir)/aivu-backend.service"; fi
}

# ---- Caddy and the firewall (server profiles) ----------------------------------
caddyfile_text() {  # exposure host backend_port frontend_port
  local exposure="$1" host="$2" be="$3" fe="$4" site globals=""
  [[ -n "${AIVU_ACME_CA:-}" ]] && globals+=$'\tacme_ca '"$AIVU_ACME_CA"$'\n'
  [[ -n "${AIVU_ACME_CA_ROOT:-}" ]] && globals+=$'\tacme_ca_root '"$AIVU_ACME_CA_ROOT"$'\n'
  if [[ "$exposure" == ip ]]; then
    # Browsers send no server name to an IP address; default_sni picks the
    # certificate. Caddy's own CA signs it, and Caddy must not touch the
    # system trust store (S8).
    globals+=$'\tdefault_sni '"$host"$'\n\tskip_install_trust\n'
    [[ "$host" == *:* ]] && site="https://[$host]" || site="https://$host"
  else
    site="$host"
  fi
  cat <<EOF
$SVC_MARK
# PATH is the only site here: ./manage.sh exposure rewrites this file.
# Backend and frontend listen on 127.0.0.1 only; this is the one public listener.
{
${globals}}

$site {
EOF
  [[ "$exposure" == ip ]] && printf '\ttls internal\n'
  cat <<EOF
	# API and narrated media go straight to the backend (streamed, not compressed).
	handle /api/* {
		reverse_proxy 127.0.0.1:$be
	}
	handle /media/* {
		reverse_proxy 127.0.0.1:$be
	}
	handle {
		encode zstd gzip
		reverse_proxy 127.0.0.1:$fe
	}
}
EOF
}

exposure_apply_caddy() {
  local f text tmp be fe
  f="$(caddyfile_path)"
  be="${ANSWERS[port_base]:-8110}"; fe=$(( be + 1 ))
  text="$(caddyfile_text "${ANSWERS[exposure]}" "$(exposure_host)" "$be" "$fe")"
  tmp="$(mktemp)"; printf '%s\n' "$text" > "$tmp"
  caddy validate --adapter caddyfile --config "$tmp" >/dev/null 2>&1 \
    || { FAIL=unknown; FAIL_DETAIL="the generated Caddyfile does not validate ($(caddy validate --adapter caddyfile --config "$tmp" 2>&1 | tail -1))"; rm -f "$tmp"; return 1; }
  if [[ -f "$f" ]] && ! grep -qF "$SVC_MARK" "$f" && [[ ! -e "$f.before-aivu" ]]; then
    svc_root cp -p "$f" "$f.before-aivu"
    note "  Your previous Caddyfile is kept as $f.before-aivu."
  fi
  if [[ -n "${AIVU_CADDYFILE:-}" ]]; then install -m 0644 "$tmp" "$f"; rm -f "$tmp"; return 0; fi
  svc_root install -m 0644 "$tmp" "$f"; rm -f "$tmp"
  svc_root systemctl enable caddy.service >/dev/null 2>&1 || true
  if systemctl is-active --quiet caddy.service; then
    svc_root systemctl reload caddy.service || svc_root systemctl restart caddy.service
  else
    svc_root systemctl start caddy.service
  fi || { FAIL=port; FAIL_DETAIL="Caddy did not start; ports 80 and 443 may be taken (journalctl -u caddy)"; return 1; }
}

# The ports sshd listens on, so enabling the firewall never locks you out.
# Read-only commands that need root to see other users' sockets and sshd's config.
_root_read() { if (( EUID == 0 )); then "$@"; else sudo "$@"; fi; }

# SSH ports to keep open: 22 always (spec §6), plus every port sshd is configured
# for (`sshd -T`, which also covers Ubuntu's socket-activated ssh.socket) or seen
# listening on. Without root, `ss -p` hides sshd, so both reads go through sudo.
ssh_ports() {
  local cfg live sshd
  sshd="$(command -v sshd || echo /usr/sbin/sshd)"
  [[ -x "$sshd" ]] && cfg="$(_root_read "$sshd" -T 2>/dev/null | awk '$1 == "port" {print $2}')"
  live="$(_root_read ss -Htlnp 2>/dev/null | awk '/"sshd"/ {n = split($4, a, ":"); print a[n]}')"
  printf '%s\n' 22 ${cfg:-} ${live:-} | grep -E '^[0-9]+$' | sort -un | tr '\n' ' ' | sed 's/ $//'
}

# ufw lives in /usr/sbin, which is not on a normal user's PATH on Debian (and is not on
# every user's PATH elsewhere); svc_root runs it through sudo, whose secure_path has it.
have_ufw() { command -v ufw >/dev/null 2>&1 || [[ -x /usr/sbin/ufw || -x /sbin/ufw ]]; }

exposure_apply_firewall() {
  local p
  if ! have_ufw; then
    warn "ufw is not installed, so no firewall was set up. Backend, frontend and Postgres still listen on 127.0.0.1 only."
    return 0
  fi
  say "  Firewall (defence in depth): deny incoming except SSH, HTTP and HTTPS."
  note "  Docker-published ports bypass ufw; PATH's Postgres is published on 127.0.0.1 only, which is the real control."
  svc_root ufw default deny incoming >/dev/null
  svc_root ufw default allow outgoing >/dev/null
  for p in $(ssh_ports); do svc_root ufw allow "$p/tcp" comment 'SSH (kept open by PATH installer)' >/dev/null; done
  svc_root ufw allow 80/tcp comment 'PATH via Caddy (HTTP, ACME and redirect)' >/dev/null
  svc_root ufw allow 443/tcp comment 'PATH via Caddy (HTTPS)' >/dev/null
  svc_root ufw --force enable >/dev/null \
    || { FAIL=unknown; FAIL_DETAIL="ufw could not be enabled (sudo ufw --force enable shows why)"; return 1; }
}

exposure_wait_https() {
  local host url
  host="$(exposure_host)"; [[ "$host" == *:* ]] && host="[$host]"
  url="https://$host/api/ping"
  for _ in $(seq 1 90); do
    curl -sf -m 5 -k --resolve "${host}:443:127.0.0.1" "$url" >/dev/null 2>&1 && return 0
    sleep 2
  done
  FAIL=verify; FAIL_DETAIL="https://$host does not answer yet (journalctl -u caddy; for a domain, ports 80/443 must be reachable from the internet)"
  return 1
}

# ---- admin -------------------------------------------------------------------------
admin_exists() {
  local email="${ANSWERS[admin_email]:-}"
  [[ -n "$email" ]] || return 1
  (cd "$APP_DIR/backend" && AIVU_ENV_FILE="$APP_DIR/.env" .venv/bin/python scripts/manage_users.py list 2>/dev/null) \
    | grep -qF "  ${email,,}  [admin, active,"
}
