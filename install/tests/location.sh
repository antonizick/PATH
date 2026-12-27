#!/usr/bin/env bash
# Where PATH lives (Phase 16g, ADR-0046/0047): install/lib/location.sh.
#   1. others_can_read / svc_can_read over fixture trees and modes
#   2. svc_service_user tests readability before it hands anything to `aivu`
#   3. install.sh from a private home folder with a server answer: the move
#      offer (yes, no, --dry-run, --yes, --move-to), the move itself (same
#      commit and origin, .env 0600, data, answers, password asked once),
#      a half-made target finished, a foreign target refused
#   4. Nick's lab state (deps/ai/narration done, data handed to aivu, services
#      failed) resumed: moves, gives the data back, re-runs deps, not ai
#   5. ./manage.sh exposure local → ip from a home folder
#   6. run_step offers no retry for a `location` failure
# No root needed: the scratch tree belongs to the user running the tests, and
# a stand-in `sudo` on PATH runs the command and logs it.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
failures=0; count=0
check() {
  local d="$1"; shift; count=$((count + 1))
  if "$@"; then echo "  ok    $d"; else echo "  FAIL  $d"; failures=$((failures + 1)); fi
}
has() { grep -qF -- "$2" "$1"; }

export NO_COLOR=1
WORK="$(mktemp -d)"; chmod 755 "$WORK"; [[ -n "${KEEP_WORK:-}" ]] && echo "work: $WORK" || trap 'rm -rf "$WORK"' EXIT

# ---- 1. the readability decision ---------------------------------------------------
(
  # shellcheck source=install/lib/ui.sh
  source "$ROOT/install/lib/ui.sh"
  # shellcheck source=install/lib/services.sh
  source "$ROOT/install/lib/services.sh"
  # shellcheck source=install/lib/location.sh
  source "$ROOT/install/lib/location.sh"
  F="$WORK/fx"; mkdir -p "$F"
  mk() { mkdir -p "$1/backend/app"; echo x > "$1/backend/app/main.py"; chmod 644 "$1/backend/app/main.py"; }
  mkdir -p "$F/home/sam" "$F/home/kim" "$F/home/srv" "$F/opt" "$F/srv"
  chmod 0750 "$F/home/sam"; chmod 0700 "$F/home/kim"; chmod 0755 "$F/home/srv" "$F/opt" "$F/srv" "$F/home"
  for d in home/sam/aivu home/kim/aivu home/srv/aivu opt/aivu srv/aivu; do mk "$F/$d"; done
  ln -s "$F/home/sam/aivu" "$F/srv/link"
  mk "$F/opt/umask"; chmod 600 "$F/opt/umask/backend/app/main.py"
  ! others_can_read "$F/home/sam/aivu"; r1=$?
  echo "$LOC_BLOCKER $LOC_BLOCKER_MODE" > "$WORK/blocker"
  ! others_can_read "$F/home/kim/aivu"; r2=$?
  others_can_read "$F/home/srv/aivu"; r3=$?
  others_can_read "$F/opt/aivu"; r4=$?
  others_can_read "$F/srv/aivu"; r5=$?
  ! others_can_read "$F/srv/link"; r6=$?
  ! others_can_read "$F/opt/umask"; r7=$?
  others_can_read "$F/opt/new/aivu"; r8=$?   # not made yet: judged by what exists
  ! others_can_read "$F/home/sam/new"; r9=$?
  printf '%s\n' "$r1 $r2 $r3 $r4 $r5 $r6 $r7 $r8 $r9" > "$WORK/r"
  # An existing service user and a password-less sudo: asking as that user decides.
  id() { [[ "${1:-}" == aivu ]] && return 0; command id "$@"; }
  sudo() { [[ "${1:-}" == -n ]] && return 0; command sudo "$@"; }
  as_svc_user() { [[ "$*" == *"/home/sam/aivu"* ]]; }   # say: a group or ACL lets aivu in
  svc_can_read "$F/home/sam/aivu"; r10=$?
  ! svc_can_read "$F/opt/aivu"; r11=$?
  echo "$r10 $r11" >> "$WORK/r"
)
read -r r1 r2 r3 r4 r5 r6 r7 r8 r9 < <(sed -n 1p "$WORK/r"); read -r r10 r11 < <(sed -n 2p "$WORK/r")
check "home folder 0750 (Ubuntu's default): the service user cannot read it" test "$r1" = 0
check "…and the blocker named is the home folder, mode 750" bash -c '[[ "$(cat "$1")" == *"/home/sam 750" ]]' _ "$WORK/blocker"
check "home folder 0700: cannot" test "$r2" = 0
check "a deliberately opened home folder (0755): can" test "$r3" = 0
check "/opt/aivu: can" test "$r4" = 0
check "/srv/aivu: can" test "$r5" = 0
check "a symlink into a private home folder: judged by where it points" test "$r6" = 0
check "code cloned under umask 077 (main.py 0600): cannot" test "$r7" = 0
check "a target not made yet under /opt: can" test "$r8" = 0
check "a target not made yet in a private home: cannot" test "$r9" = 0
check "existing aivu user + sudo -n: asking as aivu wins over the mode bits (can)" test "$r10" = 0
check "existing aivu user that is refused: cannot" test "$r11" = 0

