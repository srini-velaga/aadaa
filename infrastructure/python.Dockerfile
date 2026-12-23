FROM ghcr.io/astral-sh/uv:0.9.28 AS uv
FROM python:3.14.2-slim AS builder
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ARG SERVICE
COPY pyproject.toml uv.lock ./
COPY database/ database/
COPY packages/ packages/
COPY services/${SERVICE}/ services/${SERVICE}/
RUN uv sync --frozen --no-dev --no-editable --package finance-${SERVICE}

FROM python:3.14.2-slim
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ARG SERVICE
ARG PORT
ENV SERVICE=${SERVICE} PORT=${PORT}
USER 10001
CMD ["sh", "-c", "exec .venv/bin/uvicorn finance_${SERVICE}:app --host 0.0.0.0 --port ${PORT}"]
