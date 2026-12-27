#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH: a stranger follows README and INSTALL.md on a fresh Ubuntu server (Phase 16g).
#
#   scripts/incus-stranger.sh DISTRO SCENARIO [--keep]
#     DISTRO    jammy (22.04) | noble (24.04)
#     SCENARIO  a  README "On your own computer" block word for word (clone into ~/aivu),
#                  answer 2 (IP); the installer offers the move to /opt/aivu: accept
#               b  the same with --yes --exposure=ip: must stop before any step with a
#                  command; run that command: must end healthy
#               c  Nick's lab state: the installer from before Phase 16g run to its
#                  failure in step 4, aborted; then TROUBLESHOOTING's fix (git pull,
#                  bash install.sh): must move and end healthy
#               d  INSTALL.md block server-install into /opt/aivu: no move offer
#               e  README desktop block, answer 3 (local) in ~/aivu, then
#                  ./manage.sh exposure → 2 (IP): must offer the move and end healthy
#   scripts/incus-stranger.sh DISTRO all    every scenario, three VMs at a time
#
# The user is a normal sudo user created with the distribution's defaults, so the home
# folder has its stock mode (0750 on Ubuntu 21.04+); the script records it. The repo is
# private, so git rewrites the public URL to a bare copy (url.insteadOf), holding two
# commits: the installer before this phase (BASE, for scenario c) and this working tree.
# Answers go in on stdin (the installer echoes them). AI: Decide later (no hosted key).
# Logs and a summary: build/incus-stranger/<distro>-<scenario>/. Scenario a on noble is
# recorded with asciinema. VMs are aivu-test-stranger-<distro>-<scenario>, deleted at
# the end unless --keep. Nothing else on this machine changes.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DISTRO="${1:-}"; SCEN="${2:-}"; KEEP=0
for a in "${@:3}"; do [[ "$a" == --keep ]] && KEEP=1; done
BASE="${AIVU_STRANGER_BASE:-9fbe9fa}"   # main before Phase 16g
case "$DISTRO" in
  jammy) IMAGE=images:ubuntu/jammy/cloud ;;
  noble) IMAGE=images:ubuntu/noble/cloud ;;
  *) sed -n '2,29p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
if [[ "$SCEN" == all ]]; then
  pids=() rcs=0
  for s in a b c d e; do
    while (( $(jobs -rp | wc -l) >= 3 )); do sleep 5; done
    "$0" "$DISTRO" "$s" "${@:3}" </dev/null >/dev/null 2>&1 & pids+=($!)
    sleep 20
  done
  for p in "${pids[@]}"; do wait "$p" || rcs=1; done
  for s in a b c d e; do tail -1 "$ROOT/build/incus-stranger/$DISTRO-$s/result.txt" 2>/dev/null || echo "══ $DISTRO-$s: no result ══"; done
  exit $rcs
fi
[[ "$SCEN" =~ ^[a-e]$ ]] || { echo "scenario must be a, b, c, d, e or all" >&2; exit 2; }