# ---- 2. svc_service_user: test first, hand over after ------------------------------
(
  source "$ROOT/install/lib/ui.sh"
  source "$ROOT/install/lib/services.sh"
  APP_DIR="$WORK/svc"; mkdir -p "$APP_DIR"
  id() { [[ "${1:-}" == aivu ]] && return 0; command id "$@"; }
  svc_root() { echo "$*" >> "$WORK/svc-root.log"; }
  as_svc_user() { return 1; }
  : > "$WORK/svc-root.log"
  rc=0; svc_service_user >/dev/null || rc=$?
  echo "$rc $FAIL" > "$WORK/svc-r"
)
read -r src_rc src_fail < "$WORK/svc-r"
check "svc_service_user: an unreadable folder fails with key location" test "$src_rc $src_fail" = "1 location"
check "…before anything is chowned to aivu" bash -c '! grep -q chown "$1"' _ "$WORK/svc-root.log"
check "location is in FAILURES.md with Retry = no" grep -q '^| `location` | .* | no | ' "$ROOT/install/FAILURES.md"
check "permission no longer claims to be about a folder" bash -c '! grep "^| \`permission\`" "$1" | grep -qi folder' _ "$ROOT/install/FAILURES.md"

# ---- 3. install.sh from a private home folder ---------------------------------------
FIX="$ROOT/backend/fixtures/preflight/ubuntu-24.04"
BIN="$WORK/bin"; mkdir -p "$BIN"
cat > "$BIN/sudo" <<'EOF'
#!/usr/bin/env bash
# stand-in sudo for the tests: log, then run as this user
[[ "${1:-}" == -n || "${1:-}" == -v ]] && exit 1
echo "sudo $*" >> "$SUDO_LOG"
exec "$@"
EOF
chmod +x "$BIN/sudo"

# A small PATH checkout of the current tree (uncommitted changes included),
# committed in a repo of its own with a fake origin.
TREE="$WORK/tree"; mkdir -p "$TREE"
(cd "$ROOT" && tar -cf - .gitignore install.sh manage.sh preflight.sh deps.sh verify.sh .env.example docker-compose.yml install backend/app/main.py backend/fixtures/preflight) \
  | tar -C "$TREE" -xf -
git -C "$TREE" init -q -b main
git -C "$TREE" add -A
git -C "$TREE" -c user.name=t -c user.email=t@example.com commit -qm tree
git -C "$TREE" remote add origin https://example.com/someone/aivu.git

