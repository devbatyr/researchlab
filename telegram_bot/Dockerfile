FROM python:3.11-slim AS base

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY bot.py organizer.py profiles.py ./
COPY alembic.ini ./alembic.ini
COPY migrations ./migrations

# Test / Lint stage (includes pytest, mypy, ruff, test fixtures)
FROM base AS test
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
CMD ["pytest", "-v"]

# Lean production stage
FROM base AS prod
CMD ["python", "-m", "app"]
