# shellcheck shell=bash
# Backup, restore, update and uninstall (Phase 12; ADR-0033, spec A2, R10, S9).
#
# Sourced by manage.sh (`./manage.sh backup | restore | update | uninstall`) and
# by install.sh (`--uninstall`; an install that is already finished updates).
# Needs ui.sh, services.sh and docker.sh sourced first, and APP_DIR set.
#
# A bundle is one file, aivu-backup-YYYYmmdd-HHMMSS.tar (mode 0600), holding a
# folder with db.dump (pg_dump -Fc), media/uploads/lancedb .tar.gz and meta.json
# (checksums, PATH version, Alembic revision, embed space). The database half of
# the questions (revision, embed space, "is this database populated?") is
# backend/scripts/backup_tool.py; this file does the files, the units and the
# asking. Nothing is ever deleted before its own typed DELETE (S9).

LC_PREFIX=aivu-backup-
LC_DATA=(media uploads lancedb)   # inside backend/: what a bundle carries and uninstall asks about
LC_YES=0                          # --yes: never ask (the DELETE questions need --confirm=DELETE)
LC_CONFIRM=""                     # --confirm=DELETE: the typed word, for scripts

# ---- settings ---------------------------------------------------------------------
lc_env() {  # KEY [default] -> value in .env (empty file or key: the default)
  local v; v="$(env_get "$APP_DIR/.env" "$1")"; printf '%s' "${v:-${2:-}}"
}
lc_dir() { local d; d="$(lc_env BACKUP_DIR)"; printf '%s' "${d:-$APP_DIR/backups}"; }
lc_db() {  # container user database
  LC_DBC="$(lc_env DB_CONTAINER path-db)"; LC_DBU="$(lc_env POSTGRES_USER path)"; LC_DBN="$(lc_env POSTGRES_DB path)"
}
lc_db_running() { aivu_docker ps --filter "name=^${LC_DBC}\$" --format '{{.Status}}' 2>/dev/null | grep -q '^Up'; }
lc_tool() {  # backup_tool.py with .env loaded, as the caller; never writes bytecode
  ( cd "$APP_DIR/backend" && set -a && source "$APP_DIR/.env" 2>/dev/null; set +a
    PYTHONDONTWRITEBYTECODE=1 AIVU_ENV_FILE="$APP_DIR/.env" "$APP_DIR/backend/.venv/bin/python" scripts/backup_tool.py "$@" )
}
lc_mode() {  # system (servers) | user (this computer)
  if grep -qsx "WorkingDirectory=$APP_DIR/backend" "$(system_unit_dir)/aivu-backend.service"; then echo system; else echo user; fi
}
lc_owner() {  # the user that owns PATH's data (aivu on servers)
  stat -c %U "$APP_DIR/backend/media" 2>/dev/null || id -un
}
lc_priv() {  # run as root when the data belongs to someone else (the service user), else directly
  if [[ "$(lc_owner)" == "$(id -un)" ]]; then "$@"; else svc_root "$@"; fi
}
lc_need_install() {
  [[ -x "$APP_DIR/backend/.venv/bin/python" && -f "$APP_DIR/.env" ]] \
    || { bad "PATH is not installed here (no backend/.venv or .env in $APP_DIR). Run bash install.sh first."; return 1; }
  lc_db
}
lc_human() { numfmt --to=iec --suffix=B "${1:-0}" 2>/dev/null || echo "$1 bytes"; }

lc_flags() {  # parses the flags every lifecycle command shares; leftovers in LC_ARGS
  LC_ARGS=()
  local a
  for a in "$@"; do
    case "$a" in
      --yes|-y) LC_YES=1 ;;
      --confirm=*) LC_CONFIRM="${a#*=}" ;;
      *) LC_ARGS+=("$a") ;;
    esac
  done
}

# lc_typed_delete "what will be deleted": the S9 gate. Returns 0 only for the typed word.
lc_typed_delete() {
  local what="$1" ans
  [[ "$LC_CONFIRM" == DELETE ]] && { say "  --confirm=DELETE given: $what"; return 0; }
  if (( LC_YES )) || [[ ! -t 0 && -z "${AIVU_LC_STDIN:-}" ]]; then
    say "  Not deleting $what: it needs you to type DELETE (or --confirm=DELETE)."
    return 1
  fi
  printf '  Type DELETE to delete %s, or press Enter to keep it: ' "$what"
  IFS= read -r ans || ans=""
  [[ "$ans" == DELETE ]]
}