# new_home NAME: a fresh home (0750) with a clone at ~/aivu; sets H SRC DST LOG
new_home() {
  local base="$WORK/$1"
  H="$base/home/sam"; SRC="$H/aivu"; DST="$base/opt/aivu"; LOG="$base/out.txt"
  mkdir -p "$base/home" "$base/opt" "$base/mock"; chmod 755 "$base" "$base/home" "$base/opt"
  mkdir -p "$H"; chmod 0750 "$H"
  git clone -q "$TREE" "$SRC"
  git -C "$SRC" remote set-url origin https://example.com/someone/aivu.git
  export SUDO_LOG="$base/sudo.log"; : > "$SUDO_LOG"
  MOCK="$base/mock"; echo 41943040 > "$base/disk-kb"
}
run_in() {  # dir "input" args... ; sets RC
  local dir="$1" input="$2"; shift 2
  RC=0
  printf '%b' "$input" | (cd "$dir" && env -u DISPLAY -u WAYLAND_DISPLAY NO_COLOR=1 TERM=dumb PATH="$BIN:$PATH" \
    AIVU_STEP_LIB="$HERE/mock-steps.sh" AIVU_MOCK_DIR="$MOCK" AIVU_PREFLIGHT_FIXTURE="$FIX" \
    AIVU_FAKE_IP=203.0.113.10 AIVU_FAKE_DISK_FILE="$(dirname "$MOCK")/disk-kb" AIVU_TEST_MOVE_TARGET="$DST" \
    bash "$@") >> "$LOG" 2>&1 || RC=$?
}
ANS='2\n5\nsam@example.com\nPlenty-of-tea-42\nPlenty-of-tea-42\n1\n2\n'   # ip, decide later, admin, Piper, no demo

# 3a. interactive: accept the move
new_home a
printf 'OPENROUTER_API_KEY=sk-test-not-real\n' > "$SRC/.env"; chmod 600 "$SRC/.env"
mkdir -p "$SRC/backend/voices"; echo voice > "$SRC/backend/voices/en.onnx"
run_in "$SRC" "${ANS}y\ny\n" install.sh
check "3a accept: exit 0" test "$RC" = 0
check "3a: the reason is explained before the plan (home folder, mode 750)" has "$LOG" "/home/sam has mode 750, so other users (the service user too) cannot open it"
check "3a: the plan never names the home folder as the install folder" bash -c '! grep -q "Install type:  server-ip, in $1" "$2"' _ "$SRC" "$LOG"
check "3a: the plan names the new folder" has "$LOG" "Install type:  server-ip, in $DST"
check "3a: no step ran in the home folder (the move came first)" bash -c '[[ "$(grep -n "Moving PATH to" "$1" | head -1 | cut -d: -f1)" -lt "$(grep -n "^▸ Install system" "$1" | head -1 | cut -d: -f1)" ]]' _ "$LOG"
check "3a: same commit in $DST" test "$(git -C "$DST" rev-parse HEAD)" = "$(git -C "$SRC" rev-parse HEAD)"
check "3a: same origin, same branch tracking it" bash -c '[[ "$(git -C "$1" remote get-url origin)" == https://example.com/someone/aivu.git && "$(git -C "$1" symbolic-ref --short HEAD)" == main && "$(git -C "$1" config branch.main.remote)" == origin ]]' _ "$DST"
check "3a: .env carried with mode 600" bash -c '[[ "$(stat -c %a "$1/.env")" == 600 ]] && grep -q sk-test-not-real "$1/.env"' _ "$DST"
check "3a: data carried (a Piper voice)" test -f "$DST/backend/voices/en.onnx"
check "3a: answers carried (state in $DST, mode 600)" bash -c 'grep -q "\"exposure\": \"ip\"" "$1/install.state.json" && [[ "$(stat -c %a "$1/install.state.json")" == 600 ]]' _ "$DST"
check "3a: the admin password was asked once, and is not in the state" bash -c '[[ "$(grep -c "^Password: " "$1")" == 1 ]] && ! grep -q Plenty "$2/install.state.json"' _ "$LOG" "$DST"
check "3a: every step ran once, in $DST" bash -c '[[ "$(sort "$1/ran.log" | uniq -d)" == "" && "$(wc -l < "$1/ran.log")" -eq 7 ]]' _ "$MOCK"
check "3a: the old folder is kept, with a MOVED-TO note" bash -c 'ls "$1"/MOVED-TO-*.txt >/dev/null && [[ -f "$1/install.sh" && -f "$1/backend/voices/en.onnx" ]]' _ "$SRC"
check "3a: no move marker left behind" test ! -e "$DST/.aivu-moving-from"
check "3a: no sudo was needed (parent writable, data mine)" test ! -s "$SUDO_LOG"
check "3a: the new run says where PATH came from, and the summary says where it lives" bash -c 'grep -q "^PATH moved here from $2; your answers came along" "$1" && grep -q "^  cd $3$" "$1" && ! grep -q "Finished steps: 0" "$1"' _ "$LOG" "$(readlink -f "$SRC")" "$DST"
cp "$LOG" "$WORK/transcript-3a.txt"; : > "$LOG"
run_in "$SRC" "" install.sh --help
check "3a: install.sh in the old folder hands over to the new one" bash -c 'grep -q "^PATH moved to $2 (see the MOVED-TO note here); running the installer there" "$1"' _ "$LOG" "$DST"
: > "$LOG"; run_in "$SRC" "" manage.sh help
check "3a: so does manage.sh" bash -c 'grep -q "^PATH moved to $2 (see the MOVED-TO note here); running $2/manage.sh" "$1"' _ "$LOG" "$DST"

