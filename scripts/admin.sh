#!/bin/sh
# API do painel: só em 127.0.0.1, FORA do túnel. Publica e envia mensagens pela conta.
set -eu
cd "$(dirname "$0")/.."
exec uv run uvicorn insta_agent.admin:admin_app --host 127.0.0.1 --port "${INSTA_ADMIN_PORT:-3791}" --no-access-log
