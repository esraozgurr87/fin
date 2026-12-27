#!/usr/bin/env bash
# End-to-end test of the start/stop scripts against real Docker.
# Usage: scripts/test_scripts.sh          tests start_mac.sh / stop_mac.sh
#        scripts/test_scripts.sh --pwsh   tests the PowerShell scripts (needs pwsh)
# Runs in a temporary copy of the repo with its own container, image, volume and
# port (TEST_PORT, default 18080), so a real FinAlly and your .env are not touched.
set -euo pipefail

cd "$(dirname "$0")/.."
WORK=$(mktemp -d "${TMPDIR:-/tmp}/finally-scripts.XXXXXX")
WORK=$(cd "$WORK" && pwd -P)
REPO="$WORK/repo"

export FINALLY_CONTAINER="finally-scripttest-$$"
export FINALLY_IMAGE="finally-scripttest-$$"
export FINALLY_VOLUME="finally-scripttest-$$"
export FINALLY_PORT="${TEST_PORT:-18080}"
API="http://localhost:$FINALLY_PORT/api"

cleanup() {
    docker rm -f "$FINALLY_CONTAINER" &>/dev/null || true
    docker volume rm "$FINALLY_VOLUME" &>/dev/null || true
    docker image rm "$FINALLY_IMAGE" &>/dev/null || true
    rm -rf "$WORK"
}
trap cleanup EXIT

pass() { echo "ok   - $1"; }
fail() { echo "FAIL - $1" >&2; [[ ! -f "$WORK/out" ]] || cat "$WORK/out" >&2; exit 1; }
check() { local name=$1; shift; if "$@" >/dev/null; then pass "$name"; else fail "$name"; fi; }
# Run a script, keep its output in $WORK/out and its exit code in $CODE
run() { CODE=0; "$@" >"$WORK/out" 2>&1 || CODE=$?; }
said() { grep -qF -- "$1" "$WORK/out"; }
container_exists() { docker container inspect "$FINALLY_CONTAINER" &>/dev/null; }
no_container() { ! container_exists; }
state() { curl -fsS "$API/watchlist" | grep -o '"ticker":"[A-Z]*"'; curl -fsS "$API/portfolio" | grep -o '"cash_balance":[0-9.]*'; }

# Copy tracked and new files, but nothing ignored (.env, node_modules, ...)
mkdir "$REPO"
git ls-files -co --exclude-standard -z | tar --null -T - -cf - | tar -xf - -C "$REPO"

if [[ "${1:-}" == "--pwsh" ]]; then
    START=(pwsh -NoProfile -File "$REPO/scripts/start_windows.ps1")
    STOP=(pwsh -NoProfile -File "$REPO/scripts/stop_windows.ps1")
    BUILD_FLAGS=(-Build --build)
else
    START=("$REPO/scripts/start_mac.sh")
    STOP=("$REPO/scripts/stop_mac.sh")
    BUILD_FLAGS=(--build)
    # Stand-in browser: records whether the app was healthy when it was opened
    mkdir "$WORK/bin"
    # shellcheck disable=SC2016  # $1 belongs to the generated script
    printf '#!/bin/sh\ncurl -fsS "$1/api/health" >"%s/browser"\n' "$WORK" >"$WORK/bin/open"
    chmod +x "$WORK/bin/open"
    cp "$WORK/bin/open" "$WORK/bin/xdg-open"
    export PATH="$WORK/bin:$PATH"
fi

run "${STOP[@]}"
check "stop with nothing running succeeds" test "$CODE" -eq 0

run "${START[@]}" --bogus
check "unknown option is rejected" test "$CODE" -eq 2

run env DOCKER_HOST=tcp://127.0.0.1:1 "${START[@]}"
check "start fails when Docker is unavailable" test "$CODE" -ne 0
run env DOCKER_HOST=tcp://127.0.0.1:1 "${STOP[@]}"
check "stop fails when Docker is unavailable" test "$CODE" -ne 0

run "${START[@]}"
check "first start succeeds" test "$CODE" -eq 0
check "first start builds the image" said "Building image..."
check "missing .env is announced" said "NOTICE: no .env file found"
check ".env is a copy of .env.example" cmp -s "$REPO/.env" "$REPO/.env.example"
check "app is healthy as soon as start returns" curl -fsS -o /dev/null "$API/health"
check "frontend is served" curl -fsS -o /dev/null "http://localhost:$FINALLY_PORT/"
if [[ "${1:-}" != "--pwsh" ]]; then
    check "browser opened after the app was healthy" grep -q '"ok"' "$WORK/browser"
fi

curl -fsS -o /dev/null -X DELETE "$API/watchlist/NFLX"
curl -fsS -o /dev/null -X POST "$API/portfolio/trade" -H 'Content-Type: application/json' \
    -d '{"ticker":"AAPL","quantity":2,"side":"buy"}'
BEFORE=$(state)
check "test data was written" test "${BEFORE/NFLX/}" = "$BEFORE" -a "${BEFORE/:10000.0/}" = "$BEFORE"
echo "# user edit" >>"$REPO/.env"

run "${START[@]}"
check "second start succeeds" test "$CODE" -eq 0
check "second start does not rebuild" test "$(grep -c 'Building image' "$WORK/out")" -eq 0
check "existing .env is kept" grep -q "# user edit" "$REPO/.env"
check "data survives a second start" test "$(state)" = "$BEFORE"

run "${STOP[@]}"
check "stop succeeds" test "$CODE" -eq 0
check "stop removes the container" no_container
run "${STOP[@]}"
check "second stop succeeds" test "$CODE" -eq 0
check "stop keeps the volume" docker volume inspect "$FINALLY_VOLUME"

run "${START[@]}"
check "start after stop succeeds" test "$CODE" -eq 0
check "data survives stop and start" test "$(state)" = "$BEFORE"

for flag in "${BUILD_FLAGS[@]}"; do
    run "${START[@]}" "$flag"
    check "start $flag succeeds" test "$CODE" -eq 0
    check "start $flag rebuilds" said "Building image..."
done

# An image whose process exits at once must be reported, not waited on or ignored
run env FINALLY_IMAGE=python:3.12-slim "${START[@]}"
check "start fails when the app does not come up" test "$CODE" -ne 0
check "the failure is explained" said "did not become ready"

echo "All script tests passed."
