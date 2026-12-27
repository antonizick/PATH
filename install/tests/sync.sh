#!/usr/bin/env bash
# deploy.sh sync tests: `serve` re-installs dependencies when a lockfile changed
# (a merged phase added genanki and the live venv crashed at import). No network:
# fake uv and npm record their calls; deploy.sh runs from a scratch copy.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
failures=0; count=0
fail() { echo "  FAIL  $*"; failures=$((failures + 1)); }

APP="$WORK/app"; BIN="$WORK/bin"; LOG="$WORK/calls"
mkdir -p "$APP/install/lib" "$APP/backend/.venv/bin" "$APP/frontend/node_modules" "$BIN"
cp "$ROOT/deploy.sh" "$APP/"; cp "$ROOT/install/lib/docker.sh" "$APP/install/lib/"
echo 'alembic==1' > "$APP/backend/requirements.lock"
echo '{}' > "$APP/frontend/package-lock.json"
for t in uv npm; do printf '#!/bin/sh\necho "%s $*" >> "%s"\n' "$t" "$LOG" > "$BIN/$t"; chmod +x "$BIN/$t"; done

sync() { : > "$LOG"; PATH="$BIN:$PATH" bash "$APP/deploy.sh" sync >/dev/null 2>&1; }
check() {  # description condition
  count=$((count + 1))
  eval "$2" || fail "$1"
}

sync
check "no stamp: backend synced from the hashed lock" 'grep -q "^uv pip install .*--require-hashes -r backend/requirements.lock" "$LOG"'
check "no stamp: frontend synced with npm ci" 'grep -q "^npm ci" "$LOG"'
check "stamps written" '[[ -s "$APP/backend/.venv/.aivu-lock.sha256" && -s "$APP/frontend/node_modules/.aivu-lock.sha256" ]]'

sync
check "unchanged lockfiles: nothing installed" '[[ ! -s "$LOG" ]]'

echo 'genanki==0.13.1' >> "$APP/backend/requirements.lock"
sync
check "changed backend lock: backend synced" 'grep -q "^uv pip install" "$LOG"'
check "changed backend lock only: frontend left alone" '! grep -q "^npm" "$LOG"'

# the stamps are deps.sh's own, so ./deps.sh check agrees after a sync
count=$((count + 1))
grep -q 'aivu-lock.sha256' "$ROOT/deps.sh" || fail "deps.sh no longer uses .aivu-lock.sha256 stamps; keep deploy.sh sync_deps in step"

# a failed install stops serve and leaves the stamp, so the next start retries
printf '#!/bin/sh\nexit 1\n' > "$BIN/uv"
echo 'more==1' >> "$APP/backend/requirements.lock"
before="$(cat "$APP/backend/.venv/.aivu-lock.sha256")"
count=$((count + 1))
PATH="$BIN:$PATH" bash "$APP/deploy.sh" sync >/dev/null 2>&1 && fail "a failed uv install must exit non-zero"
count=$((count + 1))
[[ "$(cat "$APP/backend/.venv/.aivu-lock.sha256")" == "$before" ]] || fail "failed install: stamp must stay unchanged"

echo "sync: $((count - failures))/$count passed"
(( failures == 0 ))
