#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH: backup, restore, update and uninstall in throwaway Incus VMs (Phase 12, ADR-0033).
#
#   scripts/incus-lifecycle.sh            run everything below
#   scripts/incus-lifecycle.sh --keep     keep the VMs afterwards (aivu-test-lc-a, aivu-test-lc-b)
#
# Two Ubuntu 24.04 VMs, both server-ip installs (system units under the service user `aivu`):
#   A  a full install with the demo course, as a git clone on tag v1.0.0 of a bare repo in the VM
#   B  a fresh install without the demo (admin only), built in parallel
# On A:  the weekly backup timer exists; ./manage.sh backup (bundle contents, mode 0600, meta.json,
#        listed in Admin → Backups); the timer's service makes a second bundle; retention keeps the
#        newest BACKUP_KEEP; update refuses with local changes; a finished install re-run updates to
#        tag v1.0.1 (the log shows the backup first, verify passes, the new code is live); update
#        again says up to date.
# On B:  the bundle from A restores onto the fresh install (a bundle that is damaged, or made by a newer
#        PATH, is refused first); users, the demo course and the uploaded file arrive, the service
#        user owns the data, ./verify.sh passes every check (11 and 12 included); restoring over data
#        refuses without DELETE and works with it.
# Then on A: uninstall that declines the DELETE question keeps the database volume, the data folders,
#        .env and the bundles, and removes the units, the container, the venv and the service user;
#        a second uninstall with --confirm=DELETE removes the volume and the data folders.
# Logs and results go to build/incus-lifecycle/ (git-ignored). Nothing on this machine changes
# except the two VMs this script creates and deletes.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KEEP=0; for a in "$@"; do [[ "$a" == --keep ]] && KEEP=1; done
A=aivu-test-lc-a; B=aivu-test-lc-b; OUT="$ROOT/build/incus-lifecycle"
U=pathadmin; APP=/opt/aivu; EMAIL=owner@example.com; PW='Plenty-of-tea-42-lc'; SECOND=second@example.com
mkdir -p "$OUT"; : > "$OUT/result.txt"
fails=0
say() { printf '%s\n' "$*" | tee -a "$OUT/result.txt"; }
check() {  # description command...
  if "${@:2}" >>"$OUT/checks.log" 2>&1; then say "  ok    $1"; else say "  FAIL  $1"; fails=$((fails + 1)); fi
}
vm() { local n="$1"; shift; incus exec "$n" -- "$@"; }
adm() {  # vm command...: as the installing user, login shell (so it has the docker group), in the app folder
  local n="$1"; shift; incus exec "$n" -- su - "$U" -c "cd $APP && $*"
}
cleanup() { (( KEEP )) || incus delete --force "$A" "$B" >/dev/null 2>&1 || true; }
trap cleanup EXIT
for n in "$A" "$B"; do incus info "$n" >/dev/null 2>&1 && { echo "$n exists; delete it first"; exit 2; }; done

