#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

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

echo "Building and starting backend services..."
docker compose up -d --build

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