# 3b. interactive: decline
new_home b
run_in "$SRC" "${ANS}n\n" install.sh
check "3b decline: exit 3, nothing made" bash -c '[[ $1 == 3 && ! -e "$2" && ! -e "$3/install.state.json" ]]' _ "$RC" "$DST" "$SRC"
check "3b: tells both ways on" bash -c 'grep -q "run it from" "$1" && grep -q "Only this computer" "$1"' _ "$LOG"

# 3c. --dry-run shows it and changes nothing
new_home c
run_in "$SRC" "${ANS}" install.sh --dry-run
check "3c dry run: exit 0, shows the move, nothing made" bash -c '[[ $1 == 0 && ! -e "$2" ]] && grep -q "Dry run: PATH would move to" "$3"' _ "$RC" "$DST" "$LOG"

# 3d. --yes never moves; the printed command works
new_home d
run_in "$SRC" "" install.sh --yes --exposure=ip --admin-email=sam@example.com --no-demo
check "3d --yes: exit 3 before any step, nothing made" bash -c '[[ $1 == 3 && ! -e "$2" && ! -s "$3/ran.log" && ! -e "$4/install.state.json" ]]' _ "$RC" "$DST" "$MOCK" "$SRC"
cmd="$(sed -n 's/^    \(bash install.sh .*--move-to=.*\)$/\1/p' "$LOG" | head -1)"
check "3d: prints the command (original flags plus --move-to)" test "$cmd" = "bash install.sh --yes --exposure=ip --admin-email=sam@example.com --no-demo --move-to=$DST"
read -ra words <<< "$cmd"
run_in "$SRC" "" "${words[@]:1}"
check "3d: that command moves and finishes (exit 0, all steps done in $DST)" bash -c '[[ $1 == 0 ]] && grep -q "\"verify\": \"done\"" "$2/install.state.json"' _ "$RC" "$DST"
check "3d: the generated password is shown once at the end, after the move" bash -c '[[ "$(grep -c "password .*generated\|, password " "$1")" -ge 1 ]]' _ "$LOG"

# 3e. a half-made target from an interrupted move is finished
new_home e
mkdir -p "$DST/backend"; printf '%s\n' "$(readlink -f "$SRC")" > "$DST/.aivu-moving-from"; echo half > "$DST/backend/partial"
run_in "$SRC" "${ANS}y\ny\n" install.sh
check "3e half-made target: finished (exit 0, says so, marker gone)" bash -c '[[ $1 == 0 && ! -e "$2/.aivu-moving-from" && -f "$2/install.sh" ]] && grep -q "Finishing a move that was interrupted" "$3"' _ "$RC" "$DST" "$LOG"