NAME="aivu-test-stranger-$DISTRO-$SCEN"; OUT="$ROOT/build/incus-stranger/$DISTRO-$SCEN"
U=sam; EMAIL=sam@example.com; PW='Plenty-of-tea-42-strg'
mkdir -p "$OUT"; : > "$OUT/result.txt"; : > "$OUT/checks.log"
fails=0
say() { printf '%s\n' "$*" | tee -a "$OUT/result.txt"; }
check() {  # description command...
  if "${@:2}" >>"$OUT/checks.log" 2>&1; then say "  ok    $1"; else say "  FAIL  $1"; fails=$((fails + 1)); fi
}
vm() { incus exec "$NAME" -- "$@"; }
cleanup() { (( KEEP )) || incus delete --force "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT

if incus info "$NAME" >/dev/null 2>&1; then echo "$NAME exists; delete it first"; exit 2; fi
say "══ stranger: $DISTRO $SCEN ($(date '+%Y-%m-%d %H:%M %Z')) ══"
# A "4 GB" server, the smallest the docs promise. Scenario c first runs the installer from
# before Phase 16g, whose memory floor was a full 4 GiB (a 4 GB machine reads less).
MEM=4GiB; [[ "$SCEN" == c ]] && MEM=5GiB
incus launch "$IMAGE" "$NAME" --vm -c limits.cpu=3 -c limits.memory="$MEM" \
  -c security.secureboot=false -d root,size=25GiB </dev/null >"$OUT/launch.log" 2>&1
for _ in $(seq 1 120); do vm true >/dev/null 2>&1 && break; sleep 2; done
vm cloud-init status --wait >/dev/null 2>&1 || true
for _ in $(seq 1 60); do vm sh -c 'getent hosts github.com >/dev/null' && break; sleep 2; done
IP="$(vm sh -c "ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p'")"
say "VM $NAME at $IP"

# The seed: two commits (BASE, then this working tree) in a bare repo behind the public URL.
old="$(mktemp)"; new="$(mktemp)"
git -C "$ROOT" archive --format=tar.gz -o "$old" "$BASE"
(cd "$ROOT" && git ls-files -co --exclude-standard -z | tar --null -T - -czf "$new")
incus file push "$old" "$NAME/tmp/old.tgz" >/dev/null; incus file push "$new" "$NAME/tmp/new.tgz" >/dev/null
rm -f "$old" "$new"
vm bash -eu -c "
  adduser --disabled-password --gecos '' $U >/dev/null
  echo '$U ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-$U; chmod 0440 /etc/sudoers.d/90-$U
  DEBIAN_FRONTEND=noninteractive apt-get -qq update
  DEBIAN_FRONTEND=noninteractive apt-get -qq install -y openssh-server git asciinema >/dev/null
  systemctl enable --now ssh.socket 2>/dev/null || systemctl enable --now ssh
  mkdir -p /srv/seed && cd /srv/seed && git init -q -b main
  tar -xzf /tmp/old.tgz && git add -A && git -c user.email=t@t -c user.name=t commit -qm 'before 16g'
  git rm -rq . && tar -xzf /tmp/new.tgz && git add -A && git -c user.email=t@t -c user.name=t commit -qm 'phase 16g'
  git clone -q --bare /srv/seed /srv/aivu.git && chmod -R a+rX /srv/aivu.git
  git config --system url./srv/aivu.git.insteadOf https://github.com/antonizick/aivu.git
  git config --system --add safe.directory '*'
" >"$OUT/prep.log" 2>&1
HOME_MODE="$(vm stat -c %a /home/$U)"
say "  user $U, home /home/$U mode $HOME_MODE (distribution default)"
UID_G="$(vm id -u $U)"
as_user() {  # cwd cmd...: as the user, in a login-like environment (no TTY)
  local cwd="$1"; shift
  incus exec "$NAME" --user "$UID_G" --group "$UID_G" --cwd "$cwd" \
    --env HOME=/home/$U --env USER=$U --env LOGNAME=$U --env XDG_RUNTIME_DIR=/run/user/$UID_G \
    --env LANG=C.UTF-8 --env PATH=/home/$U/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin -- "$@"
}
block() { python3 "$ROOT/scripts/doc_check.py" block "$1" "$2"; }
run_script() {  # name "answers" ; runs ~/NAME.sh with the answers on stdin, log in $OUT/NAME.log, sets RC
  printf '%s' "$2" | vm sh -c "cat > /home/$U/$1.answers"; vm chown "$U:$U" "/home/$U/$1.sh" "/home/$U/$1.answers"
  RC=0; local t0=$SECONDS
  as_user /home/$U bash -c "bash ~/$1.sh < ~/$1.answers" >"$OUT/$1.log" 2>&1 || RC=$?
  say "  $1: exit $RC ($(( SECONDS - t0 )) s)"
}
put() {  # name: stdin → ~/NAME.sh, and shows it
  cat > "$OUT/$1.sh"; incus file push "$OUT/$1.sh" "$NAME/home/$U/$1.sh" >/dev/null
  say "  $1.sh:"; sed 's/^/      /' "$OUT/$1.sh" | tee -a "$OUT/result.txt" >/dev/null
}
A_IP=$'2\n5\n'"$EMAIL"$'\n'"$PW"$'\n'"$PW"$'\n1\n'   # IP, Decide later, admin, Piper; then demo
APP=/opt/aivu; ORIGIN="https://$IP"

case "$SCEN" in
  a)
    block README.md quickstart | put readme
    if [[ "$DISTRO" == noble ]]; then
      printf '%s' "${A_IP}"$'1\ny\n\n' | vm sh -c "cat > /home/$U/readme.answers"; vm chown "$U:$U" /home/$U/readme.sh /home/$U/readme.answers
      t0=$SECONDS; RC=0
      incus exec "$NAME" --force-interactive --user "$UID_G" --group "$UID_G" --cwd /home/$U \
        --env HOME=/home/$U --env USER=$U --env TERM=xterm-256color --env LANG=C.UTF-8 \
        --env PATH=/home/$U/.local/bin:/usr/local/bin:/usr/bin:/bin \
        -- asciinema rec --overwrite -q --cols 110 --rows 32 --idle-time-limit 2 \
           --title "PATH: README quick start from a home folder on Ubuntu 24.04, answer 2 (IP): the move to /opt/aivu" \
           -c "bash -c 'bash ~/readme.sh < ~/readme.answers; rc=\$?; echo; echo \"install.sh exit: \$rc\"'" /home/$U/readme.cast \
        </dev/null >"$OUT/readme.log" 2>&1 || RC=$?
      incus file pull "$NAME/home/$U/readme.cast" "$OUT/readme.cast" >/dev/null 2>&1 || true
      grep -q 'install.sh exit: 0' "$OUT/readme.cast" 2>/dev/null || RC=1
      python3 -c 'import json,re,sys
