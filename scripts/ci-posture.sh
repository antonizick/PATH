#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH: the network-posture job (spec §8 check 16, Phase 16, ADR-0037).
#
#   scripts/ci-posture.sh [--out=DIR] [--no-drill]
#
# Installs the server profile (--exposure=ip: system units, Caddy, ufw) into /opt/aivu on
# THIS machine, then proves from a SECOND CONTAINER (a different network namespace, the
# runner's own address as the target) that only SSH, 80 and 443 answer, using
# `verify.sh --remote`, which needs only bash and curl. Then the drill: publish the database
# on 0.0.0.0 (what an edited docker-compose.yml does, and Docker bypasses ufw) and require
# the same second-container check to FAIL naming check 16, then restore and require a pass.
#
# THIS CHANGES THE MACHINE (system units, a firewall, /opt/aivu). Run it on a throwaway
# runner or VM only. Exit 75 = something else holds port 80/443 (nothing changed). Needs Docker, a normal user with passwordless sudo. Output in DIR
# (default build/ci-posture): install.log, remote-*.txt, summary.txt.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/build/ci-posture"; DRILL=1; APP=/opt/aivu
for a in "$@"; do case "$a" in --out=*) OUT="${a#*=}" ;; --no-drill) DRILL=0 ;; *) echo "unknown option $a" >&2; exit 2 ;; esac; done
mkdir -p "$OUT"; : > "$OUT/summary.txt"
fails=0
say() { printf '%s\n' "$*" | tee -a "$OUT/summary.txt"; }
check() { if "${@:2}" >>"$OUT/checks.log" 2>&1; then say "  ok    $1"; else say "  FAIL  $1"; fails=$((fails + 1)); fi; }

PW="ci-$(head -c 12 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')-Pw1"; PWFILE="$(mktemp)"; printf '%s\n' "$PW" > "$PWFILE"

# A real server has sshd; some images do not. Without a listener the "only 22/80/443" check
# would fail for the wrong reason.
if ! ss -ltn | grep -qE '[:.]22 '; then
  say "no SSH listener: installing openssh-server (a real server has one)"
  sudo env DEBIAN_FRONTEND=noninteractive apt-get -qq update && sudo env DEBIAN_FRONTEND=noninteractive apt-get -qq install -y openssh-server
  sudo systemctl enable --now ssh.socket 2>/dev/null || sudo systemctl enable --now ssh
fi

# Who holds 80/443 before we start (Caddy needs both; a runner image can have its own listener).
sudo ss -ltnp 2>&1 | tee "$OUT/listeners-before.txt" >/dev/null || true
say "listeners on 80/443 before the install (must be none for Caddy):"; grep -E '[:.](80|443) ' "$OUT/listeners-before.txt" | sed 's/^/    /' | tee -a "$OUT/summary.txt" || say "    none"
# Caddy listens on every address, so ANY listener on 80 or 443 (even 127.0.0.2:443) stops it.
# Some GitHub runner images carry their own proxy there. That is the machine, not PATH: exit 75
# (EX_TEMPFAIL) so the workflow can try again on a fresh runner. Never stop what is found.
if grep -qE '[:.](80|443) ' "$OUT/listeners-before.txt"; then
  say "CANNOT RUN HERE: something else already listens on port 80 or 443, so Caddy could not start."
  exit 75
fi
say "install: the server profile in $APP"
sudo mkdir -p "$APP" && sudo chown "$(id -un):$(id -gn)" "$APP"
if git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  (cd "$ROOT" && git ls-files -co --exclude-standard -z | tar --null -T - -cf -) | tar -xf - -C "$APP"
else  # a copied tree without .git (the Incus VMs)
  tar -C "$ROOT" --exclude=./build --exclude=./install.state.json --exclude=./.env --exclude=./backend/.venv --exclude=./frontend/node_modules -cf - . | tar -xf - -C "$APP"
fi
cd "$APP"
rc=0; bash install.sh --yes --exposure=ip --ai=none --no-demo --admin-email=ci@example.com "--admin-password-file=$PWFILE" >"$OUT/install.log" 2>&1 || rc=$?
tail -25 "$OUT/install.log"
check "install.sh --exposure=ip exits 0 (got $rc)" test "$rc" = 0
if (( rc != 0 )); then
  { echo "--- listeners"; sudo ss -ltnp; echo "--- caddy"; systemctl status caddy --no-pager -l; journalctl -u caddy --no-pager -n 60
    echo "--- ufw"; sudo ufw status verbose; } >"$OUT/diagnostics.txt" 2>&1 || true
  cat "$OUT/diagnostics.txt"
  say "RESULT: FAIL ($fails)"; exit 1
