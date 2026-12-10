FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY config/ ./config/

RUN uv sync --no-dev

VOLUME ["/app/data"]
CMD ["uv", "run", "radar-vagas", "bot"]
