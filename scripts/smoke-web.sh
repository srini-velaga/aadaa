#!/bin/sh
set -eu
unset PRIVATE_DB_PASSWORD DEMO_DB_PASSWORD POSTGRES_PASSWORD
export WEB_PORT=${WEB_PORT:-3000}
node apps/web/node_modules/next/dist/bin/next start apps/web -H 127.0.0.1 -p "$WEB_PORT" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
curl -fsS --retry 10 --retry-connrefused --retry-delay 1 --max-time 10 "http://127.0.0.1:$WEB_PORT/overview" >/dev/null
kill -0 "$pid"
.venv/bin/python tests/smoke.py --web-only