# ---- backup -------------------------------------------------------------------------
lc_prune() {
  local dir keep f n i all=()
  dir="$(lc_dir)"; keep="$(lc_env BACKUP_KEEP 8)"
  [[ "$keep" =~ ^[0-9]+$ ]] && (( keep >= 1 )) || keep=8
  while IFS= read -r f; do all+=("$f"); done < <(find "$dir" -maxdepth 1 -name "$LC_PREFIX*.tar" | sort)
  n=${#all[@]}
  for (( i = 0; i < n - keep; i++ )); do
    rm -f "${all[i]}" && say "  removed the oldest bundle ${all[i]##*/} (keeping the newest $keep)"
    lc_tool forget --location "${all[i]}" >/dev/null 2>&1 || true
  done
}

# lc_backup [--label=TEXT] [--scheduled]: prints the bundle's path as its last line (BACKUP_PATH is set).
lc_backup() {
  local label=manual a dir ts name work w size d rc
  for a in "$@"; do
    case "$a" in
      --scheduled) label=scheduled ;;
      --label=*) label="${a#*=}" ;;
    esac
  done
  lc_need_install || return 1
  lc_db_running || { bad "The database container ($LC_DBC) is not running, so there is nothing to back up."; say "  Start PATH first: ./deploy.sh up"; return 1; }
  dir="$(lc_dir)"
  ( umask 077; mkdir -p "$dir" ) || { bad "Cannot create the backup folder $dir"; return 1; }
  chmod 700 "$dir" 2>/dev/null || true
  ts="$(date +%Y%m%d-%H%M%S)"; name="$LC_PREFIX$ts"
  work="$(umask 077; mktemp -d "$dir/.work-XXXXXX")"; w="$work/$name"; mkdir -p "$w"
  step_line "Backing up PATH ($label) to $dir/$name.tar"

  aivu_docker exec "$LC_DBC" pg_dump -U "$LC_DBU" -d "$LC_DBN" -Fc > "$w/db.dump" 2> "$work/pg_dump.err" \
    && [[ -s "$w/db.dump" ]] \
    || { bad "pg_dump failed: $(tail -1 "$work/pg_dump.err" 2>/dev/null)"; rm -rf "$work"; return 1; }
  say "  database dumped ($(lc_human "$(stat -c %s "$w/db.dump")"))"
  for d in "${LC_DATA[@]}"; do
    if [[ -d "$APP_DIR/backend/$d" ]]; then
      rc=0; tar -czf "$w/$d.tar.gz" -C "$APP_DIR/backend" "$d" 2>"$work/tar.err" || rc=$?
      # exit 1 = a file changed while it was read (PATH is running): the copy is still usable
      if (( rc > 1 )); then bad "could not read backend/$d: $(tail -1 "$work/tar.err")"; say "  On a server run this with sudo (the data belongs to the service user)."; rm -rf "$work"; return 1; fi
    else
      tar -czf "$w/$d.tar.gz" -T /dev/null
    fi
    say "  $d archived ($(lc_human "$(stat -c %s "$w/$d.tar.gz")"))"
  done
  lc_tool meta --dir "$w" --kind "$label" > "$w/meta.json" 2>"$work/meta.err" \
    || { bad "could not read the database's revision and embed space: $(tail -1 "$work/meta.err")"; rm -rf "$work"; return 1; }
  ( umask 077; tar -cf "$dir/$name.tar" -C "$work" "$name" ) || { bad "could not write the bundle"; rm -rf "$work"; return 1; }
  chmod 600 "$dir/$name.tar"
  rm -rf "$work"
  size="$(stat -c %s "$dir/$name.tar")"
  lc_tool register --label "$label" --location "$dir/$name.tar" --size "$size" >/dev/null 2>&1 \
    || warn "The backup is made, but it could not be listed in Admin → Backups (the database did not take the row)."
  lc_prune
  BACKUP_PATH="$dir/$name.tar"
  ok "Backup done: $BACKUP_PATH ($(lc_human "$size"))"
  say "  It holds every user's data and is readable only by you; copy it somewhere safe too."
}

# ---- scheduled backups --------------------------------------------------------------
lc_timer_unit_dir() { if [[ "$(lc_mode)" == system ]]; then system_unit_dir; else user_unit_dir; fi; }
lc_timer_texts() {  # prints "=== name" separated: service and timer
  local mode sched owner extra=""
  mode="$(lc_mode)"; sched="$(lc_env BACKUP_SCHEDULE weekly)"; owner="$(stat -c %U "$APP_DIR/.env" 2>/dev/null || id -un)"
  # The scheduled run needs Docker and the data, so on a server it runs as whoever owns .env.
  [[ "$mode" == system && "$owner" != root ]] && extra=$'User='"$owner"$'\nSupplementaryGroups=docker\n'
  cat <<EOF
=== aivu-backup.service
$SVC_MARK
[Unit]
Description=PATH backup (database, media, uploads, vector store)
Documentation=file://$APP_DIR/docs/guides/BACKUP.md

[Service]
Type=oneshot
WorkingDirectory=$APP_DIR
${extra}ExecStart=$APP_DIR/manage.sh backup --scheduled
Nice=10
=== aivu-backup.timer
$SVC_MARK
[Unit]
Description=PATH backup schedule ($sched)

[Timer]
OnCalendar=$sched
Persistent=true
RandomizedDelaySec=30min

[Install]
WantedBy=timers.target
EOF
}

