# Worker dos agentes: IA e fila, sem navegador.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1 UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 INSTA_ROOT=/app

RUN useradd --create-home --uid 1000 app && mkdir -p /app/data /app/posts /opt/venv && chown app:app /app /app/data /app/posts /opt/venv
USER app
WORKDIR /app

COPY --chown=app:app pyproject.toml uv.lock ./
COPY --chown=app:app packages ./packages
COPY --chown=app:app services ./services
RUN uv sync --frozen --no-dev --no-editable --package insta-worker

CMD ["python", "-m", "insta_worker.main"]
