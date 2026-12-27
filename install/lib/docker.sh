# shellcheck shell=bash
# Docker without "log out and back in". Adding a user to the docker group only
# takes effect in new login sessions, so a step that just added you (Phase 06)
# would otherwise fail with "permission denied" until you log out: the most
# common first-run failure of installers like this one. aivu_docker runs the
# command through `sg docker` in that case.
#
#   aivu_docker compose up -d db        # use instead of plain `docker`
#
# Returns 1 with FAIL=docker-group (see install/FAILURES.md) when Docker is
# installed but this user cannot use it even through sg.

aivu_docker() {
  if docker info >/dev/null 2>&1; then
    docker "$@"
    return
  fi
  local me
  me="$(id -un)"
  # in the group database (just added) but not in this session's groups
  if id -nG "$me" | tr ' ' '\n' | grep -qx docker && ! id -nG | tr ' ' '\n' | grep -qx docker; then
    if command -v sg >/dev/null 2>&1; then
      sg docker -c "$(printf '%q ' docker "$@")"
      return
    fi
    # some systems (Arch's cloud image) have no sg: sudo can run it as this user with group docker
    if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
      sudo -n -u "$me" -g docker -- docker "$@"
      return
    fi
  fi
  FAIL=docker-group
  FAIL_DETAIL="user $me cannot talk to the Docker daemon"
  return 1
}
