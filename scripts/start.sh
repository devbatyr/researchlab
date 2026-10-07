#!/usr/bin/env bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

# Load environment variables if present
if [ -f .env ]; then
    set -a
    . ./.env
    set +a
fi

GPTR_PORT="${GPTR_PORT:-8000}"

echo "🚀 Starting Local Autonomous Research Lab..."

if docker compose version >/dev/null 2>&1; then
    echo "Using: docker compose"
    docker compose up -d
elif command -v docker-compose >/dev/null 2>&1; then
    echo "Using: docker-compose"
    docker-compose up -d
else
    echo "❌ Error: Neither 'docker compose' nor 'docker-compose' is installed."
    exit 1
fi

echo -e "\n✅ Stack is running!"
echo -e "🔎 Search Engine:    Tavily API"
echo -e "🧠 Ollama Server:    ${OLLAMA_BASE_URL:-http://192.168.1.20:11434}"
echo -e "🌐 GPTR Web/API:     http://localhost:${GPTR_PORT}"
