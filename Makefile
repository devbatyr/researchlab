.PHONY: all test lint build

all: lint test

test:
	docker run --rm researchlab-telegram-bot:latest pytest -v

lint:
	docker run --rm -v $(PWD)/telegram_bot:/app -w /app python:3.11-slim sh -c \
		"pip install --no-cache-dir mypy ruff pydantic pydantic-settings websockets aiohttp > /dev/null && \
		ruff check app && mypy app/domain app/services"

build:
	docker compose build telegram-bot
