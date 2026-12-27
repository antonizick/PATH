#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH: services and exposure in throwaway Incus VMs (Phase 09, ADR-0007).
#
#   scripts/incus-services.sh ip       server-ip: system units, Caddy internal CA, ufw
#   scripts/incus-services.sh domain   server-domain against a Pebble ACME CA in the
#                                      VM, then ./manage.sh exposure domain → ip → domain
#   scripts/incus-services.sh local    local: the user unit, --start-at-login
#   scripts/incus-services.sh ... --keep   keep the VM afterwards
#   scripts/incus-services.sh ip --drills  also break and restore the server-only causes
#                                      verify checks 10/16/17/20 must catch (Phase 10)
#   scripts/incus-services.sh ... --demo   install --with-demo (Phase 11): the course is on
#                                      the Learn screen, its deck plays (Chromium, offline)
#                                      and through the media hand-off; remove is clean
#
# Each scenario: Ubuntu 24.04 VM aivu-test-svc-<scenario>, an installing user
# with sudo (pathadmin; the service user `aivu` is the installer's), this tree
# copied in, `bash install.sh --yes … --steps=deps,services,[exposure,]admin`,
# then checks: units active, HTTPS (or loopback HTTP on local) answers, sign-in
# through the one origin, /docs 404 on servers, a narrated deck opened through
# the real hand-off (open token → cookie → Range request on its audio), a
# reboot and the same checks again, and an off-instance scan of all TCP ports
# from this machine (servers: exactly 22, 80, 443; local: exactly 22).
# Phase 10: ./verify.sh (the 20-check suite) runs in the VM after each suite, and
# for servers `verify.sh --remote` runs from a second instance (aivu-test-svc-<scenario>-probe).
# Logs and results go to build/incus-services/<scenario>/ (git-ignored).
# Nothing on this machine changes except the VM this script creates.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCEN="${1:-}"; KEEP=0; DRILLS=0; DEMO=0
for a in "${@:2}"; do case "$a" in --keep) KEEP=1 ;; --drills) DRILLS=1 ;; --demo) DEMO=1 ;; esac; done
case "$SCEN" in ip|domain|local) ;; *) sed -n '2,29p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2 ;; esac

NAME="aivu-test-svc-$SCEN"; OUT="$ROOT/build/incus-services/$SCEN"
U=pathadmin; EMAIL=owner@example.com; PW='Plenty-of-tea-42-svc'
DOMAIN=path.example.net
if [[ "$SCEN" == local ]]; then APP=/home/$U/aivu; else APP=/opt/aivu; fi
mkdir -p "$OUT"; : > "$OUT/result.txt"
fails=0
say() { printf '%s\n' "$*" | tee -a "$OUT/result.txt"; }
check() {  # description command...
  if "${@:2}" >>"$OUT/checks.log" 2>&1; then say "  ok    $1"; else say "  FAIL  $1"; fails=$((fails + 1)); fi
}
vm() { incus exec "$NAME" -- "$@"; }
vm_user() {  # as the installing user, with a user-manager runtime dir (local scenario)
  incus exec "$NAME" --user "$UID_G" --group "$UID_G" --cwd "$APP" \
    --env HOME=/home/$U --env USER=$U --env XDG_RUNTIME_DIR=/run/user/$UID_G "${EXTRA_ENV[@]}" -- "$@"
}
EXTRA_ENV=()
PROBE="$NAME-probe"
cleanup() { (( KEEP )) || incus delete --force "$NAME" "$PROBE" >/dev/null 2>&1 || true; }
trap cleanup EXIT

if incus info "$NAME" >/dev/null 2>&1; then echo "$NAME exists; delete it first"; exit 2; fi
say "══ $SCEN ($(date '+%Y-%m-%d %H:%M %Z')) ══"
incus launch images:ubuntu/noble/cloud "$NAME" --vm -c limits.cpu=4 -c limits.memory="${AIVU_SVC_MEM:-5GiB}" \
  -c security.secureboot=false -d root,size=30GiB </dev/null >"$OUT/launch.log" 2>&1