# 3f. a target that holds something else is refused; an unreadable one too
new_home f
mkdir -p "$DST"; echo mine > "$DST/notes.txt"
run_in "$SRC" "${ANS}" install.sh
check "3f foreign target: refused (exit 3), untouched" bash -c '[[ $1 == 3 && "$(ls -A "$2")" == notes.txt ]] && grep -q "already holds something else" "$3"' _ "$RC" "$DST" "$LOG"
: > "$LOG"
run_in "$SRC" "${ANS}" install.sh --move-to="$H/elsewhere"
check "3f --move-to into a private home: refused (exit 3)" bash -c '[[ $1 == 3 && ! -e "$2" ]] && grep -q "is not a place the service user can read either" "$3"' _ "$RC" "$H/elsewhere" "$LOG"

# 3g. local answer: no check, no move, runs where it is
new_home g
run_in "$SRC" "" install.sh --yes --exposure=local --admin-email=sam@example.com --no-demo
check "3g local from a home folder: no move, exit 0" bash -c '[[ $1 == 0 && ! -e "$2" ]] && ! grep -q "has to move" "$3"' _ "$RC" "$DST" "$LOG"

# ---- 4. Nick's lab state ---------------------------------------------------------------
new_home n
cat > "$SRC/install.state.json" <<'EOF'
{
  "format": 1,
  "started": "2026-12-26 21:02 CST",
  "updated": "2026-12-26 21:40 CST",
  "last_step": "services",
  "answers": {
    "admin_email": "nick@example.com",
    "ai": "openrouter",
    "demo": "yes",
    "exposure": "ip",
    "ip": "203.0.113.10",
    "narration": "piper",
    "port_base": "8110",
    "profile": "server-ip",
    "skip_models": "0"
  },
  "steps": {
    "ai": "done",
    "deps": "done",
    "narration": "done",
    "services": "failed"
  },
  "step_notes": {
    "services": "the service user aivu cannot read /home/nick/aivu (a folder inside a home directory?); install PATH in /opt/aivu"
  },
  "versions": {}
}
EOF
chmod 600 "$SRC/install.state.json"
printf 'OPENROUTER_API_KEY=sk-test-not-real\nPIPER_VOICE=en_GB-cori-medium\n' > "$SRC/.env"; chmod 600 "$SRC/.env"
for d in media uploads lancedb voices models; do mkdir -p "$SRC/backend/$d"; echo "$d" > "$SRC/backend/$d/f"; done
AIVU_TEST_FOREIGN_DATA=1 run_in "$SRC" 'Plenty-of-tea-42\nPlenty-of-tea-42\ny\ny\n' install.sh
check "4 Nick's state: exit 0" test "$RC" = 0
check "4: answers kept (no question asked but the admin password)" bash -c '! grep -q "Question 1 of 5" "$1"' _ "$LOG"
check "4: data copied with sudo, then given to the user, in both folders" bash -c 'grep -q "sudo cp -a $2/backend/media/. $3/backend/media/" "$1" && grep -q "sudo chown -R -h .* $3/backend/media" "$1" && grep -q "sudo chown -R -h .* $2/backend/media" "$1"' _ "$SUDO_LOG" "$(readlink -f "$SRC")" "$DST"
check "4: deps runs again in $DST (absolute paths in the venv); ai and narration do not" bash -c 'grep -qx deps "$1/ran.log" && ! grep -qx ai "$1/ran.log" && ! grep -qx narration "$1/ran.log"' _ "$MOCK"
check "4: services, exposure, admin, demo and verify done in $DST" bash -c 'for s in services exposure admin demo verify; do grep -q "\"$s\": \"done\"" "$1/install.state.json" || exit 1; done' _ "$DST"
check "4: every data folder arrived" bash -c 'for d in media uploads lancedb voices models; do [[ -f "$1/backend/$d/f" ]] || exit 1; done' _ "$DST"
check "4: the old state is left as it was" grep -q '"services": "failed"' "$SRC/install.state.json"