out = "".join(d for t, k, d in (json.loads(l) for l in list(open(sys.argv[1]))[1:]) if k == "o")
sys.stdout.write(re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out).replace("\r", ""))' "$OUT/readme.cast" > "$OUT/readme.log" 2>/dev/null || true
      say "  readme: exit $RC ($(( SECONDS - t0 )) s, recorded)"
    else
      run_script readme "${A_IP}"$'1\ny\n\n'
    fi
    check "a: the install ended with exit 0" test "$RC" = 0
    check "a: the move was offered before any step" sh -c "grep -n 'PATH has to move before a server install' '$OUT/readme.log' | head -1 | cut -d: -f1 > '$OUT/l1'; grep -n 'Install system packages' '$OUT/readme.log' | head -1 | cut -d: -f1 > '$OUT/l2'; [ \"\$(cat '$OUT/l1')\" -lt \"\$(cat '$OUT/l2')\" ]"
    check "a: ~/aivu is kept with a MOVED-TO note" vm sh -c "ls /home/$U/aivu/MOVED-TO-opt-aivu.txt && test -f /home/$U/aivu/install.sh"
    ;;
  b)
    block README.md quickstart | sed 's/^bash install.sh$/bash install.sh --yes --exposure=ip --ai=none --admin-email='"$EMAIL"' --no-demo/' | put readme-yes
    run_script readme-yes ""
    check "b: --yes stops with exit 3" test "$RC" = 3
    check "b: nothing installed (no Docker, no /opt/aivu, no state)" vm sh -c "! command -v docker && ! test -e /opt/aivu && ! test -e /home/$U/aivu/install.state.json"
    cmd="$(sed -n 's/^    \(bash install.sh .*--move-to=\/opt\/aivu\)$/\1/p' "$OUT/readme-yes.log" | head -1)"
    say "  printed: $cmd"
    check "b: a command was printed" test -n "$cmd"
    printf 'cd ~/aivu\n%s\n' "$cmd" | put followed
    run_script followed ""
    check "b: following it ends with exit 0" test "$RC" = 0
    ;;
  c)
    printf '%s\n' "$(block README.md quickstart | sed 's/^bash install.sh$/git reset -q --hard HEAD~1   # the installer from before Phase 16g\nbash install.sh/')" | put old
    run_script old "${A_IP}"$'2\n\nr\na\n'
    check "c: the old installer fails in step 4 as Nick saw it" sh -c "grep -q 'cannot read /home/$U/aivu (a folder inside a home directory?)' '$OUT/old.log' && [ $RC = 3 ]"
    vm sh -c "ls -ld /home/$U/aivu/backend/media; stat -c '%U %n' /home/$U/aivu/backend/media" >> "$OUT/checks.log" 2>&1 || true
    check "c: …leaving data folders owned by aivu in ~/aivu (Nick's state)" vm sh -c "[ \"\$(stat -c %U /home/$U/aivu/backend/media)\" = aivu ]"
    awk '/^### "the service user aivu cannot read/,/^### package/' "$ROOT/docs/guides/TROUBLESHOOTING.md" > "$OUT/ts-entry.md"
    sed -n '/^```bash$/,/^```$/p' "$OUT/ts-entry.md" | sed '/^```/d' | head -3 | put fix
    run_script fix "$PW"$'\n'"$PW"$'\ny\n\n'
    check "c: the fix from TROUBLESHOOTING ends with exit 0" test "$RC" = 0
    check "c: the old folder's data is the user's again" vm sh -c "[ \"\$(stat -c %U /home/$U/aivu/backend/media)\" = $U ]"
    check "c: the new run re-ran deps in /opt/aivu, not ai or narration" sh -c "grep -q 'Set up the AI provider (done earlier)' '$OUT/fix.log' && grep -q '^✓ Install system packages and PATH.s dependencies$' '$OUT/fix.log'"
    ;;
  d)
    vm sh -c 'apt-get -qq remove -y git >/dev/null 2>&1 || true'   # the block installs it
    block docs/guides/INSTALL.md server-install | put server
    run_script server "${A_IP}"$'2\n\n'
    check "d: exit 0" test "$RC" = 0
    check "d: no move offered" sh -c "! grep -q 'has to move' '$OUT/server.log'"
    # Task 7: the glyphs under a non-UTF-8 locale, without and with a terminal.
    vm sh -c "cd $APP && LC_ALL=C bash -c '. install/lib/ui.sh; ok x; bad y; step_line z' | od -An -tx1" > "$OUT/glyphs-notty.txt" 2>&1 || true
    incus exec "$NAME" --force-interactive -- sh -c "cd $APP && LC_ALL=C script -qc \"bash -c '. install/lib/ui.sh; ok x'\" /dev/null | od -An -tx1" </dev/null > "$OUT/glyphs-tty.txt" 2>&1 || true
    vm sh -c "LC_ALL=C locale charmap" >> "$OUT/glyphs-notty.txt" 2>&1 || true
    check "d: under LC_ALL=C the installer still writes UTF-8 ✓ (e2 9c 93), no TTY" grep -q 'e2 9c 93' "$OUT/glyphs-notty.txt"
    check "d: …and with a TTY" grep -q 'e2 9c 93' "$OUT/glyphs-tty.txt"
    ;;
  e)
    vm loginctl enable-linger "$U"   # stands in for a desktop login session
    for _ in $(seq 1 30); do vm test -S "/run/user/$UID_G/bus" 2>/dev/null && break; sleep 1; done
    block README.md quickstart | put local
    run_script local $'3\n5\n'"$EMAIL"$'\n'"$PW"$'\n'"$PW"$'\n1\n2\n\nn\n'
    check "e: the local install ends with exit 0" test "$RC" = 0
    printf 'cd ~/aivu\n./manage.sh exposure\n' | put exposure
    run_script exposure $'2\ny\n\n'
    check "e: manage.sh exposure → IP ends with exit 0" test "$RC" = 0
    check "e: it offered the move" grep -q 'PATH has to move before a server install' "$OUT/exposure.log"
    check "e: the old user unit is off" as_user /home/$U sh -c '! systemctl --user is-active --quiet aivu.service' 
    ;;