wait_vm() {
  for _ in $(seq 1 120); do vm true >/dev/null 2>&1 && break; sleep 2; done
  vm cloud-init status --wait >/dev/null 2>&1 || true
  for _ in $(seq 1 60); do vm sh -c 'getent hosts github.com >/dev/null' && return 0; sleep 2; done
  return 1
}
wait_vm || { say "VM has no network"; exit 1; }
IP="$(vm sh -c "ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p'")"
say "VM $NAME at $IP"

vm bash -eu -c "
  useradd -m -s /bin/bash $U
  echo '$U ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-$U; chmod 0440 /etc/sudoers.d/90-$U
  echo '$IP $DOMAIN' >> /etc/hosts
  mkdir -p $APP && chown $U:$U $APP
  # A real server has sshd; the images: cloud VMs do not. With it, the port scan
  # also proves the firewall step keeps SSH reachable.
  DEBIAN_FRONTEND=noninteractive apt-get -qq update
  DEBIAN_FRONTEND=noninteractive apt-get -qq install -y openssh-server
  systemctl enable --now ssh.socket 2>/dev/null || systemctl enable --now ssh
  $( [[ $SCEN == local ]] && echo "loginctl enable-linger $U" )
" >"$OUT/prep.log" 2>&1
UID_G="$(vm id -u $U)"
tarball="$(mktemp)"
(cd "$ROOT" && git ls-files -co --exclude-standard -z | tar --null -T - -czf "$tarball")
incus file push "$tarball" "$NAME/tmp/aivu.tgz" >/dev/null; rm -f "$tarball"
vm bash -eu -c "tar -xzf /tmp/aivu.tgz -C $APP && chown -R $U:$U $APP && printf '%s\n' '$PW' > /home/$U/pw && chown $U /home/$U/pw && chmod 600 /home/$U/pw"
for _ in $(seq 1 30); do vm test -S "/run/user/$UID_G/bus" 2>/dev/null && break; [[ $SCEN == local ]] || break; sleep 1; done

DEMO_FLAG=--no-demo; (( DEMO )) && DEMO_FLAG=--with-demo
COMMON=(--yes --ai=none --narration=piper "$DEMO_FLAG" "--admin-email=$EMAIL" "--admin-password-file=/home/$U/pw")
say "install 1/2: deps"
t0=$SECONDS
case "$SCEN" in
  ip) EXPO=--exposure=ip ;;
  domain) EXPO="--exposure=domain:$DOMAIN" ;;
  local) EXPO=--exposure=local ;;
esac
rc=0; vm_user bash install.sh "${COMMON[@]}" "$EXPO" --steps=deps >"$OUT/install-deps.log" 2>&1 || rc=$?
say "  exit $rc ($(( SECONDS - t0 )) s)"; (( rc == 0 )) || { tail -30 "$OUT/install-deps.log"; exit 1; }