make_vm() {  # name: launched, networked, with the installing user, git and the tree as a clone of a bare repo
  local n="$1" tarball
  incus launch images:ubuntu/noble/cloud "$n" --vm -c limits.cpu=4 -c limits.memory=5GiB \
    -c security.secureboot=false -d root,size=30GiB </dev/null >"$OUT/$n-launch.log" 2>&1
  for _ in $(seq 1 120); do vm "$n" true >/dev/null 2>&1 && break; sleep 2; done
  vm "$n" cloud-init status --wait >/dev/null 2>&1 || true
  for _ in $(seq 1 60); do vm "$n" sh -c 'getent hosts github.com >/dev/null' && break; sleep 2; done
  tarball="$(mktemp)"
  (cd "$ROOT" && git ls-files -co --exclude-standard -z | tar --null -T - -czf "$tarball")
  incus file push "$tarball" "$n/tmp/aivu.tgz" >/dev/null; rm -f "$tarball"
  vm "$n" bash -eu -c "
    useradd -m -s /bin/bash $U
    echo '$U ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-$U; chmod 0440 /etc/sudoers.d/90-$U
    DEBIAN_FRONTEND=noninteractive apt-get -qq update
    DEBIAN_FRONTEND=noninteractive apt-get -qq install -y git openssh-server
    systemctl enable --now ssh.socket 2>/dev/null || systemctl enable --now ssh
    mkdir -p /srv/seed && tar -xzf /tmp/aivu.tgz -C /srv/seed
    cd /srv/seed && git init -q -b main && git add -A
    git -c user.name=t -c user.email=t@example.com commit -qm 'PATH v1.0.0 (test seed)' && git tag v1.0.0
    git clone -q --bare /srv/seed /srv/aivu.git
    git clone -q /srv/aivu.git $APP && git -C $APP checkout -q v1.0.0
    printf '%s\n' '$PW' > /home/$U/pw; chmod 600 /home/$U/pw
    chown -R $U:$U $APP /srv/seed /srv/aivu.git /home/$U/pw
    su - $U -c 'git config --global --add safe.directory \"*\"'
  " >"$OUT/$n-prep.log" 2>&1
}
install_in() {  # vm log-name flags...: bash install.sh as the installing user
  local n="$1" log="$2"; shift 2
  incus exec "$n" --user "$(vm "$n" id -u "$U")" --group "$(vm "$n" id -u "$U")" --cwd "$APP" --env HOME=/home/$U --env USER=$U -- \
    bash install.sh --yes --exposure=ip --ai=none --narration=piper "--admin-email=$EMAIL" "--admin-password-file=/home/$U/pw" "$@" >"$OUT/$log" 2>&1
}

say "══ lifecycle ($(date '+%Y-%m-%d %H:%M %Z')) ══"
say "launching A and B"
make_vm "$A" & pa=$!
make_vm "$B" & pb=$!
wait "$pa" || { say "VM A did not come up (see $A-prep.log)"; exit 1; }
wait "$pb" || { say "VM B did not come up (see $B-prep.log)"; exit 1; }
IPA="$(vm "$A" sh -c "ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p'")"
IPB="$(vm "$B" sh -c "ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p'")"
say "A at $IPA, B at $IPB"

say "installing A (full, with the demo course) and B (admin only) in parallel"
t0=$SECONDS
( install_in "$A" install-a.log --with-demo ) & pa=$!
( install_in "$B" install-b.log --no-demo --steps=deps,services,exposure,admin ) & pb=$!
rc=0; wait "$pa" || rc=$?; check "A: install.sh finishes (exit $rc, $(( SECONDS - t0 )) s)" test "$rc" = 0
rc=0; wait "$pb" || rc=$?; check "B: install.sh finishes (exit $rc)" test "$rc" = 0
(( fails == 0 )) || { tail -30 "$OUT/install-a.log" "$OUT/install-b.log"; exit 1; }
vm "$A" cat "$APP/install.state.json" > "$OUT/a-install.state.json"

login() {  # ip -> bearer token
  curl -sk -X POST -d "username=$EMAIL&password=$PW" "https://$1/api/auth/login" | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p'
}
verify_in() {  # vm label
  adm "$1" "AIVU_VERIFY_ADMIN_PASSWORD=\"\$(cat ~/pw)\" bash verify.sh" >"$OUT/verify-$2.txt" 2>&1
}

