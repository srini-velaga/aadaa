FROM ghcr.io/astral-sh/uv:0.9.28 AS uv
FROM python:3.14.2-slim AS builder
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY database/ database/
COPY packages/financial-core/ packages/financial-core/
RUN uv sync --frozen --no-dev --no-editable --extra backup

FROM python:3.14.2-slim
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
USER 10001
CMD [".venv/bin/python", "-m", "database.backup"]
