#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH: follow the README and INSTALL guide literally in a fresh Incus VM (Phase 15).
#
#   scripts/incus-docs.sh ubuntu      Ubuntu 24.04 server, "This machine's IP address":
#                                     INSTALL.md block server-install, recorded with asciinema
#                                     into docs/media/install-ubuntu-2404.cast
#   scripts/incus-docs.sh arch        Arch, "Only this computer": INSTALL.md blocks git-pacman +
#                                     local-install (the README quick-start, same commands)
#   scripts/incus-docs.sh … --keep    keep the VM afterwards
#
# The guides' commands run exactly as written (scripts/doc_check.py block extracts the
# fenced block after each <!-- doc-run: NAME --> marker). The only stand-ins:
#   * the repository is private, so git in the VM rewrites https://github.com/antonizick/aivu.git
#     to a bare copy of this working tree (git's url.insteadOf; the command text is unchanged);
#   * the installer's questions are answered on stdin (it echoes each answer, so the
#     transcript reads like a conversation): Decide later for the AI (no hosted key here),
#     Piper, the demo course;
#   * on Arch, lingering is enabled for the user, standing in for a desktop login session.
# Then the commands the guides tell a stranger to run afterwards are run once each
# (list in DOC_COMMANDS below) and the result is checked: verify passes, the page and
# sign-in answer, the demo is installed; servers also get verify.sh --remote from this
# machine (as INSTALL.md "After installing" says). Logs: build/incus-docs/<scenario>/.
# Nothing on this machine changes except the VM (aivu-test-docs-<scenario>) and build/.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCEN="${1:-}"; KEEP=0
for a in "${@:2}"; do [[ "$a" == --keep ]] && KEEP=1; done
case "$SCEN" in
  ubuntu) IMAGE=images:ubuntu/noble/cloud ;;
  arch) IMAGE=images:archlinux/cloud ;;
  *) sed -n '2,26p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
NAME="aivu-test-docs-$SCEN"; OUT="$ROOT/build/incus-docs/$SCEN"
U=sam; EMAIL=sam@example.com; PW='Plenty-of-tea-42-docs'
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
say "══ docs: $SCEN ($(date '+%Y-%m-%d %H:%M %Z')) ══"
incus launch "$IMAGE" "$NAME" --vm -c limits.cpu=4 -c limits.memory=6GiB \
  -c security.secureboot=false -d root,size=30GiB </dev/null >"$OUT/launch.log" 2>&1
for _ in $(seq 1 120); do vm true >/dev/null 2>&1 && break; sleep 2; done
vm cloud-init status --wait >/dev/null 2>&1 || true
for _ in $(seq 1 60); do vm sh -c 'getent hosts github.com >/dev/null' && break; sleep 2; done
IP="$(vm sh -c "ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p'")"
say "VM $NAME at $IP"

# A stranger's machine: one user with sudo, sshd on the server (a real server has it), git
# rewriting the public URL to a bare copy of this tree. git itself is NOT preinstalled by us:
# the guide's own block installs it.
tarball="$(mktemp)"
(cd "$ROOT" && git ls-files -co --exclude-standard -z | tar --null -T - -czf "$tarball")
incus file push "$tarball" "$NAME/tmp/aivu.tgz" >/dev/null; rm -f "$tarball"
if [[ "$SCEN" == ubuntu ]]; then
  PREP="DEBIAN_FRONTEND=noninteractive apt-get -qq update && DEBIAN_FRONTEND=noninteractive apt-get -qq install -y openssh-server git asciinema >/dev/null
        systemctl enable --now ssh.socket 2>/dev/null || systemctl enable --now ssh"
else
  PREP="pacman -Sy --noconfirm --needed git >/dev/null && loginctl enable-linger $U"
fi
vm bash -eu -c "
  useradd -m -s /bin/bash $U
  echo '$U ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-$U; chmod 0440 /etc/sudoers.d/90-$U
  $PREP
  mkdir -p /srv/seed && tar -xzf /tmp/aivu.tgz -C /srv/seed
  cd /srv/seed && git init -q && git add -A && git -c user.email=t@t -c user.name=t commit -qm tree
  git clone -q --bare /srv/seed /srv/aivu.git && chmod -R a+rX /srv/aivu.git
  git config --system url./srv/aivu.git.insteadOf https://github.com/antonizick/aivu.git
  git config --system --add safe.directory '*'
" >"$OUT/prep.log" 2>&1
[[ "$SCEN" == ubuntu ]] && vm sh -c 'apt-get -qq remove -y git >/dev/null 2>&1 || true'  # the guide installs it
UID_G="$(vm id -u $U)"
for _ in $(seq 1 30); do vm test -S "/run/user/$UID_G/bus" 2>/dev/null && break; [[ "$SCEN" == arch ]] || break; sleep 1; done
as_user() {  # cwd cmd...: as the user, in a login-like environment
  local cwd="$1"; shift
  incus exec "$NAME" --user "$UID_G" --group "$UID_G" --cwd "$cwd" \
    --env HOME=/home/$U --env USER=$U --env LOGNAME=$U --env XDG_RUNTIME_DIR=/run/user/$UID_G \
    --env PATH=/home/$U/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin -- "$@"
}

# The guide's blocks, verbatim, and the answers.
if [[ "$SCEN" == ubuntu ]]; then
  BLOCKS=(server-install); APP=/opt/aivu; ORIGIN="https://$IP"
  ANSWERS=$'2\n5\n'"$EMAIL"$'\n'"$PW"$'\n'"$PW"$'\n1\n1\n\n'
