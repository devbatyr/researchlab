FROM python:3.11-slim AS base

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

# Dev dependencies stage (cached independently from app source code)
FROM base AS dev-deps
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# Base app with source code
FROM base AS app-src
COPY app ./app
COPY bot.py organizer.py profiles.py ./
COPY alembic.ini ./alembic.ini
COPY migrations ./migrations

# Test / Lint stage
FROM dev-deps AS test
COPY app ./app
COPY bot.py organizer.py profiles.py ./
COPY alembic.ini ./alembic.ini
COPY migrations ./migrations
COPY tests ./tests
CMD ["pytest", "-v"]

# Lean production stage
FROM app-src AS prod
CMD ["python", "-m", "app"]