lc_systemctl() {  # systemctl for the right manager; skipped when the unit folder is a test hook
  local mode; mode="$(lc_mode)"
  if [[ -n "${AIVU_SYSTEMD_USER_DIR:-}${AIVU_SYSTEMD_SYSTEM_DIR:-}" ]]; then return 0; fi
  if [[ "$mode" == system ]]; then svc_root systemctl "$@"; else svc_run systemctl --user "$@"; fi
}

lc_timer_remove() {
  local dir; dir="$(lc_timer_unit_dir)"
  [[ -f "$dir/aivu-backup.timer" || -f "$dir/aivu-backup.service" ]] || { note "  No backup timer is installed."; return 0; }
  lc_systemctl disable --now aivu-backup.timer >/dev/null 2>&1 || true
  if [[ "$(lc_mode)" == system && -z "${AIVU_SYSTEMD_SYSTEM_DIR:-}" ]]; then svc_root rm -f "$dir/aivu-backup.timer" "$dir/aivu-backup.service"
  else rm -f "$dir/aivu-backup.timer" "$dir/aivu-backup.service"; fi
  lc_systemctl daemon-reload >/dev/null 2>&1 || true
  ok "Scheduled backups are off (the timer was removed)."
}

lc_timer_apply() {  # (re)write the units from BACKUP_SCHEDULE in .env and enable the timer
  local sched dir text as_root=0 name
  sched="$(lc_env BACKUP_SCHEDULE weekly)"
  [[ "$sched" == off ]] && { lc_timer_remove; return $?; }
  if command -v systemd-analyze >/dev/null 2>&1 && ! systemd-analyze calendar "$sched" >/dev/null 2>&1; then
    bad "BACKUP_SCHEDULE=$sched is not a systemd calendar expression (try daily, weekly or \"Sun 03:00\")."
    return 1
  fi
  [[ "$(lc_mode)" == system ]] && as_root=1
  dir="$(lc_timer_unit_dir)"; text="$(lc_timer_texts)"
  for name in aivu-backup.service aivu-backup.timer; do
    write_if_changed "$dir/$name" "$(awk -v n="=== $name" '$0 == n {on = 1; next} /^=== / {on = 0} on' <<<"$text")" "$as_root" || true
  done
  lc_systemctl daemon-reload
  lc_systemctl enable --now aivu-backup.timer >/dev/null \
    || { bad "systemd would not enable aivu-backup.timer"; return 1; }
  ok "Scheduled backups: $sched (keeping the newest $(lc_env BACKUP_KEEP 8)) into $(lc_dir)"
  [[ "$(lc_mode)" == user ]] && note "  A timer on this computer runs while you are logged in; a missed run happens at your next login."
  return 0
}

lc_timer_show() {
  local sched; sched="$(lc_env BACKUP_SCHEDULE weekly)"
  say "Schedule (.env BACKUP_SCHEDULE): $sched; keep the newest $(lc_env BACKUP_KEEP 8); folder $(lc_dir)"
  if [[ "$(lc_mode)" == system ]]; then systemctl list-timers aivu-backup.timer --no-pager 2>/dev/null | head -3 || true
  else systemctl --user list-timers aivu-backup.timer --no-pager 2>/dev/null | head -3 || true; fi
}

lc_schedule() {  # show | apply | off | on | set VALUE
  local sub="${1:-show}"
  lc_need_install || return 1
  case "$sub" in
    show) lc_timer_show ;;
    apply) lc_timer_apply ;;
    off) env_set "$APP_DIR/.env" BACKUP_SCHEDULE off; lc_timer_remove ;;
    on|daily|weekly|set)
      local v="${2:-weekly}"; [[ "$sub" == daily || "$sub" == weekly ]] && v="$sub"
      env_set "$APP_DIR/.env" BACKUP_SCHEDULE "$v"; lc_timer_apply ;;
    *) echo "usage: ./manage.sh backup schedule [show|apply|off|daily|weekly|set 'Sun 03:00']"; return 2 ;;
  esac
}

