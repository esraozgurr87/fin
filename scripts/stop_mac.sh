#!/usr/bin/env bash
# Stop FinAlly (macOS/Linux). Safe to run repeatedly. The data volume is kept.
set -euo pipefail

CONTAINER_NAME="${FINALLY_CONTAINER:-finally}"

if ! docker info &>/dev/null; then
    echo "Docker is not available. Install or start Docker, then try again." >&2
    exit 1
fi

if docker container inspect "$CONTAINER_NAME" &>/dev/null; then
    docker stop "$CONTAINER_NAME" >/dev/null
    docker rm "$CONTAINER_NAME" >/dev/null
    echo "FinAlly stopped. Your data is kept in the Docker volume."
else
    echo "FinAlly is not running."
fi
