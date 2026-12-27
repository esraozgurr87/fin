#!/usr/bin/env bash
# Start FinAlly in Docker (macOS/Linux). Safe to run repeatedly: an existing
# container is replaced, and data is kept in the volume.
# Usage: scripts/start_mac.sh [--build]
set -euo pipefail

CONTAINER_NAME="${FINALLY_CONTAINER:-finally}"
IMAGE_NAME="${FINALLY_IMAGE:-finally}"
VOLUME_NAME="${FINALLY_VOLUME:-finally-data}"
PORT="${FINALLY_PORT:-8000}"
HEALTH_TIMEOUT=60
URL="http://localhost:$PORT"

BUILD=false
for arg in "$@"; do
    case "$arg" in
        --build) BUILD=true ;;
        *) echo "Unknown option: $arg (usage: $0 [--build])" >&2; exit 2 ;;
    esac
done

cd "$(dirname "$0")/.."

if ! docker info &>/dev/null; then
    echo "Docker is not available. Install or start Docker, then try again." >&2
    exit 1
fi

if [[ ! -f .env ]]; then
    cp .env.example .env
    echo "NOTICE: no .env file found, so one was created from .env.example."
    echo "        Set OPENROUTER_API_KEY in .env and run this script again to use the AI chat."
fi

# Build if image doesn't exist or --build flag passed
if [[ "$BUILD" == true ]] || ! docker image inspect "$IMAGE_NAME" &>/dev/null; then
    echo "Building image..."
    docker build -t "$IMAGE_NAME" .
fi

# Replace any existing container
if docker container inspect "$CONTAINER_NAME" &>/dev/null; then
    docker stop "$CONTAINER_NAME" >/dev/null
    docker rm "$CONTAINER_NAME" >/dev/null
fi

docker run -d \
    --name "$CONTAINER_NAME" \
    -p "$PORT:8000" \
    -v "$VOLUME_NAME:/app/db" \
    --env-file .env \
    "$IMAGE_NAME" >/dev/null

# Wait for the image's HEALTHCHECK to pass
echo "Waiting for FinAlly to be ready..."
deadline=$((SECONDS + HEALTH_TIMEOUT))
while true; do
    state=$(docker container inspect --format \
        '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
        "$CONTAINER_NAME")
    if [[ "$state" == running/healthy ]]; then
        break
    fi
    if [[ "$state" == running/none ]]; then
        echo "This image has no health check. Run again with --build to update it." >&2
        exit 1
    fi
    if [[ "$state" != running/starting ]] || ((SECONDS >= deadline)); then
        echo "FinAlly did not become ready (state: $state). Recent logs:" >&2
        docker logs --tail 30 "$CONTAINER_NAME" >&2
        exit 1
    fi
    sleep 1
done

echo "FinAlly running at $URL"

# Open the browser if there is one; failing to do so is not an error
if command -v open &>/dev/null; then
    open "$URL" || true
elif command -v xdg-open &>/dev/null; then
    xdg-open "$URL" &>/dev/null || true
fi
