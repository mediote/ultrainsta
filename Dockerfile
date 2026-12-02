# Imagem única para o receptor de webhooks e para a API do painel.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1 UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1

# Chromium e fontes: a API do painel gera as imagens dos slides.
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-inter fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
ENV CHROME_BIN=/usr/bin/chromium

# Usuário sem privilégios: o Claude Code (rascunhos por IA) roda dentro da API do painel.
RUN useradd --create-home --uid 1000 app && mkdir -p /app/data /app/posts /opt/venv && chown app:app /app /app/data /app/posts /opt/venv
USER app
WORKDIR /app

COPY --chown=app:app pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY --chown=app:app insta_agent ./insta_agent
RUN uv sync --frozen --no-dev

EXPOSE 3790 3791
CMD ["uvicorn", "insta_agent.main:app", "--host", "0.0.0.0", "--port", "3790", "--no-access-log"]