else
  # On Ubuntu the git step is part of server-install; on Arch it is the pacman block.
  BLOCKS=(git-pacman local-install); APP=/home/$U/aivu; ORIGIN="http://localhost:8111"
  ANSWERS=$'3\n5\n'"$EMAIL"$'\n'"$PW"$'\n'"$PW"$'\n1\n1\n\ny\n'
fi
: > "$OUT/doc-run.sh"
for b in "${BLOCKS[@]}"; do
  { echo "# ── INSTALL.md block $b"; python3 "$ROOT/scripts/doc_check.py" block docs/guides/INSTALL.md "$b"; } >> "$OUT/doc-run.sh"
done
# The README's quick-start must be the same commands as INSTALL.md's local block.
check "README quick-start = INSTALL.md local-install" \
  diff <(python3 "$ROOT/scripts/doc_check.py" block README.md quickstart) \
       <(python3 "$ROOT/scripts/doc_check.py" block docs/guides/INSTALL.md local-install)
incus file push "$OUT/doc-run.sh" "$NAME/home/$U/doc-run.sh" >/dev/null
printf '%s' "$ANSWERS" | vm sh -c "cat > /home/$U/answers.txt"
vm chown "$U:$U" /home/$U/doc-run.sh /home/$U/answers.txt

say "install, as written in the guide:"; sed 's/^/    /' "$OUT/doc-run.sh" | tee -a "$OUT/result.txt"
t0=$SECONDS; rc=0
if [[ "$SCEN" == ubuntu ]]; then
  # asciinema records the terminal session; the cast is the guide's install as a stranger sees it.
  incus exec "$NAME" --force-interactive --user "$UID_G" --group "$UID_G" --cwd /home/$U \
    --env HOME=/home/$U --env USER=$U --env TERM=xterm-256color --env PATH=/home/$U/.local/bin:/usr/local/bin:/usr/bin:/bin \
    -- asciinema rec --overwrite -q --cols 110 --rows 32 --idle-time-limit 2 \
       --title "PATH: install on a fresh Ubuntu 24.04 server (INSTALL.md, This machine's IP address)" \
       -c "bash -c 'bash ~/doc-run.sh < ~/answers.txt; rc=\$?; echo; echo \"install.sh exit: \$rc\"'" /home/$U/install.cast \
    </dev/null >"$OUT/install.log" 2>&1 || rc=$?
  incus file pull "$NAME/home/$U/install.cast" "$OUT/install.cast" >/dev/null 2>&1 || true
  grep -q 'install.sh exit: 0' "$OUT/install.cast" 2>/dev/null || rc=1
else
  as_user /home/$U bash -c 'bash ~/doc-run.sh < ~/answers.txt' >"$OUT/install.log" 2>&1 || rc=$?
fi
say "  install exit $rc ($(( SECONDS - t0 )) s)"
(( rc == 0 )) || { tail -40 "$OUT/install.log" "$OUT/install.cast" 2>/dev/null | tail -60; fails=$((fails + 1)); }

# The commands the guides tell a stranger to run after installing, once each.
DOC_COMMANDS=(
  "./manage.sh help"
  "./manage.sh health"
  "./verify.sh --list"
  "./verify.sh --json"
  "./preflight.sh"
  "./deps.sh plan"
  "./deps.sh check"
  "./manage.sh demo status"
  "./manage.sh invite create"
  "./manage.sh invite list"
  "./manage.sh user list"
  "./manage.sh backup"
  "./manage.sh backup list"
  "./manage.sh backup schedule show"
  "./manage.sh update --dry-run"
  "./deploy.sh health"
  "./deploy.sh build"
  "cd backend && .venv/bin/python -m app.schema_check"
  "bash install.sh --help"
  "bash install.sh --dry-run"
)
say "commands from the guides:"
for c in "${DOC_COMMANDS[@]}"; do
  rc=0; as_user "$APP" bash -c "$c" </dev/null >"$OUT/cmd-$(echo "$c" | tr -c 'a-z0-9' '_' | cut -c1-60).log" 2>&1 || rc=$?
  if (( rc == 0 )); then say "  ok    $c"; else say "  FAIL  $c (exit $rc)"; fails=$((fails + 1)); fi
done

check "PATH answers at $ORIGIN" vm curl -fsk -o /dev/null "$ORIGIN/"
check "sign-in with the installer's answers works" vm sh -c \
  "curl -fsk -X POST -H 'Origin: $ORIGIN' --data-urlencode 'username=$EMAIL' \
   --data-urlencode 'password=$PW' $ORIGIN/api/auth/login | grep -q '\"access_token\":\"'"
check "the demo course is installed" sh -c "grep -q 'installed' '$OUT'/cmd-__manage_sh_demo_status*.log"
check "verify: no failed check" sh -c "grep -qE '0 failed' '$OUT'/cmd-__manage_sh_health*.log"
if [[ "$SCEN" == ubuntu ]]; then
  check "verify.sh --remote from another machine (this host)" "$ROOT/verify.sh" --remote "https://$IP"
  check "the cast holds no password" sh -c "! grep -q '$PW' '$OUT/install.cast'"
  if (( fails == 0 )); then
    mkdir -p "$ROOT/docs/media" && cp "$OUT/install.cast" "$ROOT/docs/media/install-ubuntu-2404.cast"
    say "  cast → docs/media/install-ubuntu-2404.cast ($(du -h "$OUT/install.cast" | cut -f1))"
  fi
fi
vm cat "$APP/install.state.json" > "$OUT/install.state.json" 2>/dev/null || true
say "══ $SCEN: $( (( fails == 0 )) && echo PASS || echo "FAIL ($fails)") ══"
exit $(( fails > 0 ))
