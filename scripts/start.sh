#!/usr/bin/env bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

# Load environment variables if present
if [ -f .env ]; then
    export $(grep -v '^#' .env | xargs)
fi

SEARXNG_PORT="${SEARXNG_PORT:-8080}"
GPTR_PORT="${GPTR_PORT:-8000}"

echo "🚀 Starting Local Autonomous Research Lab..."

if docker compose version >/dev/null 2>&1; then
    echo "Using: docker compose"
    docker compose up -d
elif command -v docker-compose >/dev/null 2>&1; then
    echo "Using: docker-compose"
    docker-compose up -d
else
    echo "Using native docker commands..."
    
    # Create network if not exists
    docker network inspect researchlab-net >/dev/null 2>&1 || docker network create researchlab-net

    # Start SearXNG
    if docker ps -a --format '{{.Names}}' | grep -q '^researchlab-searxng$'; then
        docker rm -f researchlab-searxng >/dev/null 2>&1 || true
    fi

    echo "Starting SearXNG on port ${SEARXNG_PORT}..."
    docker run -d \
        --name researchlab-searxng \
        --restart unless-stopped \
        --network researchlab-net \
        --network-alias searxng \
        -p "${SEARXNG_PORT}:8080" \
        -v "$DIR/searxng:/etc/searxng:ro" \
        -e "SEARXNG_BASE_URL=http://localhost:${SEARXNG_PORT}/" \
        -e "UWSGI_WORKERS=4" \
        -e "UWSGI_THREADS=4" \
        searxng/searxng:latest

    # Start GPT-Researcher
    if docker ps -a --format '{{.Names}}' | grep -q '^researchlab-gpt-researcher$'; then
        docker rm -f researchlab-gpt-researcher >/dev/null 2>&1 || true
    fi

    echo "Starting GPT-Researcher on port ${GPTR_PORT}..."
    docker run -d \
        --name researchlab-gpt-researcher \
        --restart unless-stopped \
        --network researchlab-net \
        --env-file "$DIR/.env" \
        -p "${GPTR_PORT}:8000" \
        -v "$DIR/outputs:/usr/src/app/outputs:rw" \
        -v "$DIR/my-docs:/usr/src/app/my-docs:rw" \
        researchlab-gpt-researcher:latest
fi

echo -e "\n✅ Stack is running!"
if [ "$RETRIEVER" = "tavily" ] || [ -n "$TAVILY_API_KEY" ]; then
    echo -e "🔎 Search Engine:    Tavily API"
else
    echo -e "🔎 SearXNG Search:   http://localhost:${SEARXNG_PORT}"
fi
echo -e "🧠 Ollama Server:    ${OLLAMA_BASE_URL:-http://192.168.1.20:11434}"