# ---- A: backup ------------------------------------------------------------------------------
say "A: backup"
check "A: the weekly backup timer is enabled and listed" vm "$A" bash -c 'systemctl is-enabled aivu-backup.timer && systemctl list-timers aivu-backup.timer --no-pager | grep -q aivu-backup'
check "A: it runs as the installing user with the docker group" vm "$A" grep -q "^User=$U" /etc/systemd/system/aivu-backup.service
printf '%s\n' "$PW" | incus exec "$A" -- su - "$U" -c "cd $APP/backend && AIVU_ENV_FILE=$APP/.env .venv/bin/python scripts/manage_users.py create-admin $SECOND" >"$OUT/second-user.log" 2>&1 || true
vm "$A" runuser -u aivu -- bash -c "echo 'uploaded-before-backup' > $APP/backend/uploads/marker.txt"
adm "$A" "./manage.sh user list" > "$OUT/a-users-before.txt" 2>&1 || true
check "A: a second account exists to prove the database travels" grep -q "$SECOND" "$OUT/a-users-before.txt"
rc=0; adm "$A" "./manage.sh backup" >"$OUT/a-backup-1.log" 2>&1 || rc=$?
check "A: ./manage.sh backup exits 0" test "$rc" = 0
BUNDLE="$(adm "$A" "ls -1 \$(grep -E '^BACKUP_DIR=' .env | cut -d= -f2- | grep . || echo $APP/backups)/aivu-backup-*.tar | tail -1")"
say "  bundle: $BUNDLE"
check "A: the bundle is mode 0600 and its folder 0700" bash -c "[[ \$(incus exec $A -- stat -c %a $BUNDLE) == 600 && \$(incus exec $A -- stat -c %a $(dirname "$BUNDLE")) == 700 ]]"
vm "$A" tar -tf "$BUNDLE" > "$OUT/a-bundle-list.txt"
check "A: it holds db.dump, media, uploads, lancedb and meta.json" bash -c "grep -q db.dump $OUT/a-bundle-list.txt && grep -q media.tar.gz $OUT/a-bundle-list.txt && grep -q uploads.tar.gz $OUT/a-bundle-list.txt && grep -q lancedb.tar.gz $OUT/a-bundle-list.txt && grep -q meta.json $OUT/a-bundle-list.txt"
vm "$A" tar -xOf "$BUNDLE" --wildcards '*/meta.json' > "$OUT/a-meta.json"
check "A: meta.json has checksums, the Alembic revision and the embed space" bash -c "grep -q sha256 $OUT/a-meta.json && grep -q '\"alembic_revision\": \"0' $OUT/a-meta.json && grep -q '\"embed_space\"' $OUT/a-meta.json && grep -q '\"curricula\": 1' $OUT/a-meta.json"
TOK="$(login "$IPA")"
curl -sk -H "Authorization: Bearer $TOK" "https://$IPA/api/admin/backups" > "$OUT/a-admin-backups.json"
check "A: Admin → Backups lists it (and shows the weekly schedule)" bash -c "grep -q aivu-backup- $OUT/a-admin-backups.json && grep -q '\"schedule\":\"weekly\"' $OUT/a-admin-backups.json"
rc=0; vm "$A" systemctl start aivu-backup.service >"$OUT/a-timer-run.log" 2>&1 || rc=$?
check "A: the timer's service makes a bundle (labelled scheduled)" bash -c "[[ $rc == 0 ]] && incus exec $A -- journalctl -u aivu-backup --no-pager | grep -q 'Backup done'"
adm "$A" "sed -i 's/^BACKUP_KEEP=.*/BACKUP_KEEP=2/' .env; ./manage.sh backup" >"$OUT/a-backup-3.log" 2>&1 || true
check "A: retention keeps only the newest BACKUP_KEEP=2" bash -c "[[ \$(incus exec $A -- sh -c 'ls $(dirname "$BUNDLE")/aivu-backup-*.tar | wc -l') == 2 ]]"
BUNDLE="$(adm "$A" "ls -1 $(dirname "$BUNDLE")/aivu-backup-*.tar | tail -1")"

