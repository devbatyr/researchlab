#!/usr/bin/env bash

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

echo "🛑 Stopping Local Autonomous Research Lab..."

if docker compose version >/dev/null 2>&1; then
    docker compose down
elif command -v docker-compose >/dev/null 2>&1; then
    docker-compose down
else
    docker rm -f researchlab-gpt-researcher researchlab-searxng >/dev/null 2>&1 || true
fi

echo "✅ Stopped all research lab services."
