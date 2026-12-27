# shellcheck shell=bash
# Where PATH lives (Phase 16g; ADR-0046, ADR-0047).
#
# Server installs run PATH as the system user `aivu` (ADR-0012, ADR-0030), so
# the folder must be one that user can read. A clone in a home folder usually
# is not: Ubuntu 21.04+ makes home folders 0750. location_check finds this
# right after question 1, before any step runs, and offers to move PATH to
# /opt/aivu (or --move-to=DIR), carrying the answers, .env and data, then
# continues there. The old folder is kept. Also used by `./manage.sh exposure`.
#
# Needs ui.sh, state.sh and services.sh (svc_root, SVC_USER, SVC_DATA_DIRS).
#
# Test hooks (never set on a real machine): AIVU_TEST_MOVE_TARGET replaces the
# default /opt/aivu; AIVU_TEST_FOREIGN_DATA=1 treats the data folders as owned
# by the service user (a failed earlier run), which a test cannot arrange
# without root.

LOC_DEFAULT_TARGET="${AIVU_TEST_MOVE_TARGET:-/opt/aivu}"
LOC_MARKER=.aivu-moving-from
LOC_BLOCKER=""          # the folder that stops the service user, for the message
LOC_BLOCKER_MODE=""
LOC_RERUN="bash install.sh"   # ./manage.sh exposure sets its own

