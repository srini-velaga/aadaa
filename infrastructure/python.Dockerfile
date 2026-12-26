FROM ghcr.io/astral-sh/uv:0.9.28@sha256:59240a65d6b57e6c507429b45f01b8f2c7c0bbeee0fb697c41a39c6a8e3a4cfb AS uv
FROM python:3.14.11-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS builder
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ARG SERVICE
COPY pyproject.toml uv.lock ./
COPY database/ database/
COPY packages/ packages/
COPY services/${SERVICE}/ services/${SERVICE}/
ENV UV_COMPILE_BYTECODE=1
RUN uv sync --frozen --no-dev --no-editable --package finance-${SERVICE}

FROM python:3.14.11-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ARG SERVICE
ARG PORT
ENV SERVICE=${SERVICE} PORT=${PORT}
# The slim image omits compiled files and the runtime user cannot save them, so
# every cold start would compile again. This cuts startup by about three quarters.
RUN python -m compileall -q -x "test|idlelib|site-packages" /usr/local/lib/python3.14
USER 10001
CMD ["sh", "-c", "exec .venv/bin/uvicorn finance_${SERVICE}:app --host 0.0.0.0 --port ${PORT}"]