# A test ACME CA (Pebble) with a DNS stub that answers every name with the VM's address.
pebble_up() {
  vm bash -eu -c "
    cat > /root/pebble.json <<'JSON'
{\"pebble\": {\"listenAddress\": \"0.0.0.0:14000\", \"managementListenAddress\": \"0.0.0.0:15000\",
 \"certificate\": \"/test/certs/localhost/cert.pem\", \"privateKey\": \"/test/certs/localhost/key.pem\",
 \"httpPort\": 80, \"tlsPort\": 443, \"ocspResponderURL\": \"\", \"externalAccountBindingRequired\": false}}
JSON
    docker network create pebblenet >/dev/null
    docker run -d --name challtestsrv --network pebblenet ghcr.io/letsencrypt/pebble-challtestsrv:latest \
      -defaultIPv6 '' -defaultIPv4 $IP >/dev/null
    docker run -d --name pebble --network pebblenet -p 127.0.0.1:14000:14000 -p 127.0.0.1:15000:15000 \
      -e PEBBLE_VA_NOSLEEP=1 -e PEBBLE_WFE_NONCEREJECT=0 -v /root/pebble.json:/pebble.json:ro \
      ghcr.io/letsencrypt/pebble:latest -config /pebble.json -dnsserver challtestsrv:8053 >/dev/null
    mkdir -p /etc/aivu-test
    docker cp pebble:/test/certs/pebble.minica.pem /etc/aivu-test/pebble.minica.pem
    chmod 0644 /etc/aivu-test/pebble.minica.pem
    for _ in \$(seq 1 30); do curl -sk https://127.0.0.1:14000/dir >/dev/null && break; sleep 1; done
    curl -sk https://127.0.0.1:14000/dir >/dev/null
  " >"$OUT/pebble.log" 2>&1
}
if [[ "$SCEN" == domain ]]; then
  pebble_up || { say "Pebble did not start (see pebble.log)"; exit 1; }
  EXTRA_ENV=(--env AIVU_ACME_CA=https://localhost:14000/dir --env AIVU_ACME_CA_ROOT=/etc/aivu-test/pebble.minica.pem)
  say "  Pebble ACME CA running in the VM"
fi

STEPS=services,admin; [[ "$SCEN" == local ]] || STEPS=services,exposure,admin
(( DEMO )) && STEPS+=,demo
LOGIN_FLAG=(); [[ "$SCEN" == local ]] && LOGIN_FLAG=(--start-at-login)
say "install 2/2: $STEPS"
t0=$SECONDS
rc=0; vm_user bash install.sh "${COMMON[@]}" "$EXPO" "${LOGIN_FLAG[@]}" --steps="$STEPS" >"$OUT/install-services.log" 2>&1 || rc=$?
say "  exit $rc ($(( SECONDS - t0 )) s)"; (( rc == 0 )) || { tail -40 "$OUT/install-services.log"; fails=$((fails + 1)); }
vm cat "$APP/install.state.json" > "$OUT/install.state.json" 2>/dev/null || true

# ---- checks ------------------------------------------------------------------------
host_of() { case "$1" in domain) echo "$DOMAIN" ;; ip) echo "$IP" ;; local) echo localhost ;; esac; }
base_of() { case "$1" in local) echo "http://127.0.0.1:8111" ;; *) echo "https://$(host_of "$1")" ;; esac; }
# curl from this machine (servers) or inside the VM (local is loopback-only).
c() {  # mode curl-args...
  if [[ "$1" == local ]]; then vm curl -s "${@:2}"
  else curl -s -k --resolve "$DOMAIN:443:$IP" --resolve "$DOMAIN:80:$IP" "${@:2}"; fi
}

deck_setup() {  # a narrated deck owned by the admin; prints "<curriculum id>"
  vm_user bash -c "cd backend && AIVU_ENV_FILE=$APP/.env .venv/bin/python - <<'PY'
from sqlmodel import Session, select
from app.database import engine
from app.models import Curriculum, User
with Session(engine) as s:
    u = s.exec(select(User).where(User.email == '$EMAIL')).one()
    c = s.exec(select(Curriculum).where(Curriculum.title == 'Deck test')).first()
    if c is None:
        c = Curriculum(owner_id=u.id, title='Deck test'); s.add(c); s.commit(); s.refresh(c)
    print(c.id)
PY" | tail -1
}
mint() { vm_user bash -c "cd backend && AIVU_ENV_FILE=$APP/.env .venv/bin/python -c \"
from sqlmodel import Session, select
from app.database import engine
from app.models import User
from app.media_auth import mint_open_token
with Session(engine) as s:
    print(mint_open_token(s.exec(select(User).where(User.email == '$EMAIL')).one().id))\"" | tail -1; }

