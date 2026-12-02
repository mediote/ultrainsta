#!/bin/sh
# Receptor público de webhooks em 127.0.0.1:<INSTAGRAM_PORT> (padrão 3790), fora do Docker.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${INSTAGRAM_ENV_FILE:-$ROOT/.env}"
PORT="${INSTAGRAM_PORT:-$(sed -n 's/^INSTAGRAM_PORT=//p' "$ENV_FILE" 2>/dev/null | head -1)}"
# Sem log de acesso: a query string da verificação carrega o verify token.
exec uv run uvicorn insta_webhooks.main:app --host 127.0.0.1 --port "${PORT:-3790}" --no-access-log
