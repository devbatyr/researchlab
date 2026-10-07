#!/usr/bin/env bash
set -euo pipefail

docker run --rm researchlab-telegram-bot:latest pytest -v "$@"
