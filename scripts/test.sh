#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

docker build --target test -t researchlab-telegram-bot:test "$ROOT_DIR/telegram_bot" > /dev/null
docker run --rm --network host -e DATABASE_URL="${DATABASE_URL:-postgresql+asyncpg://researchlab:researchlab@127.0.0.1:5432/researchlab}" researchlab-telegram-bot:test pytest -v "$@"