# ---- 5. ./manage.sh exposure: local → ip from a home folder -----------------------------
new_home x
cat > "$SRC/install.state.json" <<'EOF'
{
  "format": 1,
  "started": "2026-12-26 20:00 CST",
  "updated": "2026-12-26 20:30 CST",
  "last_step": "",
  "answers": {
    "admin_email": "sam@example.com",
    "ai": "none",
    "demo": "no",
    "exposure": "local",
    "narration": "piper",
    "port_base": "8110",
    "profile": "local",
    "skip_models": "0",
    "start_at_login": "no"
  },
  "steps": {
    "admin": "done",
    "ai": "done",
    "deps": "done",
    "narration": "done",
    "services": "done",
    "verify": "done"
  },
  "versions": {}
}
EOF
chmod 600 "$SRC/install.state.json"
run_in "$SRC" '2\ny\ny\n' manage.sh exposure
check "5 manage.sh exposure → ip: offers the move and ends done (exit 0)" bash -c '[[ $1 == 0 ]] && grep -q "PATH has to move before a server install" "$2"' _ "$RC" "$LOG"
check "5: the new folder runs deps, services and exposure; admin stays done" bash -c 'grep -qx exposure "$1/ran.log" && grep -qx services "$1/ran.log" && ! grep -qx admin "$1/ran.log"' _ "$MOCK"
check "5: $DST is now a server-ip install" grep -q '"profile": "server-ip"' "$DST/install.state.json"
new_home y
cp "$WORK/x/home/sam/aivu/install.state.json" "$SRC/"
run_in "$SRC" '' manage.sh exposure --exposure=ip --yes
check "5 --yes: stops, prints ./manage.sh exposure … --move-to (not install.sh, which would update)" bash -c '[[ $1 == 3 ]] && grep -q "    ./manage.sh exposure --exposure=ip --yes --move-to=$3" "$2"' _ "$RC" "$LOG" "$DST"

# ---- 6. no retry for a location failure --------------------------------------------------
new_home nr
echo 'Plenty-of-tea-42' > "$WORK/pw"
MOCK_FAIL_ALWAYS="services:location:the service user aivu cannot read /x" \
  run_in "$SRC" '\n\n' install.sh --exposure=local --ai=none --admin-email=sam@example.com --admin-password-file="$WORK/pw" --no-demo --narration=piper
check "6 location failure: offers [s]kip or [a]bort only, default abort (exit 3)" bash -c '[[ $1 == 3 ]] && grep -qF "[s]kip this step, or [a]bort? [a]:" "$2" && ! grep -qF "[r]etry" "$2"' _ "$RC" "$LOG"
check "6: its Fix gives the move command, not sudo" bash -c 'grep -q "Fix:  Move PATH to /opt/aivu" "$1" && ! grep -q "Fix:.*sudo -v" "$1"' _ "$LOG"

# ---- 7. a program a step runs cannot eat the answers ---------------------------------
new_home eat; echo 'Plenty-of-tea-42' > "$WORK/pw"
MOCK_EAT_STDIN=deps MOCK_FAIL_ALWAYS="services:port:port 8110 is already in use" \
  run_in "$SRC" '\ns\n' install.sh --exposure=local --ai=none --admin-email=sam@example.com --admin-password-file="$WORK/pw" --no-demo --narration=piper
check "7 a step's program reads stdin: it gets nothing, and the later [s]kip answer still arrives" bash -c '[[ ! -s "$1/eaten.txt" ]] && grep -q "^! Skipped. It will be listed at the end" "$2" && ! grep -q "No more input" "$2"' _ "$MOCK" "$LOG"

echo
if (( failures )); then echo "installer location: $failures failure(s) of $count"; exit 1; fi
echo "installer location: all $count checks passed"