# ---- restore --------------------------------------------------------------------------
lc_stop_app() {  # remembers whether PATH was running
  LC_WAS_UP=0
  curl -sf -m 3 "http://127.0.0.1:$(lc_env BACKEND_PORT 8110)/api/ping" >/dev/null 2>&1 && LC_WAS_UP=1
  "$APP_DIR/deploy.sh" stop >/dev/null 2>&1 || true
}
lc_db_up() { (cd "$APP_DIR" && aivu_docker compose --env-file "$APP_DIR/.env" up -d --wait db >/dev/null 2>&1); }

# lc_restore BUNDLE [--yes] [--confirm=DELETE]
lc_restore() {
  local bundle="${1:-}" scratch inner counts a d ts old new rc=0 emb_now emb_was
  [[ -n "$bundle" && -f "$bundle" ]] || { echo "usage: ./manage.sh restore <bundle.tar> [--confirm=DELETE]"; return 2; }
  lc_need_install || return 1
  bundle="$(readlink -f "$bundle")"
  scratch="$(umask 077; mktemp -d "$(lc_dir)/.restore-XXXXXX" 2>/dev/null || mktemp -d)"
  trap 'rm -rf "$scratch"; trap - RETURN' RETURN
  tar -xf "$bundle" -C "$scratch" 2>/dev/null || { bad "$bundle is not a PATH backup bundle (tar could not read it)."; return 1; }
  inner="$(find "$scratch" -mindepth 1 -maxdepth 1 -type d -name "$LC_PREFIX*" | head -1)"
  [[ -n "$inner" && -f "$inner/meta.json" && -f "$inner/db.dump" ]] || { bad "$bundle has no meta.json and db.dump: it is not a PATH backup bundle."; return 1; }
  lc_tool verify --dir "$inner" || { bad "The bundle is damaged (a checksum differs). Nothing was changed."; return 1; }
  say "Bundle: ${bundle##*/}"
  lc_tool describe --dir "$inner" | sed 's/^/  /'
  lc_tool compat --dir "$inner" || { bad "This bundle was made by a newer PATH than the one installed here."; say "  Update this PATH first (./manage.sh update), then restore. Nothing was changed."; return 1; }
  lc_db_up || { bad "Could not start the database container ($LC_DBC)."; return 1; }

  if counts="$(lc_tool populated 2>/dev/null)"; then
    say ""
    warn "This PATH already holds data: $counts."
    say "  Restoring replaces the database and the media, uploads and vector-store folders with the bundle's."
    say "  A pre-restore copy of the folders is NOT kept; make a backup first if you might want it: ./manage.sh backup"
    lc_typed_delete "the data on this PATH, replacing it with the bundle" \
      || { say "Nothing was changed."; return 3; }
  else
    note "  This PATH has no data of its own yet (a fresh install): the bundle replaces the installer's own admin account."
  fi

  lc_stop_app
  lc_db_up || { bad "Could not start the database container ($LC_DBC)."; return 1; }
  step_line "Restoring the database"
  aivu_docker exec "$LC_DBC" psql -q -v ON_ERROR_STOP=1 -U "$LC_DBU" -d "$LC_DBN" \
    -c 'SET client_min_messages = warning; DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;' >/dev/null \
    || { bad "could not empty the database before the restore (nothing was restored)."; return 1; }
  aivu_docker exec -i "$LC_DBC" pg_restore --exit-on-error --no-owner --no-acl -U "$LC_DBU" -d "$LC_DBN" < "$inner/db.dump" 2>"$scratch/pg_restore.err" \
    || { bad "pg_restore failed: $(tail -2 "$scratch/pg_restore.err" | tr '\n' ' ')"; say "  The database may be half-restored; restore again, or restore a backup you trust."; return 1; }
  ok "database restored"
  ts="$(date +%Y%m%d-%H%M%S)"
  for d in "${LC_DATA[@]}"; do
    step_line "Restoring backend/$d"
    new="$APP_DIR/backend/$d.restoring-$ts"; old="$APP_DIR/backend/$d.replaced-$ts"
    lc_priv mkdir -p "$new"
    lc_priv tar -xzf "$inner/$d.tar.gz" -C "$new" --strip-components=1 --no-same-owner \
      || { bad "could not unpack $d.tar.gz"; lc_priv rm -rf "$new"; return 1; }
    lc_priv chown -R "$(lc_owner):$(id -gn "$(lc_owner)")" "$new"
    [[ -d "$APP_DIR/backend/$d" ]] && lc_priv mv "$APP_DIR/backend/$d" "$old"
    lc_priv mv "$new" "$APP_DIR/backend/$d"
    [[ -d "$old" ]] && lc_priv rm -rf "$old"
  done
  ok "files restored"
  lc_tool migrate >/dev/null || { bad "alembic upgrade head failed after the restore (backend/scripts/backup_tool.py migrate)"; rc=1; }
  (( rc == 0 )) && ok "schema at the Alembic head"

  emb_was="$(lc_tool describe --dir "$inner" --embed-only)"
  emb_now="$(lc_tool embed)"
  if [[ "${emb_now%|*}" != "${emb_was%|*}" ]]; then
    warn "The backup's search index was built with ${emb_was%|*} (provider|model); this PATH is set to ${emb_now%|*}."
    say "  Search keeps working: Admin → Model Router decides which one is used, and the older vectors move over lazily."
    say "  To use the backup's one again, set it there (or in .env) and restart."
  else
    ok "embed space matches the backup (${emb_now%|*})"
  fi
  if (( LC_WAS_UP )); then
    step_line "Starting PATH again"
    "$APP_DIR/deploy.sh" up >/dev/null 2>&1 && ok "PATH is running" || warn "PATH did not start; see ./deploy.sh logs"
  else
    note "  PATH was not running before the restore; start it with ./deploy.sh up."
  fi
  say ""
  say "Check the result: ./manage.sh health"
  (( rc == 0 ))
}

