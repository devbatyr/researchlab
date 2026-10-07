#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

docker run --rm -v "$ROOT_DIR/telegram_bot:/app" -w /app python:3.11-slim sh -c \
    "pip install --no-cache-dir mypy ruff pydantic pydantic-settings websockets aiohttp > /dev/null && \
    ruff check app && mypy app/domain app/services"
