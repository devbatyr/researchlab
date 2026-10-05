#!/usr/bin/env bash
set -e

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -f "$DIR/.env" ]; then
    export $(grep -v '^#' "$DIR/.env" | xargs)
fi

echo -e "${BLUE}=== 🔬 Local Autonomous Research Lab: Diagnostics ===${NC}\n"

# 1. Check Ollama server
OLLAMA_HOST="${OLLAMA_BASE_URL:-http://192.168.1.20:11434}"

echo -e "[1/4] Checking Ollama endpoint at ${OLLAMA_HOST}..."

if curl -s -m 5 "${OLLAMA_HOST}/api/tags" > /dev/null; then
    echo -e "  ${GREEN}✓ Ollama server is accessible!${NC}"
    MODELS=$(curl -s "${OLLAMA_HOST}/api/tags")
    
    check_model() {
        local model_name="$1"
        if echo "$MODELS" | grep -q "\"name\":\"${model_name}"; then
            echo -e "    ${GREEN}✓ Model present: ${model_name}${NC}"
        else
            echo -e "    ${YELLOW}⚠ Model not found: ${model_name}${NC}"
        fi
    }

    check_model "deepseek-r1:14b"
    check_model "qwen3.5:9b"
    check_model "nomic-embed-text"
else
    echo -e "  ${RED}✗ Cannot reach Ollama at ${OLLAMA_HOST}${NC}"
fi

echo ""

# 2. Check Search Engine (Tavily or SearXNG)
RETRIEVER="${RETRIEVER:-tavily}"
if [ "$RETRIEVER" = "tavily" ] || [ -n "$TAVILY_API_KEY" ]; then
    echo -e "[2/4] Checking Search Engine (Tavily API)..."
    if [ -z "$TAVILY_API_KEY" ]; then
        echo -e "  ${YELLOW}⚠ TAVILY_API_KEY is not set in .env${NC}"
    else
        TAVILY_RESP=$(curl -s -m 10 -X POST "https://api.tavily.com/search" \
            -H "Content-Type: application/json" \
            -d "{\"api_key\": \"${TAVILY_API_KEY}\", \"query\": \"test\", \"max_results\": 1}" 2>/dev/null || true)
        if echo "$TAVILY_RESP" | grep -q "\"results\""; then
            echo -e "  ${GREEN}✓ Tavily API is accessible and API key is valid!${NC}"
        else
            echo -e "  ${RED}✗ Tavily API request failed or invalid key: ${TAVILY_RESP}${NC}"
        fi
    fi
else
    SEARX_PORT="${SEARXNG_PORT:-8080}"
    echo -e "[2/4] Checking SearXNG at http://localhost:${SEARX_PORT}..."

    if curl -s -m 10 "http://localhost:${SEARX_PORT}/search?q=test&format=json" > /tmp/searx_test.json 2>/dev/null; then
        if grep -q "results" /tmp/searx_test.json; then
            echo -e "  ${GREEN}✓ SearXNG is running and JSON search is functional!${NC}"
        else
            echo -e "  ${YELLOW}⚠ SearXNG responded but JSON output was not parsed properly.${NC}"
        fi
        rm -f /tmp/searx_test.json
    elif curl -s -m 3 "http://localhost:${SEARX_PORT}/" > /dev/null 2>&1; then
        echo -e "  ${GREEN}✓ SearXNG is responding on port ${SEARX_PORT}.${NC}"
    else
        echo -e "  ${YELLOW}SearXNG container is not currently responding on port ${SEARX_PORT} (start stack first).${NC}"
    fi
fi


echo ""

# 3. Check GPT-Researcher
GPTR_PORT="${GPTR_PORT:-8000}"
echo -e "[3/4] Checking GPT-Researcher at http://localhost:${GPTR_PORT}..."

if curl -s -m 5 "http://localhost:${GPTR_PORT}" > /dev/null; then
    echo -e "  ${GREEN}✓ GPT-Researcher web service is accessible!${NC}"
else
    echo -e "  ${YELLOW}GPT-Researcher container is not currently responding on port ${GPTR_PORT}.${NC}"
fi

echo ""

# 4. Check Docker Containers
echo -e "[4/4] Docker Containers status:"
docker ps --filter "name=researchlab-" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

echo -e "\n${BLUE}=== Diagnostics complete ===${NC}"
