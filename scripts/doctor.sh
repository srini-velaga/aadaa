#!/bin/sh
status=0
check() {
    if "$@"; then
        echo "OK  $*"
    else
        echo "FAIL  $* (see README prerequisites)" >&2
        status=1
    fi
}
check test "$(node -p process.versions.node)" = "$(cat .node-version)"
check test "$(pnpm --version)" = "11.25.0"
check test "$(uv --version | cut -d ' ' -f2)" = "0.9.28"
check uv python find --no-python-downloads "$(cat .python-version)"
check docker info --format '{{.ServerVersion}}'
check docker compose version
exit "$status"
