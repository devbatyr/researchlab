.PHONY: all test lint build

all: lint test

test:
	docker build --target test -t researchlab-telegram-bot:test telegram_bot
	docker run --rm -v $(CURDIR)/scripts:/scripts:ro -v $(CURDIR)/helm:/helm:ro -v $(CURDIR)/evals:/evals:ro researchlab-telegram-bot:test pytest -v

lint:
	docker build --target test -t researchlab-telegram-bot:test telegram_bot
	docker run --rm researchlab-telegram-bot:test sh -c "ruff check app && mypy app/domain app/services"

build:
	docker compose build telegram-bot