# ---- list ----------------------------------------------------------------------------
lc_list() {
  local dir f; dir="$(lc_dir)"
  [[ -d "$dir" ]] || { say "No backups yet ($dir does not exist)."; return 0; }
  say "Backups in $dir (newest last):"
  find "$dir" -maxdepth 1 -name "$LC_PREFIX*.tar" | sort | while IFS= read -r f; do
    printf '  %s  %s\n' "${f##*/}" "$(lc_human "$(stat -c %s "$f")")"
  done
}

# ---- finished or not ------------------------------------------------------------------
# A finished install has every step of its profile marked done; one that was interrupted,
# skipped or failed a step is "unfinished" and install.sh resumes it instead of updating.
install_is_finished() {
  local s
  [[ -n "${ANSWERS[profile]:-}" ]] || return 1
  for s in $(steps_for_profile "${ANSWERS[profile]}" "${ANSWERS[demo]:-no}"); do
    [[ "${STEP_STATUS[$s]:-}" == "done" ]] || return 1
  done
  return 0
}

# ---- update --------------------------------------------------------------------------
# lc_update_target: decide what to move to. Sets UP_TARGET and UP_KIND (branch|tag);
# returns 1 when already current, 2 on a problem (message printed).
lc_update_target() {
  local ref="${1:-}" cur tag major up
  git -C "$APP_DIR" rev-parse --git-dir >/dev/null 2>&1 || { bad "$APP_DIR is not a git checkout, so it cannot update itself."; return 2; }
  git -C "$APP_DIR" fetch --tags --quiet 2>/dev/null || { bad "Could not reach the git remote (git fetch failed). Check this machine's network."; return 2; }
  cur="$(git -C "$APP_DIR" rev-parse HEAD)"
  if [[ -n "$ref" ]]; then
    UP_TARGET="$ref"; UP_LOCAL="$ref"
    if git -C "$APP_DIR" rev-parse -q --verify "refs/tags/$ref" >/dev/null; then UP_KIND=tag; else UP_KIND=branch; UP_TARGET="origin/$ref"; fi
  elif git -C "$APP_DIR" symbolic-ref -q HEAD >/dev/null; then
    up="$(git -C "$APP_DIR" rev-parse --abbrev-ref '@{u}' 2>/dev/null)" \
      || { bad "This branch tracks no remote branch; update with ./manage.sh update --ref=<branch or tag>."; return 2; }
    UP_TARGET="$up"; UP_KIND=branch; UP_LOCAL="$(git -C "$APP_DIR" symbolic-ref --short HEAD)"
  elif tag="$(git -C "$APP_DIR" describe --exact-match --tags 2>/dev/null)"; then
    major="${tag%%.*}"
    UP_TARGET="$(git -C "$APP_DIR" tag --list "$major.*" | { if [[ "$tag" == *-* ]]; then cat; else grep -v -- '-'; fi; } | sort -V | tail -1)"
    UP_KIND=tag
  else
    bad "This checkout is on a bare commit, not a branch or a release tag; update with ./manage.sh update --ref=<branch or tag>."
    return 2
  fi
  git -C "$APP_DIR" rev-parse -q --verify "$UP_TARGET^{commit}" >/dev/null \
    || { bad "Nothing named '$UP_TARGET' exists on the remote."; return 2; }
  UP_FROM="$cur"; UP_TO="$(git -C "$APP_DIR" rev-parse "$UP_TARGET^{commit}")"
  [[ "$cur" == "$UP_TO" ]] && return 1
  git -C "$APP_DIR" merge-base --is-ancestor "$UP_TO" "$cur" 2>/dev/null && return 1   # we are already ahead
  return 0
}

lc_describe_rev() { git -C "$APP_DIR" describe --tags --always "$1" 2>/dev/null || echo "${1:0:9}"; }

