#!/usr/bin/env bash
# Optional: add PATH to Omarchy Control Center (OCC), if you use it (spec §10.2 R9).
# Never called by install.sh. Model: YTPL2's scripts/occ-card.sh.
#
#   scripts/occ-card.sh add [--config FILE]     add the card, or rewrite it in place
#   scripts/occ-card.sh remove [--config FILE]  take it out again
#   scripts/occ-card.sh print                   show the card without changing anything
#
# The card controls the installer's user unit aivu.service ("Only this computer"
# installs: bash install.sh), so OCC and ./manage.sh start and stop the same
# thing. Ports and the URL come from this folder's .env. The block sits between
# two marker lines (any line starting "# >>> path card" … "# <<< path card", so a
# hand-made block with those markers is replaced too) and only that block is
# changed; the file is backed up first and checked with `occ check` (restored if
# OCC refuses it). OCC reads its config once at start: quit and relaunch OCC.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

BEGIN="# >>> path card (managed by PATH scripts/occ-card.sh)"
BEGIN_PREFIX="# >>> path card"
END="# <<< path card"
die() { printf 'occ-card: %s\n' "$*" >&2; exit 1; }

action="${1:-}"; (($#)) && shift
config="${XDG_CONFIG_HOME:-$HOME/.config}/occ/services.toml"
while (($#)); do
  [[ $# -ge 2 ]] || die "$1 needs a value"
  case "$1" in
    --config) config="$2" ;;
    *) die "unknown option: $1" ;;
  esac
  shift 2
done

env_val() { awk -v k="$1" 'index($0, k "=") == 1 { v = substr($0, length(k) + 2) } END { sub(/[ \t]+#.*$/, "", v); print v }' "$ROOT/.env" 2>/dev/null; }

block() {
  local be fe origin unit
  be="$(env_val BACKEND_PORT)"; be="${be:-8110}"
  fe="$(env_val FRONTEND_PORT)"; fe="${fe:-8111}"
  origin="$(env_val FRONTEND_ORIGIN)"; origin="${origin:-http://localhost:$fe}"
  unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/aivu.service"
  # Paths go into TOML strings: refuse anything that would need escaping.
  [[ "$ROOT" == /* && "$ROOT" != *[\"\\\']* ]] || die "unusable folder path: $ROOT"
  grep -qsx "WorkingDirectory=$ROOT" "$unit" \
    || die "no aivu.service for $ROOT; run bash install.sh (\"Only this computer\") first"
  cat <<TOML
$BEGIN
# PATH (AI tutor). OCC starts and stops the installer's user unit aivu.service,
# which runs \`deploy.sh serve\` from $ROOT: the Postgres container, the
# backend (127.0.0.1:$be) and the built frontend (127.0.0.1:$fe). Stop ends all
# three, so a stopped PATH costs nothing. A start may rebuild the frontend first.
[[service]]
id = "path"
name = "PATH"
description = "AI tutor: curricula, Socratic professor, spaced repetition"
kind = "systemd"
units = ["aivu.service"]
start_grace = "90s"
port = $fe
health = { url = "http://127.0.0.1:$be/api/health", expect_json_field = "status", expect_json_value = "ok" }
open_url = "$origin"
logs = [{ kind = "journal", error_regex = '^(ERROR|CRITICAL):|✗ ' }]
start_note = "Also starts PATH's Postgres container (and the Ollama unit named in .env, if it is stopped)."
confirm = { stop = "PATH goes offline (frontend, backend and its Postgres container). Accounts and curricula stay in the database volume; a lesson build in progress is interrupted." }
memory_ceiling = "4GiB"
requires = ["$ROOT/deploy.sh", "$ROOT/backend/.venv/bin/python", "$ROOT/frontend/node_modules"]
$END
TOML
}

has_block() { grep -q "^$BEGIN_PREFIX" "$config"; }
has_unmanaged() { grep -qE '^[[:space:]]*id[[:space:]]*=[[:space:]]*"path"' "$config"; }

strip_block() {  # file -> file without the marked block (and the blank line before it)
  awk -v begin="$BEGIN_PREFIX" -v end="$END" '
    index($0, begin) == 1 { skip = 1; if (blank > 0) blank--; next }
    skip { if ($0 == end) skip = 0; next }
    $0 == "" { blank++; next }
    { while (blank > 0) { print ""; blank-- } print }
    END { while (blank > 0) { print ""; blank-- } }
  ' "$1"
}

case "$action" in
  print) block ;;
  add)
    [[ -f "$config" ]] || { echo "No OCC config at $config; no card added."; exit 0; }
    config="$(realpath -- "$config")"
    text="$(block)"
    if has_block; then
      grep -qxF -- "$END" "$config" || die "$config has a path card start marker but no end marker"
    elif has_unmanaged; then
      die "$config already has a service \"path\" without markers; remove it by hand first"
    fi
    backup="$config.bak-path-$(date +%Y%m%d-%H%M%S)"
    cp -p -- "$config" "$backup"
    new="$(mktemp "$config.XXXXXX")"
    trap 'rm -f -- "$new"' EXIT
    cp -p -- "$config" "$new"   # keeps the mode (OCC refuses a group- or world-writable file)
    { strip_block "$backup"; echo; printf '%s\n' "$text"; } > "$new"
    if command -v occ >/dev/null 2>&1 && ! occ check -config "$new" >/dev/null; then
      occ check -config "$new" || true
      die "occ check refused the new file; $config was not changed"
    fi
    mv -- "$new" "$config"
    echo "PATH card written to $config (backup: $backup)."
    echo "Relaunch OCC to see it: occ quit, then occ."
    ;;
  remove)
    [[ -f "$config" ]] || { echo "No OCC config at $config; no card to remove."; exit 0; }
    config="$(realpath -- "$config")"
    if ! has_block; then
      if has_unmanaged; then echo "Warning: $config has a \"path\" service without markers; remove it by hand."
      else echo "No PATH card in $config."; fi
      exit 0
    fi
    grep -qxF -- "$END" "$config" || die "$config has the start marker but no end marker"
    backup="$config.bak-path-removed-$(date +%Y%m%d-%H%M%S)"
    cp -p -- "$config" "$backup"
    new="$(mktemp "$config.XXXXXX")"
    trap 'rm -f -- "$new"' EXIT
    cp -p -- "$config" "$new"
    strip_block "$backup" > "$new"
    mv -- "$new" "$config"
    echo "Removed the PATH card from $config (backup: $backup). Relaunch OCC to apply it."
    ;;
  *) die "usage: occ-card.sh add|remove|print [--config FILE]" ;;
esac