deck_check() {  # mode label
  local m="$1" base jar loc code cid tok
  base="$(base_of "$m")"; jar="$(mktemp)"
  cid="$(deck_setup)"
  vm bash -c "d=$APP/backend/media/decks/$cid/1-demo; mkdir -p \$d; echo '<html>deck</html>' > \$d/index.html; head -c 50000 /dev/urandom > \$d/audio.mp3; chown -R \$(stat -c %U $APP/backend/media) $APP/backend/media/decks"
  if [[ "$m" != local ]]; then
    code="$(c "$m" -o /dev/null -w '%{http_code}' "$base/media/decks/$cid/1-demo/audio.mp3")"
    check "[$2] deck audio without the cookie is refused (401)" test "$code" = 401
  fi
  tok="$(mint)"
  if [[ "$m" == local ]]; then
    loc="$(vm curl -s -o /dev/null -c /tmp/jar -w '%{http_code} %{redirect_url}' "$base/api/media/open?t=$tok&p=decks/$cid/1-demo/index.html")"
    code="$(vm curl -s -b /tmp/jar -H 'Range: bytes=0-999' -o /dev/null -w '%{http_code} %{size_download}' "$base/media/decks/$cid/1-demo/audio.mp3")"
  else
    loc="$(c "$m" -o /dev/null -c "$jar" -w '%{http_code} %{redirect_url}' "$base/api/media/open?t=$tok&p=decks/$cid/1-demo/index.html")"
    check "[$2] the hand-off sets a Secure cookie" grep -qE '^#HttpOnly_[^	]*	FALSE	/media/?	TRUE' "$jar"
    code="$(c "$m" -b "$jar" -H 'Range: bytes=0-999' -o /dev/null -w '%{http_code} %{size_download}' "$base/media/decks/$cid/1-demo/audio.mp3")"
  fi
  check "[$2] deck hand-off redirects to the deck on this origin" bash -c '[[ $0 == "302 "*"/media/decks/"*"/1-demo/index.html" ]]' "$loc"
  check "[$2] deck audio plays (Range → 206, 1000 bytes)" test "$code" = "206 1000"
  rm -f "$jar"
}