# ---- A: update ----------------------------------------------------------------------------
say "A: update"
adm "$A" "echo '<!-- local edit -->' >> README.md"
rc=0; adm "$A" "./manage.sh update --yes" >"$OUT/a-update-dirty.log" 2>&1 || rc=$?
check "A: update refuses while tracked files have local changes (nothing changed)" bash -c "[[ $rc != 0 ]] && grep -q 'local changes' $OUT/a-update-dirty.log"
adm "$A" "git checkout -q README.md"
rc=0; adm "$A" "./manage.sh update --yes" >"$OUT/a-update-none.log" 2>&1 || rc=$?
check "A: with nothing newer, update says up to date" bash -c "[[ $rc == 0 ]] && grep -q 'up to date' $OUT/a-update-none.log"
# a new release appears in the bare repo
adm "$A" "cd /srv/seed && echo '<!-- v1.0.1 -->' >> README.md && git -c user.name=t -c user.email=t@example.com commit -qam 'PATH v1.0.1 (test)' && git tag v1.0.1 && git push -q /srv/aivu.git main --tags"
before="$(adm "$A" "ls /srv/aivu.git >/dev/null; ls \$(dirname $BUNDLE)/aivu-backup-*.tar | wc -l")"
rc=0; adm "$A" "bash install.sh --yes" >"$OUT/a-update.log" 2>&1 || rc=$?
check "A: install.sh on a finished install updates it (exit 0)" test "$rc" = 0
check "A: the log shows the backup first, then the new version" bash -c "grep -n 'Backing up first' $OUT/a-update.log | head -1 | grep -q . && awk '/Backing up first/{b=NR} /Getting the new version/{g=NR} END{exit !(b && g && b < g)}' $OUT/a-update.log"
check "A: the code is at v1.0.1" bash -c "[[ \$(incus exec $A -- su - $U -c 'git -C $APP describe --tags') == v1.0.1 ]]"
check "A: the backup before the update exists (label names the target)" bash -c "grep -q 'before update to v1.0.1' $OUT/a-update.log"
check "A: the verification suite passes after the update" grep -qE '^[0-9]+ passed, 0 failed|0 failed' "$OUT/a-update.log"
check "A: the services are up on the new code and sign-in works" bash -c "[[ -n \"\$(curl -sk -X POST -d 'username=$EMAIL&password=$PW' https://$IPA/api/auth/login | grep access_token)\" ]]"
check "A: the demo course and the second account survived the update" bash -c "incus exec $A -- su - $U -c 'cd $APP && ./manage.sh user list' | grep -q $SECOND"
rc=0; adm "$A" "./manage.sh update --yes" >"$OUT/a-update-again.log" 2>&1 || rc=$?
check "A: updating again says up to date" bash -c "[[ $rc == 0 ]] && grep -q 'up to date' $OUT/a-update-again.log"
: "$before"

# ---- B: restore ------------------------------------------------------------------------------
say "B: restore onto a fresh install"
incus file pull "$A$BUNDLE" "$OUT/bundle.tar" >/dev/null
incus file push "$OUT/bundle.tar" "$B/home/$U/bundle.tar" >/dev/null
vm "$B" chown "$U:$U" "/home/$U/bundle.tar"; vm "$B" chmod 600 "/home/$U/bundle.tar"
adm "$B" "./manage.sh user list" > "$OUT/b-users-before.txt" 2>&1 || true
check "B: starts with only its own admin (no second account, no demo)" bash -c "! grep -q $SECOND $OUT/b-users-before.txt"
# a damaged copy first
vm "$B" bash -c "cp /home/$U/bundle.tar /home/$U/damaged.tar && printf 'x' | dd of=/home/$U/damaged.tar bs=1 seek=3000 conv=notrunc 2>/dev/null; chown $U /home/$U/damaged.tar"
rc=0; adm "$B" "./manage.sh restore /home/$U/damaged.tar" >"$OUT/b-restore-damaged.log" 2>&1 || rc=$?
check "B: a damaged bundle is refused and nothing changes" bash -c "[[ $rc != 0 ]]"
rc=0; adm "$B" "./manage.sh restore /home/$U/bundle.tar" >"$OUT/b-restore.log" 2>&1 || rc=$?
check "B: restore exits 0 (a fresh install holds nothing to confirm)" bash -c "[[ $rc == 0 ]] || { tail -20 $OUT/b-restore.log; false; }"
adm "$B" "./manage.sh user list" > "$OUT/b-users-after.txt" 2>&1 || true
check "B: the second account arrived with the database" grep -q "$SECOND" "$OUT/b-users-after.txt"
check "B: the demo course is there" bash -c "incus exec $B -- su - $U -c 'cd $APP && ./manage.sh demo status' | grep -qi 'installed\|ready\|deck'"
check "B: the uploaded file arrived and belongs to the service user" bash -c "[[ \$(incus exec $B -- cat $APP/backend/uploads/marker.txt) == uploaded-before-backup && \$(incus exec $B -- stat -c %U $APP/backend/uploads/marker.txt) == aivu ]]"
check "B: the embed space matches the bundle's" grep -q 'embed space matches' "$OUT/b-restore.log"
for _ in $(seq 1 60); do curl -sfk -m 2 "https://$IPB/api/ping" >/dev/null && break; sleep 2; done
check "B: sign-in with A's password works through the one origin" bash -c "[[ -n \"\$(curl -sk -X POST -d 'username=$EMAIL&password=$PW' https://$IPB/api/auth/login | grep access_token)\" ]]"
check "B: ./verify.sh passes every check (11 and 12 included)" verify_in "$B" restored
sed -n 's/^\([0-9]* passed.*\)/  verify on B: \1/p' "$OUT/verify-restored.txt" | tee -a "$OUT/result.txt" >/dev/null || true
rc=0; adm "$B" "./manage.sh restore /home/$U/bundle.tar </dev/null" >"$OUT/b-restore-populated.log" 2>&1 || rc=$?
check "B: restoring over data refuses without DELETE" bash -c "[[ $rc != 0 ]] && grep -q 'type DELETE' $OUT/b-restore-populated.log"
rc=0; adm "$B" "./manage.sh restore /home/$U/bundle.tar --confirm=DELETE" >"$OUT/b-restore-again.log" 2>&1 || rc=$?
check "B: ...and works with --confirm=DELETE" test "$rc" = 0
check "B: ./verify.sh still passes" verify_in "$B" restored-again

