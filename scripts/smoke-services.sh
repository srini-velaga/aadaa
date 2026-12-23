#!/bin/sh
set -eu

network="finance-smoke-$$"
api= worker= db=
docker network create "$network" >/dev/null
cleanup() {
    for id in ${api:-} ${worker:-} ${db:-}; do
        docker rm -fv "$id" >/dev/null
    done
    docker network rm "$network" >/dev/null
}
trap cleanup EXIT
trap 'exit 1' INT TERM
db=$(docker run -d --network "$network" --network-alias db \
    -e POSTGRES_DB=finance -e POSTGRES_USER=demo -e POSTGRES_PASSWORD=temporary \
    postgres:17-alpine)

start_service() {
    docker run -d --network "$network" -p "127.0.0.1:$2:$2" \
        -e POSTGRES_HOST=db -e POSTGRES_PASSWORD=temporary "finance-$1:local"
}
if [ "$#" -eq 0 ]; then set -- api worker; fi
ports=""
for service in "$@"; do
    docker run --rm "finance-$service:local" .venv/bin/python -c '
import os
from importlib.util import find_spec
import financial_core, providers
for name in ("api", "worker"):
    assert (find_spec("finance_" + name) is not None) == (name == os.environ["SERVICE"])
'
    case "$service" in
        api) api=$(start_service api 8000); ports="$ports 8000" ;;
        worker) worker=$(start_service worker 8001); ports="$ports 8001" ;;
        *) exit 2 ;;
    esac
done

expect() {
    tries=0
    while [ "$tries" -lt 20 ]; do
        code=$(curl -s --max-time 4 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$1" || true)
        if [ "$code" = "$2" ]; then
            echo "$1 returned $code"
            return
        fi
        tries=$((tries + 1))
        sleep 1
    done
    echo "$1 expected $2, got $code" >&2
    exit 1
}
check_services() {
    for port in $ports; do
        expect "$port/healthz" 200
        expect "$port/readyz" "$1"
    done
}
check_services 200
docker stop "$db" >/dev/null
check_services 503
docker start "$db" >/dev/null
check_services 200