esac

# Every server scenario ends at the same place: PATH from /opt/aivu, healthy over HTTPS.
check "PATH lives in /opt/aivu and its units run from there" vm sh -c "grep -q 'WorkingDirectory=$APP/backend' /etc/systemd/system/aivu-backend.service && systemctl is-active aivu-backend aivu-frontend"
check "PATH answers at $ORIGIN" vm curl -fsk -o /dev/null "$ORIGIN/"
LOGIN_PW="$PW"
[[ "$SCEN" == b ]] && LOGIN_PW="$(sed -n 's/^  Sign in: *[^,]*, password \([^ ]*\)$/\1/p' "$OUT/followed.log" | tail -1)"
check "sign-in with the installer's answers works" vm sh -c \
  "curl -fsk -X POST -H 'Origin: $ORIGIN' --data-urlencode 'username=$EMAIL' \
   --data-urlencode 'password=$LOGIN_PW' $ORIGIN/api/auth/login | grep -q '\"access_token\":\"'"
rc=0; as_user "$APP" ./manage.sh health </dev/null >"$OUT/health.log" 2>&1 || rc=$?
check "./manage.sh health: 0 failed" sh -c "[ $rc = 0 ] && grep -qE '[0-9]+ passed, 0 failed' '$OUT/health.log'"
check "verify.sh --remote from this host" "$ROOT/verify.sh" --remote "$ORIGIN"
check "no password in any log" sh -c "! grep -rq '$PW' '$OUT'/*.log '$OUT'/*.cast 2>/dev/null"
# What a stranger saw that the docs do not mention: every warning line, for review.
grep -hE '^(! |✗ )|WARNING|^(E|W): |npm warn' "$OUT"/*.log 2>/dev/null | cut -c1-200 | sort | uniq -c > "$OUT/warnings.txt" || true
say "  warnings and failures seen (review against the docs): $(wc -l < "$OUT/warnings.txt") distinct"
vm cat "$APP/install.state.json" > "$OUT/install.state.json" 2>/dev/null || true
say "══ $DISTRO-$SCEN: $( (( fails == 0 )) && echo PASS || echo "FAIL ($fails)") ══"
exit $(( fails > 0 ))
