#!/usr/bin/env bash
# Optional: a "PATH" entry in your desktop's app launcher (spec §10.2 R9).
# Never called by install.sh by default.
#
#   scripts/desktop-entry.sh add      write ~/.local/share/applications/path-aivu.desktop
#   scripts/desktop-entry.sh remove   delete it
#   scripts/desktop-entry.sh print    show it without writing anything
#   scripts/desktop-entry.sh open     what the entry runs: start PATH if this is an
#                                     "Only this computer" install, wait until it
#                                     answers, then open it in the browser
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/applications/path-aivu.desktop"
die() { printf 'desktop-entry: %s\n' "$*" >&2; exit 1; }
env_val() { awk -v k="$1" 'index($0, k "=") == 1 { v = substr($0, length(k) + 2) } END { sub(/[ \t]+#.*$/, "", v); print v }' "$ROOT/.env" 2>/dev/null; }

entry() {
  [[ "$ROOT" != *[[:space:]\"\\\'\`\$]* ]] || die "the folder path $ROOT contains characters a .desktop Exec line cannot hold"
  cat <<EOF
[Desktop Entry]
Type=Application
Name=PATH
GenericName=AI tutor
Comment=Curricula, a Socratic AI professor and spaced repetition
Exec=$ROOT/scripts/desktop-entry.sh open
Icon=accessories-dictionary
Terminal=false
Categories=Education;
EOF
}

open_path() {
  local be fe url unit
  be="$(env_val BACKEND_PORT)"; be="${be:-8110}"
  fe="$(env_val FRONTEND_PORT)"; fe="${fe:-8111}"
  url="$(env_val FRONTEND_ORIGIN)"; url="${url:-http://localhost:$fe}"
  unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/aivu.service"
  if grep -qsx "WorkingDirectory=$ROOT" "$unit" && ! systemctl --user is-active --quiet aivu.service; then
    systemctl --user start aivu.service
    for _ in $(seq 1 90); do curl -sf -m 2 "http://127.0.0.1:$be/api/ping" >/dev/null 2>&1 && break; sleep 1; done
  fi
  exec xdg-open "$url"
}

case "${1:-}" in
  print) entry ;;
  add)
    mkdir -p "$(dirname "$DEST")"
    entry > "$DEST"
    command -v desktop-file-validate >/dev/null && desktop-file-validate "$DEST"
    echo "Added $DEST (it may take a moment to appear in the launcher)."
    ;;
  remove) rm -f -- "$DEST"; echo "Removed $DEST." ;;
  open) open_path ;;
  *) die "usage: desktop-entry.sh add|remove|print|open" ;;
esac
