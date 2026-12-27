#!/usr/bin/env bash
# install/lib/lifecycle.sh without Docker, root or systemd changes (Phase 12):
#   - the typed-DELETE gate (S9): only the exact word, never under --yes alone;
#   - retention: the oldest bundles go, the newest BACKUP_KEEP stay, rows are forgotten;
#   - the backup timer: unit texts, local vs server, off removes, a bad schedule is refused;
#   - which version `update` moves to: branch, newest tag of the same major, --ref, bare commit;
#   - a finished install is told from an unfinished one;
#   - the uninstall plan names what it removes and what it keeps.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
failures=0; count=0
check() {  # description command... : passes when the command succeeds
  local d="$1"; shift; count=$((count + 1))
  if "$@"; then echo "  ok    $d"; else echo "  FAIL  $d"; failures=$((failures + 1)); fi
}
refuse() {  # description command... : passes when the command fails
  local d="$1"; shift; count=$((count + 1))
  if "$@"; then echo "  FAIL  $d"; failures=$((failures + 1)); else echo "  ok    $d"; fi
}
is() { [[ "$1" == "$2" ]]; }   # is ACTUAL EXPECTED
export NO_COLOR=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
# shellcheck source=install/lib/ui.sh
source "$ROOT/install/lib/ui.sh"
# shellcheck source=install/lib/state.sh
source "$ROOT/install/lib/state.sh"
ROOT="$ROOT"   # steps.sh finds its sibling libraries through ROOT
# shellcheck source=install/lib/steps.sh
source "$ROOT/install/lib/steps.sh"   # also sources services.sh and lifecycle.sh
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
APP_DIR="$WORK/app"; mkdir -p "$APP_DIR/backend/media"
printf '%s\n' 'BACKUP_KEEP=2' "BACKUP_DIR=$WORK/bk" 'BACKUP_SCHEDULE=weekly' 'DB_VOLUME=testvol' > "$APP_DIR/.env"
chmod 600 "$APP_DIR/.env"

# ---- the S9 gate ---------------------------------------------------------------------
gate() {  # answer yes confirm: exit code of lc_typed_delete (the answer arrives on stdin)
  ( LC_YES="$2"; LC_CONFIRM="$3"; AIVU_LC_STDIN=1; printf '%s\n' "$1" | lc_typed_delete "the data" >/dev/null )
}
check  "typing DELETE is accepted" gate DELETE 0 ""
refuse "delete in lower case is not" gate delete 0 ""
refuse "yes is not" gate yes 0 ""
refuse "an empty answer keeps the data" gate "" 0 ""
refuse "--yes alone never deletes, even with DELETE waiting on stdin" gate DELETE 1 ""
check  "--confirm=DELETE is the typed word for scripts" gate "" 1 DELETE
refuse "--confirm=anything-else is not" gate "" 1 nope
refuse "no terminal and no test hook: refuses rather than read stray input" \
  bash -c 'ROOT="$0"; source "$0/install/lib/ui.sh"; source "$0/install/lib/state.sh"; source "$0/install/lib/steps.sh" && LC_YES=0 && LC_CONFIRM="" && echo DELETE | lc_typed_delete x >/dev/null' "$ROOT"

# ---- retention -----------------------------------------------------------------------
mkdir -p "$WORK/bk"
for n in 1 2 3 4 5; do : > "$WORK/bk/aivu-backup-2026010$n-030000.tar"; done
: > "$WORK/bk/notes.tar"          # not ours: never touched
FORGOT="$WORK/forgot.log"; : > "$FORGOT"
lc_tool() { [[ "$1" == forget ]] && echo "$3" >> "$FORGOT"; return 0; }   # stand-in for backup_tool.py
lc_prune >/dev/null
unset -f lc_tool
check "keeps the newest BACKUP_KEEP bundles" bash -c '[[ "$(ls "$0"/aivu-backup-*.tar | wc -l)" == 2 && -e "$0/aivu-backup-20260105-030000.tar" && -e "$0/aivu-backup-20260104-030000.tar" ]]' "$WORK/bk"
check "removes the oldest and forgets their rows" bash -c '[[ "$(wc -l < "$0")" == 3 ]] && grep -q 20260101 "$0"' "$FORGOT"
check "files that are not bundles are left alone" test -e "$WORK/bk/notes.tar"

# ---- the backup timer ----------------------------------------------------------------
export AIVU_SYSTEMD_USER_DIR="$WORK/user-units" AIVU_SYSTEMD_SYSTEM_DIR="$WORK/system-units"
mkdir -p "$AIVU_SYSTEMD_USER_DIR" "$AIVU_SYSTEMD_SYSTEM_DIR"
lc_timer_apply >/dev/null
check "this computer: a user timer and service, weekly, persistent" bash -c '[[ -f "$0/aivu-backup.service" ]] && grep -q "^OnCalendar=weekly" "$0/aivu-backup.timer" && grep -q "Persistent=true" "$0/aivu-backup.timer"' "$AIVU_SYSTEMD_USER_DIR"
check "the service runs manage.sh backup --scheduled from the install folder" grep -q "^ExecStart=$APP_DIR/manage.sh backup --scheduled" "$AIVU_SYSTEMD_USER_DIR/aivu-backup.service"
refuse "a user service sets no User=" grep -q '^User=' "$AIVU_SYSTEMD_USER_DIR/aivu-backup.service"
env_set "$APP_DIR/.env" BACKUP_SCHEDULE "Sun 03:00"
lc_timer_apply >/dev/null
check "a changed schedule is rewritten" grep -q '^OnCalendar=Sun 03:00' "$AIVU_SYSTEMD_USER_DIR/aivu-backup.timer"
if command -v systemd-analyze >/dev/null 2>&1; then
  env_set "$APP_DIR/.env" BACKUP_SCHEDULE "whenever"
  refuse "a schedule systemd cannot read is refused" bash -c 'lc_timer_apply >/dev/null 2>&1' || true
  check "...and the old timer stays" grep -q 'Sun 03:00' "$AIVU_SYSTEMD_USER_DIR/aivu-backup.timer"
