#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════════
# PATH verification suite: the definition of "working" (spec §8, Phase 10).
#
#   ./verify.sh                 run all 20 checks on this install
#   ./verify.sh --json          one JSON document (for CI)
#   ./verify.sh --only=1,3,15   run only these checks   (--skip=11,14 leaves some out)
#   ./verify.sh --list          list the checks and their fixes
#   ./verify.sh --remote https://HOST [--ssh-port=N]
#                               from ANOTHER machine: the off-box checks of a server
#                               install (only 22/80/443 answer, the origin serves the
#                               app and its API over HTTPS, nothing leaks). Needs only
#                               bash and curl; no PATH checkout on that machine.
#
# One line per check (✓ pass, ✗ fail with its fix, – skipped with the reason).
# The exit code is the number of failed checks. Also run by ./manage.sh health
# and by install.sh's last step. Changes nothing on the install.
# ════════════════════════════════════════════════════════════════════════════
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() { sed -n '3,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

# ── --remote: off-box checks, bash + curl only ────────────────────────────────
remote() {
  local url="${1%/}" ssh_ports="$2" host fails=0 open expect code hdr body
  [[ "$url" == https://* ]] || { echo "--remote needs the https:// address people use" >&2; return 2; }
  host="${url#https://}"; host="${host%%/*}"; host="${host%:*}"; host="${host#[}"; host="${host%]}"
  r_ok()   { printf '  ✓ %s: %s\n' "$1" "$2"; }
  r_fail() { printf '  ✗ %s: %s\n         fix: %s\n' "$1" "$2" "$3"; fails=$((fails + 1)); }
  echo "PATH off-box verification of $url (from $(hostname))"

  # 16: every TCP port; only SSH, 80 and 443 may answer. Each subshell tries one port; a batch
  # waits until every one of them has started before its 1.5 s deadline, so a busy machine
  # cannot mistake a port it never tried for a closed one (it says incomplete). How many run
  # at once follows the machine: a quarter of the process limit, one per MB of free memory.
  local lim mem conc per
  lim="$(ulimit -u)"; [[ "$lim" =~ ^[0-9]+$ ]] || lim=65536
  mem="$(awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo 2>/dev/null)"; mem="${mem:-1024}"
  conc=$(( lim / 4 < mem ? lim / 4 : mem )); (( conc > 1024 )) && conc=1024; (( conc < 32 )) && conc=32
  per=$(( conc < 256 ? conc : 256 ))
  open="$(seq 1 65535 | xargs -n "$per" -P "$(( conc / per ))" bash -c '
      h=$0 f=$(mktemp) n=$#
      for p; do (echo >>"$f"; exec 3<>"/dev/tcp/$h/$p" && echo "$p") 2>/dev/null & done
      for _ in $(seq 300); do [ "$(wc -l <"$f")" -ge "$n" ] && break; sleep 0.1; done
      [ "$(wc -l <"$f")" -ge "$n" ] || echo incomplete
      sleep 1.5; kill $(jobs -p) 2>/dev/null; wait 2>/dev/null; rm -f "$f"' "$host" 2>/dev/null \
    | sort -n | uniq | tr '\n' ' ' | sed 's/ $//')"
  expect="$(printf '%s\n' $ssh_ports 80 443 | sort -n | uniq | tr '\n' ' ' | sed 's/ $//')"
  if [[ "$open" == "$expect" ]]; then r_ok "16 Only SSH/80/443 reachable from outside" "open TCP ports: $open"
  else r_fail "16 Only SSH/80/443 reachable from outside" "open TCP ports: ${open:-none} (expected $expect)" \
    "On the server: ./verify.sh names what listens publicly; Docker-published ports bypass ufw, bind them to 127.0.0.1"; fi

  # 17: the app and its API on the one HTTPS origin; plain HTTP redirects; HSTS.
  code="$(curl -sk -o /dev/null -w '%{http_code}' -m 15 "$url/")"
  body="$(curl -sk -m 15 "$url/api/ping" || true)"
  hdr="$(curl -sk -D - -o /dev/null -m 15 "$url/api/ping" | tr 'A-Z' 'a-z' || true)"
  local redir; redir="$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' -m 15 "http://$host/" || true)"
  if [[ "$code" == 200 && "$body" == *'"ok":true'* && "$hdr" == *strict-transport-security* && "$redir" == 30[18]" https://"* ]]; then
    r_ok "17 Origin coherence (off-box)" "page and /api/ping on $url, HSTS, http:// redirects to https://"
  else
    r_fail "17 Origin coherence (off-box)" "page $code, /api/ping '${body:0:40}', HSTS $([[ $hdr == *strict-transport* ]] && echo yes || echo no), http:// → '${redir}'" \
      "On the server: ./manage.sh exposure re-applies Caddy and the origin settings"
  fi

  # 20: anonymous health carries reachability only; no API docs.
  body="$(curl -sk -m 15 "$url/api/health" || true)"
  local docs=""
  for p in /docs /redoc /openapi.json; do
    code="$(curl -sk -o /dev/null -w '%{http_code}' -m 15 "$url$p")"; [[ "$code" == 404 ]] || docs+=" $p=$code"
  done
  if [[ "$body" == *'"status":"ok"'* && ! "$body" =~ error|arn:aws|https?:// && -z "$docs" ]]; then
    r_ok "20 Anonymous health leaks nothing; no /docs" "reachability only; /docs, /redoc, /openapi.json 404"
  else
    r_fail "20 Anonymous health leaks nothing; no /docs" "health '${body:0:80}'${docs:+, answering:$docs}" \
      "On the server: ENABLE_API_DOCS=false in .env and restart; update PATH"
  fi
  echo; echo "$((3 - fails)) passed, $fails failed"
  return "$fails"
}

args=(); remote_url=""; ssh_ports=22
while (( $# )); do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --remote) remote_url="${2:-}"; shift ;;
    --remote=*) remote_url="${1#*=}" ;;
    --ssh-port=*) ssh_ports="${1#*=}"; ssh_ports="${ssh_ports//,/ }" ;;
    --json|--list) args+=("$1") ;;
    --only=*|--skip=*) args+=("${1%%=*}" "${1#*=}") ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done
if [[ -n "$remote_url" ]]; then rc=0; remote "$remote_url" "$ssh_ports" || rc=$?; exit "$rc"; fi

# ── on this install ───────────────────────────────────────────────────────────
PY="$ROOT/backend/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  echo "✗ PATH's Python environment is missing ($PY)." >&2
  echo "  fix: bash deps.sh (or bash install.sh) creates it." >&2
  exit 1
fi
if [[ -f "$ROOT/.env" ]]; then
  [[ -r "$ROOT/.env" ]] || { echo "✗ $ROOT/.env is not readable by $(id -un); run this as the user who installed PATH." >&2; exit 1; }
  set -a; source "$ROOT/.env"; set +a
fi
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-0}"
cd "$ROOT/backend"
exec "$PY" -W ignore -m app.verify "${args[@]}"
