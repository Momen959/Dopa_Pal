#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

FORCE_BUILD=0
if [ "${1:-}" = "--build" ] || [ "${1:-}" = "-b" ]; then
    FORCE_BUILD=1
fi

export DOCKER_BUILDKIT=1
export COMPOSE_DOCKER_CLI_BUILD=1

echo "Starting dopaPal local stack + Electron desktop client..."

if [ ! -f .env ]; then
    echo "Creating .env from .env.example..."
    cp .env.example .env
fi

if ! docker info > /dev/null 2>&1; then
    echo "Error: Docker daemon is not running. Please launch Docker and try again."
    exit 1
fi

echo "Cleaning stale containers (preserving database volumes)..."
docker compose down --remove-orphans > /dev/null 2>&1 || true

# Only rebuild backend image when missing, dependencies/Dockerfile changed, or --build is passed.
NEED_BUILD="$FORCE_BUILD"
if ! docker image inspect dopapal_system-backend > /dev/null 2>&1; then
    NEED_BUILD=1
fi

STAMP_FILE=".backend-deps.sha256"
DEPS_HASH=""
if command -v sha256sum > /dev/null 2>&1; then
    DEPS_HASH=$(sha256sum server/pyproject.toml server/uv.lock server/Dockerfile 2>/dev/null | sha256sum | awk '{print $1}')
elif command -v shasum > /dev/null 2>&1; then
    DEPS_HASH=$(shasum -a 256 server/pyproject.toml server/uv.lock server/Dockerfile 2>/dev/null | shasum -a 256 | awk '{print $1}')
fi

PREV_HASH=""
if [ -f "$STAMP_FILE" ]; then
    PREV_HASH=$(cat "$STAMP_FILE")
fi
if [ -n "$DEPS_HASH" ] && [ "$DEPS_HASH" != "$PREV_HASH" ]; then
    NEED_BUILD=1
fi

if [ "$NEED_BUILD" -eq 1 ]; then
    echo "Building and starting backend services (uv wheel cache enabled)..."
    docker compose up -d --build
    if [ -n "$DEPS_HASH" ]; then
        echo "$DEPS_HASH" > "$STAMP_FILE"
    fi
else
    echo "Backend dependencies unchanged — reusing existing Docker image (pass --build to force)."
    docker compose up -d
fi

echo "Waiting for backend health at http://127.0.0.1:8000/health ..."
if command -v curl > /dev/null 2>&1; then
    HEALTHY=0
    for _ in $(seq 1 30); do
        if curl -fsS "http://127.0.0.1:8000/health" > /dev/null 2>&1; then
            HEALTHY=1
            break
        fi
        sleep 1
    done
    if [ "$HEALTHY" -eq 1 ]; then
        echo "Backend is healthy at http://localhost:8000/docs"
    else
        echo "Warning: Backend did not respond healthy within 30s. Check 'docker compose logs backend'."
    fi
else
    sleep 3
fi

if grep -iqE '^LLM_PROVIDER=ollama' .env 2>/dev/null && command -v curl > /dev/null 2>&1; then
    if ! curl -fsS "http://127.0.0.1:11434/api/tags" > /dev/null 2>&1; then
        echo "Note: LLM_PROVIDER=ollama is enabled, but local Ollama is not responding on port 11434."
        echo "      Run 'ollama serve' if you want local LLM enrichment; deterministic fallback still works."
    fi
fi

if ! command -v npm > /dev/null 2>&1; then
    echo "Warning: npm / Node.js is not installed, so the Electron desktop client cannot be launched."
    echo "Install Node.js 18+ and run: npm --prefix client install && npm --prefix client run dev"
    echo
    echo "--- Streaming live backend logs [Press Ctrl+C to stop] ---"
    docker compose logs -f backend
    exit 0
fi

if [ ! -d client/node_modules ]; then
    echo "Installing Electron client dependencies..."
    npm --prefix client install
fi

echo
echo "dopaPal backend is up (API docs: http://localhost:8000/docs)."
echo "Launching Electron desktop client... [Press Ctrl+C to stop client]"
echo "To stop Docker backend later, run: docker compose down"
echo
unset ELECTRON_RUN_AS_NODE
npm --prefix client run dev