# lc_update [--ref=X] [--yes] [--dry-run]; phase 1 (this process, old code): back up, stop, move the code.
# Phase 2 is a fresh process, so the new code's own scripts run (lc_update_finish).
lc_update() {
  local ref="" dry=0 a rc=0 old
  for a in "$@"; do case "$a" in --ref=*) ref="${a#*=}" ;; --dry-run) dry=1 ;; esac; done
  lc_need_install || return 1
  if ! ( ROOT="$APP_DIR"; STATE_FILE="$APP_DIR/install.state.json"; source "$APP_DIR/install/lib/state.sh"; source "$APP_DIR/install/lib/steps.sh"; state_load && install_is_finished ) 2>/dev/null; then
    bad "This install is not finished (install.state.json shows steps still to do). Run bash install.sh to finish it; it updates once it is complete."
    return 1
  fi
  if ! git -C "$APP_DIR" diff --quiet HEAD -- 2>/dev/null; then
    bad "Tracked files in $APP_DIR have local changes, so a git update could conflict:"
    git -C "$APP_DIR" status --short --untracked-files=no | head -8 | sed 's/^/    /'
    say "  Commit, stash or discard them, then run ./manage.sh update again. Nothing was changed."
    return 1
  fi
  lc_update_target "$ref" || rc=$?
  if (( rc == 1 )); then ok "PATH is up to date ($(lc_describe_rev HEAD)). Nothing to do."; return 0; fi
  (( rc == 2 )) && return 1
  old="$UP_FROM"
  say "Update available: $(lc_describe_rev "$UP_FROM") → $(lc_describe_rev "$UP_TO")  ($UP_TARGET)"
  git -C "$APP_DIR" log --oneline --no-decorate -n 12 "$UP_FROM..$UP_TO" | sed 's/^/  /'
  if (( dry )); then say "Dry run: nothing was changed."; return 0; fi
  if ! (( LC_YES )); then confirm "Back up, then update?" Y || { say "Nothing was changed."; return 3; }; fi

  banner "1/3 Backing up first"
  lc_backup --label="before update to $(lc_describe_rev "$UP_TO")" || { bad "The backup failed, so the update did not start. Nothing was changed."; return 1; }
  local bundle="$BACKUP_PATH"
  banner "2/3 Getting the new version"
  lc_stop_app
  if [[ "$UP_KIND" == branch ]]; then
    git -C "$APP_DIR" checkout --quiet "$UP_LOCAL" 2>/dev/null \
      && git -C "$APP_DIR" merge --ff-only --quiet "$UP_TARGET" \
      || { bad "git could not fast-forward $UP_LOCAL to $UP_TARGET (the local branch has its own commits)."; say "  PATH is stopped; start it again with ./deploy.sh up. Nothing else changed."; return 1; }
  else
    git -C "$APP_DIR" checkout --quiet "$UP_TARGET" \
      || { bad "git could not check out $UP_TARGET."; say "  PATH is stopped; start it again with ./deploy.sh up."; return 1; }
  fi
  ok "code is now at $(lc_describe_rev HEAD)"
  # Phase 2 runs the new manage.sh, so a changed installer or unit text is used at once.
  AIVU_UPDATE_FROM="$old" AIVU_UPDATE_BUNDLE="$bundle" exec "$APP_DIR/manage.sh" update --continue
}

# lc_update_finish: phase 2 of update, running the NEW code.
lc_update_finish() {
  local from="${AIVU_UPDATE_FROM:-}" bundle="${AIVU_UPDATE_BUNDLE:-}" rc=0 vrc=0
  banner "3/3 Reinstalling what changed, migrating, restarting, checking"
  lc_run_steps deps,services || rc=$?
  if (( rc != 0 )); then
    bad "The update stopped at an installer step (above)."
    lc_rollback_hint "$from" "$bundle"; return 1
  fi
  step_line "Schema check"
  (cd "$APP_DIR/backend" && AIVU_ENV_FILE="$APP_DIR/.env" PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m app.schema_check) \
    || { bad "The database does not match this version."; lc_rollback_hint "$from" "$bundle"; return 1; }
  step_line "Verification suite"
  bash "$APP_DIR/verify.sh" || vrc=$?
  say ""
  if (( vrc == 0 )); then
    ok "Updated to $(lc_describe_rev HEAD), and every check passes. The backup from before the update is $bundle."
  else
    bad "Updated to $(lc_describe_rev HEAD), but $vrc check(s) fail (above, each with its fix)."
    lc_rollback_hint "$from" "$bundle"
    return 1
  fi
}

