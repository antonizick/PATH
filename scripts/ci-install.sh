#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH: a clean install on THIS machine, then the verification suite as JSON.
# What the "install" CI job runs (.github/workflows/install.yml); also run inside the
# Incus matrix VMs (scripts/incus-matrix.sh --all). Phase 16, ADR-0037.
#
#   scripts/ci-install.sh none                 --ai=none (the AI checks skip)
#   scripts/ci-install.sh ollama               --ai=local with one tiny model (qwen3:0.6b +
#                                              all-minilm, ~0.6 GB): proves Ollama, the routing
#                                              and the AI checks 6, 7, 12, 18 end to end
#   scripts/ci-install.sh openrouter|bedrock   hosted lane; needs OPENROUTER_API_KEY, or
#                                              AIVU_AWS_ACCESS_KEY + AIVU_AWS_SECRET_KEY
#   Options: --out=DIR (default build/ci), --port-base=N
#
# THIS CHANGES THE MACHINE (packages, Docker, Ollama, a user unit). Run it on a throwaway
# runner or VM, never on a machine you care about. Needs a normal user with passwordless sudo.
# Output in DIR: install.log, verify.json, summary.txt. Exit 0 only if the install exited 0,
# verify.sh reported no failed check, the demo course is installed, and (ollama) the AI checks
# really ran instead of skipping.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:-}"; shift || true
OUT="$ROOT/build/ci"; PORT_BASE=""
for a in "$@"; do case "$a" in --out=*) OUT="${a#*=}" ;; --port-base=*) PORT_BASE="${a#*=}" ;; *) echo "unknown option $a" >&2; exit 2 ;; esac; done
case "$MODE" in none|ollama|openrouter|bedrock) ;; *) sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2 ;; esac
mkdir -p "$OUT"
EMAIL=ci@example.com; PW="ci-$(head -c 12 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')-Pw1"
PWFILE="$(mktemp)"; trap 'rm -f "$PWFILE"' EXIT; printf '%s\n' "$PW" > "$PWFILE"

# The local profile runs as a systemd user unit: it needs the user's manager and bus, which a
# CI runner or a bare VM login does not have until lingering is on.
if [[ -z "${XDG_RUNTIME_DIR:-}" ]]; then XDG_RUNTIME_DIR="/run/user/$(id -u)"; export XDG_RUNTIME_DIR; fi
if [[ ! -S "$XDG_RUNTIME_DIR/bus" ]]; then
  sudo loginctl enable-linger "$(id -un)"
  for _ in $(seq 1 30); do [[ -S "$XDG_RUNTIME_DIR/bus" ]] && break; sleep 1; done
fi

args=(--yes --exposure=local "--admin-email=$EMAIL" "--admin-password-file=$PWFILE")
[[ -n "$PORT_BASE" ]] && args+=("--port-base=$PORT_BASE")
case "$MODE" in
  none) args+=(--ai=none) ;;
  ollama)
    # A tier file of one row: the cpu row, but a 0.6 GB model. Speed "-" = not measured, so
    # check 14 skips (it has no floor to compare with).
    printf 'cpu\t0\ttiny (CI)\t0.6\tqwen3:0.6b\tqwen3:0.6b\tall-minilm\t-\t-\ttiny CI tier\n' > "$OUT/tiny-tiers.tsv"
    export AIVU_TIERS_FILE="$OUT/tiny-tiers.tsv"; args+=(--ai=local) ;;
  openrouter) [[ -n "${OPENROUTER_API_KEY:-}" ]] || { echo "OPENROUTER_API_KEY is not set" >&2; exit 2; }; args+=(--ai=openrouter) ;;
  bedrock) [[ -n "${AIVU_AWS_ACCESS_KEY:-}" && -n "${AIVU_AWS_SECRET_KEY:-}" ]] || { echo "AIVU_AWS_ACCESS_KEY / AIVU_AWS_SECRET_KEY are not set" >&2; exit 2; }; args+=(--ai=bedrock) ;;
esac

cd "$ROOT"
echo "== install.sh ${args[*]//$PW/***} (log: $OUT/install.log)"
t0=$SECONDS; irc=0
bash install.sh "${args[@]}" >"$OUT/install.log" 2>&1 || irc=$?
tail -40 "$OUT/install.log"
echo "== install exit $irc after $(( SECONDS - t0 )) s"

# The install's own last step already ran the suite; this run is the artefact (JSON).
AIVU_VERIFY_ADMIN_EMAIL="$EMAIL" AIVU_VERIFY_ADMIN_PASSWORD="$PW" ./verify.sh --json >"$OUT/verify.json" 2>"$OUT/verify.err" || true
./manage.sh demo status --json >"$OUT/demo.json" 2>&1 || true

python3 - "$OUT" "$MODE" "$irc" <<'PY' | tee "$OUT/summary.txt"
import json, sys
out, mode, irc = sys.argv[1], sys.argv[2], int(sys.argv[3])
problems = []
if irc: problems.append(f"install.sh exited {irc} (see install.log)")
try:
    v = json.load(open(f"{out}/verify.json"))
except Exception as e:
    print(f"verify.json is not JSON ({e}); stderr:\n" + open(f"{out}/verify.err").read()[-800:]); sys.exit(1)
by = {c["id"]: c for c in v["checks"]}
print(f"profile {v['profile']}: {v['passed']} passed, {v['failed']} failed, {v['skipped']} skipped")
for c in v["checks"]:
    mark = {"pass": "ok  ", "fail": "FAIL", "skip": "skip"}[c["status"]]
    print(f"  {mark} {c['id']:>2} {c['name']}" + (f": {c['detail']}" if c["status"] != "pass" else ""))
    if c["status"] == "fail": print(f"       fix: {c['fix']}")
if v["failed"]: problems.append(f"{v['failed']} verification check(s) failed")
ai = {6, 7, 12, 18}
if mode in ("ollama", "openrouter", "bedrock"):
    skipped = sorted(i for i in ai if by.get(i, {}).get("status") != "pass")
    if skipped: problems.append(f"AI checks {skipped} did not pass (with an AI provider they must run, not skip)")
else:
    ran = sorted(i for i in ai if by.get(i, {}).get("status") == "pass")
    if ran: problems.append(f"AI checks {ran} passed with --ai=none; expected them to skip")
try:
    d = json.load(open(f"{out}/demo.json"))
    if not (d.get("installed") and d.get("decks_ready") == 1): problems.append(f"demo course not ready: {d}")
except Exception as e:
    problems.append(f"demo status unreadable: {e}")
print("RESULT:", "FAIL: " + "; ".join(problems) if problems else "PASS")
sys.exit(1 if problems else 0)
PY