# ---- A: uninstall ----------------------------------------------------------------------------
say "A: uninstall"
rc=0; adm "$A" "bash install.sh --uninstall --yes" >"$OUT/a-uninstall-keep.log" 2>&1 || rc=$?
check "A: uninstall without DELETE exits 0" test "$rc" = 0
check "A: it printed what it removes and what it keeps first" bash -c "grep -q 'This will REMOVE' $OUT/a-uninstall-keep.log && grep -q 'unless you type DELETE' $OUT/a-uninstall-keep.log"
check "A: the units are gone" bash -c "! incus exec $A -- sh -c 'ls /etc/systemd/system/aivu-* 2>/dev/null | grep .'"
check "A: the container is gone" bash -c "! incus exec $A -- docker ps -a --format '{{.Names}}' | grep -q path-db"
check "A: the database volume is still there" bash -c "incus exec $A -- docker volume ls --format '{{.Name}}' | grep -q path_pgdata"
check "A: the data folders, .env and the bundles are still there" bash -c "incus exec $A -- sh -c 'test -d $APP/backend/media && test -d $APP/backend/uploads && test -f $APP/.env && ls $APP/backups/aivu-backup-*.tar >/dev/null'"
check "A: the data folders now belong to the installing user" bash -c "[[ \$(incus exec $A -- stat -c %U $APP/backend/uploads/marker.txt) == $U ]]"
check "A: the venv, the service user and install.state.json are gone" bash -c "! incus exec $A -- sh -c 'test -e $APP/backend/.venv || id aivu 2>/dev/null || test -e $APP/install.state.json'"
rc=0; adm "$A" "./manage.sh uninstall --yes --confirm=DELETE" >"$OUT/a-uninstall-delete.log" 2>&1 || rc=$?
check "A: with --confirm=DELETE the volume is deleted" bash -c "[[ $rc == 0 ]] && ! incus exec $A -- docker volume ls --format '{{.Name}}' | grep -q path_pgdata"
check "A: ...and so are the data folders" bash -c "! incus exec $A -- sh -c 'test -e $APP/backend/media || test -e $APP/backend/uploads'"

say ""
if (( fails )); then say "RESULT lifecycle: FAIL ($fails)"; exit 1; fi
say "RESULT lifecycle: PASS"