lc_rollback_hint() {
  say ""
  say "To go back to the version you had ($(lc_describe_rev "${1:-HEAD}")):"
  say "  git -C $APP_DIR checkout ${1:-<previous commit>}"
  say "  ./manage.sh restore ${2:-<the backup made before the update>} --confirm=DELETE"
}

# Re-run installer steps through the installer's own runner (the same way ./manage.sh exposure does).
lc_run_steps() {  # steps (comma list); forgets that they are done so they run again
  local lib s
  ROOT="$APP_DIR"
  for lib in flags state machine questions runner; do
    # shellcheck source=/dev/null
    source "$APP_DIR/install/lib/$lib.sh"
  done
  # shellcheck source=/dev/null
  source "${AIVU_STEP_LIB:-$APP_DIR/install/lib/steps.sh}"
  flags_reset
  STATE_FILE="$APP_DIR/install.state.json"
  state_load || { bad "install.state.json is missing."; return 1; }
  OPT_YES=1
  # shellcheck disable=SC2034  # read by the sourced runner (build_step_list)
  OPT_STEPS="$1"
  machine_preflight >/dev/null 2>&1 || true
  derive_profile
  for s in ${1//,/ }; do unset "STEP_STATUS[$s]" "STEP_NOTE[$s]"; done
  state_save
  run_all_steps
}

# ---- uninstall -------------------------------------------------------------------------
lc_uninstall_plan() {  # prints what will happen; sets LC_U_* lists
  local mode ucaddy dir s d
  mode="$(lc_mode)"; dir="$(lc_dir)"
  LC_U_UNITS=()
  if [[ "$mode" == system ]]; then
    for s in "${SYSTEM_UNITS[@]}" aivu-backup.service aivu-backup.timer; do [[ -f "$(system_unit_dir)/$s" ]] && LC_U_UNITS+=("$(system_unit_dir)/$s"); done
  fi
  for s in aivu.service aivu-backup.service aivu-backup.timer; do [[ -f "$(user_unit_dir)/$s" ]] && LC_U_UNITS+=("$(user_unit_dir)/$s"); done
  ucaddy=0; [[ -f "$(caddyfile_path)" ]] && grep -qF "$SVC_MARK" "$(caddyfile_path)" && ucaddy=1
  LC_U_CADDY=$ucaddy
  heading "This will REMOVE (no data in it):"
  if (( ${#LC_U_UNITS[@]} )); then printf '  • systemd units: %s\n' "${LC_U_UNITS[*]}"; else say "  • (no PATH systemd units found)"; fi
  say "  • the database container $LC_DBC (stopped and removed; its volume stays unless you type DELETE below)"
  say "  • the Python environment $APP_DIR/backend/.venv, the frontend's node_modules and build, the downloaded voices and models"
  say "  • $APP_DIR/install.state.json"
  if (( ucaddy )); then
    say "  • Caddy's PATH configuration $(caddyfile_path)$([[ -e "$(caddyfile_path).before-aivu" ]] && echo " (your earlier Caddyfile, $(caddyfile_path).before-aivu, is put back)"); Caddy is stopped"
    { command -v ufw || [[ -x /usr/sbin/ufw || -x /sbin/ufw ]]; } >/dev/null 2>&1 && say "  • the firewall rules for ports 80 and 443 that PATH added (SSH stays open; ufw stays enabled)"
  fi
  id "$SVC_USER" >/dev/null 2>&1 && [[ "$mode" == system ]] && say "  • the service user '$SVC_USER' (its home /var/lib/aivu); the data folders below are handed to you first if you keep them"
  heading "This will NOT touch:"
  say "  • $APP_DIR itself (the code), $APP_DIR/.env (it holds the database password), and your backups in $dir"
  say "  • Ollama and its models (shared with other programs), Docker, and every system package"
  heading "This holds your data. It is kept unless you type DELETE:"
  say "  • the database volume $(lc_env DB_VOLUME path_pgdata): every account, curriculum, session and review"
  for d in "${LC_DATA[@]}"; do [[ -d "$APP_DIR/backend/$d" ]] && say "  • $APP_DIR/backend/$d ($(du -sh "$APP_DIR/backend/$d" 2>/dev/null | cut -f1))"; done
  return 0
}

lc_uninstall() {
  local mode u d vol dc
  [[ -f "$APP_DIR/.env" ]] || { bad "PATH is not installed here (no .env in $APP_DIR)."; return 1; }
  lc_db
  mode="$(lc_mode)"; vol="$(lc_env DB_VOLUME path_pgdata)"
  banner "Uninstall PATH"
  lc_uninstall_plan
  say ""
  if ! (( LC_YES )) && [[ -z "$LC_CONFIRM" ]]; then confirm "Remove what is listed under REMOVE (your data is asked about next)?" N || { say "Nothing was changed."; return 3; }; fi
  # The data question comes FIRST so a declined answer never leaves a half-uninstalled system: it is answered
  # before anything is stopped, and only acted on at the end.
  local del_data=0
  lc_typed_delete "the database volume $vol and the data folders above (every user's work)" && del_data=1

  step_line "Stopping PATH"
  "$APP_DIR/deploy.sh" stop >/dev/null 2>&1 || true
  if [[ "$mode" == system ]]; then
    svc_root systemctl disable --now aivu-backup.timer aivu-frontend.service aivu-backend.service aivu-db.service >/dev/null 2>&1 || true
  fi
  systemctl --user disable --now aivu.service aivu-backup.timer >/dev/null 2>&1 || true
  for u in "${LC_U_UNITS[@]}"; do
    if [[ "$u" == "$(system_unit_dir)"/* && -z "${AIVU_SYSTEMD_SYSTEM_DIR:-}" ]]; then svc_root rm -f "$u"; else rm -f "$u"; fi
  done
  [[ -z "${AIVU_SYSTEMD_USER_DIR:-}${AIVU_SYSTEMD_SYSTEM_DIR:-}" ]] && {
    svc_root systemctl daemon-reload >/dev/null 2>&1 || true; systemctl --user daemon-reload >/dev/null 2>&1 || true; }
  ok "units removed"

  if (( LC_U_CADDY )); then
    if [[ -e "$(caddyfile_path).before-aivu" ]]; then svc_root mv -f "$(caddyfile_path).before-aivu" "$(caddyfile_path)"
    else svc_root rm -f "$(caddyfile_path)"; fi
    [[ -z "${AIVU_CADDYFILE:-}" ]] && svc_root systemctl disable --now caddy.service >/dev/null 2>&1 || true
    if { command -v ufw || [[ -x /usr/sbin/ufw || -x /sbin/ufw ]]; } >/dev/null 2>&1 && svc_root ufw status 2>/dev/null | grep -q 'PATH via Caddy'; then
      svc_root ufw delete allow 80/tcp >/dev/null 2>&1 || true
      svc_root ufw delete allow 443/tcp >/dev/null 2>&1 || true
    fi
    ok "Caddy and firewall rules put back"
  fi

  # Program files first: on a server the service user wrote into the venv (bytecode) and the voices, so
  # they go before the user does, and as root.
  local rmp=(rm -rf); [[ "$mode" == system ]] && rmp=(svc_root rm -rf)
  "${rmp[@]}" "${APP_DIR:?}/backend/.venv" "${APP_DIR:?}/backend/voices" "${APP_DIR:?}/backend/models" \
    "${APP_DIR:?}/frontend/node_modules" "${APP_DIR:?}/frontend/build" "${APP_DIR:?}/frontend/.svelte-kit" \
    || warn "some files under $APP_DIR could not be removed (look at the lines above)"
  rm -f "$APP_DIR/install.state.json"
  ok "environment and installer state removed"

  dc="$LC_DBC"
  if aivu_docker inspect "$dc" >/dev/null 2>&1; then aivu_docker rm -f "$dc" >/dev/null 2>&1 && ok "container $dc removed"; fi

  if (( del_data )); then
    step_line "Deleting your data (you typed DELETE)"
    aivu_docker volume rm -f "$vol" >/dev/null 2>&1 && ok "database volume $vol deleted" || warn "could not delete the volume $vol (docker volume rm $vol)"
    for d in "${LC_DATA[@]}"; do lc_priv rm -rf "${APP_DIR:?}/backend/$d"; done
    ok "data folders deleted"
  else
    note "  Kept: the database volume $vol and the data folders."
    if [[ "$mode" == system ]] && id "$SVC_USER" >/dev/null 2>&1; then
      for d in "${LC_DATA[@]}"; do [[ -d "$APP_DIR/backend/$d" ]] && svc_root chown -R "$(id -un):$(id -gn)" "$APP_DIR/backend/$d"; done
      ok "the data folders now belong to you, not to '$SVC_USER'"
    fi
  fi
  if [[ "$mode" == system ]] && id "$SVC_USER" >/dev/null 2>&1; then
    svc_root userdel -r "$SVC_USER" >/dev/null 2>&1 || svc_root userdel "$SVC_USER" >/dev/null 2>&1 || warn "could not remove the user $SVC_USER"
    ok "service user removed"
  fi
  say ""
  if (( del_data )); then
    say "PATH is uninstalled and its data is deleted. Delete $APP_DIR yourself if you no longer want the code."
  else
    say "PATH is uninstalled. Your data is still there: reinstall with bash install.sh (same $APP_DIR/.env) to get it back,"
    say "or restore a backup from $(lc_dir). Delete $APP_DIR yourself, after copying what you want, if you no longer want the code."
  fi
}