fi

ADDR="$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')"
say "a second container will probe https://$ADDR (this machine's own address)"
# The probe is a container with NO network of its own, wired to this machine by a veth pair, so
# its packets arrive like a stranger's: on an interface that is not a Docker bridge. (A
# container on Docker's own bridge cannot see a port published on 0.0.0.0: Docker's DNAT rule
# skips traffic from that bridge and ufw then drops it, so a leak would pass unseen.)
PROBE=aivu-probe; V_HOST=aivu-vh; V_BOX=aivu-vb
probe_down() { docker rm -f "$PROBE" >/dev/null 2>&1 || true; sudo ip link del "$V_HOST" >/dev/null 2>&1 || true; }
trap 'probe_down; rm -f "$PWFILE"' EXIT
probe_up() {
  local pid
  docker build -q -t aivu-probe - >"$OUT/probe-build.log" 2>&1 <<'DOCKERFILE'
FROM ubuntu:24.04
RUN apt-get update -qq && apt-get install -y -qq curl >/dev/null && rm -rf /var/lib/apt/lists/*
DOCKERFILE
  probe_down
  docker run -d --name "$PROBE" --network none -v "$APP/verify.sh:/verify.sh:ro" aivu-probe sleep infinity >/dev/null
  pid="$(docker inspect -f '{{.State.Pid}}' "$PROBE")"
  sudo ip link add "$V_HOST" type veth peer name "$V_BOX"
  sudo ip link set "$V_BOX" netns "$pid"
  sudo ip addr add 10.99.0.1/30 dev "$V_HOST"; sudo ip link set "$V_HOST" up
  sudo nsenter -t "$pid" -n sh -c 'ip link set lo up && ip addr add 10.99.0.2/30 dev aivu-vb && ip link set aivu-vb up && ip route add default via 10.99.0.1'
  docker exec "$PROBE" curl -sk -m 10 -o /dev/null "https://$ADDR/api/ping" || { echo "the probe cannot reach $ADDR at all"; return 1; }
}
remote() {  # label -> verify.sh --remote from the probe container; output in remote-<label>.txt
  docker exec "$PROBE" bash /verify.sh --remote "https://$ADDR" --ssh-port=22 >"$OUT/remote-$1.txt" 2>&1
}
check "the probe container (own network namespace, veth to this machine) reaches https://$ADDR" probe_up
remote clean || true
cat "$OUT/remote-clean.txt"
check "second container: --remote passes on a clean install (16 ports, 17 origin, 20 health)" grep -q ' 0 failed' "$OUT/remote-clean.txt"
check "second container: check 16 saw exactly 22 80 443" grep -q '✓ 16 .*open TCP ports: 22 80 443' "$OUT/remote-clean.txt"

if (( DRILL )); then
  say "drill: publish the database on 0.0.0.0, then restore"
  compose="$APP/docker-compose.yml"
  sudo sed -i 's#"127.0.0.1:${DB_PORT#"0.0.0.0:${DB_PORT#' "$compose"
  grep -q '"0.0.0.0:${DB_PORT' "$compose" || { say "  FAIL  drill setup: the compose file has no loopback DB publish line to break"; fails=$((fails + 1)); }
  sudo systemctl restart aivu-db; sleep 3
  remote drill || true
  grep -E '^\s+[✓✗] ' "$OUT/remote-drill.txt" | sed 's/^/    /' | tee -a "$OUT/summary.txt" >/dev/null
  check "drill: the second container FAILS check 16 when the DB is on 0.0.0.0" grep -q '✗ 16 ' "$OUT/remote-drill.txt"
  check "drill: the failure prints its fix" grep -Eq 'fix:' "$OUT/remote-drill.txt"
  sudo sed -i 's#"0.0.0.0:${DB_PORT#"127.0.0.1:${DB_PORT#' "$compose"
  sudo systemctl restart aivu-db; sleep 3
  remote restored || true
  check "drill: check 16 passes again after the restore" grep -q '✓ 16 ' "$OUT/remote-restored.txt"
fi

say ""
if (( fails )); then say "RESULT: FAIL ($fails)"; exit 1; fi
say "RESULT: PASS"