# others_can_read DIR -> 0 if a user who is neither the owner nor in the group
# could reach DIR and read PATH's code in it: o+x on DIR and every folder above
# it, o+r on DIR, and o+r on backend/app/main.py when it exists. Decided from
# the permission bits, not the path name, so an opened /home/srv/aivu works.
others_can_read() {
  local d p mode
  d="$(readlink -f -- "$1" 2>/dev/null || printf '%s' "$1")"
  LOC_BLOCKER=""; LOC_BLOCKER_MODE=""
  p="$d"
  while [[ ! -e "$p" ]]; do p="$(dirname "$p")"; done   # a target not made yet: judge what exists
  while true; do
    mode="$(stat -c %a -- "$p" 2>/dev/null)" || mode=0
    if (( (8#$mode & 1) == 0 )); then LOC_BLOCKER="$p"; LOC_BLOCKER_MODE="$mode"; return 1; fi
    [[ "$p" == / ]] && break
    p="$(dirname "$p")"
  done
  [[ -d "$d" ]] || return 0
  mode="$(stat -c %a -- "$d")"
  if (( (8#$mode & 4) == 0 )); then LOC_BLOCKER="$d"; LOC_BLOCKER_MODE="$mode"; return 1; fi
  if [[ -f "$d/backend/app/main.py" ]]; then
    mode="$(stat -c %a -- "$d/backend/app/main.py")"
    if (( (8#$mode & 4) == 0 )); then LOC_BLOCKER="$d/backend/app/main.py"; LOC_BLOCKER_MODE="$mode"; return 1; fi
  fi
  return 0
}

# svc_can_read DIR -> 0 if the service user can (or, before it exists, could)
# read PATH there. When `aivu` exists and sudo answers without a password,
# asking as that user is the authority (it sees groups and ACLs too).
svc_can_read() {
  if id "$SVC_USER" >/dev/null 2>&1 && { (( EUID == 0 )) || sudo -n true 2>/dev/null; } \
     && [[ -f "$1/backend/app/main.py" ]]; then
    as_svc_user test -x "$1" -a -r "$1/backend/app/main.py" 2>/dev/null && return 0
    LOC_BLOCKER="${LOC_BLOCKER:-$1}"
    others_can_read "$1" || true
    return 1
  fi
  others_can_read "$1"
}

# A folder is "PATH's" when it holds the installer; empty or missing is free.
loc_dir_state() {  # dir -> missing | empty | ours (a half-made move from here) | path | other
  local d="$1"
  [[ -e "$d" ]] || { echo missing; return; }
  [[ -d "$d" ]] || { echo other; return; }
  if [[ -f "$d/$LOC_MARKER" ]]; then
    [[ "$(cat "$d/$LOC_MARKER")" == "$(readlink -f -- "$APP_DIR")" ]] && { echo ours; return; }
    echo other; return
  fi
  [[ -z "$(ls -A -- "$d" 2>/dev/null)" ]] && { echo empty; return; }
  [[ -f "$d/install.sh" ]] && { echo path; return; }
  echo other
}

# What a re-run should be told to type: the original arguments, with the move.
loc_rerun_command() {  # target
  local a out="$LOC_RERUN"
  for a in "${ORIG_ARGS[@]}"; do
    case "$a" in --move-to=*|--app-dir=*|--dry-run) continue ;; esac
    out+=" $a"
  done
  printf '%s --move-to=%s' "$out" "$1"
}

loc_explain() {  # target
  local target="$1" why
  why="$APP_DIR is a folder the service user cannot open"
  [[ -n "$LOC_BLOCKER" ]] && why="$LOC_BLOCKER has mode $LOC_BLOCKER_MODE, so other users (the service user too) cannot open it"
  [[ "$LOC_BLOCKER" == /home/* || "$LOC_BLOCKER" == /root* ]] && why+="; Ubuntu keeps home folders private"
  heading "PATH has to move before a server install"
  say "  A server install runs PATH as its own system user, \`$SVC_USER\`, so it keeps"
  say "  running when you log out. That user cannot read PATH where it is now:"
  say "    $why."
  say ""
  say "  The installer can move PATH to $target and carry on there:"
  say "    • a copy of this checkout (same commit and origin), your answers, .env and data"
  say "    • the Python environment and the frontend are built again there (about a minute)"
  say "    • $APP_DIR is kept as it is; nothing in it is deleted"
  say "  It needs sudo to create $target; every such command is printed first."
}

# location_check: on a server answer, make sure PATH lives where the service
# user can read it; offer the move if not. Returns 0 to go on here; it execs
# the installer in the new folder after a move, and exits 3 when it stops.
# mode: install (default) or exposure (./manage.sh exposure).
location_check() {
  local mode="${1:-install}" target st
  target="${OPT_MOVE_TO:-$LOC_DEFAULT_TARGET}"
  target="${target%/}"
  if [[ -z "$OPT_MOVE_TO" ]]; then
    [[ "${ANSWERS[profile]:-local}" == server-* ]] || return 0
    svc_can_read "$APP_DIR" && return 0
  elif [[ "$(readlink -f -- "$target")" == "$(readlink -f -- "$APP_DIR")" ]]; then
    return 0
  fi

  if [[ "${ANSWERS[profile]:-local}" != server-* ]] || svc_can_read "$APP_DIR"; then
    heading "Moving PATH (--move-to=$target)"
    say "  Your answers, .env and data come along; $APP_DIR is kept as it is."
  else
    loc_explain "$target"
  fi
  if ! others_can_read "$target"; then
    say ""
    bad "$target is not a place the service user can read either ($LOC_BLOCKER has mode $LOC_BLOCKER_MODE)."
    say "  Choose a folder outside home folders, for example: $(loc_rerun_command /opt/aivu)"
    exit 3
  fi
  st="$(loc_dir_state "$target")"
  if [[ "$st" == other || "$st" == path ]]; then
    say ""
    bad "$target already holds something else, so PATH cannot move there."
    say "  Move it aside or pick another folder: $(loc_rerun_command /srv/aivu)"
    exit 3
  fi
  loc_list_uncommitted

  if (( OPT_DRY_RUN )); then
    say ""
    say "Dry run: PATH would move to $target and continue there; nothing was changed."
    exit 0
  fi
  if (( OPT_YES )) && [[ -z "$OPT_MOVE_TO" ]]; then
    say ""
    bad "Stopped before installing anything: --yes never moves PATH on its own."
    say "  To move it to $target and install there, run this from $APP_DIR:"
    say "    $(loc_rerun_command "$target")"
    [[ "$mode" == install ]] && say "  Or choose \"Only this computer\" (--exposure=local), which runs from here."
    exit 3
  fi
  if [[ -z "$OPT_MOVE_TO" ]] && ! confirm "Move PATH to $target and continue there?" Y; then
    say ""
    say "Stopped before changing anything. Two ways on:"
    say "  • run it from $target: $(loc_rerun_command "$target")"
    if [[ "$mode" == exposure ]]; then say "  • or keep PATH as it is now: nothing was changed"
    else say "  • or keep it here as \"Only this computer\": bash install.sh --reconfigure, answer 3"; fi
    exit 3
  fi
  loc_relocate "$target" "$mode"
}

loc_list_uncommitted() {
  local changes
  git -C "$APP_DIR" rev-parse --git-dir >/dev/null 2>&1 || return 0
  changes="$(git -C "$APP_DIR" status --porcelain 2>/dev/null | head -20)"
  [[ -z "$changes" ]] && return 0
  say ""
  warn "These local changes are not copied (the move copies the last commit):"
  printf '%s\n' "$changes" | sed 's/^/      /'
  say "    Copy them over yourself afterwards if you need them."
}

# Has any file in DIR an owner other than me (a failed run handed it to `aivu`)?
loc_foreign() {
  [[ -d "$1" ]] || return 1
  [[ "${AIVU_TEST_FOREIGN_DATA:-0}" == 1 && -n "$(ls -A -- "$1")" ]] && return 0
  [[ -n "$(find "$1" ! -user "$(id -u)" -print -quit 2>/dev/null)" ]]
}

# The move. Safe to run again after an interruption: the marker file names the
# source, and every part (fetch, checkout, copies) can be repeated.
# shellcheck disable=SC2034  # STATE_FILE / STATE_LAST_STEP are read by state_save
loc_relocate() {  # target mode
  local dst="$1" mode="$2" src me grp origin commit branch d st
  src="$(readlink -f -- "$APP_DIR")"; me="$(id -un)"; grp="$(id -gn)"
  say ""
  step_line "Moving PATH to $dst"
  st="$(loc_dir_state "$dst")"
  if [[ "$st" == missing ]]; then
    if [[ -w "$(dirname "$dst")" ]]; then install -d -m 0755 "$dst"
    else svc_root install -d -o "$me" -g "$grp" -m 0755 "$dst" || { bad "Could not create $dst."; exit 3; }; fi
  elif [[ ! -w "$dst" ]]; then
    svc_root chown "$me:$grp" "$dst" || { bad "Could not take over the empty folder $dst."; exit 3; }
  fi
  [[ "$st" == ours ]] && note "  Finishing a move that was interrupted."
  printf '%s\n' "$src" > "$dst/$LOC_MARKER"

  # 1. the code: the same commit, the same origin; build products are not copied.
  if git -C "$src" rev-parse --git-dir >/dev/null 2>&1; then
    commit="$(git -C "$src" rev-parse HEAD)"
    branch="$(git -C "$src" symbolic-ref -q --short HEAD || true)"
    origin="$(git -C "$src" remote get-url origin 2>/dev/null || true)"
    (
      umask 022; set -e
      git -C "$dst" init -q
      git -C "$dst" config core.sharedRepository false
      git -C "$dst" fetch -q --tags "$src" "+refs/heads/*:refs/remotes/origin/*"
      if [[ -n "$branch" ]]; then
        git -C "$dst" checkout -q -f -B "$branch" "$commit"
      else
        git -C "$dst" checkout -q -f --detach "$commit"
      fi
      if [[ -n "$origin" ]]; then
        git -C "$dst" remote get-url origin >/dev/null 2>&1 \
          && git -C "$dst" remote set-url origin "$origin" || git -C "$dst" remote add origin "$origin"
        if [[ -n "$branch" ]]; then
          git -C "$dst" config "branch.$branch.remote" origin
          git -C "$dst" config "branch.$branch.merge" "refs/heads/$branch"
        fi
      fi
    ) || { bad "Copying the code to $dst failed; run the same command again to finish the move."; exit 3; }
    ok "code: commit ${commit:0:7}${branch:+ on $branch}${origin:+, origin $origin}"
  else
    local ex=() x
    for x in backend/.venv backend/.python frontend/node_modules frontend/build .env install.state.json backups "${SVC_DATA_DIRS[@]}"; do
      ex+=("--exclude=./$x")
    done
    (umask 022; tar -C "$src" "${ex[@]}" -cf - . | tar -C "$dst" -xf -) \
      || { bad "Copying the files to $dst failed; run the same command again."; exit 3; }
    ok "files copied (not a git checkout; the Python environment and frontend are left behind)"
  fi

  # 2. .env and the data folders. The database is a Docker volume named in .env: it stays put.
  [[ -f "$src/.env" ]] && { cp -p "$src/.env" "$dst/.env"; chmod 600 "$dst/.env"; ok ".env (mode 0600)"; }
  for d in "${SVC_DATA_DIRS[@]}" backups; do
    [[ -d "$src/$d" && -n "$(ls -A -- "$src/$d" 2>/dev/null)" ]] || continue
    mkdir -p "$dst/$d"
    if loc_foreign "$src/$d"; then
      svc_root cp -a "$src/$d/." "$dst/$d/" && svc_root chown -R -h "$me:$grp" "$dst/$d" \
        || { bad "Copying $d failed; run the same command again to finish the move."; exit 3; }
      # Give the old copy back, so it can be kept or deleted without sudo.
      svc_root chown -R -h "$me:$grp" "$src/$d" || true
    else
      cp -a "$src/$d/." "$dst/$d/" || { bad "Copying $d failed; run the same command again."; exit 3; }
    fi
  done
  ok "data folders: ${SVC_DATA_DIRS[*]#backend/} (where present)"

  # 3. the answers and progress. The venv and frontend hold absolute paths, so the
  #    deps step and the services step (which builds the frontend) run again there.
  unset 'STEP_STATUS[deps]' 'STEP_NOTE[deps]' 'STEP_STATUS[services]' 'STEP_NOTE[services]'
  [[ "$mode" == exposure ]] && unset 'STEP_STATUS[exposure]' 'STEP_NOTE[exposure]'
  STATE_LAST_STEP=""; STATE_FILE="$dst/install.state.json"   # read by state_save
  state_save
  ok "answers and progress carried (install.state.json, mode 0600)"

  # 4. a note in the old folder; the marker goes last: the move is complete.
  cat > "$src/MOVED-TO-$(printf '%s' "${dst#/}" | tr '/' '-').txt" <<EOF
PATH was moved from this folder to $dst on $(date '+%Y-%m-%d %H:%M %Z').
Now in: $dst
A server install runs as the system user '$SVC_USER', which cannot read this folder.
PATH now runs from $dst; use $dst/manage.sh from now on.
bash install.sh and ./manage.sh run here hand over to $dst while this note exists.
This folder is no longer used. Keep it or delete it: rm -rf $src
EOF
  rm -f "$dst/$LOC_MARKER"
  ok "PATH now lives in $dst ($src is kept; see MOVED-TO-*.txt there)"

  say ""
  say "Continuing in $dst…"
  [[ -n "${ADMIN_PASSWORD:-}" ]] && export AIVU_CARRIED_ADMIN_PASSWORD="$ADMIN_PASSWORD" \
    AIVU_CARRIED_ADMIN_PASSWORD_GENERATED="${ADMIN_PASSWORD_GENERATED:-0}"
  local args=() a
  for a in "${ORIG_ARGS[@]}"; do
    case "$a" in --move-to=*|--app-dir=*|--exposure=*|--reconfigure) continue ;; esac
    args+=("$a")
  done
  cd "$dst" || exit 3
  ui_release_answers
  AIVU_MOVED_FROM="$src" exec bash "$dst/install.sh" "${args[@]}"
}

# After a move, the old folder's install.sh and manage.sh hand over to the new one.
loc_moved_to() {  # dir -> prints the folder PATH moved to (0), or returns 1
  local f to
  for f in "$1"/MOVED-TO-*.txt; do
    [[ -f "$f" ]] || continue
    to="$(sed -n 's/^Now in: //p' "$f" | head -1)"
    [[ -n "$to" && -f "$to/install.sh" ]] && { printf '%s' "$to"; return 0; }
  done
  return 1
}