fi
env_set "$APP_DIR/.env" BACKUP_SCHEDULE off
lc_timer_apply >/dev/null
check "off removes the timer and the service" bash -c '[[ ! -e "$0/aivu-backup.timer" && ! -e "$0/aivu-backup.service" ]]' "$AIVU_SYSTEMD_USER_DIR"
env_set "$APP_DIR/.env" BACKUP_SCHEDULE weekly
printf '%s\n' "WorkingDirectory=$APP_DIR/backend" > "$AIVU_SYSTEMD_SYSTEM_DIR/aivu-backend.service"   # what a server install has
lc_timer_apply >/dev/null
check "a server: system units, run as the owner of .env, with the docker group" bash -c '[[ -f "$0/aivu-backup.timer" ]] && grep -q "^User=$(id -un)" "$0/aivu-backup.service" && grep -q "^SupplementaryGroups=docker" "$0/aivu-backup.service"' "$AIVU_SYSTEMD_SYSTEM_DIR"
rm -f "$AIVU_SYSTEMD_SYSTEM_DIR/aivu-backend.service"

# ---- which version update moves to ------------------------------------------------------
git init -q --bare -b main "$WORK/remote.git"
git clone -q "$WORK/remote.git" "$WORK/seed" 2>/dev/null
( cd "$WORK/seed"
  commit() { echo "$1" > f.txt; git add f.txt; git commit -q -m "$1"; }
  commit one; git tag v1.0.0; commit two; git tag v1.1.0; commit three; git tag v1.2.0-rc1
  commit four; git tag v2.0.0; git push -q origin main --tags )
git clone -q "$WORK/remote.git" "$WORK/clone" 2>/dev/null
target_of() {  # [ref]: "<rc> <kind> <target>" for the clone
  local rc=0; APP_DIR="$WORK/clone"; UP_TARGET=""; UP_KIND=""
  lc_update_target "${1:-}" >/dev/null 2>&1 || rc=$?
  echo "$rc ${UP_KIND:-} ${UP_TARGET:-}"
}
check "on a branch at the remote's tip: already current" is "$(target_of | cut -c1)" 1
git -C "$WORK/clone" reset -q --hard v1.1.0
check "on a branch behind its remote: fast-forward to origin/main" is "$(target_of)" "0 branch origin/main"
git -C "$WORK/clone" checkout -q v1.0.0
check "on a release tag: the newest tag of the same major, never a pre-release or the next major" is "$(target_of)" "0 tag v1.1.0"
check "--ref=v2.0.0 goes to that tag" is "$(target_of v2.0.0)" "0 tag v2.0.0"
check "--ref=nonesuch is an error, not a guess" is "$(target_of nonesuch | cut -c1)" 2
git -C "$WORK/clone" checkout -q v1.1.0
check "on the newest tag of the major: current" is "$(target_of | cut -c1)" 1
git -C "$WORK/clone" checkout -q --detach v1.1.0
git -C "$WORK/clone" commit -q --allow-empty -m "local work, no tag"
check "a bare commit that is no tag: asks for --ref" is "$(target_of | cut -c1)" 2
APP_DIR="$WORK/app"

# ---- finished or not -----------------------------------------------------------------
declare -A ANSWERS=([profile]=local [demo]=no)
for s in deps ai narration services admin; do STEP_STATUS[$s]="done"; done
refuse "a step still to do (verify): not finished" install_is_finished
STEP_STATUS[verify]="done"
check  "every step done: finished" install_is_finished
STEP_STATUS[ai]=skipped
refuse "a skipped step: not finished (install.sh resumes it)" install_is_finished
STEP_STATUS[ai]="done"; ANSWERS[demo]=yes
refuse "the demo step counts when it was chosen" install_is_finished

# ---- the uninstall plan ----------------------------------------------------------------
LC_DBC=path-db
plan="$(lc_uninstall_plan 2>&1)"
check "the plan lists what is removed" grep -q 'This will REMOVE' <<<"$plan"
check "the volume and the data folders are named as kept unless DELETE is typed" bash -c '[[ "$0" == *"testvol"* && "$0" == *"unless you type DELETE"* && "$0" == *"backend/media"* ]]' "$plan"
check "the plan says .env, the code, backups and Ollama are not touched" bash -c '[[ "$0" == *".env"* && "$0" == *"your backups"* && "$0" == *"Ollama"* ]]' "$plan"

echo
if (( failures )); then echo "lifecycle: $failures of $count checks FAILED"; exit 1; fi
echo "lifecycle: all $count checks pass"
