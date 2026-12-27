#!/usr/bin/env bash
# Build the production image and run the end-to-end tests against it.
# Usage: test/run.sh [playwright test options], for example: test/run.sh -g "buy"
# Exits non-zero if anything fails. Needs only Docker.
set -euo pipefail

cd "$(dirname "$0")"

# Its own project per run, so that runs do not disturb each other or a real FinAlly
export COMPOSE_PROJECT_NAME="finally-e2e-$$"
COMPOSE=(docker compose -f docker-compose.test.yml)

cleanup() {
    # Tests remove their own containers; this catches those of an interrupted run
    local label="label=finally.e2e=$COMPOSE_PROJECT_NAME"
    docker ps -aq --filter "$label" | xargs docker rm -f &>/dev/null || true
    docker volume ls -q --filter "$label" | xargs docker volume rm &>/dev/null || true
    "${COMPOSE[@]}" down --volumes --rmi local &>/dev/null || true
}
trap cleanup EXIT

mkdir -p test-results
"${COMPOSE[@]}" build
"${COMPOSE[@]}" run --rm playwright "$@"