# ---- Phase 11: the demo course --------------------------------------------------------
as_owner() {  # run in the VM as the user who owns PATH's data (aivu on servers)
  local o; o="$(vm stat -c %U "$APP/backend/media")"
  vm runuser -u "$o" -- env AIVU_ENV_FILE=/dev/null HOME="$(vm getent passwd "$o" | cut -d: -f6)" "$@"
}
demo_check() {  # mode label
  local m="$1" l="$2" base tok tok2 cid url jar code loc out
  base="$(base_of "$m")"; jar="$(mktemp)"
  tok="$(c "$m" -X POST -d "username=$EMAIL&password=$PW" "$base/api/auth/login" | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')"
  out="$(c "$m" -H "Authorization: Bearer $tok" "$base/api/curricula")"
  check "[$l] the demo course is the admin's curriculum" bash -c '[[ $0 == *"How Memory Works"* ]]' "$out"
  cid="$(printf '%s' "$out" | python3 -c 'import json,sys; print(next(c["id"] for c in json.load(sys.stdin) if c["title"].startswith("How Memory Works")))' 2>/dev/null || true)"
  out="$(c "$m" -H "Authorization: Bearer $tok" "$base/api/learn/$cid")"
  check "[$l] Learn shows its 3 lessons, compiled" bash -c '[[ $(grep -o "\"status\":\"ready\"" <<<"$0" | wc -l) -ge 3 ]]' "$out"
  url="$(c "$m" -H "Authorization: Bearer $tok" "$base/api/learn/$cid/media" | python3 -c 'import json,sys; print(next(a["url"] for a in json.load(sys.stdin)["assets"] if a["kind"]=="slides" and a["url"]))' 2>/dev/null || true)"
  check "[$l] lesson 1 has a ready narrated deck ($url)" bash -c '[[ $0 == /media/decks/*/index.html ]]' "$url"
  out="$(as_owner bash -c "cd $APP/backend && PLAYWRIGHT_BROWSERS_PATH=0 .venv/bin/python -c 'import json,sys; from pathlib import Path; from app.verify.deck import play; r=play(Path(sys.argv[1]), seconds=4); print(json.dumps({\"slides\": r[\"slides\"], \"failed\": r[\"failed\"], \"audio\": r[\"audio\"]}))' $APP/backend${url}" 2>"$OUT/demo-play.err" | tail -1)"
  printf '%s\n' "$out" > "$OUT/demo-play-$(slug "$l").json"
  check "[$l] the demo deck plays in Chromium with the network off (7 slides, 0 failed requests, audio moving)" \
    python3 -c 'import json,sys; r=json.loads(sys.argv[1]); assert r["slides"]==7 and not r["failed"] and r["audio"] and r["audio"]["time"]>0' "$out"
  tok2="$(mint)"
  if [[ "$m" == local ]]; then
    loc="$(vm curl -s -o /dev/null -c /tmp/jar -w '%{http_code} %{redirect_url}' "$base/api/media/open?t=$tok2&p=${url#/media/}")"
    code="$(vm curl -s -b /tmp/jar -H 'Range: bytes=0-999' -o /dev/null -w '%{http_code} %{size_download}' "$base${url%index.html}audio/slide.02.mp3")"
  else
    loc="$(c "$m" -o /dev/null -c "$jar" -w '%{http_code} %{redirect_url}' "$base/api/media/open?t=$tok2&p=${url#/media/}")"
    code="$(c "$m" -b "$jar" -H 'Range: bytes=0-999' -o /dev/null -w '%{http_code} %{size_download}' "$base${url%index.html}audio/slide.02.mp3")"
  fi
  check "[$l] the demo deck opens through the hand-off" bash -c '[[ $0 == "302 "*"$1" ]]' "$loc" "$url"
  check "[$l] its narration streams (Range → 206, 1000 bytes)" test "$code" = "206 1000"
  rm -f "$jar"
  DEMO_DECK="$APP/backend${url%/index.html}"
}
demo_remove_check() {
  local rc=0 base tok out
  base="$(base_of "$SCEN")"
  vm_user bash manage.sh demo remove >"$OUT/demo-remove.log" 2>&1 || rc=$?
  check "./manage.sh demo remove exits 0" test "$rc" = 0
  tok="$(c "$SCEN" -X POST -d "username=$EMAIL&password=$PW" "$base/api/auth/login" | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')"
  out="$(c "$SCEN" -H "Authorization: Bearer $tok" "$base/api/curricula")"
  check "remove: the demo curriculum is gone (other courses stay)" bash -c '[[ $0 == "["* && $0 != *"How Memory Works"* ]]' "$out"
  check "remove: the deck's files are gone" bash -c '! incus exec '"$NAME"' -- test -e '"$DEMO_DECK"
  out="$(vm_user bash -c "cd backend && AIVU_ENV_FILE=$APP/.env .venv/bin/python -c \"
from sqlmodel import Session, select
from app.database import engine
from app.models import Assessment, Lesson, LessonAsset, ReviewCard, Source
with Session(engine) as s:
    print(sum(len(s.exec(select(t)).all()) for t in (Lesson, LessonAsset, Source, Assessment, ReviewCard)))\"" | tail -1)"
  check "remove: no rows left in any demo table ($out)" test "$out" = 0
  rc=0; vm_user bash manage.sh demo install >"$OUT/demo-reinstall.log" 2>&1 || rc=$?
  check "./manage.sh demo install again exits 0 (and says the sources wait for an AI model)" bash -c '[[ $0 == 0 ]] && grep -q "not embedded yet" '"$OUT/demo-reinstall.log" "$rc"
  rc=0; vm_user bash manage.sh demo install >"$OUT/demo-reinstall2.log" 2>&1 || rc=$?
  check "a second demo install changes nothing" bash -c '[[ $0 == 0 ]] && grep -q "already there" '"$OUT/demo-reinstall2.log" "$rc"
}

# ---- Phase 10: the verification suite on the instance, and off-box from a probe ----------
slug() { local s="${1// /-}"; printf '%s' "${s//[^A-Za-z0-9-]/}"; }
verify_in() {  # label [verify args...] ; as the installing user with all its groups (docker)
  vm su - "$U" -c "cd $APP && AIVU_VERIFY_ADMIN_PASSWORD=\"\$(cat ~/pw)\" bash verify.sh ${*:2}" >"$OUT/verify-$(slug "$1").txt" 2>&1
}
probe_up() {
  # A small VM, like the others: unprivileged containers need a subuid/subgid map this
  # host may not have, and setting one up is a machine-wide change.
  incus launch images:ubuntu/noble/cloud "$PROBE" --vm -c limits.cpu=2 -c limits.memory=2GiB \
    -c security.secureboot=false </dev/null >"$OUT/probe.log" 2>&1 || return 1
  for _ in $(seq 1 120); do incus exec "$PROBE" -- getent hosts archive.ubuntu.com >/dev/null 2>&1 && break; sleep 2; done
  incus exec "$PROBE" -- sh -c "echo '$IP $DOMAIN' >> /etc/hosts; command -v curl >/dev/null || (apt-get -qq update && apt-get -qq install -y curl)" >>"$OUT/probe.log" 2>&1
  incus file push "$ROOT/verify.sh" "$PROBE/root/verify.sh" >/dev/null
}
verify_remote() {  # mode label
  incus exec "$PROBE" -- bash /root/verify.sh --remote "https://$(host_of "$1")" >"$OUT/remote-$(slug "$2").txt" 2>&1
}

suite() {  # mode label
  local m="$1" l="$2" base out
  base="$(base_of "$m")"
  if [[ "$m" == local ]]; then
    check "[$l] user unit active" vm_user systemctl --user is-active aivu.service
    check "[$l] user unit enabled (--start-at-login)" vm_user systemctl --user is-enabled aivu.service
  else
    check "[$l] system units active" vm systemctl is-active aivu-db aivu-backend aivu-frontend caddy
    check "[$l] backend runs as the service user aivu" bash -c '[[ $(incus exec '"$NAME"' -- ps -o user= -C python | sort -u) == aivu ]]'
  fi
  out="$(c "$m" -o /dev/null -w '%{http_code}' "$base/")"
  check "[$l] the app page answers ($base)" test "$out" = 200
  out="$(c "$m" -X POST -d "username=$EMAIL&password=$PW" "$base/api/auth/login")"
  check "[$l] sign-in through the one origin returns a token" bash -c '[[ $0 == *access_token* ]]' "$out"
  if [[ "$m" == local ]]; then
    check "[$l] API docs available on local (/docs 200 on the backend)" bash -c '[[ $(incus exec '"$NAME"' -- curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8110/docs) == 200 ]]'
  else
    check "[$l] /docs is 404" test "$(c "$m" -o /dev/null -w '%{http_code}' "$base/docs")" = 404
    check "[$l] /openapi.json is 404" test "$(c "$m" -o /dev/null -w '%{http_code}' "$base/openapi.json")" = 404
    check "[$l] http:// redirects to https://" bash -c '[[ $0 == 30[18]" https://"* ]]' \
      "$(c "$m" -o /dev/null -w '%{http_code} %{redirect_url}' "http://$(host_of "$m")/")"
    check "[$l] HSTS on API responses over HTTPS" bash -c '[[ $0 == *strict-transport-security* ]]' "$(c "$m" -D - -o /dev/null "$base/api/ping" | tr 'A-Z' 'a-z')"
    if [[ "$m" == domain ]]; then
      check "[$l] the certificate comes from the ACME CA (Pebble)" bash -c 'echo | openssl s_client -connect '"$IP"':443 -servername '"$DOMAIN"' 2>/dev/null | openssl x509 -noout -issuer | grep -qi pebble'
    else
      check "[$l] the certificate is Caddy's own (internal CA) for the IP" bash -c 'echo | openssl s_client -connect '"$IP"':443 2>/dev/null | openssl x509 -noout -issuer -ext subjectAltName | grep -qi "caddy local authority" '
    fi
  fi
  deck_check "$m" "$l"
  check "[$l] ./verify.sh on the instance: no check fails" verify_in "$l"
  sed -n 's/^\([0-9]* passed.*\)/  verify: \1/p' "$OUT/verify-$(slug "$l").txt" | tee -a "$OUT/result.txt" >/dev/null || true
  if [[ "$m" != local ]]; then
    check "[$l] ./verify.sh --remote from a second instance: no check fails" verify_remote "$m" "$l"
  fi
}

port_scan() {  # expected open ports, space-separated
  local open
  open="$(seq 1 65535 | xargs -P 512 -I{} bash -c 'timeout 1 bash -c "</dev/tcp/'"$IP"'/{}" 2>/dev/null && echo {} || true' | sort -n | tr '\n' ' ' | sed 's/ $//')"
  say "  open TCP ports seen from this machine: ${open:-none}"
  check "off-instance scan: only $1 open" test "$open" = "$1"
}

# ---- Phase 10 failure drills: break the real cause, the check must fail with its fix,
# restore, the check must pass again. Outputs in drill-*.txt.
drill() {  # name check-number restore-cmd break-cmd  (commands run in the VM as root)
  local name="$1" n="$2" fixcmd="$3" breakcmd="$4"
  vm bash -c "$breakcmd" >>"$OUT/drills.log" 2>&1
  verify_in "drill $name broken" "--only=$n" || true
  cp "$OUT/verify-drill-$name-broken.txt" "$OUT/drill-$name.txt"
  check "drill $name: check $n fails" grep -q "✗ *$n " "$OUT/drill-$name.txt"
  check "drill $name: the failure prints a fix" grep -q "fix:" "$OUT/drill-$name.txt"
  if [[ "$name" == db-public ]]; then
    verify_remote "$SCEN" "drill $name broken" || true
    cp "$OUT/remote-drill-$name-broken.txt" "$OUT/drill-$name-remote.txt"
    check "drill $name: --remote check $n fails too" grep -q "✗ $n " "$OUT/drill-$name-remote.txt"
  elif [[ "$n" == 16 || "$n" == 20 ]]; then
    # ufw off or API docs on: the services still bind loopback and Caddy forwards only /api
    # and /media, so nothing new is visible from outside; only the on-box check sees it.
    verify_remote "$SCEN" "drill $name broken" || true
    cp "$OUT/remote-drill-$name-broken.txt" "$OUT/drill-$name-remote.txt"
    check "drill $name: --remote still passes (loopback binds, Caddy routes)" grep -q "✓ $n " "$OUT/drill-$name-remote.txt"
  fi
  vm bash -c "$fixcmd" >>"$OUT/drills.log" 2>&1
  check "drill $name: check $n passes after the fix" verify_in "drill $name fixed" "--only=$n"
  grep -E '^\s+[✓✗] ' "$OUT/drill-$name.txt" "$OUT/verify-drill-$name-fixed.txt" | sed 's/^/    /' | tee -a "$OUT/result.txt" >/dev/null
}
drills() {
  say "failure drills"
  local env="$APP/.env" compose="$APP/docker-compose.yml"
  local up="systemctl restart aivu-backend && for i in \$(seq 60); do curl -sf -m 2 -o /dev/null http://127.0.0.1:8110/api/ping && break; sleep 1; done"
  drill db-public 16 \
    "sed -i 's#\"0.0.0.0:\${DB_PORT#\"127.0.0.1:\${DB_PORT#' $compose && systemctl restart aivu-db" \
    "sed -i 's#\"127.0.0.1:\${DB_PORT#\"0.0.0.0:\${DB_PORT#' $compose && systemctl restart aivu-db && sleep 3"
  drill firewall-off 16 "ufw --force enable" "ufw --force disable"
  drill api-docs 20 \
    "sed -i 's/^ENABLE_API_DOCS=.*/ENABLE_API_DOCS=false/' $env && $up" \
    "sed -i 's/^ENABLE_API_DOCS=.*/ENABLE_API_DOCS=true/' $env && $up"
  drill cookie 17 \
    "sed -i 's/^MEDIA_COOKIE_SECURE=.*/MEDIA_COOKIE_SECURE=true/' $env && $up" \
    "sed -i 's/^MEDIA_COOKIE_SECURE=.*/MEDIA_COOKIE_SECURE=false/' $env && $up"
  drill disk 10 \
    "rm -f /var/tmp/aivu-fill" \
    "fallocate -l \$(( \$(df --output=avail -B1 $APP | tail -1) - 1024*1024*1024 )) /var/tmp/aivu-fill"
}

reboot_vm() {
  say "rebooting"
  incus restart "$NAME" >/dev/null
  wait_vm || { say "VM did not come back"; fails=$((fails + 1)); return; }
  for _ in $(seq 1 90); do
    # The frontend answers before the backend has migrated and started, so wait on
    # the API through the one origin, not the page.
    if [[ "$SCEN" == local ]]; then vm curl -sf -m 2 -o /dev/null http://127.0.0.1:8111/api/ping && break
    else curl -sfk -m 2 -o /dev/null --resolve "$DOMAIN:443:$IP" "$(base_of "$SCEN")/api/ping" && break; fi
    sleep 2
  done
}

if (( fails == 0 )) && [[ "$SCEN" != local ]]; then
  probe_up || { say "probe instance did not start (see probe.log)"; fails=$((fails + 1)); }
fi
if (( fails == 0 )); then
  suite "$SCEN" "$SCEN"
  (( DEMO )) && demo_check "$SCEN" "demo"
  if [[ "$SCEN" == domain ]]; then
    say "exposure: domain → ip (./manage.sh exposure)"
    rc=0; vm_user bash manage.sh exposure --exposure=ip --yes >"$OUT/exposure-to-ip.log" 2>&1 || rc=$?
    check "manage.sh exposure → ip exits 0" test "$rc" = 0
    check ".env follows: FRONTEND_ORIGIN=https://$IP" vm grep -qx "FRONTEND_ORIGIN=https://$IP" "$APP/.env"
    suite ip "after → ip"
    say "exposure: ip → domain"
    rc=0; vm_user bash manage.sh exposure --exposure=domain:$DOMAIN --yes >"$OUT/exposure-to-domain.log" 2>&1 || rc=$?
    check "manage.sh exposure → domain exits 0" test "$rc" = 0
    check ".env follows: FRONTEND_ORIGIN=https://$DOMAIN" vm grep -qx "FRONTEND_ORIGIN=https://$DOMAIN" "$APP/.env"
    suite domain "after → domain"
  fi
  reboot_vm
  suite "$SCEN" "after reboot"
  if (( DEMO )); then demo_check "$SCEN" "demo after reboot"; demo_remove_check; fi
  if [[ "$SCEN" == local ]]; then port_scan "22"; else port_scan "22 80 443"; fi
  (( DRILLS )) && [[ "$SCEN" != local ]] && drills
fi

vm bash -c "journalctl -u aivu-backend -u aivu-frontend -u aivu-db -u caddy --no-pager -n 300" > "$OUT/journal.log" 2>&1 || true
say ""
if (( fails )); then say "RESULT $SCEN: FAIL ($fails)"; exit 1; fi
say "RESULT $SCEN: PASS"
