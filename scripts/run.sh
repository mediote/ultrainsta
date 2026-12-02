#!/bin/sh
# Sobe o receptor em 127.0.0.1:<INSTAGRAM_PORT> (padrão 3790).
set -eu
cd "$(dirname "$0")/.."
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${INSTAGRAM_ENV_FILE:-$ROOT/.env}"
[ -f "$ENV_FILE" ] || ENV_FILE="$HOME/.claude/channels/instagram/.env"
PORT="${INSTAGRAM_PORT:-$(sed -n 's/^INSTAGRAM_PORT=//p' "$ENV_FILE" 2>/dev/null | head -1)}"
# Sem log de acesso: a query string da verificação carrega o verify token.
exec uv run uvicorn insta_agent.main:app --host 127.0.0.1 --port "${PORT:-3790}" --no-access-log
